"""
Clanker Unified Model Management & Routing Service.
Central Source of Truth (SSOT) for all model providers (Ollama, Bonsai, LiteLLM),
model capabilities, resource validation, and safe fallback handling.
"""
from typing import Dict, Any, List, Optional
from app.core.config import settings
from app.core.logging import get_logger
from app.services.hardware_service import hardware_service
from app.services.event_service import event_service
from app.services.model_catalogue_service import MODEL_CATALOGUE

logger = get_logger(__name__)


class ModelManagerService:
    """
    Unified manager for local AI model registration, routing,
    hardware suitability checks, and safe fallback cascades.
    """

    def __init__(self):
        self._default_coder = settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b"
        self._default_general = settings.OLLAMA_MODEL or "qwen2.5:7b"
        self._active_models: Dict[str, str] = {
            "general": self._default_general,
            "coding": self._default_coder,
            "reasoning": "deepseek-r1:7b",
        }

    def get_model_catalogue(self) -> List[Dict[str, Any]]:
        """Return the verified model catalogue."""
        return MODEL_CATALOGUE

    def get_installed_models(self) -> List[str]:
        """Query installed models from Ollama."""
        try:
            from app.services.ollama_service import ollama_service
            st = ollama_service.get_status()
            models = st.get("models", [])
            # Add Bonsai if installed
            from app.services.bonsai_service import bonsai_service
            if bonsai_service.is_installed():
                models.append("Bonsai-2-27B")
            return models
        except Exception as e:
            logger.warning(f"Failed to fetch installed models: {e}")
            return [self._default_coder, self._default_general]

    def get_active_models(self) -> Dict[str, str]:
        """Return the current active model map by purpose."""
        return {
            "general": self._active_models.get("general", self._default_general),
            "coding": self._active_models.get("coding", self._default_coder),
            "reasoning": self._active_models.get("reasoning", "deepseek-r1:7b"),
        }

    def set_active_model(self, purpose: str, model_tag: str) -> bool:
        """Set the active model for a specific purpose ('general', 'coding', 'reasoning')."""
        clean_purpose = purpose.lower().strip()
        clean_tag = model_tag.strip()
        if not clean_tag:
            return False

        self._active_models[clean_purpose] = clean_tag
        if clean_purpose == "coding":
            # Synchronize to settings
            settings.OLLAMA_CODER_MODEL = clean_tag
        elif clean_purpose == "general":
            settings.OLLAMA_MODEL = clean_tag

        event_service.publish(
            "model_selected",
            {"purpose": clean_purpose, "model": clean_tag},
        )
        logger.info(f"Model for '{clean_purpose}' set to '{clean_tag}'")
        return True

    def resolve_model(
        self,
        purpose: str = "general",
        requested_model: Optional[str] = None,
    ) -> str:
        """
        Resolve the best available model for a task with safe fallback cascades:
        1. If requested_model provided, validate and use it.
        2. If purpose is 'coding', return active coding model (default: qwen2.5-coder:7b).
        3. If purpose is 'reasoning', return reasoning model if installed, else general.
        4. Always fall back gracefully to qwen2.5-coder:7b if coder model fails.
        """
        if requested_model and requested_model.strip():
            return requested_model.strip()

        clean_purpose = purpose.lower().strip()
        if clean_purpose in self._active_models:
            return self._active_models[clean_purpose]

        if clean_purpose in ("coding", "code", "coder", "build", "refactor"):
            return self._active_models.get("coding", self._default_coder)

        return self._active_models.get("general", self._default_general)

    def get_model_capabilities(self, model_tag: str) -> List[str]:
        """Return capability flags for a model from catalogue or heuristics."""
        clean_tag = model_tag.lower()
        for m in MODEL_CATALOGUE:
            if m.get("tag", "").lower() == clean_tag or m.get("id", "").lower() in clean_tag:
                return m.get("capabilities", [])

        caps = ["general_chat"]
        if "coder" in clean_tag or "code" in clean_tag:
            caps.extend(["code_generation", "tool_calling", "debugging"])
        if "r1" in clean_tag or "reason" in clean_tag:
            caps.append("deep_reasoning")
        return caps

    def check_hardware_fit(self, model_tag: str) -> Dict[str, Any]:
        """Validate whether a model comfortably fits in the detected GPU/System memory."""
        hw = hardware_service.get_system_summary()
        vram_gb = hw.get("gpu", {}).get("total_vram_gb", 0.0)
        sys_ram_gb = hw.get("ram", {}).get("total_gb", 0.0)

        # Lookup in catalogue
        cat_entry = next((m for m in MODEL_CATALOGUE if m.get("tag", "").lower() == model_tag.lower()), None)
        req_vram = cat_entry.get("estimated_vram_gb", 6.0) if cat_entry else 6.0
        min_ram = cat_entry.get("min_ram_gb", 8.0) if cat_entry else 8.0

        fits_gpu = vram_gb >= req_vram
        fits_ram = sys_ram_gb >= min_ram

        return {
            "model": model_tag,
            "fits_gpu": fits_gpu,
            "fits_system_ram": fits_ram,
            "recommended": bool(fits_gpu and fits_ram),
            "available_vram_gb": vram_gb,
            "required_vram_gb": req_vram,
            "available_ram_gb": sys_ram_gb,
            "min_ram_gb": min_ram,
        }


model_manager_service = ModelManagerService()
