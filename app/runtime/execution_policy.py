"""
Clanker V2 — Shared Task Classification, Execution-First Policy & Deployment Pre-flight.

Integrated across `unified_orchestrator.py`, `chat_engine.py`, `dsh_adapter.py`,
and `runtime_routes.py` so every Clanker entry point enforces execution over
passive instructions while respecting safety and authorization boundaries.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class TaskClass(str, Enum):
    ANSWER = "answer"
    PLAN = "plan"
    CREATE = "create"
    MODIFY = "modify"
    EXECUTE = "execute"
    RESEARCH = "research"


@dataclass
class TaskClassification:
    task_class: TaskClass
    requires_execution: bool
    requests_deployment: bool = False
    requests_local_run: bool = False
    is_storefront: bool = False
    is_web_app: bool = False
    is_automation: bool = False
    is_memory: bool = False
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["task_class"] = self.task_class.value
        return d


# ── Regex & keyword heuristics (intent over literal keywords) ────────────────

_EXPLICIT_PLAN_PATTERNS = (
    r"^(give me|create|write|draft|outline|make|propose)\s+(a\s+|an\s+)?(plan|roadmap|strategy|architecture|blueprint|steps|outline|checklist)\b",
    r"^plan\s+(out|how|the|a|my)\b",
    r"^how\s+should\s+(i|we)\s+(plan|architect|structure|approach|design)\b",
)

_PURE_ANSWER_STARTERS = (
    "explain ", "what is ", "what are ", "what does ", "what do ", "what happens ",
    "why is ", "why are ", "why does ", "why do ", "why did ", "why can't ", "why cant ",
    "how does ", "how do ", "how would ", "tell me about ", "teach me ",
    "who is ", "who was ", "describe ", "define ", "meaning of ",
    "difference between ", "give me an example of ", "brainstorm ",
    "help me understand ", "write a poem", "write a story", "write an essay",
    "can you explain ", "could you explain ", "can you describe ", "could you describe ",
    "can you tell me ", "could you tell me ", "can you teach ", "could you teach ",
)

_POLITE_PREFIX_RE = re.compile(
    r"^(please\s+|hey\s+|hi\s+|clanker[,:\s]+|can\s+you\s+|could\s+you\s+|would\s+you\s+|"
    r"help\s+me\s+|i\s+want\s+you\s+to\s+|i\s+need\s+you\s+to\s+|go\s+ahead\s+and\s+)+",
    re.IGNORECASE,
)

_DOC_SIGNALS = (
    "from my notes", "uploaded document", "uploaded pdf", "attached document",
    "summarize the pdf", "summarize this pdf", "summarize the document", "summarize this document",
    "compare the two", "compare both", "compare these documents", "on page",
    ".pdf", ".docx", ".csv", ".xlsx", ".pptx",
)

_DOC_PAGE_RE = re.compile(r"\bpage\s+\d+\b", re.IGNORECASE)

_RESEARCH_STARTERS = (
    "search the web", "search online", "browse the web", "browse the internet",
    "google ", "look up online", "look up on the web", "find online",
    "latest news", "current weather", "who won the", "current price of",
    "research ",
)

_MEMORY_SIGNALS = (
    "remember that", "remember this", "save this to my brain", "save to my brain",
    "save to brain", "save in my brain", "store in my brain", "what does my brain say",
    "search my brain", "check my memory", "search my notes", "do you remember",
    "what is my preference", "what are my preferences", "recall from brain",
)

_AUTOMATION_SIGNALS = (
    "remind me to", "set a reminder", "schedule a reminder", "create a reminder",
    "remind me every", "daily reminder", "schedule a task", "create an automation",
    "automate this", "every evening", "every morning", "every day at", "every weekday",
)

_ANALYSIS_SIGNALS = (
    "inspect my project", "inspect the project", "inspect my current project",
    "analyse my project", "analyze my project", "audit my project", "audit the codebase",
    "tell me what needs fixing", "find what needs fixing", "what needs fixing in my project",
    "check my project", "review this project", "review this codebase", "inspect this repo",
    "find bugs in this project", "what is broken in this project",
)

_STOREFRONT_SIGNALS = (
    "amazon-style", "amazon style", "amazon clone", "like amazon",
    "e-commerce", "ecommerce", "online store", "storefront", "shopping site",
    "shopping website", "marketplace", "product catalog", "shop website",
)

_WEB_ARTIFACT_WORDS = (
    "website", "web app", "webapp", "site", "storefront", "store", "portfolio",
    "landing page", "dashboard", "homepage", "frontend", "ui", "page", "app",
    "application", "clone", "tool", "tracker", "calculator", "game", "blog",
)

_CREATE_VERBS = (
    "build", "create", "make", "scaffold", "generate", "develop", "construct",
    "spin up", "set up", "setup", "start a new",
)

_MODIFY_VERBS = (
    "fix", "edit", "modify", "update", "change", "refactor", "patch", "repair",
    "rewrite", "rename", "replace", "remove", "delete", "add ", "implement",
    "improve", "optimize", "style", "wire up", "integrate",
)

_EXECUTE_SIGNALS = (
    "run the app", "run this app", "run the application", "run the project",
    "run the server", "run the tests", "run pytest", "run npm", "run tests",
    "run command", "run build", "npm install", "npm run", "pip install",
    "start the server", "start server", "start the dev server", "start dev server",
    "start the app", "start the application", "launch the app", "launch the site",
    "preview website", "preview the site", "host project", "host the project",
    "host it", "host this", "host online", "host website", "host the website",
    "deploy", "publish", "ship it", "put it online", "push live", "go live",
    "git commit", "git push", "git pull", "git status", "git diff",
    "build the project", "build project",
)

_DEPLOY_SIGNALS = (
    "deploy", "publish", "host it", "host online", "host this online",
    "host the website", "host website", "put it online", "make it live",
    "go live", "ship it", "production deploy", "vercel", "netlify",
    "cloudflare pages", "github pages", "fly.io", "render.com", "and host",
)

_LOCAL_RUN_SIGNALS = (
    "run the app", "run this app", "run the application", "run the project",
    "run it", "start the server", "start server", "start the dev server",
    "start dev server", "preview", "localhost", "host locally", "host project",
    "host the project", "serve project", "serve it",
)

_PASSIVE_TUTORIAL_PATTERNS = (
    r"\bfirst,\s+(create|install|open|run|set up|initialize)\b",
    r"\bstep\s+1\s*[:.\-]",
    r"\byou\s+(can|should|will need to|need to)\s+(create|run|install|open|deploy|build|edit|execute)\b",
    r"\bhere(?:'s| is)\s+(how\s+(?:to|you\s+can)|a\s+step-by-step)\b",
    r"\bopen\s+(?:your\s+)?terminal\b",
    r"\brun\s+the\s+following\s+command\b",
    r"\bi\s+(?:can't|cannot|am unable to)\s+(?:directly\s+)?(?:create|edit|run|deploy|modify|build|access)\b",
    r"\bto\s+deploy\s+(?:your|this|the)\s+(?:site|app|website|project)\b",
)


def _strip_polite_prefix(lower_text: str) -> str:
    return _POLITE_PREFIX_RE.sub("", lower_text).strip()


def is_external_deployment_request(text: str) -> bool:
    p = text.strip().lower()
    if any(p.startswith(s) for s in _PURE_ANSWER_STARTERS):
        return False
    if any(re.search(pat, p) for pat in _EXPLICIT_PLAN_PATTERNS):
        return False
    return any(sig in p for sig in _DEPLOY_SIGNALS)


def looks_like_passive_tutorial(text: str) -> bool:
    """Return True when an answer reads like step-by-step instructions instead of completed work."""
    raw = (text or "").strip().lower()
    if not raw:
        return False
    hits = sum(1 for pat in _PASSIVE_TUTORIAL_PATTERNS if re.search(pat, raw))
    if hits >= 2:
        return True
    # Single strong refusal/tutorial marker without completed-action phrasing
    strong_single = (
        r"\bstep\s+1\s*[:.\-]",
        r"\bhere(?:'s| is)\s+(?:how\s+(?:to|you\s+can)|a\s+step-by-step)\b",
        r"\bfirst,\s+(create|install|open|run|set up|initialize)\b",
        r"\bi\s+(?:can't|cannot|am unable to)\s+(?:directly\s+)?(?:create|edit|run|deploy|modify|build)\b",
    )
    if any(re.search(pat, raw) for pat in strong_single):
        return True
    return False


def classify_task(
    text: str,
    *,
    has_active_ws: bool = False,
    has_attached_docs: bool = False,
) -> TaskClassification:
    """
    Classify a user request into one of the six V2 execution-first TaskClasses:
    ANSWER, PLAN, CREATE, MODIFY, EXECUTE, or RESEARCH.
    """
    raw = (text or "").strip()
    p = raw.lower()
    core = _strip_polite_prefix(p)

    is_storefront = any(s in p for s in _STOREFRONT_SIGNALS)
    is_web_app = is_storefront or any(w in p for w in _WEB_ARTIFACT_WORDS)
    req_deploy = is_external_deployment_request(raw)
    req_local_run = any(s in p for s in _LOCAL_RUN_SIGNALS)

    # 1. Explicit Plan / Roadmap / Strategy request (stay non-mutating)
    if any(re.search(pat, core) for pat in _EXPLICIT_PLAN_PATTERNS) or any(
        re.search(pat, p) for pat in _EXPLICIT_PLAN_PATTERNS
    ):
        return TaskClassification(
            task_class=TaskClass.PLAN,
            requires_execution=False,
            is_web_app=is_web_app,
            reason="Explicit planning/roadmap request",
        )

    # 2. Pure conceptual explanations / code-example snippets / Q&A (before broad verbs)
    is_example_request = bool(
        re.search(r"\b(give me|show me|provide|write)\s+(a\s+|an\s+)?(concise\s+|short\s+|simple\s+|quick\s+)?(python\s+|js\s+|javascript\s+|json\s+|curl\s+|pytest\s+|code\s+)?example\b", p)
    )
    if (any(p.startswith(s) for s in _PURE_ANSWER_STARTERS) or is_example_request) and not any(
        k in p for k in ("in this file", "in my project", "and build", "and create", "and fix", "and deploy")
    ):
        return TaskClassification(
            task_class=TaskClass.ANSWER,
            requires_execution=False,
            reason="Conceptual explanation, example snippet, or factual question",
        )

    # 3. Document Q&A / analysis (non-mutating unless explicitly building a site/reminder)
    if (has_attached_docs or any(sig in p for sig in _DOC_SIGNALS) or _DOC_PAGE_RE.search(p)) and not (
        is_storefront or any(k in p for k in ("build me a portfolio", "create a responsive portfolio", "build a website", "remind me to", "every evening"))
    ):
        return TaskClassification(
            task_class=TaskClass.RESEARCH,
            requires_execution=False,
            reason="Document Q&A or analysis request",
        )

    # 4. Automation / scheduling
    if any(trig in p for trig in _AUTOMATION_SIGNALS):
        return TaskClassification(
            task_class=TaskClass.EXECUTE,
            requires_execution=True,
            is_automation=True,
            reason="Scheduled task or automation request",
        )

    # 5. Memory save vs recall
    if any(trig in p for trig in _MEMORY_SIGNALS):
        is_save = any(k in p for k in ("remember that", "remember this", "save", "store in"))
        return TaskClassification(
            task_class=TaskClass.MODIFY if is_save else TaskClass.RESEARCH,
            requires_execution=is_save,
            is_memory=True,
            reason="Obsidian Brain memory operation",
        )

    # 6. Read-only project inspection/analysis
    if any(trig in p for trig in _ANALYSIS_SIGNALS):
        return TaskClassification(
            task_class=TaskClass.RESEARCH,
            requires_execution=False,
            reason="Read-only project inspection/analysis",
        )

    # 7. Explicit CREATE requests (websites, storefronts, apps, files, projects)
    starts_with_create = any(core.startswith(v + " ") or core == v for v in _CREATE_VERBS)
    has_create_phrase = any(
        phrase in p
        for phrase in (
            "build me a", "build me an", "create me a", "create me an",
            "make me a", "make me an", "build a ", "build an ", "create a ",
            "create an ", "make a ", "make an ", "scaffold a ", "generate a ",
            "portfolio website", "responsive portfolio", "new project",
        )
    )
    if (starts_with_create or has_create_phrase) and (
        is_web_app
        or any(w in p for w in ("project", "file", "script", "api", "server", "backend", "component", "function", "module", "bot", "cli", "repo"))
        or is_storefront
    ):
        return TaskClassification(
            task_class=TaskClass.CREATE,
            requires_execution=True,
            requests_deployment=req_deploy,
            requests_local_run=req_local_run or is_web_app,
            is_storefront=is_storefront,
            is_web_app=is_web_app,
            reason="Actionable creation request (artifact/app/project)",
        )

    # 8. Web research (non-mutating)
    if any(core.startswith(w) for w in _RESEARCH_STARTERS) or "search google for" in p:
        return TaskClassification(
            task_class=TaskClass.RESEARCH,
            requires_execution=False,
            reason="Web research request",
        )

    # 9. Standalone DEPLOY / RUN / EXECUTE requests
    if any(sig in p for sig in _EXECUTE_SIGNALS) or req_deploy:
        return TaskClassification(
            task_class=TaskClass.EXECUTE,
            requires_execution=True,
            requests_deployment=req_deploy,
            requests_local_run=req_local_run or (not req_deploy),
            is_web_app=is_web_app,
            reason="Execution, run, test, or deployment request",
        )

    # 10. Explicit MODIFY requests
    starts_with_modify = any(core.startswith(v.strip() + " ") for v in _MODIFY_VERBS)
    has_file_ref = any(ext in p for ext in (".html", ".css", ".js", ".ts", ".tsx", ".py", ".json", ".md", "homepage", "navbar", "header", "footer", "codebase", "project", "file"))
    has_modify_phrase = any(
        sig in p
        for sig in (
            "fix the ", "fix my ", "fix this", "edit the ", "edit file",
            "modify the ", "modify file", "update the ", "update file",
            "refactor ", "add dark mode", "add a button", "add search",
            "change the code", "add a route", "add an endpoint", "add test",
        )
    )
    if has_modify_phrase or (starts_with_modify and (has_active_ws or has_file_ref)):
        return TaskClassification(
            task_class=TaskClass.MODIFY,
            requires_execution=True,
            requests_deployment=req_deploy,
            requests_local_run=req_local_run or ("run " in p and "app" in p),
            is_web_app=is_web_app,
            reason="Actionable modification request",
        )

    # 11. Questions / general conversation fallback
    if p.startswith(("how ", "what ", "why ", "when ", "where ", "who ", "which ", "is ", "are ", "does ", "do ")):
        return TaskClassification(
            task_class=TaskClass.ANSWER,
            requires_execution=False,
            reason="Conversational question",
        )

    return TaskClassification(
        task_class=TaskClass.ANSWER,
        requires_execution=False,
        reason="General conversation",
    )


# ── Deployment & Capability Pre-flight Checks (zero secret leakage) ──────────

_DEPLOY_PROVIDER_SPECS = [
    {
        "id": "vercel",
        "cli": "vercel",
        "label": "Vercel",
        "token_envs": ("VERCEL_TOKEN",),
        "auth_files": (".vercel/auth.json", "AppData/Roaming/com.vercel.cli/Data/auth.json"),
        "deploy_cmd": ["vercel", "--prod", "--yes"],
        "auth_hint": "Run `vercel login` or set `VERCEL_TOKEN` in your environment.",
    },
    {
        "id": "netlify",
        "cli": "netlify",
        "label": "Netlify",
        "token_envs": ("NETLIFY_AUTH_TOKEN",),
        "auth_files": (".config/netlify/config.json", "AppData/Roaming/netlify/Config/config.json"),
        "deploy_cmd": ["netlify", "deploy", "--prod"],
        "auth_hint": "Run `netlify login` or set `NETLIFY_AUTH_TOKEN` in your environment.",
    },
    {
        "id": "cloudflare-pages",
        "cli": "wrangler",
        "label": "Cloudflare Pages (Wrangler)",
        "token_envs": ("CLOUDFLARE_API_TOKEN",),
        "auth_files": (".wrangler/config/default.toml", ".config/.wrangler/config/default.toml"),
        "deploy_cmd": None,  # Requires explicit project name/dir; probed safely
        "auth_hint": "Run `wrangler login` or set `CLOUDFLARE_API_TOKEN` in your environment.",
    },
    {
        "id": "github-pages",
        "cli": "gh",
        "label": "GitHub CLI / Pages",
        "token_envs": ("GH_TOKEN", "GITHUB_TOKEN"),
        "auth_files": (".config/gh/hosts.yml", "AppData/Roaming/GitHub CLI/hosts.yml"),
        "deploy_cmd": None,  # Requires git remote + pages configuration
        "auth_hint": "Run `gh auth login` or set `GITHUB_TOKEN`, and push to a GitHub repository with Pages enabled.",
    },
]


def probe_deployment_capabilities(workspace_path: Optional[str | Path] = None) -> Dict[str, Any]:
    """
    Inspect real locally installed deployment CLIs, non-secret auth presence,
    and project readiness. NEVER returns or logs credential values.
    """
    home = Path.home()
    ws = Path(workspace_path).resolve() if workspace_path else None

    installed_tools: List[str] = []
    for tool in ("node", "npm", "python", "git", "gh", "vercel", "netlify", "wrangler", "cloudflared", "docker"):
        if shutil.which(tool):
            installed_tools.append(tool)

    providers: List[Dict[str, Any]] = []
    authorized_providers: List[str] = []
    blockers: List[str] = []

    for spec in _DEPLOY_PROVIDER_SPECS:
        cli_path = shutil.which(spec["cli"])
        has_env_token = any(bool(os.environ.get(env_name, "").strip()) for env_name in spec["token_envs"])
        has_auth_file = any((home / rel).exists() for rel in spec["auth_files"])
        installed = cli_path is not None
        authenticated = has_env_token or has_auth_file
        supports_auto_deploy = bool(spec["deploy_cmd"])

        providers.append(
            {
                "id": spec["id"],
                "label": spec["label"],
                "cli": spec["cli"],
                "installed": installed,
                "authenticated": authenticated,
                "supports_auto_deploy": supports_auto_deploy,
                "auth_hint": spec["auth_hint"],
            }
        )
        if installed and authenticated and supports_auto_deploy:
            authorized_providers.append(spec["id"])

    has_public_tunnel = "cloudflared" in installed_tools

    # Workspace readiness check
    has_index_html = False
    build_script: Optional[str] = None
    has_dist = False
    if ws and ws.exists():
        has_index_html = (ws / "index.html").exists()
        has_dist = (ws / "dist").exists() or (ws / "build").exists()
        pkg_file = ws / "package.json"
        if pkg_file.exists():
            try:
                pkg = json.loads(pkg_file.read_text(encoding="utf-8", errors="ignore"))
                scripts = pkg.get("scripts") or {}
                if isinstance(scripts.get("build"), str):
                    build_script = scripts["build"]
            except Exception:
                pass

    project_ready = has_index_html or has_dist or bool(build_script)
    can_deploy = len(authorized_providers) > 0

    if not can_deploy:
        any_installed = [p for p in providers if p["installed"]]
        if any_installed:
            names = ", ".join(p["label"] for p in any_installed)
            blockers.append(f"Deployment CLI detected ({names}), but no authenticated session or API token is configured.")
            next_action = any_installed[0]["auth_hint"]
        else:
            blockers.append("No supported deployment CLI (Vercel, Netlify, Wrangler, or GitHub CLI) is installed or authenticated on this machine.")
            next_action = (
                "Install and authenticate a free static host CLI (e.g. `npm i -g vercel && vercel login` "
                "or `npm i -g netlify-cli && netlify login`), or grant access to an authorized hosting account."
            )
    else:
        next_action = f"Ready to deploy using: {', '.join(authorized_providers)}."

    return {
        "workspace": str(ws) if ws else None,
        "installed_tools": installed_tools,
        "providers": providers,
        "authorized_providers": authorized_providers,
        "can_deploy": can_deploy,
        "has_public_tunnel": has_public_tunnel,
        "project_ready": project_ready,
        "has_index_html": has_index_html,
        "has_dist": has_dist,
        "build_script": build_script,
        "blockers": blockers,
        "next_required_action": next_action,
    }


def verify_http_url(url: str, timeout: float = 3.0) -> Dict[str, Any]:
    """Perform a lightweight real HTTP GET check and return honest reachability status."""
    try:
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Clanker-Verifier/2.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(2048).decode("utf-8", errors="ignore")
            return {
                "reachable": 200 <= resp.status < 400,
                "status_code": resp.status,
                "body_length_sample": len(body),
                "has_html": "<html" in body.lower() or "<!doctype" in body.lower(),
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        return {"reachable": False, "status_code": exc.code, "body_length_sample": 0, "has_html": False, "error": str(exc)}
    except Exception as exc:
        return {"reachable": False, "status_code": None, "body_length_sample": 0, "has_html": False, "error": str(exc)}


def execute_authorized_deployment(
    workspace_path: str | Path,
    capabilities: Optional[Dict[str, Any]] = None,
    timeout: int = 90,
) -> Dict[str, Any]:
    """
    Attempt a real production deployment ONLY when an authorized provider CLI exists.
    Never fabricates a live URL and never claims localhost is publicly deployed.
    """
    ws = Path(workspace_path).resolve()
    caps = capabilities or probe_deployment_capabilities(ws)

    if not caps.get("can_deploy"):
        return {
            "deployed": False,
            "provider": None,
            "live_url": None,
            "status": "blocked_missing_auth",
            "verified": False,
            "blockers": caps.get("blockers") or ["No authorized deployment provider available."],
            "next_required_action": caps.get("next_required_action") or "Authenticate a deployment provider CLI first.",
            "output_excerpt": "",
        }

    if not ws.exists():
        return {
            "deployed": False,
            "provider": None,
            "live_url": None,
            "status": "blocked_missing_workspace",
            "verified": False,
            "blockers": [f"Workspace directory does not exist: {ws}"],
            "next_required_action": "Create or select a valid project workspace before deploying.",
            "output_excerpt": "",
        }

    # Build production bundle first if package.json defines a build script
    if caps.get("build_script"):
        npm_exe = shutil.which("npm")
        if npm_exe:
            try:
                build_proc = subprocess.run(
                    [npm_exe, "run", "build"],
                    cwd=str(ws),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                if build_proc.returncode != 0:
                    return {
                        "deployed": False,
                        "provider": None,
                        "live_url": None,
                        "status": "build_failed",
                        "verified": False,
                        "blockers": ["Production build (`npm run build`) failed before deployment."],
                        "next_required_action": "Fix the build errors reported below and retry deployment.",
                        "output_excerpt": (build_proc.stderr or build_proc.stdout or "")[-600:],
                    }
            except Exception as exc:
                return {
                    "deployed": False,
                    "provider": None,
                    "live_url": None,
                    "status": "build_error",
                    "verified": False,
                    "blockers": [f"Could not run production build: {exc}"],
                    "next_required_action": "Ensure Node.js/npm can run inside the project workspace.",
                    "output_excerpt": str(exc),
                }

    # Pick first authorized provider with an automated deploy command
    spec_by_id = {s["id"]: s for s in _DEPLOY_PROVIDER_SPECS}
    errors: List[str] = []
    for provider_id in caps.get("authorized_providers", []):
        spec = spec_by_id.get(provider_id)
        if not spec or not spec.get("deploy_cmd"):
            continue
        exe = shutil.which(spec["cli"])
        if not exe:
            continue
        cmd = [exe, *spec["deploy_cmd"][1:]]
        # Netlify needs an explicit --dir when deploying static folder
        if provider_id == "netlify":
            publish_dir = "dist" if (ws / "dist").exists() else ("build" if (ws / "build").exists() else ".")
            cmd.extend(["--dir", publish_dir])
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(ws),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
            urls = re.findall(r"https://[A-Za-z0-9._\-]+\.[A-Za-z]{2,}(?:/[^\s\"'<>)]*)?", combined)
            if proc.returncode == 0 and urls:
                live_url = urls[-1].rstrip(".,;:")
                check = verify_http_url(live_url, timeout=5.0)
                return {
                    "deployed": True,
                    "provider": spec["label"],
                    "live_url": live_url,
                    "status": "deployed_verified" if check["reachable"] else "deployed_unverified",
                    "verified": bool(check["reachable"]),
                    "verification": check,
                    "blockers": [] if check["reachable"] else [f"URL returned but verification check failed: {check.get('error') or check.get('status_code')}"],
                    "next_required_action": "",
                    "output_excerpt": combined[-400:],
                }
            errors.append(f"{spec['label']} exited {proc.returncode}: {combined[-240:]}")
        except Exception as exc:
            errors.append(f"{spec['label']} failed: {exc}")

    return {
        "deployed": False,
        "provider": None,
        "live_url": None,
        "status": "deploy_failed",
        "verified": False,
        "blockers": errors or ["Authorized deployment command failed without returning a verified live URL."],
        "next_required_action": "Inspect the deployment CLI output and confirm project permissions/account access.",
        "output_excerpt": "\n".join(errors)[-600:],
    }


def build_execution_directive(
    classification: TaskClassification,
    *,
    workspace_path: Optional[str] = None,
    deploy_caps: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Build a concise, token-budget-safe execution-first directive for local models
    (kept compact to avoid overflowing num_ctx=8192).
    """
    if not classification.requires_execution:
        return ""

    parts = [
        f"[CLANKER EXECUTION-FIRST POLICY — task={classification.task_class.value.upper()}]",
        "Execute the requested work using real tools; DO NOT reply with tutorials, step-by-step instructions, or unexecuted plans.",
        "Workflow: inspect workspace -> execute changes -> verify output/tests -> fix errors -> report outcome concisely.",
        "Final report must state: what changed, file paths, what was verified, and any exact blockers.",
        "Safety: ordinary reversible workspace edits may proceed; require approval before destructive actions outside the workspace, paid services, or using unauthenticated accounts.",
    ]
    if workspace_path:
        parts.append(f"Workspace: {workspace_path}")
    if classification.requests_deployment:
        caps = deploy_caps or probe_deployment_capabilities(workspace_path)
        if caps.get("can_deploy"):
            parts.append(f"Deploy providers authorized: {', '.join(caps['authorized_providers'])}. Verify live URL before claiming deployed.")
        else:
            parts.append(
                "No public deployment provider is authenticated right now. "
                "NEVER fabricate a live URL or claim localhost is publicly deployed; "
                "finish building & running locally, then report the exact auth blocker."
            )
    return "\n".join(parts)
