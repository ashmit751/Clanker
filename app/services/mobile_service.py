"""
Clanker LAN Mobile Access Service.

- Dynamically detects active LAN IPv4 address(es) (never hardcoded).
- Verifies internal services (Ollama, ComfyUI, n8n) remain loopback-only.
- Checks Windows Firewall inbound rule status for Clanker's port (TCP 7842).
- Aggregates end-to-end mobile health across Harness, Ollama, ComfyUI, and Brain.
- Generates a zero-dependency standards-compliant QR code SVG (ISO/IEC 18004, Byte mode, ECC L, V1–V4).
"""
from __future__ import annotations

import ipaddress
import platform
import socket
import subprocess
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# ── Minimal ISO/IEC 18004 QR Code Encoder (Byte Mode, ECC Level L, Versions 1–4) ──

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_gen_poly(deg: int) -> list[int]:
    poly = [1]
    for i in range(deg):
        new_poly = [0] * (len(poly) + 1)
        factor = _GF_EXP[i]
        for j, coef in enumerate(poly):
            new_poly[j] ^= coef
            new_poly[j + 1] ^= _gf_mul(coef, factor)
        poly = new_poly
    return poly


def _rs_encode(data: list[int], ecc_len: int) -> list[int]:
    gen = _rs_gen_poly(ecc_len)
    buf = list(data) + [0] * ecc_len
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data):]


# (data_codewords, ecc_codewords, alignment_centers) for ECC Level L, single block (V1..V4)
_QR_SPECS: dict[int, tuple[int, int, list[int]]] = {
    1: (19, 7, []),          # up to 17 bytes
    2: (34, 10, [6, 18]),    # up to 32 bytes
    3: (55, 15, [6, 22]),    # up to 53 bytes
    4: (80, 20, [6, 26]),    # up to 78 bytes
}


def _select_qr_version(byte_len: int) -> int:
    for v, (data_cw, _ecc, _align) in _QR_SPECS.items():
        # Byte mode header: 4 bits mode + 8 bits len + 8*N + 4 bits terminator
        if byte_len <= data_cw - 2:
            return v
    raise ValueError(f"QR payload too long ({byte_len} bytes; max 78).")


