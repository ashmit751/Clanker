#!/usr/bin/env python3
"""
mini-SWE-agent Execution Runner for Clanker.
Runs inside the dedicated mini-SWE-agent virtual environment.
Emits real-time JSONL events on stdout for Clanker IDE / streaming consumption.
"""
import os
import sys
import json
import argparse
import logging
import traceback
from pathlib import Path

# Suppress banner & enable zero-cost tracking for local Ollama models
os.environ["MSWEA_SILENT_STARTUP"] = "1"
os.environ["MSWEA_COST_TRACKING"] = "ignore_errors"
os.environ["PYTHONUNBUFFERED"] = "1"

# Silence external root loggers to keep stdout clean for JSONL events
logging.basicConfig(level=logging.WARNING, stream=sys.stderr)

try:
    import minisweagent
    from minisweagent.models.litellm_model import LitellmModel, LitellmModelConfig
    from minisweagent.environments.local import LocalEnvironment
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.config import builtin_config_dir, get_config_from_spec
    from minisweagent.utils.serialize import recursive_merge
    import subprocess
except ImportError as e:
    sys.stdout.write(json.dumps({"type": "error", "message": f"Failed to import mini-swe-agent: {e}"}) + "\n")
    sys.stdout.flush()
    sys.exit(1)


def emit(event: dict):
    """Write a JSON event line to stdout and flush immediately."""
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


