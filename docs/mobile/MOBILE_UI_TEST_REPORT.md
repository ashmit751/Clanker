# Clanker V2 — Mobile UI Responsiveness Test Report

## Summary

Fixed Clanker V2 Minimal Mode's mobile layout (`≤720px`) using **strictly mobile-scoped CSS** and viewport metadata updates. Zero changes were made to the backend, networking, AI runtime, API routes, image generation, or desktop UI (`>720px`).

## Files Changed

- `frontend/index.html` (+2/-2 lines):
  - Added `viewport-fit=cover, interactive-widget=resizes-content` to `<meta name="viewport">` for notch safe-area insets and Android soft keyboard resize behavior.
  - Bumped `minimal-mode.css` cache-buster from `v=5.1` to `v=5.3` so mobile browsers pick up updated styles immediately.
- `frontend/assets/minimal-mode.css`:
  - Scoped all layout changes strictly inside `@media (max-width: 720px)`, `@media (max-width: 420px)`, and `@media (max-width: 720px) and (max-height: 520px)`.
  - Converted the permanent left vertical rail (`.minimal-rail`) into a full-width horizontal bottom navigation bar with safe-area bottom inset, preserving all 4 sections (Sessions/Chat, Quick Commands, Document Library + badge, Settings/Classic Mode).
  - Updated `.minimal-header` to fit on a single compact row with ellipsis truncation on session titles and compact status pill (`● Synced` on `≤420px`, `● Clanker v2.4 · Synced` on `>420px`).
  - Fixed responsive image/SVG scaling by replacing the mismatched `.minimal-msg-content` selector with `.minimal-msg-bubble img` / `.minimal-msg-bubble a > img` (`max-width: 100%`, `max-height: 60dvh`, `object-fit: contain`, preserved aspect ratio) and responsive Mermaid/SVG/table/code overflow scrolling.
  - Made message action bars (`.minimal-msg-actions`: `Edit`, `Retry`, `Branch`, `Copy`, and version pager) always visible (`opacity: 0.94`), wrapped cleanly, and touch-friendly (`min-height: 32px`) on mobile viewports (moved override after base rule to fix CSS cascade order).
  - Compacted the composer for small screens and Android keyboard open: `16px` textarea font (prevents auto-zoom), single swipeable horizontal slash-command row with subtle fade mask, single-line model tag with ellipsis, visible Attach/Mic/Send controls, and eliminated the stray cyan scrollbar inside the composer and popover menus.
  - Constrained JS-positioned popovers (`#minimal-sessions-dropdown`, `#minimal-settings-popover`, `#minimal-model-popover`) cleanly within mobile viewport bounds with `8px` side insets.
  - Added compact height overrides for `@media (max-width: 720px) and (max-height: 520px)` to keep header, scrolling chat, composer, and navigation visible when the soft keyboard is open.

## Environment & Test Method

- Real headless Chromium/Edge rendering (`msedge.exe --headless=new`) driven via Chrome DevTools Protocol against the live Clanker server (`http://127.0.0.1:7842`) with browser cache disabled.
- Loaded real conversation **#159 (`V2 Intelligence Live Verify`)**, containing:
  - Long multi-paragraph assistant responses.
  - Mermaid flowchart SVG.
  - Generated SVG poster (`/api/media/generated/conv159_c276f4cf82.svg`, `512×768`).
  - Generated portrait PNG (`/api/media/generated/conv159_c89f2a6829.png`, `512×768`).
  - User and assistant message action buttons (`Edit`, `Retry`, `Branch`, `Copy`).
- Tested viewports: `320×640`, `375×812`, `393×852`, `430×932`, `375×420` (simulated keyboard open), and `1280×800` (desktop regression check).
- Console errors: **0 before, 0 after**.
- Frontend syntax check (`npm run check:frontend`): **PASSED**.

## Before vs. After Measurements

