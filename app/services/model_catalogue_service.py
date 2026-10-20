"""
Clanker Model Catalogue and Recommendation Engine.
Maintains verified Ollama model metadata and provides resource-aware recommendations
based on detected hardware (VRAM, RAM, CPU).
"""
from typing import Dict, Any, List, Optional
from app.services.hardware_service import hardware_service


# Verified catalogue of official Ollama models (updated October 2026)
# Metadata based on official Ollama library manifests and benchmarked resource profiles.
MODEL_CATALOGUE: List[Dict[str, Any]] = [
    {
        "id": "qwen2.5-coder-7b",
        "name": "Qwen2.5-Coder 7B",
        "tag": "qwen2.5-coder:7b",
        "family": "qwen2.5",
        "intended_use": "Coding & Repository Engineering",
        "priority_category": "best_coding",
        "priority_label": "Best for Coding",
        "parameters": "7.6B",
        "quantization": "Q4_K_M",
        "download_size_gb": 4.7,
        "estimated_vram_gb": 5.8,
        "min_ram_gb": 8.0,
        "default_context": 8192,
        "max_context": 32768,
        "capabilities": ["code_generation", "tool_calling", "debugging", "unit_tests", "refactoring"],
        "strengths": "Top-tier coding benchmark performance in 7B class. Superb JavaScript, Python, HTML/CSS, and shell comprehension.",
        "tradeoffs": "Moderate download size (~4.7 GB); requires at least 6GB VRAM for full GPU offload.",
        "source_url": "https://ollama.com/library/qwen2.5-coder:7b",
    },
    {
        "id": "qwen2.5-7b",
        "name": "Qwen2.5 7B",
        "tag": "qwen2.5:7b",
        "family": "qwen2.5",
        "intended_use": "General Chat & Versatile Assistance",
        "priority_category": "best_overall",
        "priority_label": "Best Overall",
        "parameters": "7.6B",
        "quantization": "Q4_K_M",
        "download_size_gb": 4.7,
        "estimated_vram_gb": 5.8,
        "min_ram_gb": 8.0,
        "default_context": 8192,
        "max_context": 32768,
        "capabilities": ["general_chat", "summarization", "writing", "code_generation", "structured_output"],
        "strengths": "Highly capable instruction following, broad general knowledge, multilingual, strong all-rounder.",
        "tradeoffs": "Slightly less specialized for deep multi-file repo refactors than Qwen2.5-Coder.",
        "source_url": "https://ollama.com/library/qwen2.5:7b",
    },
    {
        "id": "deepseek-r1-7b",
        "name": "DeepSeek-R1 7B (Distill)",
        "tag": "deepseek-r1:7b",
        "family": "deepseek",
        "intended_use": "Deep Reasoning & Algorithm Logic",
        "priority_category": "best_reasoning",
        "priority_label": "Best for Reasoning",
        "parameters": "7.6B",
        "quantization": "Q4_K_M",
        "download_size_gb": 4.7,
        "estimated_vram_gb": 5.9,
        "min_ram_gb": 8.0,
        "default_context": 8192,
        "max_context": 32768,
        "capabilities": ["chain_of_thought", "math_logic", "code_analysis", "complex_debugging"],
        "strengths": "Outputs step-by-step internal reasoning to tackle complex math, tricky edge cases, and architectural puzzles.",
        "tradeoffs": "Takes slightly longer to complete answers due to generating reasoning steps first.",
        "source_url": "https://ollama.com/library/deepseek-r1:7b",
    },
    {
        "id": "qwen2.5-coder-1.5b",
        "name": "Qwen2.5-Coder 1.5B",
        "tag": "qwen2.5-coder:1.5b",
        "family": "qwen2.5",
        "intended_use": "Fast & Lightweight Coding",
        "priority_category": "fastest_practical",
        "priority_label": "Fastest Practical Option",
        "parameters": "1.54B",
        "quantization": "Q4_K_M",
        "download_size_gb": 1.0,
        "estimated_vram_gb": 1.8,
        "min_ram_gb": 4.0,
        "default_context": 8192,
        "max_context": 32768,
        "capabilities": ["rapid_autocomplete", "syntax_checks", "quick_functions", "low_memory"],
        "strengths": "Ultra-fast response speed (60-90+ tok/s on modern GPUs), downloads in seconds (~1 GB), minimal memory footprint.",
        "tradeoffs": "Smaller parameter size means it can struggle with highly complex multi-file architectural planning.",
        "source_url": "https://ollama.com/library/qwen2.5-coder:1.5b",
    },
    {
        "id": "llama3.2-3b",
        "name": "Llama 3.2 3B",
        "tag": "llama3.2:3b",
        "family": "llama3.2",
        "intended_use": "Snappy Lightweight General Chat",
        "priority_category": "fast_general",
        "priority_label": "Lightweight General Chat",
        "parameters": "3.2B",
        "quantization": "Q4_K_M",
        "download_size_gb": 2.0,
        "estimated_vram_gb": 2.8,
        "min_ram_gb": 6.0,
        "default_context": 8192,
        "max_context": 16384,
        "capabilities": ["general_chat", "quick_summaries", "casual_assistance"],
        "strengths": "Fast and punchy conversational responses with low resource usage.",
        "tradeoffs": "Modest coding proficiency compared to specialized coder models.",
        "source_url": "https://ollama.com/library/llama3.2:3b",
    },
    {
        "id": "llama3.2-1b",
        "name": "Llama 3.2 1B",
        "tag": "llama3.2:1b",
        "family": "llama3.2",
        "intended_use": "Ultra-Fast Lightweight Assistant",
        "priority_category": "ultralight_general",
        "priority_label": "Ultra-Fast 1B Option",
        "parameters": "1.23B",
        "quantization": "Q4_K_M",
        "download_size_gb": 1.3,
        "estimated_vram_gb": 1.5,
        "min_ram_gb": 4.0,
        "default_context": 8192,
        "max_context": 131072,
        "capabilities": ["general_chat", "quick_summaries", "casual_assistance", "rapid_drafting"],
        "strengths": "Lightning fast inference (100+ tokens/sec on RTX 5060), tiny download (1.3 GB), minimal memory use.",
        "tradeoffs": "Lightweight model designed for short-form tasks and speed rather than complex software architecture.",
        "source_url": "https://ollama.com/library/llama3.2:1b",
    },
    {
        "id": "deepseek-r1-1.5b",
        "name": "DeepSeek-R1 1.5B (Distill)",
        "tag": "deepseek-r1:1.5b",
        "family": "deepseek",
        "intended_use": "Fast Reasoning & Math Logic",
        "priority_category": "fast_reasoning",
        "priority_label": "Lightweight Reasoning",
        "parameters": "1.78B",
        "quantization": "Q4_K_M",
        "download_size_gb": 1.1,
        "estimated_vram_gb": 1.9,
        "min_ram_gb": 4.0,
        "default_context": 8192,
        "max_context": 32768,
        "capabilities": ["chain_of_thought", "math_logic", "code_analysis", "step_by_step_thinking"],
        "strengths": "Fast reasoning with internal thinking tokens, quick download (~1.1 GB), low VRAM requirements.",
        "tradeoffs": "Reasoning tokens add slight latency before concluding answer.",
        "source_url": "https://ollama.com/library/deepseek-r1:1.5b",
    },
    {
        "id": "qwen3-8b",
        "name": "Qwen3 8B",
        "tag": "qwen3:8b",
        "family": "qwen3",
        "intended_use": "Balanced General & Coding Intelligence",
        "priority_category": "installed_default",
        "priority_label": "Currently Active",
        "parameters": "8.2B",
        "quantization": "Q4_K_M",
        "download_size_gb": 4.9,
        "estimated_vram_gb": 6.1,
        "min_ram_gb": 8.0,
        "default_context": 8192,
        "max_context": 40960,
        "capabilities": ["general_chat", "coding", "tool_calling", "long_context"],
        "strengths": "High capacity 8B model with extensive context window and robust reasoning.",
        "tradeoffs": "Requires 6GB+ VRAM for pure GPU inference.",
        "source_url": "https://ollama.com/library/qwen3:8b",
    },
    {
        "id": "qwen2.5-coder-14b",
        "name": "Qwen2.5-Coder 14B",
        "tag": "qwen2.5-coder:14b",
        "family": "qwen2.5",
        "intended_use": "Advanced Large-Scale Code Synthesis",
        "priority_category": "advanced",
        "priority_label": "Advanced Option",
        "parameters": "14.7B",
        "quantization": "Q4_K_M",
        "download_size_gb": 9.0,
        "estimated_vram_gb": 10.8,
        "min_ram_gb": 16.0,
        "default_context": 8192,
        "max_context": 32768,
        "capabilities": ["expert_coding", "system_design", "deep_refactor", "complex_algorithms"],
        "strengths": "Exceptional coding depth rivaling much larger cloud models.",
        "tradeoffs": "Requires ~11GB VRAM for full GPU acceleration. On 8GB GPUs, will partially offload to system RAM, which reduces tokens/second.",
        "source_url": "https://ollama.com/library/qwen2.5-coder:14b",
    },
]


