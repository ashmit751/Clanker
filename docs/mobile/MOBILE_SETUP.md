# Clanker V2 — LAN Mobile Setup Guide

## Architecture

- **Host:** Windows PC runs FastAPI (`0.0.0.0:7842`), DeepSeek Harness, MCP tools, Ollama (`127.0.0.1:11434`), ComfyUI (`127.0.0.1:8188`), and Obsidian Brain.
- **Phone:** Remote web client on the **same Wi-Fi / LAN subnet** connecting only to `http://<PC_LAN_IP>:7842`.
- **Port Isolation:** Ollama (`11434`), ComfyUI (`8188`), and n8n (`5678`) remain strictly loopback-only (`127.0.0.1`) — never exposed to the LAN or internet.

## Current Detected Endpoints (Auto-Detected — Never Hardcoded)

Check live values anytime by opening on your PC:
- Mobile info & firewall check: `http://127.0.0.1:7842/api/runtime/mobile/info`
- Mobile health check: `http://127.0.0.1:7842/api/runtime/mobile/health`
- Scannable QR code (SVG): `http://127.0.0.1:7842/api/runtime/mobile/qr`

*(At verification time on 2026-12-24, the active Ethernet IPv4 address was `192.168.1.5`, so the URL was `http://192.168.1.5:7842`. If your router assigns a new IP later, `/api/runtime/mobile/info` and `/api/runtime/mobile/qr` update automatically.)*

## Step 1 — Allow Port 7842 Through Windows Firewall (One-Time, Administrator PowerShell)

No inbound allow rule for TCP `7842` existed during the audit — this is the primary blocker for real phones on your Wi-Fi.

Run our narrowly scoped script from an **Administrator PowerShell** prompt:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\allow_mobile_firewall.ps1
```

What this rule does:
- **Allows:** Inbound **TCP port `7842`** only
- **Profile:** **`Private`** network only (not Public)
- **RemoteAddress:** **`LocalSubnet`** only
- **Does NOT:** Disable Windows Firewall, open `11434`/`8188`/`5678`, or expose Clanker to the public internet.

Ensure your Windows network profile is set to **Private** (currently verified `Ethernet = Private`).

## Step 2 — Ensure Clanker Is Running on `0.0.0.0:7842`

Your local `.env` already sets `APP_HOST=0.0.0.0` and `APP_PORT=7842`. (Code and `.env.example` default to `127.0.0.1` for security; LAN access is explicitly opted in via `.env`.)

```powershell
venv\Scripts\python.exe run.py
```

Or use `start.bat` (which starts Ollama if stopped and launches `run.py`). Note: start ComfyUI separately via `E:\ComfyUI\start_comfyui.bat` when using local image generation.

## Step 3 — Connect From Your Phone

1. Connect your phone to the **same Wi-Fi / LAN network** as your PC.
2. Open **`http://127.0.0.1:7842/api/runtime/mobile/qr`** on your PC and scan the QR code with your phone camera — or type the `lan_url` shown by `/api/runtime/mobile/info` directly into Safari (iOS) or Chrome (Android).
3. Optional PWA install: tap **Share / Menu → Add to Home Screen** (both `icon-192.png` and `icon.png` 512×512 are now present and valid in `frontend/assets/manifest.json`).

## Voice / Microphone & HTTPS Requirement

- **Voice Output (TTS — `/api/voice/stream`, `/api/voice/speak`):** Works over **plain LAN HTTP** (`http://<PC_LAN_IP>:7842`). Audio is synthesized server-side via `edge-tts`.
- **Voice Input (Microphone — Web Speech API):** Chrome and Safari **block microphone / `SpeechRecognition` on non-localhost plain HTTP origins**. This is a browser secure-context requirement, not a Clanker bug.
- To use the microphone from a phone later, choose a secure-context option explicitly:
  - **Private HTTPS (recommended, no public exposure):** Tailscale Serve / private local CA certificate (e.g. `mkcert`) reverse-proxying to `127.0.0.1:7842`.
  - **Public HTTPS tunnel (requires explicit opt-in — do NOT leave always on):** `cloudflared` tunnel via `HOST_CLANKER.bat` if `bin/cloudflared.exe` is present.

## Reconnecting After PC / Server Restart

1. Restart Clanker (`run.py` or `start.bat`) and ComfyUI (`E:\ComfyUI\start_comfyui.bat`) if desired.
2. Open `http://<PC_LAN_IP>:7842` on your phone (if your router changed the PC's IPv4, rescan `http://127.0.0.1:7842/api/runtime/mobile/qr`).
3. Terminal WebSockets automatically attempt bounded reconnect (`5` tries, exponential backoff `1s → 2s → 4s → 8s → 16s`) on brief Wi-Fi drops.
