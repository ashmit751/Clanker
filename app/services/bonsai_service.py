"""
Bonsai 2 Service Layer for Clanker.
Provides an OpenAI-compatible adapter for PrismML's Bonsai 2 27B model
running on llama-server with CUDA acceleration.
"""
import os
import json
import asyncio
import subprocess
from pathlib import Path
from typing import AsyncIterator, Dict, Any, List, Optional
import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class BonsaiError(Exception):
    """Raised when the Bonsai 2 runtime is unavailable or encounters an error."""
    pass


class BonsaiService:
    def __init__(self):
        self.host = getattr(settings, "BONSAI_HOST", "http://127.0.0.1:8080")
        if "localhost" in self.host:
            self.host = self.host.replace("localhost", "127.0.0.1")
        self.model_name = getattr(settings, "BONSAI_MODEL", "Bonsai-2-27B")
        self.timeout = getattr(settings, "BONSAI_TIMEOUT", 180)
        self.demo_dir = Path("E:/AI/Bonsai-demo").resolve()
        self._server_proc: Optional[subprocess.Popen] = None

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.host,
            timeout=httpx.Timeout(connect=5.0, read=self.timeout, write=30.0, pool=5.0),
        )

    def is_installed(self) -> bool:
        """Check if official Bonsai demo and model files exist on E: drive."""
        model_dir = self.demo_dir / "models" / "bonsai2-gguf" / "27B"
        if not model_dir.exists():
            return False
        has_weights = any(model_dir.glob("*-PQ2_0.gguf")) or any(model_dir.glob("*-PTQ1_0.gguf"))
        has_bin = (self.demo_dir / "bin" / "cuda" / "llama-server.exe").exists() or \
                  (self.demo_dir / "bin" / "cpu" / "llama-server.exe").exists()
        return has_weights and has_bin

    def get_gpu_info(self) -> Dict[str, Any]:
        """Fetch dedicated NVIDIA GPU memory and utilization via nvidia-smi."""
        try:
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts = [p.strip() for p in res.stdout.strip().split("\n")[0].split(",")]
                if len(parts) >= 5:
                    return {
                        "gpu_name": parts[0],
                        "vram_total_mb": int(parts[1]),
                        "vram_used_mb": int(parts[2]),
                        "vram_free_mb": int(parts[3]),
                        "gpu_util_pct": int(parts[4]),
                    }
        except Exception:
            pass
        return {}

    def get_status(self) -> Dict[str, Any]:
        """Synchronously check health and runtime parameters of Bonsai server."""
        import urllib.request
        gpu_info = self.get_gpu_info()
        installed = self.is_installed()

        status = {
            "name": self.model_name,
            "display_name": "Bonsai 2 27B (PrismML)",
            "parameter_count": "27B",
            "format": "PQ2_0 (ternary 2.13 bpw)",
            "runtime": "llama.cpp (PrismML CUDA 13.3)",
            "host": self.host,
            "installed": installed,
            "running": False,
            "context_window": getattr(settings, "BONSAI_CTX", 8192),
            "gpu": gpu_info,
            "error": None,
        }

        try:
            req = urllib.request.Request(f"{self.host}/health", method="GET")
            with urllib.request.urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    status["running"] = True
                    status["status"] = "online"
                    return status
        except Exception as e:
            status["error"] = str(e)
            status["status"] = "offline"

        return status

    async def check_health(self) -> Dict[str, Any]:
        """Asynchronously query the server's health status."""
        try:
            async with self._client() as client:
                r = await client.get("/health")
                if r.status_code == 200:
                    return {"status": "ok", "running": True, "message": "Bonsai 2 27B runtime is online"}
                return {"status": "degraded", "running": False, "message": f"Server status: {r.status_code}"}
        except httpx.ConnectError:
            return {"status": "offline", "running": False, "message": f"Cannot connect to Bonsai server at {self.host}"}
        except Exception as e:
            return {"status": "error", "running": False, "message": str(e)}

    async def list_models(self) -> List[Dict[str, Any]]:
        """List active model from Bonsai server."""
        try:
            async with self._client() as client:
                r = await client.get("/v1/models")
                if r.status_code == 200:
                    data = r.json()
                    models = data.get("data", [])
                    return models if models else [{"id": self.model_name}]
        except Exception:
            pass
        return [{"id": self.model_name}]

    async def chat_stream(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        options: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[tuple[str, str]]:
        """
        Stream an OpenAI-compatible chat completion from llama-server.
        Yields (type, text) tuples:
        - ("thinking", reasoning_chunk): Bonsai reasoning thoughts
        - ("content", content_chunk): actual response text
        """
        sampling = {
            "temperature": 1.0,
            "top_p": 0.95,
            "top_k": 20,
            "min_p": 0.05,
            "max_tokens": 16384,
        }
        if options:
            sampling.update(options)

        payload = {
            "model": model or self.model_name,
            "messages": messages,
            "stream": True,
            **sampling,
        }

        try:
            async with self._client() as client:
                async with client.stream("POST", "/v1/chat/completions", json=payload) as response:
                    if response.status_code >= 400:
                        err_body = await response.aread()
                        err_text = err_body.decode("utf-8", errors="ignore")
                        raise BonsaiError(f"Bonsai server error ({response.status_code}): {err_text}")

                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        line = line.strip()
                        if line.startswith("data: "):
                            data_str = line[6:].strip()
                            if data_str == "[DONE]":
                                return
                            try:
                                chunk = json.loads(data_str)
                                choices = chunk.get("choices", [])
                                if not choices:
                                    continue
                                delta = choices[0].get("delta", {})
                                reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
                                content = delta.get("content") or ""
                                if reasoning:
                                    yield ("thinking", reasoning)
                                if content:
                                    yield ("content", content)
                            except json.JSONDecodeError:
                                continue
        except httpx.ConnectError:
            raise BonsaiError(f"Cannot connect to Bonsai server at {self.host}. Start it via setup/start script.")
        except httpx.ReadTimeout:
            raise BonsaiError("Bonsai server took too long to respond. The model may be busy or reloading.")
        except BonsaiError:
            raise
        except Exception as e:
            raise BonsaiError(f"Unexpected error communicating with Bonsai 2: {e}")

    async def chat_complete(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        options: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Non-streaming OpenAI-compatible chat completion."""
        sampling = {
            "temperature": 1.0,
            "top_p": 0.95,
            "top_k": 20,
            "min_p": 0.05,
            "max_tokens": 8192,
        }
        if options:
            sampling.update(options)

        payload = {
            "model": model or self.model_name,
            "messages": messages,
            "stream": False,
            **sampling,
        }

        try:
            async with self._client() as client:
                r = await client.post("/v1/chat/completions", json=payload)
                if r.status_code >= 400:
                    raise BonsaiError(f"Bonsai server error ({r.status_code}): {r.text}")
                data = r.json()
                choices = data.get("choices", [])
                if choices:
                    return choices[0].get("message", {}).get("content", "")
                return ""
        except httpx.ConnectError:
            raise BonsaiError(f"Cannot connect to Bonsai server at {self.host}.")
        except BonsaiError:
            raise
        except Exception as e:
            raise BonsaiError(f"Unexpected error communicating with Bonsai 2: {e}")

    def start_server(self, port: int = 8080, context_length: int = 8192) -> bool:
        """Launch the official llama-server background process for Bonsai 2."""
        if not self.is_installed():
            logger.error("Bonsai 2 runtime or weights are not yet installed in E:/AI/Bonsai-demo")
            return False

        current_status = self.get_status()
        if current_status.get("running"):
            logger.info("Bonsai server is already running and responsive.")
            return True

        bin_dir = self.demo_dir / "bin" / "cuda"
        server_bin = bin_dir / "llama-server.exe"
        if not server_bin.exists():
            server_bin = self.demo_dir / "bin" / "cpu" / "llama-server.exe"
            bin_dir = self.demo_dir / "bin" / "cpu"

        model_file = self.demo_dir / "models" / "bonsai2-gguf" / "27B" / "Ternary-Bonsai-2-27B-PQ2_0.gguf"
        mmproj_file = self.demo_dir / "models" / "bonsai2-gguf" / "27B" / "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"

        if not model_file.exists():
            logger.error(f"Bonsai 2 model file not found: {model_file}")
            return False

        env = os.environ.copy()
        env["PATH"] = f"{bin_dir};{env.get('PATH', '')}"

        cmd = [
            str(server_bin),
            "-m", str(model_file),
            "--host", "127.0.0.1",
            "--port", str(port),
            "-ngl", "99",
            "-fa", "on",
            "-c", str(context_length),
            "--temp", "1.0",
            "--top-p", "0.95",
            "--top-k", "20",
            "--min-p", "0.05",
            "--alias", "Bonsai-2-27B,gpt-4o",
            "--jinja",
        ]
        if mmproj_file.exists():
            cmd.extend(["--mmproj", str(mmproj_file), "--no-mmproj-offload"])

        try:
            log_path = self.demo_dir / "bonsai_server.log"
            log_file = open(log_path, "a", encoding="utf-8")

            # CREATE_NO_WINDOW allows standalone daemon execution
            creation_flags = 0x08000000  # CREATE_NO_WINDOW
            self._server_proc = subprocess.Popen(
                cmd,
                cwd=str(self.demo_dir),
                env=env,
                stdout=log_file,
                stderr=log_file,
                creationflags=creation_flags,
            )
            logger.info(f"Launched Bonsai 2 llama-server (PID {self._server_proc.pid}) on port {port}")
            return True
        except Exception as e:
            logger.error(f"Failed to start Bonsai 2 server: {e}")
            return False

    def stop_server(self) -> bool:
        """Terminate any local llama-server running Bonsai 2."""
        stopped = False
        if self._server_proc and self._server_proc.poll() is None:
            try:
                self._server_proc.terminate()
                self._server_proc.wait(timeout=5)
                stopped = True
            except Exception:
                try:
                    self._server_proc.kill()
                    stopped = True
                except Exception:
                    pass

        # Also terminate any stray llama-server.exe listening on port 8080
        try:
            res = subprocess.run(
                ["powershell", "-Command", "Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue | Stop-Process -Force"],
                capture_output=True,
                check=False,
            )
            if res.returncode == 0:
                stopped = True
        except Exception:
            pass

        return stopped


bonsai_service = BonsaiService()
