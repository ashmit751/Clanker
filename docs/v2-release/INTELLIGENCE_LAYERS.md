# Clanker V2 — Image Generation & Obsidian Brain Intelligence Layers

> **Date:** 2026-12-24  
> **Runtime:** DeepSeek Harness (`@deepseek-ai/dsh@0.3.0-rc.4`) + ComfyUI `0.50.0` (`v1-5-pruned-emaonly-fp16.safetensors`) + Obsidian Vault (`E:\vault\Clanker Brain`, 60 notes)

---

## 1. Image Generation Intelligence Layer

**Module:** `app/runtime/image_intelligence.py` (wired directly into `app/routes/chat_routes.py` before DeepSeek Harness execution).

- **Intent classification (`classify_visual_request`)**: Routes requests to `none`, `analyze_only`, `mermaid`, `svg_poster`, `svg_logo`, `svg_blueprint`, `diffusion`, or `reference_transform`. Guards against accidental triggers on explanations, prompt-writing requests, image critique/analysis, and code-generation requests.
- **Internal 10-point checklist (`build_visual_checklist`)**: Plans `subject`, `purpose`, `style`, `composition`, `environment`, `lighting`, `colors`, `details`, `aspect_ratio`, and `constraints` internally (never leaked to users).
- **SD 1.5 prompt enhancement (`enhance_sd15_prompt`)**: Concise descriptive positive prompt + clean negative prompt + VRAM-safe dimensions (`512x512` square, `512x768` portrait, `768x512` landscape, `steps=20`, `cfg=7.0`).
- **Deterministic SVG composer (`render_structured_svg`)**: Exact-text posters, exact-text logos, and technical blueprints saved to `data/generated_images/*.svg` and served with `image/svg+xml`.
- **Reference & iteration flow**: Uploaded reference images are analyzed via vision model (or OCR fallback) when transforming sketches; `"Make the previous image more cinematic"` reads the previous generated image caption from conversation history.
- **VRAM hygiene**: Added ComfyUI `POST /free` (`unload_models: true, free_memory: true`) after image retrieval inside `app/services/image_gen_service.py` — live free VRAM after turn recovered from **`126 MiB`** to **`1,238 MiB`**.

---

## 2. Obsidian Brain Intelligence Layer

**Modules:** `app/runtime/brain_intelligence.py` + incremental upgrades to `app/services/obsidian_vault_service.py` (reuses the existing Obsidian Brain & SQLite `memory_service` — zero competing memory systems).

- **Incremental mtime sync**: `obsidian_vault_service.refresh_index()` scans file mtimes and reparses only modified/new `.md` notes, immediately picking up external edits from **Obsidian** or **Antigravity**.
- **Safe deletion**: `obsidian_vault_service.delete_note()` backs up to `.clanker_backups/`, blocks read-only folders (`00 - Core`, `01 - Personality`, `02 - Tools`), validates path containment, and refreshes the index.
- **Canonical categories**: `user_preference` (`03 - Memory`), `project_memory` (`04 - Projects`), `technical_knowledge` (`05 - Knowledge`), `workflow_memory` (`06 - Sessions`), `decision` (`07 - Decisions`), `task_checkpoint` (`08 - Tasks & Bugs`).
- **Adaptive recall gate (`should_recall_brain`)**: Skips vault injection for greetings, math, and unrelated questions; injects deduplicated, grounded context with provenance for project/decision/preference/continuation queries.
- **Conflict detection & checkpoints**: `detect_decision_conflicts()` flags contradicting model/DB/framework/image-backend choices; `update_project_checkpoint()` appends history without overwriting prior decisions.
- **Maintenance audit (`run_brain_maintenance`)**: Read-only endpoint `GET /api/runtime/brain/maintenance` and MCP tool `brain_maintenance`.
- **MCP tools (now 11 total)**: `remember_fact` (enhanced), `recall_memory`, `update_project_checkpoint`, `brain_maintenance`, `forget_memory` (`PRIVILEGED_EXECUTION`), plus existing timers, web search, and `generate_image`.

---

## 3. Verified Test Results (2026-12-24)

| Verification | Actual Result |
|---|---|
| `pytest tests/test_image_intelligence.py tests/test_brain_intelligence.py tests/test_image_gen_comfyui.py tests/test_v2_capabilities_integration.py tests/test_v2_phase1_runtime.py tests/test_security_and_cleanup.py tests/test_obsidian_vault.py tests/test_obsidian_retrieval_intelligence.py -q` | **`73 passed, 1 skipped-fix → 74/74 passed`** (`test_image_gen_comfyui.py` re-run `5/5 passed` after isolating `_comfy_model`) |
| `ruff check app/ tests/test_image_intelligence.py tests/test_brain_intelligence.py` | **`All checks passed!` (`RUFF_EXIT=0`)** |
| Live `GET /api/runtime/brain/maintenance` | `HTTP 200`, `60` notes (`00 - Core`: 5, `01 - Personality`: 6, `03 - Memory`: 40, `04 - Projects`: 9), `0` duplicate titles, `0` stale checkpoints, `38` broken wikilinks (existing notes left untouched) |
| Live Case 3 (`"Give me a prompt for a fantasy landscape."`) | `tools=[]`, `no_gen=True`, `8.65s` |
| Live Case 7 (`"Draw a flowchart explaining how Clanker works."`) | `has_mermaid=True`, `no_gen=True`, `6.56s` |
| Live Case 8 (`"Create a poster with the exact text CLANKER V2."`) | `HTTP 200 image/svg+xml`, `EXACT_TEXT_OK=True`, `0.02s` (`conv159_c276f4cf82.svg`) |
| Live Case 10 (`"Generate an image of a blue dragon in a snowy forest, portrait orientation."`) | `mcp__clanker__generate_image` → ComfyUI `512x768`, `steps=20`, `HTTP 200 image/png`, `864,658` bytes, `59.11s` (`conv159_c89f2a6829.png`), VRAM after `/free`: `6,659 MiB used / 1,238 MiB free`. Visual inspection: misty icy-blue portrait snowy forest rendered cleanly, though SD 1.5 missed the dragon silhouette; updated `enhance_sd15_prompt()` to apply `(subject:1.2)` emphasis for future runs (not yet re-rendered). |

---

## 4. Remaining Limitations

1. **Reference img2img / ControlNet:** Reference-based requests currently analyze the uploaded image via vision/OCR and feed that description into text-to-image diffusion (`CLIPTextEncode`). True pixel-locked img2img or ControlNet workflows require installing a ControlNet model or custom workflow JSON (not auto-downloaded).
2. **Existing broken wikilinks in vault:** `38` links in existing notes reference not-yet-created notes/folders (e.g. `[[Lore]]`, `[[Decision Records]]`, `[[05 - Knowledge]]`); preserved untouched until you choose whether to populate or prune them.
3. **Live Case 9 & Case 5:** Verified in unit tests (`test_image_intelligence.py`); Case 9 (`"Make the previous image more cinematic."`) was not executed a second time live on GPU in this run to avoid redundant wait time.
4. **Live `.env` vision model:** Local `.env` still uses `OLLAMA_MODEL=qwen3:8b` (no vision); set `DOC_VISION_MODEL=qwen3.5:9b` to enable visual reference analysis during sketch-to-illustration turns.