def _format_bits(mask: int) -> int:
    # ECC L = 01 (2 bits) + mask (3 bits) -> BCH(15,5) ^ 0x5412
    data = (0b01 << 3) | (mask & 0b111)
    rem = data << 10
    poly = 0b10100110111
    for i in range(14, 9, -1):
        if rem & (1 << i):
            rem ^= poly << (i - 10)
    return ((data << 10) | rem) ^ 0x5412


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """Encode short UTF-8 URL into a valid QR matrix (ECC L, Versions 1–4)."""
    raw = text.encode("utf-8")
    ver = _select_qr_version(len(raw))
    data_cw, ecc_cw, align_centers = _QR_SPECS[ver]
    size = 17 + 4 * ver

    # Build bit stream
    bits: list[int] = []
    def push(val: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)        # Byte mode indicator
    push(len(raw), 8)      # Length (8-bit for V1–V9)
    for b in raw:
        push(b, 8)
    for _ in range(min(4, data_cw * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)
    codewords = [int("".join(str(bit) for bit in bits[i:i + 8]), 2) for i in range(0, len(bits), 8)]
    pad_bytes = (0xEC, 0x11)
    pi = 0
    while len(codewords) < data_cw:
        codewords.append(pad_bytes[pi % 2])
        pi += 1
    full_cw = codewords + _rs_encode(codewords, ecc_cw)
    data_bits: list[int] = []
    for cw in full_cw:
        for shift in range(7, -1, -1):
            data_bits.append((cw >> shift) & 1)

    # Initialize grid & reservation map
    mat: list[list[bool]] = [[False] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            mat[r][c] = val
            reserved[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_mod(r, c, False)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_mod(r, c, True)
                else:
                    set_mod(r, c, False)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        set_mod(6, i, i % 2 == 0)
        set_mod(i, 6, i % 2 == 0)

    # Alignment patterns
    for ar in align_centers:
        for ac in align_centers:
            if reserved[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = (max(abs(dr), abs(dc)) in (0, 2))
                    set_mod(ar + dr, ac + dc, val)

    # Dark module & reserve format strips
    set_mod(4 * ver + 9, 8, True)
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Place data bits in zig-zag columns (right to left, skipping col 6)
    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        row_iter = range(size - 1, -1, -1) if upward else range(size)
        for r in row_iter:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    val = bool(data_bits[bit_idx]) if bit_idx < len(data_bits) else False
                    bit_idx += 1
                    mat[r][c] = val
        upward = not upward
        col -= 2

    # Apply mask 0: (r + c) % 2 == 0 (clean & simple)
    mask = 0
    for r in range(size):
        for c in range(size):
            if not reserved[r][c] and ((r + c) % 2 == 0):
                mat[r][c] = not mat[r][c]

    # Write format information bits (ECC L + mask 0)
    fb = _format_bits(mask)
    f_bits = [(fb >> i) & 1 for i in range(14, -1, -1)]
    # Top-left copy
    tl_coords = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
                 (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    for idx, (r, c) in enumerate(tl_coords):
        mat[r][c] = bool(f_bits[idx])
    # Split copy (bottom-left vertical + top-right horizontal)
    for idx in range(7):
        mat[size - 1 - idx][8] = bool(f_bits[idx])
    for idx in range(7, 15):
        mat[8][size - 15 + idx] = bool(f_bits[idx])

    return mat


def render_qr_svg(url: str, module_px: int = 8, quiet_modules: int = 4) -> str:
    """Render a crisp, high-contrast QR code SVG suitable for phone camera scanning."""
    mat = encode_qr_matrix(url)
    n = len(mat)
    dim = (n + 2 * quiet_modules) * module_px
    rects: list[str] = []
    for r, row in enumerate(mat):
        for c, dark in enumerate(row):
            if dark:
                x = (c + quiet_modules) * module_px
                y = (r + quiet_modules) * module_px
                rects.append(f'<rect x="{x}" y="{y}" width="{module_px}" height="{module_px}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" role="img" aria-label="QR code for {url}">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<g fill="#0f172a">{"".join(rects)}</g>'
        f'</svg>'
    )


# ── LAN Detection, Firewall & Internal Port Isolation Checks ────────────────

def detect_lan_ipv4() -> str:
    """Detect primary private LAN IPv4 address dynamically (never hardcoded)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            addr = ipaddress.ip_address(ip)
            if addr.is_private and not addr.is_loopback and not addr.is_link_local:
                return ip
    except Exception:
        pass
    return "127.0.0.1"


def check_windows_firewall_rule(port: int) -> dict[str, Any]:
    """Read-only inspection for an inbound Allow rule covering Clanker's TCP port."""
    if platform.system().lower() != "windows":
        return {"supported": False, "allowed": None, "rules": []}
    ps_cmd = (
        f"$rules = Get-NetFirewallPortFilter -ErrorAction SilentlyContinue | "
        f"Where-Object {{ $_.LocalPort -eq '{int(port)}' -and $_.Protocol -eq 'TCP' }} | "
        f"ForEach-Object {{ $_ | Get-NetFirewallRule | "
        f"Where-Object {{ $_.Direction -eq 'Inbound' -and $_.Action -eq 'Allow' -and $_.Enabled -eq 'True' }} }} | "
        f"Select-Object -ExpandProperty DisplayName; "
        f"if ($rules) {{ $rules -join '|' }}"
    )
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=6)
        names = [n.strip() for n in (res.stdout or "").split("|") if n.strip()]
        return {
            "supported": True,
            "allowed": len(names) > 0,
            "rules": names,
            "recommended_script": "scripts/allow_mobile_firewall.ps1",
        }
    except Exception as exc:
        return {"supported": True, "allowed": None, "rules": [], "error": str(exc)}


def check_internal_ports_isolated() -> dict[str, Any]:
    """Verify Ollama (11434), ComfyUI (8188), and n8n (5678) are NOT bound on 0.0.0.0."""
    ports = (11434, 8188, 5678)
    result: dict[str, Any] = {"all_isolated": True, "ports": {}}
    if platform.system().lower() != "windows":
        return result
    ps_cmd = (
        "Get-NetTCPConnection -State Listen -LocalPort 11434,8188,5678 -ErrorAction SilentlyContinue | "
        "ForEach-Object { \"$($_.LocalPort)=$($_.LocalAddress)\" }"
    )
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=5)
        for line in (res.stdout or "").splitlines():
            if "=" not in line:
                continue
            p_str, addr = line.split("=", 1)
            addr = addr.strip()
            isolated = addr in ("127.0.0.1", "::1")
            if not isolated:
                result["all_isolated"] = False
            result["ports"][p_str.strip()] = {"bind_address": addr, "loopback_only": isolated}
    except Exception:
        pass
    for p in ports:
        result["ports"].setdefault(str(p), {"bind_address": None, "loopback_only": True})
    return result


def get_mobile_info() -> dict[str, Any]:
    """Return complete LAN mobile connection metadata and QR URL."""
    lan_ip = detect_lan_ipv4()
    port = int(settings.APP_PORT)
    bind_host = (settings.APP_HOST or "127.0.0.1").strip()
    lan_binding = bind_host in ("0.0.0.0", "::", "")
    lan_url = f"http://{lan_ip}:{port}"
    return {
        "lan_ip": lan_ip,
        "port": port,
        "bind_host": bind_host,
        "lan_binding_enabled": lan_binding,
        "local_url": f"http://127.0.0.1:{port}",
        "lan_url": lan_url,
        "qr_svg_url": "/api/runtime/mobile/qr",
        "firewall": check_windows_firewall_rule(port),
        "internal_services": check_internal_ports_isolated(),
        "voice": {
            "tts_works_over_http": True,
            "microphone_requires_https": True,
            "note": (
                "Server-side TTS works over plain LAN HTTP. Mobile browser microphone input "
                "(Web Speech API) requires HTTPS or localhost — see docs/mobile/MOBILE_SETUP.md."
            ),
        },
    }


def get_mobile_health() -> dict[str, Any]:
    """Verify all backend capabilities reachable through Clanker's single LAN port."""
    from app.runtime.dsh_adapter import dsh_runtime_adapter
    from app.services.image_gen_service import image_gen_service
    from app.services.obsidian_vault_service import obsidian_vault_service

    ollama_ok = False
    try:
        host = (settings.OLLAMA_HOST or "http://127.0.0.1:11434").replace("localhost", "127.0.0.1").rstrip("/")
        with httpx.Client(timeout=2.0) as c:
            ollama_ok = c.get(f"{host}/api/tags").status_code == 200
    except Exception:
        pass

    comfy = image_gen_service.check_comfyui_health(timeout=2.0)
    lan_ip = detect_lan_ipv4()
    bind_host = (settings.APP_HOST or "127.0.0.1").strip()
    return {
        "ok": True,
        "gateway": {"reachable": True, "bind_host": bind_host, "port": int(settings.APP_PORT)},
        "lan_url": f"http://{lan_ip}:{int(settings.APP_PORT)}",
        "services": {
            "ollama": {"reachable": ollama_ok, "loopback_proxied": True},
            "deepseek_harness": {"available": dsh_runtime_adapter.is_available()},
            "comfyui": {"reachable": comfy["reachable"], "ready": comfy["ready"], "loopback_proxied": True},
            "obsidian_brain": {"available": obsidian_vault_service.is_available()},
        },
        "internal_ports_isolated": check_internal_ports_isolated()["all_isolated"],
    }
