"""
Clanker - Local AI Desktop Assistant
Application entry point
"""
import socket
import uvicorn
from app.core.config import settings
from app.core.logging import setup_logging


def get_local_ip() -> str:
    """Detect machine's primary IPv4 address on the local network."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    setup_logging()
    local_ip = get_local_ip()
    port = settings.APP_PORT

    print("\n" + "=" * 62)
    print("  [CLANKER] ADVANCED LOCAL AI INTERFACE")
    print("=" * 62)
    print(f"  :: Local Machine:   http://localhost:{port}")
    if settings.APP_HOST in ("0.0.0.0", ""):
        print(f"  :: Wi-Fi / Mobile:  http://{local_ip}:{port}")
        print("  :: Network Access:  ENABLED (Listening on 0.0.0.0)")
    else:
        print(f"  :: Host Binding:    {settings.APP_HOST}:{port}")
    print(f"  :: Ollama Engine:   {settings.OLLAMA_HOST} [{settings.OLLAMA_MODEL}]")
    print("=" * 62 + "\n")

    uvicorn.run(
        "app.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=settings.APP_DEBUG,
        reload_dirs=["app"] if settings.APP_DEBUG else None,
        reload_excludes=[
            "data/*",
            "logs/*",
            "brain/*",
            "scratch/*",
            "*.db*",
            "*.sqlite*",
            "*.log",
            "clanker-agent-sandbox/*",
        ] if settings.APP_DEBUG else None,
        log_level=settings.APP_LOG_LEVEL.lower(),
    )
