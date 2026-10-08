"""
Audio and TTS service using edge-tts.
Produces natural voice synthesis for Clanker.
"""
import io
import edge_tts
from app.core.logging import get_logger

logger = get_logger(__name__)

# Default voices (e.g. en-US-ChristopherNeural or en-US-GuyNeural, or en-GB-RyanNeural)
DEFAULT_VOICE = "en-US-ChristopherNeural"


class TTSService:
    def __init__(self, voice: str = DEFAULT_VOICE):
        self.voice = voice

    async def stream_chunks(self, text: str, voice: str | None = None, rate: str = "+20%"):
        """Yield MP3 audio chunks in real time as they arrive from edge-tts."""
        v = voice or self.voice
        communicate = edge_tts.Communicate(text, v, rate=rate)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                yield chunk["data"]

    async def synthesize(self, text: str, voice: str | None = None, rate: str = "+20%") -> bytes:
        """Synthesize text into MP3 audio bytes with adjusted speaking rate."""
        v = voice or self.voice
        try:
            communicate = edge_tts.Communicate(text, v, rate=rate)
            buffer = io.BytesIO()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    buffer.write(chunk["data"])
            buffer.seek(0)
            return buffer.read()
        except Exception as e:
            logger.error(f"TTS synthesis error: {e}")
            raise


tts_service = TTSService()
