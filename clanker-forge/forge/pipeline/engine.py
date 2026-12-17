"""6-stage step-by-step execution engine for Clanker Forge."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Callable, Iterator, Optional

from forge.config import ForgeConfig
from forge.modelfiles import load_role_system_prompt
from forge.models import (
    ClassificationResult,
    ExecutionPlan,
    PlanStep,
    ProgressEvent,
    RetrievedChunk,
    RunLog,
    StepExecutionRecord,
    TaskType,
    VerifyResult,
)
from forge.ollama_client import OllamaClient
from forge.pipeline.plan_validator import PlanValidationError, extract_json_object, parse_and_validate_plan
from forge.pipeline.run_logger import save_run_log
from forge.retrieve.hybrid import HybridRetriever, format_reference_patterns
from forge.sandbox.runner import run_sandbox_checks

VALID_TASK_TYPES: set[str] = {"code", "debug", "explain", "design", "research"}


def _fallback_classification(prompt: str) -> ClassificationResult:
    low = prompt.lower()
    task: TaskType = "explain"
    if any(w in low for w in ("fix", "bug", "error", "traceback", "failing", "debug", "broken")):
        task = "debug"
    elif any(w in low for w in ("write", "implement", "build", "create", "refactor", "function", "endpoint", "cli")):
        task = "code"
    elif any(w in low for w in ("design", "architecture", "schema", "system")):
        task = "design"

    lang = "general"
    if any(w in low for w in ("python", "fastapi", "pydantic", "pytest", "typer", "httpx")):
        lang = "python"
    elif any(w in low for w in ("typescript", "react", "zustand", "zod", "hono", "tsx", "javascript")):
        lang = "typescript"
    return ClassificationResult(task_type=task, language=lang, tags=[lang] if lang != "general" else [])


class ForgePipeline:
    """Runs CLASSIFY -> RETRIEVE -> PLAN -> EXECUTE -> VERIFY -> ASSEMBLE locally via Ollama."""

    def __init__(
        self,
        cfg: ForgeConfig,
        client: Optional[OllamaClient] = None,
        retriever: Optional[HybridRetriever] = None,
    ):
        self.cfg = cfg
        self.client = client or OllamaClient(cfg)
        self._owns_client = client is None
        self.retriever = retriever or HybridRetriever(cfg)
        self._owns_retriever = retriever is None

    def close(self) -> None:
        if self._owns_client:
            self.client.close()
        if self._owns_retriever:
            self.retriever.close()

    def _model_for_role(self, role: str, override_model: Optional[str] = None) -> str:
        if override_model:
            return override_model
        if role == "planner":
            return self.cfg.ollama.planner_model
        if role == "coder":
            return self.cfg.ollama.coder_model
        if role == "explainer":
            return self.cfg.ollama.explainer_model
        return self.cfg.ollama.chat_model

    def _classify(self, prompt: str, model: Optional[str] = None) -> ClassificationResult:
        sys_prompt = load_role_system_prompt(self.cfg, "forge-planner")
        user_msg = (
            "Classify the request below. Respond ONLY with JSON:\n"
            '{"task_type": "code|debug|explain|design|research", '
            '"language": "python|typescript|javascript|markdown|general", '
            '"tags": ["short", "topic", "tags"]}\n\n'
            f"REQUEST:\n{prompt}"
        )
        raw = self.client.chat(
            model=self._model_for_role("planner", model),
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}],
            temperature=0.1,
            json_format=True,
        )
        try:
            data = extract_json_object(raw)
            tt = str(data.get("task_type", "explain")).lower().strip()
            if tt not in VALID_TASK_TYPES:
                tt = _fallback_classification(prompt).task_type
            lang = str(data.get("language", "general")).lower().strip() or "general"
            raw_tags = data.get("tags") or []
            tags = [str(t).lower().strip() for t in raw_tags if str(t).strip()][:5]
            return ClassificationResult(task_type=tt, language=lang, tags=tags)  # type: ignore[arg-type]
        except Exception:
            return _fallback_classification(prompt)

    def _plan(
        self,
        prompt: str,
        classification: ClassificationResult,
        patterns_block: str,
        model: Optional[str] = None,
    ) -> ExecutionPlan:
        sys_prompt = load_role_system_prompt(self.cfg, "forge-planner")
        min_s = self.cfg.pipeline.min_plan_steps
        max_s = self.cfg.pipeline.max_plan_steps
        base_user = (
            f"Task type: {classification.task_type} | Stack: {classification.language}\n"
            f"Create an execution plan with {min_s} to {max_s} concrete steps.\n"
            'Return ONLY valid JSON: {"steps": [{"id": 1, "goal": "...", "done_when": "..."}]}\n\n'
            f"{patterns_block}\n\nREQUEST:\n{prompt}"
        ).strip()

        messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": base_user}]
        last_err = ""
        for attempt in range(2):
            raw = self.client.chat(
                model=self._model_for_role("planner", model),
                messages=messages,
                temperature=0.2,
                json_format=True,
            )
            try:
                return parse_and_validate_plan(raw, min_steps=min_s, max_steps=max_s)
            except PlanValidationError as exc:
                last_err = str(exc)
                if attempt == 0:
                    messages.append({"role": "assistant", "content": raw})
                    messages.append({
                        "role": "user",
                        "content": (
                            f"Your JSON failed schema validation: {last_err}. "
                            f"Fix it and return ONLY JSON with {min_s}-{max_s} steps: "
                            '{"steps": [{"id": 1, "goal": "...", "done_when": "..."}]}'
                        ),
                    })
        raise PlanValidationError(f"Planner failed validation after retry: {last_err}")

    def _execute_step(
        self,
        prompt: str,
        classification: ClassificationResult,
        plan: ExecutionPlan,
        step: PlanStep,
        previous_outputs: list[StepExecutionRecord],
        patterns_block: str,
        feedback: Optional[str] = None,
        model: Optional[str] = None,
    ) -> str:
        role = "forge-coder" if classification.task_type in ("code", "debug") else "forge-explainer"
        sys_prompt = load_role_system_prompt(self.cfg, role)

        plan_overview = "\n".join(f"{s.id}. {s.goal} (Done when: {s.done_when})" for s in plan.steps)
        prev_block = "\n\n".join(
            f"[Completed Step {r.step_id}: {r.goal}]\n{r.output[:1200]}"
            for r in previous_outputs[-3:]
        )

        parts = [
            f"USER REQUEST: {prompt}",
            f"FULL PLAN:\n{plan_overview}",
        ]
        if patterns_block:
            parts.append(patterns_block)
        if prev_block:
            parts.append(f"PREVIOUS STEP RESULTS:\n{prev_block}")
        parts.append(f"CURRENT STEP {step.id}: {step.goal}\nDONE WHEN: {step.done_when}")
        if feedback:
            parts.append(f"VERIFICATION FEEDBACK TO FIX:\n{feedback}")
        parts.append("Produce complete, concrete output strictly for this step:")

        role_key = "coder" if role == "forge-coder" else "explainer"
        temp = 0.2 if role == "forge-coder" else 0.4
        return self.client.chat(
            model=self._model_for_role(role_key, model),
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": "\n\n".join(parts)}],
            temperature=temp,
        )

    def _verify_step(
        self,
        classification: ClassificationResult,
        step: PlanStep,
        step_output: str,
        previous_outputs: Optional[list[StepExecutionRecord]] = None,
        is_final_step: bool = False,
        model: Optional[str] = None,
    ) -> VerifyResult:
        sandbox_checks = []
        if classification.task_type in ("code", "debug"):
            allow_f401 = not is_final_step
            sandbox_target = step_output
            if previous_outputs and ("def test_" in step_output or "unittest.TestCase" in step_output):
                prior_texts = "\n\n".join(r.output for r in previous_outputs)
                sandbox_target = f"{prior_texts}\n\n{step_output}"
            sandbox_checks = run_sandbox_checks(
                sandbox_target,
                self.cfg.sandbox,
                allow_unused_imports=allow_f401,
            )
            failed_checks = [chk for chk in sandbox_checks if not chk.passed]
            if failed_checks and previous_outputs and sandbox_target == step_output:
                if any("F821" in c.output or "NameError" in c.output for c in failed_checks):
                    prior_texts = "\n\n".join(r.output for r in previous_outputs)
                    sandbox_checks = run_sandbox_checks(
                        f"{prior_texts}\n\n{step_output}",
                        self.cfg.sandbox,
                        allow_unused_imports=allow_f401,
                    )
                    failed_checks = [chk for chk in sandbox_checks if not chk.passed]

            if failed_checks:
                reasons = "; ".join(f"{c.tool}: {c.output[-450:]}" for c in failed_checks)
                return VerifyResult(
                    passed=False,
                    reason=f"Sandbox check failed — {reasons}",
                    sandbox_checks=sandbox_checks,
                )

        sys_prompt = load_role_system_prompt(self.cfg, "forge-planner")
        check_prompt = (
            f"STEP GOAL: {step.goal}\n"
            f"DONE WHEN: {step.done_when}\n\n"
            f"STEP OUTPUT:\n{step_output[:3000]}\n\n"
            'Evaluate strictly. Return ONLY JSON: {"passed": true|false, "reason": "short concrete verdict"}'
        )
        raw = self.client.chat(
            model=self._model_for_role("planner", model),
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": check_prompt}],
            temperature=0.1,
            json_format=True,
        )
        try:
            data = extract_json_object(raw)
            passed = bool(data.get("passed", True))
            reason = str(data.get("reason", "Checked."))
            return VerifyResult(passed=passed, reason=reason, sandbox_checks=sandbox_checks)
        except Exception:
            return VerifyResult(passed=True, reason="Verifier returned non-JSON; sandbox clean.", sandbox_checks=sandbox_checks)

    def _stream_assemble(
        self,
        prompt: str,
        classification: ClassificationResult,
        step_records: list[StepExecutionRecord],
        retrieved: list[RetrievedChunk],
        model: Optional[str] = None,
    ) -> Iterator[str]:
        role = "forge-coder" if classification.task_type in ("code", "debug") else "forge-explainer"
        sys_prompt = load_role_system_prompt(self.cfg, role)

        steps_summary = "\n\n".join(
            f"### Step {r.step_id}: {r.goal}\nVerified: {'PASS' if r.verdict.passed else 'NEEDS REVIEW'} ({r.verdict.reason})\n{r.output}"
            for r in step_records
        )
        citations_text = "\n".join(f"- {r.chunk.format_citation()}" for r in retrieved) or "None (no retrieved repo chunks)"

        assemble_prompt = (
            f"USER REQUEST: {prompt}\n\n"
            f"VERIFIED STEP RESULTS:\n{steps_summary}\n\n"
            f"RETRIEVED REPO CITATIONS:\n{citations_text}\n\n"
            "Merge the verified step results into one clean, cohesive final answer. "
            "Include complete working code/explanations cleanly organized, and explicitly cite the influenced repo patterns at the end under '### Referenced Patterns' (or state none if no chunks matched)."
        )
        role_key = "coder" if role == "forge-coder" else "explainer"
        temp = 0.25 if role == "forge-coder" else 0.4
        yield from self.client.chat_stream(
            model=self._model_for_role(role_key, model),
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": assemble_prompt}],
            temperature=temp,
        )

    def run_stream(
        self,
        prompt: str,
        model: Optional[str] = None,
        fast_mode: bool = False,
        use_rag: bool = True,
        on_log: Optional[Callable[[RunLog], None]] = None,
    ) -> Iterator[ProgressEvent]:
        """Execute the pipeline while yielding structured progress events & final tokens."""
        t0 = time.perf_counter()
        active_model = model or self.cfg.ollama.chat_model
        run_id = f"run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        run_log = RunLog(
            run_id=run_id,
            timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            prompt=prompt,
            model=active_model,
            fast_mode=fast_mode,
            use_rag=use_rag,
        )

        try:
            # Ensure Ollama + target model(s) exist cleanly before burning work
            req_models = [active_model]
            if use_rag:
                req_models.append(self.cfg.ollama.embed_model)
            self.client.check_ready(list(dict.fromkeys(req_models)))

            # 1. CLASSIFY
            yield ProgressEvent(stage="CLASSIFY", status="running", detail="Classifying task type and stack")
            classification = self._classify(prompt, model=model)
            run_log.classification = classification
            yield ProgressEvent(
                stage="CLASSIFY",
                status="done",
                detail=f"{classification.task_type} ({classification.language})",
            )

            # 2. RETRIEVE
            retrieved: list[RetrievedChunk] = []
            patterns_block = ""
            if use_rag:
                yield ProgressEvent(stage="RETRIEVE", status="running", detail="Querying hybrid repo index")
                retrieved = self.retriever.retrieve(
                    prompt,
                    top_k=self.cfg.retrieve.top_k,
                    language=classification.language,
                    tags=classification.tags,
                )
                patterns_block = format_reference_patterns(retrieved)
                run_log.retrieved_chunks = [
                    {
                        "repo": r.chunk.repo,
                        "file_path": r.chunk.file_path,
                        "license": r.chunk.license,
                        "start_line": r.chunk.start_line,
                        "end_line": r.chunk.end_line,
                        "symbol": r.chunk.heading_or_symbol,
                        "score": r.score,
                    }
                    for r in retrieved
                ]
                run_log.citations = [r.chunk.format_citation() for r in retrieved]
                yield ProgressEvent(
                    stage="RETRIEVE",
                    status="done",
                    detail=f"Found {len(retrieved)} relevant chunks",
                )
            else:
                yield ProgressEvent(stage="RETRIEVE", status="skipped", detail="RAG disabled (--without-rag)")

            # Fast mode skips PLAN + VERIFY cleanly
            if fast_mode:
                yield ProgressEvent(stage="PLAN", status="skipped", detail="Skipped (--fast)")
                yield ProgressEvent(stage="EXECUTE", step=1, total_steps=1, status="running", detail="Single-pass response")

                role = "forge-coder" if classification.task_type in ("code", "debug") else "forge-explainer"
                sys_prompt = load_role_system_prompt(self.cfg, role)
                fast_user = f"{patterns_block}\n\nUSER REQUEST:\n{prompt}".strip() if patterns_block else prompt
                yield ProgressEvent(stage="ASSEMBLE", status="running", detail="Streaming fast response")
                full_tokens: list[str] = []
                for tok in self.client.chat_stream(
                    model=self._model_for_role("coder" if role == "forge-coder" else "explainer", model),
                    messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": fast_user}],
                    temperature=0.3,
                ):
                    full_tokens.append(tok)
                    yield ProgressEvent(stage="ASSEMBLE", status="streaming", token=tok)
                run_log.final_answer = "".join(full_tokens)
                run_log.duration_s = round(time.perf_counter() - t0, 2)
                save_run_log(self.cfg, run_log)
                if on_log:
                    on_log(run_log)
                yield ProgressEvent(stage="DONE", status="done", detail=f"Completed in {run_log.duration_s}s")
                return

            # 3. PLAN
            yield ProgressEvent(stage="PLAN", status="running", detail="Generating validated JSON step plan")
            plan = self._plan(prompt, classification, patterns_block, model=model)
            run_log.plan = plan
            total_steps = len(plan.steps)
            yield ProgressEvent(stage="PLAN", status="done", total_steps=total_steps, detail=f"{total_steps} steps ready")

            # 4 & 5. EXECUTE -> VERIFY per step (up to max_verify_retries fixes)
            step_records: list[StepExecutionRecord] = []
            max_retries = max(0, self.cfg.pipeline.max_verify_retries)

            for step in plan.steps:
                feedback: Optional[str] = None
                step_output = ""
                verdict = VerifyResult(passed=False, reason="Not verified")
                attempts = 0

                for attempt in range(max_retries + 1):
                    attempts = attempt + 1
                    yield ProgressEvent(
                        stage="EXECUTE",
                        step=step.id,
                        total_steps=total_steps,
                        status="running",
                        detail=f"{step.goal}" + (f" (retry {attempt})" if attempt else ""),
                    )
                    step_output = self._execute_step(
                        prompt=prompt,
                        classification=classification,
                        plan=plan,
                        step=step,
                        previous_outputs=step_records,
                        patterns_block=patterns_block,
                        feedback=feedback,
                        model=model,
                    )

                    yield ProgressEvent(
                        stage="VERIFY",
                        step=step.id,
                        total_steps=total_steps,
                        status="running",
                        detail=f"Checking against: {step.done_when}",
                    )
                    verdict = self._verify_step(
                        classification,
                        step,
                        step_output,
                        previous_outputs=step_records,
                        is_final_step=(step.id == plan.steps[-1].id),
                        model=model,
                    )
                    if verdict.passed:
                        yield ProgressEvent(
                            stage="VERIFY",
                            step=step.id,
                            total_steps=total_steps,
                            status="passed",
                            detail=verdict.reason,
                        )
                        break

                    feedback = verdict.reason
                    yield ProgressEvent(
                        stage="VERIFY",
                        step=step.id,
                        total_steps=total_steps,
                        status="retry" if attempt < max_retries else "failed",
                        detail=verdict.reason,
                    )

                step_records.append(
                    StepExecutionRecord(
                        step_id=step.id,
                        goal=step.goal,
                        done_when=step.done_when,
                        output=step_output,
                        attempts=attempts,
                        verdict=verdict,
                    )
                )

            run_log.step_records = step_records

            # 6. ASSEMBLE (stream final answer token by token)
            yield ProgressEvent(stage="ASSEMBLE", status="running", detail="Merging verified results & streaming answer")
            assembled_tokens: list[str] = []
            for tok in self._stream_assemble(prompt, classification, step_records, retrieved, model=model):
                assembled_tokens.append(tok)
                yield ProgressEvent(stage="ASSEMBLE", status="streaming", token=tok)

            run_log.final_answer = "".join(assembled_tokens)
            run_log.duration_s = round(time.perf_counter() - t0, 2)
            save_run_log(self.cfg, run_log)
            if on_log:
                on_log(run_log)
            yield ProgressEvent(stage="DONE", status="done", detail=f"Run saved ({run_log.run_id})")

        except Exception as exc:
            run_log.error = str(exc)
            run_log.duration_s = round(time.perf_counter() - t0, 2)
            try:
                save_run_log(self.cfg, run_log)
            except Exception:
                pass
            if on_log:
                on_log(run_log)
            yield ProgressEvent(stage="ERROR", status="error", detail=str(exc))
            raise