| Viewport | Overflowing Elements | `scrollWidth / innerWidth` | Rail (`w×h`) | Canvas Width | Header Right Edge | Header Height | Composer Height | Image Width | Max Action Right Edge |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `welcome_393` | `0 → 0` | `393 / 393` | `48×852 → 393×51` | `345 → 393` | `381 → 383` | `54 → 49` | `136 → 95` | `—` | `—` |
| `chat_320` | `5 → 0` | `320 / 320` | `48×640 → 320×51` | `272 → 320` | `435 → 310` | `54 → 49` | `162 → 95` | `170 → 269` | `307` (≤320) |
| `chat_375` | `4 → 0` | `375 / 375` | `48×812 → 375×51` | `327 → 375` | `435 → 365` | `54 → 49` | `136 → 95` | `220 → 324` | `362` (≤375) |
| `chat_393` | `3 → 0` | `393 / 393` | `48×852 → 393×51` | `345 → 393` | `435 → 383` | `54 → 49` | `136 → 95` | `237 → 342` | `380` (≤393) |
| `chat_430` | `2 → 0` | `430 / 430` | `48×932 → 430×51` | `382 → 430` | `435 → 420` | `54 → 49` | `136 → 95` | `271 → 379` | `417` (≤430) |
| `keyboard_375x420` | `4 → 0` | `375 / 375` | `48×420 → 375×41` | `327 → 375` | `435 → 367` | `54 → 41` | `136 → 84` | `220 → 324` | `362` (≤375) |
| `image_393` | `3 → 0` | `393 / 393` | `48×852 → 393×51` | `345 → 393` | `435 → 383` | `54 → 49` | `136 → 95` | `237 → 342` | `380` (≤393) |
| `desktop_1280` | `0 → 0` | `1280 / 1280` | `54×800 → 54×800` | `1226 → 1226` | `1258 → 1258` | `54 → 54` | `121 → 121` | `514 → 514` | `1045` |

### Popover Bounds (`320×640`)

| Popover | Before | After |
|---|---|---|
| `#minimal-sessions-dropdown` | `left: 72, width: 310, right: 382` (forced viewport resize to `382px`, clipped dates) | `left: 8, width: 304, right: 312` (full titles + dates visible, subtle scrollbar) |
| `#minimal-settings-popover` | `left: 64, width: 230, right: 294, bottom: 624` | `left: 8, width: 304, right: 312, bottom: 580` (docked cleanly above bottom nav) |

## Checklist Coverage

- **Sidebar → mobile bottom nav**: Verified across all 4 mobile widths (`320`, `375`, `393`, `430`), all 4 sections preserved.
- **Top navigation overflow**: Verified `0` overflowing elements across all widths (`435px → ≤ innerWidth`).
- **Chat messages & long responses**: Verified wrapping, readable width (`+48px` extra width on every phone), zero clipping.
- **Message actions (`Edit`, `Retry`, `Branch`, `Copy`)**: Verified visible by default on mobile (`opacity: 0.94`), touch-friendly `32px` height, never overflowing right edge.
- **Generated images & multiple images**: Both SVG poster and portrait PNG (`512×768`) scale proportionally (`269px` @320, `324px` @375, `342px` @393, `379px` @430) with preserved `2:3` aspect ratio (`342×511` @393) and clickable full-res links.
- **Composer with keyboard open (`375×420`)**: Verified Attach, Mic, Send, swipeable slash pills, and model selector remain visible without clipping; `254px` scrollable chat viewport remains.
- **Desktop regression (`1280×800`)**: Zero pixel difference across rail, canvas, header, composer, image width, and action bounds.
- **Light / Dark themes**: Clanker currently ships a dark theme only — repository search found no `data-theme`, `light-theme`, `light-mode`, or theme-toggle implementation in `frontend/`. Dark theme verified across all viewports; light theme does not exist to test.

## Screenshots

Raw before/after screenshots were captured in the conversation scratch directory and key pairs copied to the artifact folder:
- `before_chat_320.png` / `after_chat_320.png`
- `before_chat_393.png` / `after_chat_393.png`
- `before_sessions_320.png` / `after_sessions_320.png`
- `before_keyboard_375x420.png` / `after_keyboard_375x420.png`
- `after_image_393.png`, `after_welcome_393.png`, `after_desktop_1280.png`

## Remaining Manual Verification on Real Android Device

Automated headless Chromium viewport tests cannot fully replicate OS-level Android keyboard animation, gesture bar safe-area insets, or physical touch ergonomics. After hard-refreshing `http://192.168.1.5:7842` on the phone (to pick up `minimal-mode.css?v=5.3`), please check:
1. Soft keyboard open/close transition with `interactive-widget=resizes-content`.
2. Bottom nav clearance above Android gesture navigation pill (`env(safe-area-inset-bottom)`).
3. Horizontal swipe feel across the `/sync /tasks /status /docs /code` pill strip.
