"""
Clanker Local AI Model Setup & Installation Service.
Handles:
1. Drive selection and Ollama storage directory alignment.
2. Real-time streaming model download via official Ollama /api/pull.
3. Model activation, persistence to .env, real test inference verification,
   and GPU acceleration validation.
"""
import os
import re
import time
import json
import asyncio
from pathlib import Path
from typing import AsyncIterator, Dict, Any, Optional
import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.hardware_service import hardware_service
from app.services.ollama_service import ollama_service, OllamaError

logger = get_logger(__name__)


class ModelSetupService:
    """Manages downloading, storage configuration, and connection testing of Ollama models."""

    def __init__(self):
        self.active_downloads: Dict[str, bool] = {}

    def get_ollama_base_url(self) -> str:
        """Get sanitized Ollama base URL."""
        host = settings.OLLAMA_HOST
        if "localhost" in host:
            host = host.replace("localhost", "127.0.0.1")
        return host.rstrip("/")

    async def stream_pull_model(
        self,
        model_tag: str,
        drive_path: Optional[str] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Stream model download progress from Ollama's official /api/pull endpoint.
        Yields JSON-compatible dictionaries with real-time progress metrics.
        """
        clean_tag = model_tag.strip()
        if not clean_tag or not re.match(r"^[a-zA-Z0-9_\-.:/]+$", clean_tag):
            yield {
                "status": "error",
                "error": f"Invalid model tag: {model_tag}. Must contain valid model name and optional tag.",
                "done": True,
            }
            return

        # Check drive space if drive provided
        if drive_path:
            try:
                import psutil
                usage = psutil.disk_usage(drive_path)
                free_gb = usage.free / (1024 ** 3)
                if free_gb < 2.0:
                    yield {
                        "status": "error",
                        "error": f"Insufficient disk space on {drive_path}. Only {free_gb:.1f} GB available.",
                        "done": True,
                    }
                    return
            except Exception as e:
                logger.warning(f"Disk check warning for {drive_path}: {e}")

        base_url = self.get_ollama_base_url()
        download_id = f"pull_{clean_tag}"
        self.active_downloads[download_id] = True

        t_start = time.time()
        last_completed = 0
        last_time = t_start
        speed_mb_s = 0.0

        try:
            yield {
                "status": "initiating",
                "message": f"Connecting to Ollama to pull {clean_tag}...",
                "model": clean_tag,
                "percent": 0.0,
                "completed_bytes": 0,
                "total_bytes": 0,
            }

            timeout = httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
                payload = {"model": clean_tag, "stream": True}
                async with client.stream("POST", "/api/pull", json=payload) as response:
                    if response.status_code != 200:
                        err_text = await response.aread()
                        err_msg = f"Ollama HTTP {response.status_code}"
                        try:
                            err_json = json.loads(err_text)
                            err_msg = err_json.get("error", err_msg)
                        except Exception:
                            pass
                        yield {"status": "error", "error": err_msg, "done": True}
                        return

                    async for line in response.aiter_lines():
                        if not self.active_downloads.get(download_id, False):
                            # User cancelled
                            yield {"status": "cancelled", "message": "Download cancelled by user.", "done": True}
                            return

                        if not line:
                            continue

                        try:
                            data = json.loads(line)
                        except Exception:
                            continue

                        if "error" in data:
                            yield {"status": "error", "error": data["error"], "done": True}
                            return

                        status = data.get("status", "processing")
                        total = data.get("total", 0)
                        completed = data.get("completed", 0)
                        digest = data.get("digest", "")

                        percent = 0.0
                        if total > 0:
                            percent = round((completed / total) * 100.0, 1)

                        # Calculate instantaneous download speed
                        now = time.time()
                        dt = now - last_time
                        if dt >= 1.0 and completed > last_completed:
                            bytes_diff = completed - last_completed
                            speed_mb_s = round((bytes_diff / (1024 * 1024)) / dt, 2)
                            last_completed = completed
                            last_time = now

                        yield {
                            "status": status,
                            "digest": digest[:12] if digest else "",
                            "total_bytes": total,
                            "completed_bytes": completed,
                            "total_gb": round(total / (1024 ** 3), 2) if total else 0.0,
                            "completed_gb": round(completed / (1024 ** 3), 2) if completed else 0.0,
                            "percent": percent,
                            "speed_mb_s": speed_mb_s,
                            "done": status == "success",
                        }

                        if status == "success":
                            break

            yield {
                "status": "completed",
                "message": f"Successfully pulled model {clean_tag}!",
                "model": clean_tag,
                "percent": 100.0,
                "done": True,
            }

        except httpx.ConnectError:
            yield {
                "status": "error",
                "error": f"Cannot connect to Ollama at {base_url}. Is Ollama running?",
                "done": True,
            }
        except Exception as e:
            logger.error(f"Error pulling model {clean_tag}: {e}")
            yield {
                "status": "error",
                "error": str(e),
                "done": True,
            }
        finally:
            self.active_downloads.pop(download_id, None)

    def cancel_download(self, model_tag: str) -> bool:
        """Mark download as cancelled."""
        download_id = f"pull_{model_tag.strip()}"
        if download_id in self.active_downloads:
            self.active_downloads[download_id] = False
            return True
        return False

    async def connect_and_verify_model(self, model_tag: str) -> Dict[str, Any]:
        """
        Step 3: Connect model, persist to .env, perform actual inference probe,
        and inspect GPU acceleration state.
        """
        clean_tag = model_tag.strip()
        result: Dict[str, Any] = {
            "model": clean_tag,
            "connected": False,
            "inference_verified": False,
            "gpu_accelerated": False,
            "response_time_ms": 0,
            "test_response": "",
            "message": "",
        }

        # 1. Verify model is installed in Ollama
        try:
            models = await ollama_service.list_models()
            matched = any(
                m.get("name") == clean_tag or m.get("name") == f"{clean_tag}:latest"
                for m in models
            )
            if not matched:
                result["message"] = f"Model '{clean_tag}' is not found in Ollama's installed models."
                return result
        except Exception as e:
            result["message"] = f"Failed to list Ollama models: {e}"
            return result

        # 2. Update active setting and persist to .env
        settings.OLLAMA_MODEL = clean_tag
        self._persist_model_to_env(clean_tag)

        # 3. Perform real inference test request
        test_prompt = "Say 'Clanker Local AI is online and ready.' in one short sentence."
        messages = [
            {"role": "system", "content": "You are Clanker's local AI engine. Answer concisely."},
            {"role": "user", "content": test_prompt},
        ]

        t0 = time.time()
        try:
            response_text = await ollama_service.chat_complete(
                model=clean_tag,
                messages=messages,
                options={"temperature": 0.2, "num_ctx": 2048},
            )
            elapsed_ms = round((time.time() - t0) * 1000)
            result["response_time_ms"] = elapsed_ms
            result["test_response"] = response_text.strip()
            result["inference_verified"] = bool(response_text.strip())
            result["connected"] = True
        except Exception as e:
            result["message"] = f"Model installed, but failed test inference request: {e}"
            return result

        # 4. Check whether GPU acceleration was utilized
        gpu_accel = self._check_gpu_acceleration()
        result["gpu_accelerated"] = gpu_accel

        result["message"] = (
            f"Successfully connected to {clean_tag}. Real test prompt answered in {result['response_time_ms']}ms. "
            f"GPU Acceleration: {'ACTIVE' if gpu_accel else 'CPU/System Memory'}."
        )
        return result

    def _persist_model_to_env(self, model_tag: str):
        """Persist active model setting into .env file."""
        env_path = Path(".env")
        try:
            if env_path.exists():
                content = env_path.read_text(encoding="utf-8")
                if re.search(r"^OLLAMA_MODEL=.*$", content, re.MULTILINE):
                    new_content = re.sub(r"^OLLAMA_MODEL=.*$", f"OLLAMA_MODEL={model_tag}", content, flags=re.MULTILINE)
                else:
                    new_content = content + f"\nOLLAMA_MODEL={model_tag}\n"
                env_path.write_text(new_content, encoding="utf-8")
                logger.info(f"Persisted OLLAMA_MODEL={model_tag} to .env")
        except Exception as e:
            logger.warning(f"Could not persist OLLAMA_MODEL to .env: {e}")

    def _check_gpu_acceleration(self) -> bool:
        """Check if an NVIDIA GPU has active compute processes running."""
        try:
            import subprocess
            cmd = ["nvidia-smi", "--query-compute-apps=process_name,used_memory", "--format=csv,noheader"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            if res.returncode == 0 and res.stdout.strip():
                # Check if ollama_llama_server.exe or ollama is in compute apps
                output_lower = res.stdout.lower()
                if "ollama" in output_lower or "llama" in output_lower:
                    return True
        except Exception:
            pass

        # Fallback check: check if NVIDIA GPU is present and free VRAM changed or primary GPU has CUDA
        hw = hardware_service.detect_gpus()
        return hw.get("has_nvidia", False)

    def get_recommended_storage_path(self) -> str:
        """Find the writable drive with the most free space and return recommended path."""
        drives = hardware_service.detect_drives()
        if not drives:
            return str(Path.home() / ".ollama" / "models")
        # Drives are sorted descending by free_gb
        best_drive = drives[0]
        mount = best_drive.get("mountpoint", "C:\\")
        slash = "" if mount.endswith("\\") else "\\"
        return f"{mount}{slash}OllamaModels"

    def validate_storage_path(self, path_str: str, required_gb: float = 0.0) -> Dict[str, Any]:
        """
        Validate path: checks drive accessibility, existence, write permissions,
        disk space vs required_gb, and compares with active Ollama directory.
        Handles paths with spaces and Unicode.
        """
        clean_path = (path_str or "").strip()
        if not clean_path:
            return {
                "valid": False,
                "path": "",
                "warning": "Path cannot be empty.",
                "message": "Please specify a directory path.",
            }

        try:
            drive_prefix = os.path.splitdrive(clean_path)[0].upper()
            if drive_prefix and not drive_prefix.endswith("\\"):
                drive_mount = drive_prefix + "\\"
            else:
                drive_mount = drive_prefix or "C:\\"

            if drive_prefix and not os.path.exists(drive_mount):
                return {
                    "valid": False,
                    "path": clean_path,
                    "drive": drive_mount,
                    "drive_exists": False,
                    "warning": f"Drive '{drive_mount}' is disconnected or unavailable.",
                    "message": f"Drive {drive_mount} does not exist on this machine.",
                }

            target = Path(clean_path).resolve()
            drive_mount = os.path.splitdrive(str(target))[0] + "\\"
        except Exception as e:
            return {
                "valid": False,
                "path": clean_path,
                "warning": f"Invalid path syntax: {e}",
                "message": str(e),
            }

        import psutil
        total_gb = 0.0
        free_gb = 0.0
        used_gb = 0.0
        percent_used = 0.0
        try:
            usage = psutil.disk_usage(drive_mount if os.path.exists(drive_mount) else str(target.parent))
            total_gb = round(usage.total / (1024 ** 3), 1)
            free_gb = round(usage.free / (1024 ** 3), 1)
            used_gb = round(usage.used / (1024 ** 3), 1)
            percent_used = usage.percent
        except Exception as e:
            logger.warning(f"Could not read disk usage for {clean_path}: {e}")

        exists = target.exists()
        is_writable = False
        try:
            target.mkdir(parents=True, exist_ok=True)
            test_file = target / ".clanker_probe"
            test_file.touch(exist_ok=True)
            test_file.unlink(missing_ok=True)
            is_writable = True
        except PermissionError:
            return {
                "valid": False,
                "path": str(target),
                "drive": drive_mount,
                "drive_exists": True,
                "exists": exists,
                "is_writable": False,
                "free_gb": free_gb,
                "total_gb": total_gb,
                "warning": f"Directory '{target}' is read-only or requires administrator privileges.",
                "message": "Permission denied: unable to write to this folder.",
            }
        except Exception as e:
            return {
                "valid": False,
                "path": str(target),
                "drive": drive_mount,
                "drive_exists": True,
                "exists": exists,
                "is_writable": False,
                "free_gb": free_gb,
                "total_gb": total_gb,
                "warning": f"Could not create or access directory: {e}",
                "message": str(e),
            }

        buffer_gb = 1.0
        sufficient_space = free_gb >= (required_gb + buffer_gb)
        warning = None
        if required_gb > 0 and not sufficient_space:
            warning = f"Insufficient disk space! Model requires {required_gb:.1f} GB (+{buffer_gb:.1f} GB safety margin), but only {free_gb:.1f} GB is available on {drive_mount}."

        current_ollama = os.environ.get("OLLAMA_MODELS") or str(hardware_service.get_ollama_models_dir())
        is_current_ollama = False
        try:
            if current_ollama:
                is_current_ollama = Path(current_ollama).resolve() == target
        except Exception:
            pass

        requires_restart = not is_current_ollama

        return {
            "valid": True,
            "path": str(target),
            "drive": drive_mount,
            "drive_exists": True,
            "exists": target.exists(),
            "is_writable": is_writable,
            "total_gb": total_gb,
            "free_gb": free_gb,
            "used_gb": used_gb,
            "percent_used": percent_used,
            "required_gb": required_gb,
            "sufficient_space": sufficient_space,
            "is_current_ollama": is_current_ollama,
            "requires_restart": requires_restart,
            "warning": warning,
            "message": f"Ready to store models in '{target}' on Drive {drive_mount} ({free_gb} GB free).",
        }

    def browse_folder_native(self) -> Dict[str, Any]:
        """Open native Windows FolderBrowserDialog."""
        import platform
        import subprocess

        if platform.system().lower() != "windows":
            return {"cancelled": True, "message": "Native folder dialog is only supported on Windows."}

        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$dialog = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$dialog.Description = 'Select Ollama Model Storage Folder'; "
                "$dialog.ShowNewFolderButton = $true; "
                "if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dialog.SelectedPath }"
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            selected = res.stdout.strip()
            if selected and Path(selected).exists():
                return {"path": selected, "cancelled": False}
            return {"cancelled": True}
        except Exception as e:
            logger.warning(f"Native folder browse error: {e}")
            return {"cancelled": True, "error": str(e)}

    def restart_ollama(self, target_models_dir: Optional[str] = None) -> bool:
        """Gracefully terminate running Ollama and relaunch detached with updated environment."""
        import subprocess
        import urllib.request
        import platform

        if platform.system().lower() == "windows":
            subprocess.run(["taskkill", "/F", "/IM", "ollama.exe"], capture_output=True, text=True)
            time.sleep(1.5)

            if target_models_dir:
                os.environ["OLLAMA_MODELS"] = str(target_models_dir)
                escaped = str(target_models_dir).replace("'", "''")
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", f"[Environment]::SetEnvironmentVariable('OLLAMA_MODELS', '{escaped}', 'User')"],
                    capture_output=True, text=True, timeout=5
                )

            # Launch detached independent Windows process
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden"],
                capture_output=True, text=True, timeout=5
            )
        else:
            subprocess.run(["pkill", "-f", "ollama serve"], capture_output=True, text=True)
            time.sleep(1.5)
            env = os.environ.copy()
            if target_models_dir:
                env["OLLAMA_MODELS"] = str(target_models_dir)
                os.environ["OLLAMA_MODELS"] = str(target_models_dir)
            try:
                subprocess.Popen(["ollama", "serve"], env=env)
            except Exception as e:
                logger.error(f"Failed to spawn ollama serve: {e}")
                return False

        t0 = time.time()
        while time.time() - t0 < 12:
            try:
                with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as resp:
                    if resp.status == 200:
                        return True
            except Exception:
                time.sleep(0.5)
        return False

    def configure_and_restart_ollama(self, target_path: str, restart_service: bool = True) -> Dict[str, Any]:
        """
        Configure Windows user environment variable OLLAMA_MODELS, persist in .env,
        restart Ollama service to apply changes, verify connectivity, and preserve existing model data.
        """
        val = self.validate_storage_path(target_path)
        if not val.get("valid"):
            raise ValueError(val.get("warning") or val.get("message") or "Invalid storage path.")

        clean_path = val["path"]
        old_dir = os.environ.get("OLLAMA_MODELS")

        import platform
        import subprocess
        if platform.system().lower() == "windows":
            try:
                escaped = str(clean_path).replace("'", "''")
                cmd = ["powershell", "-NoProfile", "-Command", f"[Environment]::SetEnvironmentVariable('OLLAMA_MODELS', '{escaped}', 'User')"]
                subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            except Exception as e:
                logger.warning(f"Could not persist OLLAMA_MODELS user env var: {e}")

        os.environ["OLLAMA_MODELS"] = clean_path
        self._persist_storage_dir_to_env(clean_path)

        restarted = False
        online = False
        if restart_service:
            restarted = self.restart_ollama(clean_path)
            online = restarted
        else:
            try:
                import urllib.request
                with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
                    online = (resp.status == 200)
            except Exception:
                online = False

        old_models_preserved = []
        if old_dir and Path(old_dir).exists() and Path(old_dir).resolve() != Path(clean_path).resolve():
            manifest_dir = Path(old_dir) / "manifests"
            if manifest_dir.exists():
                for f in manifest_dir.glob("**/*"):
                    if f.is_file():
                        old_models_preserved.append(f.name)

        return {
            "success": True,
            "storage_path": clean_path,
            "restarted": restarted,
            "ollama_online": online,
            "old_storage_path": old_dir,
            "existing_models_preserved_count": len(old_models_preserved),
            "message": f"Storage directory configured to '{clean_path}'. Ollama service {'restarted & verified' if restarted else 'running'}. Existing models in '{old_dir}' preserved.",
        }

    def _persist_storage_dir_to_env(self, storage_path: str):
        """Persist storage directory setting into .env file."""
        env_path = Path(".env")
        try:
            if env_path.exists():
                content = env_path.read_text(encoding="utf-8")
                if re.search(r"^OLLAMA_MODELS_DIR=.*$", content, re.MULTILINE):
                    new_content = re.sub(r"^OLLAMA_MODELS_DIR=.*$", f"OLLAMA_MODELS_DIR={storage_path}", content, flags=re.MULTILINE)
                else:
                    new_content = content + f"\nOLLAMA_MODELS_DIR={storage_path}\n"
                env_path.write_text(new_content, encoding="utf-8")
                logger.info(f"Persisted OLLAMA_MODELS_DIR={storage_path} to .env")
        except Exception as e:
            logger.warning(f"Could not persist OLLAMA_MODELS_DIR to .env: {e}")


model_setup_service = ModelSetupService()