class WindowsBashEnvironment(LocalEnvironment):
    """
    Subclass of LocalEnvironment that routes commands through Git Bash
    on Windows, allowing sed, cat <<EOF, grep, awk, and standard shell utilities.
    """
    def __init__(self, bash_path: str = r"C:\Program Files\Git\bin\bash.exe", **kwargs):
        super().__init__(**kwargs)
        self.bash_path = bash_path

    def execute(self, action: dict, cwd: str = "", *, timeout: int | None = None):
        command = action.get("command", "")
        target_cwd = cwd or self.config.cwd or os.getcwd()
        env = os.environ.copy()
        env.update(self.config.env)
        to = timeout or self.config.timeout

        try:
            if os.name == "nt" and os.path.exists(self.bash_path):
                proc = subprocess.Popen(
                    [self.bash_path, "-c", command],
                    cwd=target_cwd,
                    env=env,
                    encoding="utf-8",
                    errors="replace",
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                stdout, _ = proc.communicate(timeout=to)
                output = {"output": stdout, "returncode": proc.returncode, "exception_info": ""}
            else:
                return super().execute(action, cwd=target_cwd, timeout=to)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, _ = proc.communicate()
            output = {
                "output": stdout or "",
                "returncode": -1,
                "exception_info": f"Command timed out after {to}s: {command}",
            }
        except Exception as e:
            raw_output = getattr(e, "output", None)
            raw_output = raw_output.decode("utf-8", errors="replace") if isinstance(raw_output, bytes) else (raw_output or "")
            output = {
                "output": raw_output,
                "returncode": -1,
                "exception_info": f"Execution error: {e}",
            }

        self._check_finished(output)
        return output


class StreamingMiniSweAgent(DefaultAgent):
    """
    DefaultAgent subclass that intercepts reasoning thoughts, tool calls,
    and tool execution observations, emitting them as live events.
    """
    def query(self) -> dict:
        emit({"type": "step.start", "step": self.n_calls + 1})
        msg = super().query()

        # Emit thought if model generated reasoning text
        content = msg.get("content")
        if content:
            emit({"type": "thought", "step": self.n_calls, "text": content})

        # Emit tool calls
        for action in msg.get("extra", {}).get("actions", []):
            emit({
                "type": "action",
                "step": self.n_calls,
                "command": action.get("command", ""),
                "tool_call_id": action.get("tool_call_id", ""),
            })

        return msg

    def execute_actions(self, message: dict) -> list[dict]:
        outputs = []
        for action in message.get("extra", {}).get("actions", []):
            output = self.env.execute(action)
            outputs.append(output)

            out_text = output.get("output", "")
            # Cap streamed observation preview to 4000 characters to prevent buffer bloat
            preview = out_text if len(out_text) <= 4000 else out_text[:4000] + "\n... [truncated]"
            emit({
                "type": "observation",
                "step": self.n_calls,
                "command": action.get("command", ""),
                "output": preview,
                "returncode": output.get("returncode", 0),
                "exception_info": output.get("exception_info", ""),
            })

        obs_msgs = self.model.format_observation_messages(message, outputs, self.get_template_vars())
        added = self.add_messages(*obs_msgs)
        emit({"type": "step.completed", "step": self.n_calls})
        return added


def main():
    parser = argparse.ArgumentParser(description="mini-SWE-agent runner for Clanker")
    parser.add_argument("--workspace", required=True, help="Canonical workspace directory")
    parser.add_argument("--instruction", required=True, help="Task instruction")
    parser.add_argument("--model", default="ollama/qwen2.5-coder:7b", help="Model spec for LiteLLM")
    parser.add_argument("--ollama-base-url", default="http://127.0.0.1:11434", help="Ollama API base URL")
    parser.add_argument("--step-limit", type=int, default=15, help="Maximum agent steps")
    parser.add_argument("--cost-limit", type=float, default=0.0, help="Maximum cost (0.0 for local)")
    parser.add_argument("--timeout", type=int, default=60, help="Per-command timeout in seconds")
    parser.add_argument("--trajectory-path", default="", help="Path to write trajectory JSON")
    parser.add_argument("--git-bash-path", default=r"C:\Program Files\Git\bin\bash.exe", help="Path to Git Bash")
    parser.add_argument("--system-info", default="", help="Optional system context override")

    args = parser.parse_args()

    workspace_path = Path(args.workspace).resolve()
    if not workspace_path.exists() or not workspace_path.is_dir():
        emit({"type": "error", "message": f"Workspace directory does not exist: {workspace_path}"})
        sys.exit(1)

    # Setup trajectory destination
    if args.trajectory_path:
        traj_path = Path(args.trajectory_path).resolve()
    else:
        traj_dir = workspace_path / ".clanker" / "trajectories"
        traj_dir.mkdir(parents=True, exist_ok=True)
        traj_path = traj_dir / f"mini_swe_last.json"

    emit({
        "type": "clanker.start",
        "engine": "mini-swe-agent",
        "version": minisweagent.__version__,
        "workspace": str(workspace_path),
        "model": args.model,
        "instruction": args.instruction,
        "step_limit": args.step_limit,
    })

    try:
        # Load mini template config
        cfg = get_config_from_spec(builtin_config_dir / "mini.yaml")

        model_kwargs = {}
        if "ollama" in args.model.lower():
            model_kwargs["api_base"] = args.ollama_base_url.rstrip("/")

        model_cfg = LitellmModelConfig(
            model_name=args.model,
            model_kwargs=model_kwargs,
            cost_tracking="ignore_errors",
        )
        model = LitellmModel(config_class=lambda **kw: model_cfg)

        env = WindowsBashEnvironment(
            bash_path=args.git_bash_path,
            cwd=str(workspace_path),
            timeout=args.timeout,
        )

        agent_kwargs = recursive_merge(
            cfg.get("agent", {}),
            {
                "step_limit": args.step_limit,
                "cost_limit": args.cost_limit,
                "output_path": traj_path,
            }
        )

        agent = StreamingMiniSweAgent(model=model, env=env, **agent_kwargs)

        result = agent.run(args.instruction)

        emit({
            "type": "clanker.complete",
            "exit_status": result.get("exit_status", "Completed"),
            "submission": result.get("submission", ""),
            "trajectory_path": str(traj_path),
            "api_calls": agent.n_calls,
            "cost": agent.cost,
            "success": result.get("exit_status") in ("Submitted", "Completed", ""),
        })

    except Exception as e:
        emit({
            "type": "error",
            "message": str(e),
            "traceback": traceback.format_exc(),
        })
        sys.exit(1)


if __name__ == "__main__":
    main()