class ModelCatalogueService:
    """Evaluates hardware against model resource demands to generate tailored recommendations."""

    def get_catalogue(self) -> List[Dict[str, Any]]:
        """Return the static verified model catalogue."""
        return MODEL_CATALOGUE

    def recommend_models(self, system_summary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Evaluate user PC hardware against the catalogue.
        Labels each model as:
        - RECOMMENDED: full GPU acceleration within detected VRAM budget.
        - POSSIBLE_WITH_TRADEOFFS: partial CPU offloading or high memory utilization.
        - NOT_RECOMMENDED: exceeds practical system capacity.
        """
        if not system_summary:
            system_summary = hardware_service.get_system_summary()

        gpu_info = system_summary.get("gpu", {})
        ram_info = system_summary.get("ram", {})
        drives_info = system_summary.get("drives", [])
        ollama_info = system_summary.get("ollama", {})

        total_vram_gb = gpu_info.get("total_vram_gb") or 0.0
        free_vram_gb = (gpu_info.get("primary") or {}).get("vram_free_gb") or 0.0
        has_nvidia = gpu_info.get("has_nvidia", False)

        total_ram_gb = ram_info.get("total_gb") or 0.0
        avail_ram_gb = ram_info.get("available_gb") or 0.0

        # Maximum free storage available across any writable drive
        max_free_disk_gb = max((d.get("free_gb", 0.0) for d in drives_info if d.get("is_writable")), default=0.0)

        # Set of already installed tags
        installed_tags = set(m.get("tag", "").lower() for m in ollama_info.get("installed_models", []))
        installed_names = set(m.get("name", "").lower() for m in ollama_info.get("installed_models", []))

        evaluated_models: List[Dict[str, Any]] = []

        for m in MODEL_CATALOGUE:
            tag_clean = m["tag"].lower()
            is_installed = (tag_clean in installed_tags) or (tag_clean in installed_names)
            needed_vram = m["estimated_vram_gb"]
            download_size = m["download_size_gb"]

            # Hardware assessment logic
            rating: str = "RECOMMENDED"
            rating_reason: str = ""
            performance_tier: str = "GPU Accelerated"

            # 1. Disk space check
            if not is_installed and max_free_disk_gb < (download_size + 2.0):
                rating = "NOT_RECOMMENDED"
                rating_reason = f"Insufficient disk space. Model requires {download_size} GB, but highest free drive space is {max_free_disk_gb} GB."
                performance_tier = "Disk Constrained"

            # 2. GPU VRAM evaluation
            elif total_vram_gb > 0:
                if needed_vram <= (total_vram_gb * 0.95):
                    # Fits comfortably in VRAM
                    rating = "RECOMMENDED"
                    rating_reason = f"Fits comfortably in {total_vram_gb:.1f} GB VRAM ({needed_vram:.1f} GB required). Pure GPU acceleration."
                    performance_tier = "Full GPU Offload"
                elif needed_vram <= (total_vram_gb + avail_ram_gb * 0.7):
                    # Exceeds VRAM, but fits across VRAM + available RAM with CPU offloading
                    rating = "POSSIBLE_WITH_TRADEOFFS"
                    vram_deficit = round(needed_vram - total_vram_gb, 1)
                    rating_reason = (
                        f"Requires ~{needed_vram:.1f} GB total memory. Exceeds {total_vram_gb:.1f} GB VRAM by ~{vram_deficit} GB; "
                        "will run using CPU offloading to system RAM, which reduces generation speed."
                    )
                    performance_tier = "Partial CPU Offload"
                else:
                    # Exceeds both VRAM and available RAM budget
                    rating = "NOT_RECOMMENDED"
                    rating_reason = (
                        f"Model memory demand (~{needed_vram:.1f} GB) exceeds safe hardware headroom. "
                        f"System has {total_vram_gb:.1f} GB VRAM and {avail_ram_gb:.1f} GB free RAM."
                    )
                    performance_tier = "OOM Risk"

            # 3. CPU-only configuration (no dedicated GPU)
            else:
                if needed_vram <= (avail_ram_gb * 0.75):
                    rating = "POSSIBLE_WITH_TRADEOFFS"
                    rating_reason = (
                        f"No dedicated GPU detected. Model will run entirely on CPU/RAM ({needed_vram:.1f} GB RAM required). "
                        "Generation will be slower than with a dedicated GPU."
                    )
                    performance_tier = "CPU Only"
                else:
                    rating = "NOT_RECOMMENDED"
                    rating_reason = f"Requires ~{needed_vram:.1f} GB available RAM, but only {avail_ram_gb:.1f} GB is currently free."
                    performance_tier = "Insufficient RAM"

            item = dict(m)
            item.update({
                "rating": rating,  # RECOMMENDED | POSSIBLE_WITH_TRADEOFFS | NOT_RECOMMENDED
                "rating_reason": rating_reason,
                "performance_tier": performance_tier,
                "is_installed": is_installed,
            })
            evaluated_models.append(item)

        # Organize by recommendation category
        best_coding = next((m for m in evaluated_models if m.get("priority_category") == "best_coding"), evaluated_models[0])
        best_overall = next((m for m in evaluated_models if m.get("priority_category") == "best_overall"), evaluated_models[1])
        best_reasoning = next((m for m in evaluated_models if m.get("priority_category") == "best_reasoning"), evaluated_models[2])
        fastest = next((m for m in evaluated_models if m.get("priority_category") == "fastest_practical"), evaluated_models[3])
        advanced = next((m for m in evaluated_models if m.get("priority_category") == "advanced"), evaluated_models[-1])

        # Pick default top recommendation based on hardware capability
        # For a machine with 8GB VRAM (like RTX 5060), Qwen2.5-Coder 7B is the ideal top recommendation for Clanker
        default_top = best_coding if best_coding["rating"] == "RECOMMENDED" else best_overall

        return {
            "default_recommendation": default_top,
            "featured": [best_coding, best_overall, best_reasoning, fastest, advanced],
            "all_models": evaluated_models,
            "system_profile": {
                "gpu_model": (gpu_info.get("primary") or {}).get("model", "None / CPU"),
                "vram_gb": total_vram_gb,
                "ram_gb": total_ram_gb,
                "cpu_model": system_summary.get("cpu", {}).get("model", "Unknown"),
            },
        }


model_catalogue_service = ModelCatalogueService()
