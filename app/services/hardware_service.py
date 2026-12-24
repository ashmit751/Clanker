"""
Clanker Hardware Discovery Service.
Provides accurate, non-privileged local hardware inspection for PC resources:
CPU, RAM, GPU(s), VRAM, Storage Drives, and Ollama runtime status.
"""
import os
import sys
import shutil
import platform
import subprocess
from pathlib import Path
from typing import Dict, Any, List, Optional
import time
import threading
import psutil

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class HardwareService:
    """Accurately detects system hardware resources and Ollama installation state."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cached_cpu_name: Optional[str] = None
        self._gpu_cache: Optional[Dict[str, Any]] = None
        self._gpu_cache_ts: float = 0.0
        self._gpu_cache_ttl: float = 2.5

    def get_system_summary(self) -> Dict[str, Any]:
        """Collect full hardware and runtime environment profile."""
        os_info = self.detect_os()
        cpu_info = self.detect_cpu()
        ram_info = self.detect_ram()
        gpu_info = self.detect_gpus()
        drives_info = self.detect_drives()
        ollama_info = self.detect_ollama()

        return {
            "os": os_info,
            "cpu": cpu_info,
            "ram": ram_info,
            "gpu": gpu_info,
            "drives": drives_info,
            "ollama": ollama_info,
            "can_run_local_ai": (
                ollama_info.get("installed", False)
                and ram_info.get("total_gb", 0) >= 7.0
            ),
        }

    def detect_os(self) -> Dict[str, Any]:
        """Detect OS name, version, architecture."""
        return {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "architecture": platform.machine(),
            "python_version": platform.python_version(),
            "is_windows": platform.system().lower() == "windows",
        }

    def detect_cpu(self) -> Dict[str, Any]:
        """Detect CPU model and core counts (caches static CPU model name)."""
        logical_cores = psutil.cpu_count(logical=True) or 1
        physical_cores = psutil.cpu_count(logical=False) or logical_cores

        if self._cached_cpu_name is None:
            cpu_name = platform.processor() or "Unknown CPU"
            if platform.system().lower() == "windows":
                try:
                    cmd = ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Processor | Select-Object -ExpandProperty Name"]
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                    if res.returncode == 0 and res.stdout.strip():
                        cpu_name = res.stdout.strip().splitlines()[0].strip()
                except Exception as e:
                    logger.debug(f"Could not refine CPU name via PowerShell: {e}")
            self._cached_cpu_name = cpu_name

        return {
            "model": self._cached_cpu_name,
            "physical_cores": physical_cores,
            "logical_cores": logical_cores,
            "usage_percent": psutil.cpu_percent(interval=None),
        }

    def detect_ram(self) -> Dict[str, Any]:
        """Detect system RAM total, available, and percentage."""
        try:
            vm = psutil.virtual_memory()
            total_gb = round(vm.total / (1024 ** 3), 2)
            avail_gb = round(vm.available / (1024 ** 3), 2)
            used_gb = round((vm.total - vm.available) / (1024 ** 3), 2)
            return {
                "total_gb": total_gb,
                "available_gb": avail_gb,
                "used_gb": used_gb,
                "percent_used": vm.percent,
            }
        except Exception as e:
            logger.warning(f"RAM detection error: {e}")
            return {
                "total_gb": 0.0,
                "available_gb": 0.0,
                "used_gb": 0.0,
                "percent_used": 0.0,
                "error": str(e),
            }

    def detect_gpus(self, force_refresh: bool = False) -> Dict[str, Any]:
        """
        Detect installed GPUs and VRAM with short TTL cache to prevent subprocess stalls.
        Prioritizes NVIDIA via nvidia-smi, falls back to Windows CIM.
        """
        now = time.monotonic()
        with self._lock:
            if not force_refresh and self._gpu_cache is not None and (now - self._gpu_cache_ts) < self._gpu_cache_ttl:
                return self._gpu_cache

        gpus: List[Dict[str, Any]] = []
        has_nvidia = False

        # 1. Check NVIDIA via nvidia-smi
        try:
            cmd = [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,driver_version,temperature.gpu,utilization.gpu",
                "--format=csv,noheader,nounits",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if res.returncode == 0 and res.stdout.strip():
                has_nvidia = True
                lines = res.stdout.strip().splitlines()
                for idx, line in enumerate(lines):
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 5:
                        name = parts[0]
                        try:
                            total_mb = float(parts[1])
                            used_mb = float(parts[2])
                            free_mb = float(parts[3])
                            driver_ver = parts[4]
                            temp = float(parts[5]) if len(parts) >= 6 and parts[5].replace(".", "").isdigit() else None
                            util_pct = float(parts[6]) if len(parts) >= 7 and parts[6].replace(".", "").isdigit() else None
                        except (ValueError, IndexError):
                            total_mb = 0.0
                            used_mb = 0.0
                            free_mb = 0.0
                            driver_ver = parts[4] if len(parts) > 4 else "Unknown"
                            temp = None
                            util_pct = None

                        total_gb = round(total_mb / 1024.0, 2)
                        free_gb = round(free_mb / 1024.0, 2)

                        gpus.append({
                            "index": idx,
                            "vendor": "NVIDIA",
                            "model": name,
                            "vram_total_mb": total_mb,
                            "vram_total_gb": total_gb,
                            "vram_used_mb": used_mb,
                            "vram_used_gb": round(used_mb / 1024.0, 2),
                            "vram_free_mb": free_mb,
                            "vram_free_gb": free_gb,
                            "driver_version": driver_ver,
                            "temperature_c": temp,
                            "utilization_pct": util_pct,
                            "cuda_supported": True,
                        })
        except Exception as e:
            logger.debug(f"nvidia-smi query skipped or unavailable: {e}")

        # 2. If no NVIDIA detected or additional GPUs present, check Windows CIM Win32_VideoController
        if not gpus and platform.system().lower() == "windows":
            try:
                ps_cmd = [
                    "powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM, DriverVersion | ConvertTo-Json"
                ]
                res = subprocess.run(ps_cmd, capture_output=True, text=True, timeout=6)
                if res.returncode == 0 and res.stdout.strip():
                    import json
                    raw = json.loads(res.stdout)
                    controllers = raw if isinstance(raw, list) else [raw]
                    for idx, c in enumerate(controllers):
                        name = c.get("Name", "Unknown GPU")
                        raw_ram = c.get("AdapterRAM")
                        # AdapterRAM may overflow on 32-bit uint or be unavailable for modern GPUs (>4GB)
                        vram_gb = round(raw_ram / (1024 ** 3), 2) if raw_ram and raw_ram > 0 else None
                        vendor = "Unknown"
                        name_lower = name.lower()
                        if "nvidia" in name_lower:
                            vendor = "NVIDIA"
                        elif "amd" in name_lower or "radeon" in name_lower:
                            vendor = "AMD"
                        elif "intel" in name_lower:
                            vendor = "Intel"

                        gpus.append({
                            "index": idx,
                            "vendor": vendor,
                            "model": name,
                            "vram_total_mb": round(vram_gb * 1024, 0) if vram_gb else None,
                            "vram_total_gb": vram_gb,
                            "driver_version": c.get("DriverVersion", "Unknown"),
                            "cuda_supported": vendor == "NVIDIA",
                        })
            except Exception as e:
                logger.debug(f"Win32_VideoController detection skipped: {e}")

        primary_gpu = gpus[0] if gpus else None
        has_gpu = len(gpus) > 0
        total_vram_gb = sum(g.get("vram_total_gb") or 0.0 for g in gpus)

        result = {
            "has_gpu": has_gpu,
            "has_nvidia": has_nvidia,
            "gpu_count": len(gpus),
            "primary": primary_gpu,
            "all_gpus": gpus,
            "total_vram_gb": round(total_vram_gb, 2) if total_vram_gb > 0 else None,
        }
        with self._lock:
            self._gpu_cache = result
            self._gpu_cache_ts = time.monotonic()
        return result

    def get_resource_snapshot(self) -> Dict[str, Any]:
        """Fast lightweight snapshot of CPU, System RAM, Clanker Process RSS, GPU VRAM, and active Ollama models."""
        cpu = self.detect_cpu()
        ram = self.detect_ram()
        gpu = self.detect_gpus()

        proc_rss_mb = 0.0
        try:
            proc_rss_mb = round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 1)
        except Exception:
            pass

        loaded_models = []
        try:
            import urllib.request
            import json as _json
            host = settings.OLLAMA_HOST.replace("localhost", "127.0.0.1").rstrip("/")
            with urllib.request.urlopen(f"{host}/api/ps", timeout=1.5) as resp:
                ps_data = _json.loads(resp.read().decode("utf-8"))
                for m in ps_data.get("models", []):
                    loaded_models.append({
                        "name": m.get("name"),
                        "size_gb": round((m.get("size") or 0) / (1024 ** 3), 2),
                        "size_vram_gb": round((m.get("size_vram") or 0) / (1024 ** 3), 2),
                    })
        except Exception:
            pass

        return {
            "cpu_percent": cpu.get("usage_percent", 0.0),
            "cpu_model": cpu.get("model", ""),
            "ram": ram,
            "process_rss_mb": proc_rss_mb,
            "gpu": gpu.get("primary"),
            "loaded_models": loaded_models,
        }

    def detect_drives(self) -> List[Dict[str, Any]]:
        """
        List storage drives, total capacity, free space, and Ollama models path match.
        """
        drives: List[Dict[str, Any]] = []
        active_ollama_path = self.get_ollama_models_dir()

        try:
            partitions = psutil.disk_partitions(all=False)
            for p in partitions:
                if "cdrom" in p.opts or not p.mountpoint:
                    continue
                try:
                    usage = psutil.disk_usage(p.mountpoint)
                    total_gb = round(usage.total / (1024 ** 3), 1)
                    free_gb = round(usage.free / (1024 ** 3), 1)
                    used_gb = round(usage.used / (1024 ** 3), 1)

                    is_writable = self._test_drive_writable(p.mountpoint)

                    is_current_storage = False
                    if active_ollama_path:
                        try:
                            drive_prefix = os.path.splitdrive(str(active_ollama_path))[0].upper()
                            mount_prefix = os.path.splitdrive(p.mountpoint)[0].upper()
                            is_current_storage = bool(drive_prefix and drive_prefix == mount_prefix)
                        except Exception:
                            pass

                    drives.append({
                        "mountpoint": p.mountpoint,
                        "device": p.device,
                        "fstype": p.fstype,
                        "total_gb": total_gb,
                        "free_gb": free_gb,
                        "used_gb": used_gb,
                        "percent_used": usage.percent,
                        "is_writable": is_writable,
                        "is_current_ollama_storage": is_current_storage,
                        "suitable_for_models": is_writable and free_gb >= 10.0,
                    })
                except (PermissionError, OSError):
                    continue
        except Exception as e:
            logger.warning(f"Error enumerating drives: {e}")

        drives.sort(key=lambda d: d.get("free_gb", 0), reverse=True)
        return drives

    def _test_drive_writable(self, path_str: str) -> bool:
        """Test write permission safely with a tiny temporary probe file."""
        test_file = Path(path_str) / ".clanker_write_test"
        try:
            test_file.touch(exist_ok=True)
            test_file.unlink(missing_ok=True)
            return True
        except Exception:
            pass

        # If root root is restricted on Windows, check if user profile or subfolder is writable
        try:
            drive_prefix = os.path.splitdrive(path_str)[0].upper()
            home_prefix = os.path.splitdrive(str(Path.home()))[0].upper()
            if drive_prefix == home_prefix:
                return True
        except Exception:
            pass

        try:
            sub = Path(path_str) / "OllamaModels"
            sub.mkdir(parents=True, exist_ok=True)
            test_f = sub / ".clanker_write_test"
            test_f.touch(exist_ok=True)
            test_f.unlink(missing_ok=True)
            return True
        except Exception:
            pass

        return False

    def detect_ollama(self) -> Dict[str, Any]:
        """
        Inspect Ollama binary presence, runtime connectivity, version, and installed models.
        """
        import urllib.request
        import json

        binary_path = shutil.which("ollama")
        installed = binary_path is not None

        if not installed and platform.system().lower() == "windows":
            common_paths = [
                Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
                Path(os.environ.get("PROGRAMFILES", "")) / "Ollama" / "ollama.exe",
            ]
            for cp in common_paths:
                if cp.exists():
                    binary_path = str(cp)
                    installed = True
                    break

        host = settings.OLLAMA_HOST
        if "localhost" in host:
            host = host.replace("localhost", "127.0.0.1")

        is_running = False
        version = None
        models: List[Dict[str, Any]] = []

        try:
            with urllib.request.urlopen(f"{host}/api/version", timeout=2) as resp:
                v_data = json.loads(resp.read().decode("utf-8"))
                version = v_data.get("version")
                is_running = True
        except Exception:
            pass

        if is_running:
            try:
                with urllib.request.urlopen(f"{host}/api/tags", timeout=3) as resp:
                    t_data = json.loads(resp.read().decode("utf-8"))
                    raw_models = t_data.get("models", [])
                    for m in raw_models:
                        size_gb = round(m.get("size", 0) / (1024 ** 3), 2)
                        models.append({
                            "name": m.get("name"),
                            "tag": m.get("name"),
                            "size_bytes": m.get("size", 0),
                            "size_gb": size_gb,
                            "modified_at": m.get("modified_at"),
                            "digest": m.get("digest"),
                            "details": m.get("details", {}),
                        })
            except Exception as e:
                logger.debug(f"Failed to fetch model list from Ollama: {e}")

        models_dir = self.get_ollama_models_dir()

        return {
            "installed": installed,
            "binary_path": binary_path,
            "running": is_running,
            "host": host,
            "version": version,
            "models_dir": str(models_dir) if models_dir else None,
            "installed_models": models,
            "installed_models_count": len(models),
        }

    def get_ollama_models_dir(self) -> Optional[Path]:
        """
        Determine the active Ollama models directory.
        Checks OLLAMA_MODELS env var, then default ~/.ollama/models.
        """
        env_dir = os.environ.get("OLLAMA_MODELS")
        if env_dir and Path(env_dir).exists():
            return Path(env_dir)

        default_dir = Path.home() / ".ollama" / "models"
        if default_dir.exists():
            return default_dir

        return Path(env_dir) if env_dir else default_dir


hardware_service = HardwareService()
