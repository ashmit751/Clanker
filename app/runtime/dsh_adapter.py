"""
DeepSeek Harness (DSH) Async Runtime Adapter for Clanker V2.

Spawns one persistent headless `dsh --profile sdk` child process communicating
over newline-delimited JSON-RPC 2.0 on stdin/stdout (zero Electron/Web UI bloat).
All framework-specific wire details stay encapsulated in this module.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.runtime.base import (
    AgentRuntimeAdapter,
    ApprovalOutcome,
    PendingApproval,
    RuntimeEvent,
    RuntimeHealth,
)
from app.runtime.execution_policy import build_execution_directive, classify_task
from app.runtime.safe_tools import classify_tool_permission
from app.services.ollama_proxy_service import ollama_proxy_service

logger = get_logger(__name__)


class DshProtocolError(RuntimeError):
    """Raised when DeepSeek Harness returns a JSON-RPC error or exits unexpectedly."""


class DshRuntimeAdapter(AgentRuntimeAdapter):
    """Async JSON-RPC 2.0 supervisor for the isolated DeepSeek Harness runtime."""

    def __init__(
        self,
        *,
        runtime_dir: Optional[str | Path] = None,
        dsh_home: Optional[str | Path] = None,
        profile: Optional[str] = None,
        patch_file: Optional[str | Path] = None,
        proxy_url: Optional[str] = None,
        proxy_key: Optional[str] = None,
    ):
        repo_root = Path(__file__).resolve().parents[2]
        self.repo_root = repo_root
        self.runtime_dir = Path(runtime_dir or settings.DSH_RUNTIME_DIR)
        if not self.runtime_dir.is_absolute():
            self.runtime_dir = (repo_root / self.runtime_dir).resolve()
        self.dsh_bin = self.runtime_dir / "node_modules" / "@deepseek-ai" / "dsh" / "lib" / "bin.js"
        self.patch_file = Path(patch_file) if patch_file else (self.runtime_dir / "clanker.cordis.patch.yml")
        self.dsh_home = Path(dsh_home or settings.DSH_HOME)
        if not self.dsh_home.is_absolute():
            self.dsh_home = (repo_root / self.dsh_home).resolve()
        self.profile = profile or settings.DSH_PROFILE or "sdk"
        self.proxy_url = proxy_url or f"http://127.0.0.1:{settings.APP_PORT}/api/ollama/v1"
        self.proxy_key = proxy_key or ollama_proxy_service.proxy_key

        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader_task: Optional[asyncio.Task[None]] = None
        self._stderr_task: Optional[asyncio.Task[None]] = None
        self._start_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()

        self._next_id = 1
        self._pending_responses: dict[int, asyncio.Future[Any]] = {}
        self._session_queues: dict[str, asyncio.Queue[RuntimeEvent]] = {}
        self._pending_approvals: dict[str, tuple[PendingApproval, asyncio.Future[ApprovalOutcome]]] = {}
        self._active_sessions: set[str] = set()
        self._attached_sessions: set[str] = set()
        self._stderr_tail: list[str] = []

        self._initialized = False
        self._init_cwd: Optional[str] = None
        self._active_model: str = settings.OLLAMA_MODEL
        self._server_version: Optional[str] = None
        self._last_error: Optional[str] = None

    @property
    def provider_name(self) -> str:
        return "deepseek-harness"

    def is_available(self) -> bool:
        return bool(shutil.which("node")) and self.dsh_bin.exists() and self.patch_file.exists()

    def _build_env(self, model: str, permission_mode: str) -> dict[str, str]:
        env = dict(os.environ)
        env["DSH_HOME"] = str(self.dsh_home)
        env["DSH_TELEMETRY_DISABLED"] = "1"
        env["DSH_TELEMETRY_MODE"] = "DISABLED"
        env["DSH_PERMISSION_MODE"] = permission_mode
        env["CLANKER_OLLAMA_KEY"] = self.proxy_key
        env["CLANKER_OLLAMA_PROXY_URL"] = self.proxy_url
        env["CLANKER_OLLAMA_MODEL"] = model
        env["CLANKER_GATEWAY_URL"] = f"http://127.0.0.1:{settings.APP_PORT}"
        venv_py = self.repo_root / "venv" / "Scripts" / "python.exe"
        env["CLANKER_PYTHON"] = str(venv_py) if venv_py.exists() else "python"
        env["CLANKER_MCP_SCRIPT"] = str((self.repo_root / "app" / "runtime" / "clanker_mcp_server.py").resolve())
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    async def start(
        self,
        *,
        cwd: Optional[str] = None,
        model: Optional[str] = None,
        permission_mode: str = "workspace-write",
    ) -> bool:
        """Start (or reuse) the persistent DSH stdio runtime and run `initialize`."""
        async with self._start_lock:
            if self._proc is not None and self._proc.returncode is None and self._initialized:
                return True

            if not self.is_available():
                self._last_error = f"DeepSeek Harness binary or Node.js missing at {self.dsh_bin}"
                logger.warning(self._last_error)
                return False

            self.dsh_home.mkdir(parents=True, exist_ok=True)
            resolved_cwd = str(Path(cwd).resolve()) if cwd else str(self.repo_root)
            chosen_model = model or settings.OLLAMA_MODEL
            env = self._build_env(chosen_model, permission_mode)

            cmd = [
                "node",
                str(self.dsh_bin),
                "--profile",
                self.profile,
                "--patch",
                str(self.patch_file),
            ]
            logger.info(f"Starting DeepSeek Harness runtime: {' '.join(cmd)} (DSH_HOME={self.dsh_home})")
            self._stderr_tail.clear()
            self._last_error = None

            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=resolved_cwd,
                env=env,
                limit=16 * 1024 * 1024,
            )
            self._reader_task = asyncio.create_task(self._read_stdout_loop(), name="dsh-stdout-reader")
            self._stderr_task = asyncio.create_task(self._read_stderr_loop(), name="dsh-stderr-reader")

            try:
                init_res = await self._send_request(
                    "initialize",
                    {
                        "cwd": resolved_cwd,
                        "approvalRequests": True,
                        "provider": "clanker-ollama",
                        "model": chosen_model,
                    },
                    timeout=35.0,
                )
                server_info = (init_res or {}).get("serverInfo") or {}
                self._server_version = str(server_info.get("version") or "unknown")
                self._active_model = chosen_model
                self._init_cwd = resolved_cwd
                self._initialized = True
                logger.info(
                    f"DeepSeek Harness initialized (name={server_info.get('name')}, version={self._server_version}, model={chosen_model})"
                )
                return True
            except Exception as exc:
                self._last_error = str(exc)
                logger.error(f"DeepSeek Harness initialize failed: {exc} | stderr={self._stderr_tail[-5:]}")
                await self.stop()
                return False

    async def stop(self) -> None:
        """Gracefully shut down DSH and fail closed any pending approvals/requests."""
        self._initialized = False

        # Cancel all waiting approvals (fail closed)
        for req_id, (_pending, fut) in list(self._pending_approvals.items()):
            if not fut.done():
                fut.set_result("cancelled")
            self._pending_approvals.pop(req_id, None)

        proc = self._proc
        if proc is not None and proc.returncode is None:
            try:
                await asyncio.wait_for(self._send_request("shutdown", None, timeout=2.0), timeout=2.5)
            except Exception:
                pass
            if proc.stdin and not proc.stdin.is_closing():
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    proc.kill()

        for task in (self._reader_task, self._stderr_task):
            if task and not task.done():
                task.cancel()
        self._reader_task = None
        self._stderr_task = None
        self._proc = None

        for fut in self._pending_responses.values():
            if not fut.done():
                fut.set_exception(DshProtocolError("DeepSeek Harness runtime stopped."))
        self._pending_responses.clear()
        self._active_sessions.clear()
        self._attached_sessions.clear()

    async def health(self) -> RuntimeHealth:
        running = self._proc is not None and self._proc.returncode is None and self._initialized
        return RuntimeHealth(
            provider=self.provider_name,
            available=self.is_available(),
            running=running,
            version=self._server_version,
            active_model=self._active_model,
            active_sessions=len(self._active_sessions),
            pending_approvals=len(self._pending_approvals),
            details={
                "profile": self.profile,
                "dsh_home": str(self.dsh_home),
                "patch_file": str(self.patch_file),
                "proxy_url": self.proxy_url,
                "init_cwd": self._init_cwd,
                "stderr_tail": self._stderr_tail[-5:],
            },
            error=self._last_error,
        )

    async def _write_json(self, obj: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None or self._proc.returncode is not None:
            raise DshProtocolError("DeepSeek Harness process is not running.")
        line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        async with self._write_lock:
            self._proc.stdin.write(line)
            await self._proc.stdin.drain()

    async def _send_request(self, method: str, params: Any = None, timeout: float = 120.0) -> Any:
        req_id = self._next_id
        self._next_id += 1
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending_responses[req_id] = fut
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        try:
            await self._write_json(msg)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending_responses.pop(req_id, None)

    async def _read_stderr_loop(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        try:
            while True:
                raw = await self._proc.stderr.readline()
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace").rstrip()
                if text:
                    self._stderr_tail.append(text)
                    if len(self._stderr_tail) > 40:
                        self._stderr_tail = self._stderr_tail[-40:]
                    logger.debug(f"[DSH stderr] {text}")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.debug(f"DSH stderr loop ended: {exc}")

    async def _read_stdout_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            while True:
                raw = await self._proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    frame = json.loads(line)
                except json.JSONDecodeError:
                    # Non-JSON noise on stdout is ignored per dsh-sdk-protocol framing rules
                    logger.debug(f"[DSH stdout non-JSON] {line[:200]}")
                    continue

                if "id" in frame and "method" in frame:
                    # Server-to-client request (e.g., approval/request or user-question/ask)
                    asyncio.create_task(self._handle_server_request(frame))
                elif "id" in frame:
                    # Response to our outbound request
                    rid = frame["id"]
                    fut = self._pending_responses.get(rid)
                    if fut and not fut.done():
                        if "error" in frame and frame["error"] is not None:
                            err = frame["error"]
                            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                            fut.set_exception(DshProtocolError(msg))
                        else:
                            fut.set_result(frame.get("result"))
                elif "method" in frame:
                    self._handle_notification(frame["method"], frame.get("params") or {})
        except asyncio.CancelledError:
            return
        except Exception as exc:
            self._last_error = f"DSH stdout reader failed: {exc}"
            logger.error(self._last_error)
        finally:
            # Notify any waiting sessions that transport closed
            for sid, q in list(self._session_queues.items()):
                q.put_nowait(RuntimeEvent(type="error", text="DeepSeek Harness runtime disconnected."))
                q.put_nowait(RuntimeEvent(type="done", text="disconnected"))
            for fut in self._pending_responses.values():
                if not fut.done():
                    fut.set_exception(DshProtocolError("DeepSeek Harness closed stdout unexpectedly."))

    async def _handle_server_request(self, frame: dict[str, Any]) -> None:
        rpc_id = frame["id"]
        method = frame["method"]
        params = frame.get("params") or {}

        if method == "approval/request":
            req_id = f"apr_{uuid.uuid4().hex[:10]}"
            sid = str(params.get("sessionId") or "")
            tool_name = str(params.get("toolName") or "unknown")
            reason = str(params.get("reason") or f"DeepSeek Harness requested permission to run '{tool_name}'.")
            call_id = params.get("callId")
            perm_level = classify_tool_permission(tool_name, reason)
            pending = PendingApproval(
                request_id=req_id,
                session_id=sid,
                tool_name=tool_name,
                permission_level=perm_level,
                reason=reason,
                call_id=call_id,
            )
            fut: asyncio.Future[ApprovalOutcome] = asyncio.get_running_loop().create_future()
            self._pending_approvals[req_id] = (pending, fut)

            q = self._session_queues.get(sid)
            if q is not None:
                await q.put(
                    RuntimeEvent(
                        type="approval_request",
                        text=f"Approval required for '{tool_name}' ({perm_level.value}): {reason}",
                        data=pending.to_dict(),
                    )
                )

            try:
                outcome = await asyncio.wait_for(fut, timeout=180.0)
            except asyncio.TimeoutError:
                outcome = "rejected"
            except Exception:
                outcome = "cancelled"
            finally:
                self._pending_approvals.pop(req_id, None)

            try:
                await self._write_json({"jsonrpc": "2.0", "id": rpc_id, "result": {"outcome": outcome}})
            except Exception as exc:
                logger.warning(f"Failed sending approval response for {req_id}: {exc}")
            return

        if method == "user-question/ask":
            # Default safe dismissal in Phase 1 (interactive user-question UI added in Phase 3+)
            try:
                await self._write_json({"jsonrpc": "2.0", "id": rpc_id, "result": {"cancelled": True}})
            except Exception:
                pass
            return

        try:
            await self._write_json(
                {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32601, "message": f"Method not handled by Clanker Gateway: {method}"},
                }
            )
        except Exception:
            pass

    def _handle_notification(self, method: str, params: dict[str, Any]) -> None:
        sid = str(params.get("sessionId") or "")
        q = self._session_queues.get(sid)

        if method == "session.event":
            ev = params.get("event") or {}
            ev_type = str(ev.get("type") or "")
            data = ev.get("data") or {}
            if q is None:
                return

            if ev_type == "turn/start":
                q.put_nowait(RuntimeEvent(type="stage", text="Understanding request...", data={"event": ev_type}))
            elif ev_type == "step/start":
                q.put_nowait(RuntimeEvent(type="stage", text="Processing step...", data={"event": ev_type}))
            elif ev_type == "tool/call":
                tname = str(data.get("name") or data.get("toolName") or data.get("tool") or "tool")
                targs = data.get("arguments") or data.get("args") or data.get("input") or {}
                q.put_nowait(
                    RuntimeEvent(
                        type="tool_call",
                        text=f"Calling tool `{tname}`",
                        data={"name": tname, "arguments": targs, "call_id": data.get("callId") or data.get("id")},
                    )
                )
            elif ev_type == "tool/result":
                tname = str(data.get("name") or data.get("toolName") or data.get("tool") or "tool")
                is_err = bool(data.get("isError"))
                q.put_nowait(
                    RuntimeEvent(
                        type="tool_result",
                        text=f"Tool `{tname}` {'failed' if is_err else 'completed'}",
                        data={"name": tname, "is_error": is_err, "call_id": data.get("callId") or data.get("id")},
                    )
                )
            elif ev_type == "assistant/message":
                msg = data.get("message") or {}
                blocks = msg.get("content") or []
                text_out = self._extract_text_blocks(blocks)
                if text_out:
                    q.put_nowait(RuntimeEvent(type="content", text=text_out, data={"committed": True}))
            elif ev_type == "assistant/attempt":
                err = data.get("error") or {}
                if err:
                    q.put_nowait(RuntimeEvent(type="error", text=str(err.get("message") or err)))
            elif ev_type == "turn/end":
                q.put_nowait(RuntimeEvent(type="done", text="turn_end", data={"event": ev_type}))
            else:
                q.put_nowait(RuntimeEvent(type="session_event", text=ev_type, data={"event": ev_type}))
            return

        if method == "session.status":
            status = params.get("status")
            if status == "running":
                self._active_sessions.add(sid)
            elif status == "idle":
                self._active_sessions.discard(sid)
            return

        if method == "session.query.completed" and q is not None:
            final_text = str(params.get("finalResponse") or "")
            q.put_nowait(
                RuntimeEvent(
                    type="done",
                    text=str(params.get("finishReason") or "completed"),
                    data={"final_response": final_text},
                )
            )

    @staticmethod
    def _extract_text_blocks(blocks: Any) -> str:
        if isinstance(blocks, str):
            return blocks
        if not isinstance(blocks, list):
            return ""
        parts: list[str] = []
        for b in blocks:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(str(b.get("text") or ""))
        return "".join(parts)

    async def set_working_directory(self, session_id: str, cwd: str) -> str:
        res = await self._send_request(
            "session/working-directory/set",
            {"sessionId": session_id, "path": str(Path(cwd).resolve())},
            timeout=15.0,
        )
        return str((res or {}).get("cwd") or cwd)

    async def run_stream(
        self,
        session_id: str,
        prompt: str,
        *,
        model: Optional[str] = None,
        cwd: Optional[str] = None,
        permission_mode: str = "workspace-write",
        time_zone: Optional[str] = None,
    ) -> AsyncIterator[RuntimeEvent]:
        """
        Execute one turn on DeepSeek Harness and yield normalized live events.
        Pairs DSH's durable `session.event` lifecycle stream with real-time token chunks.
        """
        target_model = (model or self._active_model or settings.OLLAMA_MODEL).strip()
        if not self._initialized or (target_model != self._active_model and len(self._active_sessions) == 0):
            if self._initialized and target_model != self._active_model:
                # Restart with updated default model route (safe while no active session is running)
                await self.stop()
            ok = await self.start(cwd=cwd, model=target_model, permission_mode=permission_mode)
            if not ok:
                yield RuntimeEvent(type="error", text=self._last_error or "Failed to start DeepSeek Harness.")
                yield RuntimeEvent(type="done", text="error")
                return

        if cwd and self._init_cwd and str(Path(cwd).resolve()) != self._init_cwd:
            try:
                await self.set_working_directory(session_id, cwd)
            except Exception as exc:
                logger.warning(f"Could not set DSH session cwd to {cwd}: {exc}")

        q: asyncio.Queue[RuntimeEvent] = asyncio.Queue()
        self._session_queues[session_id] = q
        self._active_sessions.add(session_id)

        # Tap live Ollama proxy tokens so UI sees real-time streaming (DSH JSON-RPC commits assistant/message per step)
        streamed_any_live_token = False
        tool_calls_count = 0
        tool_errors_count = 0

        # Apply concise execution-first directive ONLY for actionable CREATE/MODIFY/EXECUTE requests.
        # ANSWER / PLAN / RESEARCH prompts remain untouched to preserve speed and avoid unneeded tool calls.
        task_cls = classify_task(prompt, has_active_ws=bool(cwd or self._init_cwd))
        effective_prompt = prompt
        if task_cls.requires_execution:
            directive = build_execution_directive(task_cls, workspace_path=cwd or self._init_cwd)
            if directive:
                effective_prompt = f"{directive}\n\nUSER REQUEST:\n{prompt}"

        async def _on_live_token(kind: str, chunk: str) -> None:
            nonlocal streamed_any_live_token
            if chunk:
                streamed_any_live_token = True
                await q.put(RuntimeEvent(type="thinking" if kind == "thinking" else "content", text=chunk, data={"live": True}))

        token_hook = ollama_proxy_service.register_token_listener(_on_live_token)
        wait_task: Optional[asyncio.Task[Any]] = None
        try:
            params: dict[str, Any] = {
                "sessionId": session_id,
                "contentBlocks": [{"type": "text", "text": effective_prompt}],
            }
            if time_zone:
                params["timeZone"] = time_zone

            yield RuntimeEvent(type="stage", text=f"Routing turn to DeepSeek Harness ({target_model})...")
            try:
                query_res = await self._send_request("session/query", params, timeout=30.0)
                self._attached_sessions.add(session_id)
            except DshProtocolError as exc:
                if "already exists" in str(exc).lower() and session_id not in self._attached_sessions:
                    logger.info(f"Resuming persisted DSH session '{session_id}' before querying.")
                    await self._send_request(
                        "session/resume",
                        {"sessionId": session_id, "permissionMode": permission_mode},
                        timeout=20.0,
                    )
                    self._attached_sessions.add(session_id)
                    query_res = await self._send_request("session/query", params, timeout=30.0)
                else:
                    raise
            if isinstance(query_res, dict) and query_res.get("kind") == "command":
                exec_res = query_res.get("execution") or {}
                result_obj = exec_res.get("result") or {}
                txt = str(result_obj.get("text") or "")
                if txt:
                    yield RuntimeEvent(type="content", text=txt)
                yield RuntimeEvent(type="done", text=str(result_obj.get("kind") or "completed"))
                return

            wait_task = asyncio.create_task(
                self._send_request("session/wait", {"sessionId": session_id}, timeout=settings.OLLAMA_TIMEOUT * 3)
            )
            while True:
                if wait_task.done() and q.empty():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=0.25)
                except asyncio.TimeoutError:
                    continue

                # Avoid duplicating text when live proxy streaming already delivered tokens for this message
                if ev.type == "content" and ev.data.get("committed") and streamed_any_live_token:
                    streamed_any_live_token = False
                    continue

                if ev.type == "tool_call":
                    tool_calls_count += 1
                elif ev.type == "tool_result" and ev.data.get("is_error"):
                    tool_errors_count += 1
                elif ev.type == "done":
                    ev.data.setdefault("task_class", task_cls.task_class.value)
                    ev.data.setdefault("tool_calls_count", tool_calls_count)
                    ev.data.setdefault("tool_errors_count", tool_errors_count)

                yield ev
                if ev.type == "done" and wait_task.done():
                    break

            if wait_task is not None:
                await wait_task
        except asyncio.CancelledError:
            await self.cancel_session(session_id)
            raise
        except Exception as exc:
            logger.error(f"DSH session '{session_id}' failed: {exc}")
            yield RuntimeEvent(type="error", text=str(exc))
            yield RuntimeEvent(type="done", text="error")
        finally:
            ollama_proxy_service.unregister_token_listener(token_hook)
            self._session_queues.pop(session_id, None)
            self._active_sessions.discard(session_id)
            if wait_task is not None and not wait_task.done():
                wait_task.cancel()

    async def cancel_session(self, session_id: str) -> bool:
        """Fail closed pending approvals for session and interrupt running state."""
        cancelled_any = False
        for req_id, (pending, fut) in list(self._pending_approvals.items()):
            if pending.session_id == session_id and not fut.done():
                fut.set_result("cancelled")
                cancelled_any = True
        if session_id in self._active_sessions:
            cancelled_any = True
        return cancelled_any

    def list_pending_approvals(self, session_id: Optional[str] = None) -> list[PendingApproval]:
        items = [pair[0] for pair in self._pending_approvals.values()]
        if session_id is not None:
            items = [item for item in items if item.session_id == session_id]
        return items

    async def resolve_approval(self, request_id: str, outcome: ApprovalOutcome) -> bool:
        entry = self._pending_approvals.get(request_id)
        if not entry:
            return False
        _pending, fut = entry
        if fut.done():
            return False
        fut.set_result(outcome)
        return True


dsh_runtime_adapter = DshRuntimeAdapter()
