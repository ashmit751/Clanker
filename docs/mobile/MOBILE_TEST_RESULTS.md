# Clanker V2 — Mobile Connectivity Test Results

> **Date:** 2026-12-24  
> **Host PC:** Windows 10 | Ethernet `192.168.1.5/24` (`Private` profile) | `APP_HOST=0.0.0.0:7842`

---

## 1. Root Cause of Previous Mobile Access Failure

1. **Missing Windows Firewall inbound allow rule for TCP `7842`:** No active inbound Allow rule existed for port `7842`, so external LAN devices (phones on Wi-Fi) are dropped by Windows Defender Firewall until `scripts/allow_mobile_firewall.ps1` is run as Administrator.
2. **Missing PWA icon files in `frontend/assets/manifest.json`:** Referenced `/assets/icon-192.png` and `/assets/icon-512.png`, neither of which existed (only `icon.png` 512×512 existed). Fixed by generating real `icon-192.png` and updating `manifest.json`.
3. **No WebSocket auto-reconnect on transient Wi-Fi drops:** `frontend/assets/app.js` permanently showed `[Terminal session disconnected]` on `ws.onclose`. Fixed with bounded exponential backoff (`5` attempts, `1s → 16s`).
4. **No mobile discovery / health / QR endpoints:** Added `app/services/mobile_service.py` + `GET /api/runtime/mobile/{info,health,qr}`.
5. **Browser secure-context rule for microphone (expected behavior):** Mobile browsers block `SpeechRecognition` over plain `http://192.168.1.5:7842` — requires HTTPS. Server-side TTS works over plain HTTP.

*(Already healthy before edits: relative `/api/*` fetch URLs, dynamic `ws://`/`wss://` host URLs, `0.0.0.0:7842` backend binding, loopback-only `11434`/`8188`, and responsive CSS `@media` rules.)*

---

## 2. Automated & PC-Side LAN Verification Results

| # | Check | Method | Actual Result |
|---|---|---|---|
| 1 | QR code matrix & SVG XML | `pytest tests/test_mobile_access.py` | **PASS** (`25×25` V2-L matrix, finder patterns valid, valid XML `<svg>`) |
| 2 | Dynamic LAN IP & PWA icons | `pytest tests/test_mobile_access.py` | **PASS** (`192.168.1.5`, `icon-192.png` + `icon.png` exist) |
| 3 | Mobile API endpoints & isolation | `pytest tests/test_mobile_access.py` | **PASS** (`3/3 passed`, `4.24s`, `internal_ports_isolated: true`) |
| 4 | Frontend JS syntax check | `npm run check:frontend` | **PASS** (`0`) |
| 5 | Ruff lint on changed Python files | `ruff check mobile_service.py runtime_routes.py test_mobile_access.py` | **PASS** (`All checks passed!`) |
| 6 | Desktop access (`127.0.0.1:7842/`) | Live HTTP GET | **PASS** (`HTTP 200`, `183,836 B`) |
| 7 | PC-to-LAN-IP static assets | Live HTTP GET on `192.168.1.5:7842` | **PASS**: `/`, `manifest.json` (`502 B`), `icon-192.png` (`29,691 B`), `icon.png` (`196,363 B`), `/api/runtime/mobile/qr` (`15,376 B`, `image/svg+xml`) |
| 8 | PC-to-LAN-IP API health endpoints | Live HTTP GET on `192.168.1.5:7842` | **PASS**: `/api/runtime/mobile/health` (`200`), `/api/runtime/gpu/status` (`200`), `/api/runtime/brain/maintenance` (`200`) |
| 9 | Streaming chat over LAN IP | Live SSE `POST 192.168.1.5:7842/api/chat/conversations/{id}/send` | **PASS**: exact `'LAN_CHAT_OK'`, `4.86s`, `errs=[]` (test conv cleaned up) |
| 10 | Internal service port isolation | `Get-NetTCPConnection` via `/api/runtime/mobile/info` | **PASS**: `11434=127.0.0.1`, `8188=127.0.0.1`, `5678=not listening` (`all_isolated: true`) |
| 11 | Windows Firewall status | `Get-NetFirewallPortFilter` | **BLOCKED (action needed)**: `allowed: false`, no inbound rule for TCP `7842`. Run `scripts/allow_mobile_firewall.ps1` as Administrator. |

---

## 3. Requires a Real Phone (NOT Claimed Verified Yet)

The following **cannot** be verified from the Windows PC alone and should be tested after running `scripts/allow_mobile_firewall.ps1` as Administrator:
- Real phone on Wi-Fi opening `http://192.168.1.5:7842` (or scanning `/api/runtime/mobile/qr`).
- Real touch ergonomics, virtual keyboard behavior, scrolling, and zero horizontal overflow on iOS Safari / Android Chrome.
- Phone-initiated ComfyUI image display, file/PDF upload from phone picker, and Obsidian Brain recall on phone screen.
- Real Wi-Fi toggle/drop WebSocket reconnect from phone terminal.
- Microphone voice input over a secure HTTPS origin (requires HTTPS/Tailscale Serve/local CA cert — plain LAN HTTP blocks `SpeechRecognition`).
- Re-connecting from the phone after a PC reboot (and verifying router DHCP IP lease or re-scanning QR).
