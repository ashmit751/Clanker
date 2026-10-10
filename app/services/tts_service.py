"""
Audio and TTS service using edge-tts.
Produces natural voice synthesis for Clanker.
"""
import io
import edge_tts
from app.core.logging import get_logger

logger = get_logger(__name__)

# Premium neural female voices (e.g. en-US-AvaNeural, en-US-JennyNeural, en-US-AriaNeural, en-GB-SoniaNeural)
DEFAULT_VOICE = "en-US-AvaNeural"
DEFAULT_RATE = "+10%"


class TTSService:
    def __init__(self, voice: str = DEFAULT_VOICE):
        self.voice = voice

    async def stream_chunks(self, text: str, voice: str | None = None, rate: str = DEFAULT_RATE):
        """Yield MP3 audio chunks in real time as they arrive from edge-tts."""
        v = voice or self.voice
        communicate = edge_tts.Communicate(text, v, rate=rate or DEFAULT_RATE)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                yield chunk["data"]

    async def synthesize(self, text: str, voice: str | None = None, rate: str = DEFAULT_RATE) -> bytes:
        """Synthesize text into MP3 audio bytes with adjusted speaking rate."""
        v = voice or self.voice
        try:
            communicate = edge_tts.Communicate(text, v, rate=rate or DEFAULT_RATE)
            buffer = io.BytesIO()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    buffer.write(chunk["data"])
            buffer.seek(0)
            return buffer.read()
        except Exception as e:
            logger.error(f"TTS synthesis error: {e}")
            raise

    async def get_all_voices(self):
        """Fetch and cache all available edge-tts voices, categorized for easy UI consumption."""
        if hasattr(self, "_cached_voices") and self._cached_voices:
            return self._cached_voices

        recommended_ids = {
            "en-US-AvaNeural",
            "en-US-JennyNeural",
            "en-US-AriaNeural",
            "en-GB-SoniaNeural",
            "en-US-EmmaNeural",
            "en-CA-ClaraNeural",
            "en-AU-NatashaNeural",
            "en-IN-NeerjaExpressiveNeural",
            "en-US-ChristopherNeural",
            "en-US-GuyNeural",
            "en-GB-RyanNeural",
            "en-US-BrianNeural",
        }

        try:
            raw_voices = await edge_tts.list_voices()
            voices = []
            for v in raw_voices:
                voices.append({
                    "id": v["ShortName"],
                    "name": v.get("FriendlyName", v["ShortName"]),
                    "gender": v.get("Gender", "Unknown"),
                    "locale": v.get("Locale", "Unknown"),
                    "is_recommended": v["ShortName"] in recommended_ids,
                })

            # Sort: recommended first, then locale, then short name
            voices.sort(key=lambda x: (not x["is_recommended"], x["locale"], x["id"]))
            self._cached_voices = voices
            return voices
        except Exception as e:
            logger.warning(f"Could not load full edge-tts voices list: {e}")
            return [
                {"id": "en-US-AvaNeural", "name": "Ava (Neural, Smooth & Natural)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-JennyNeural", "name": "Jenny (Neural, Clear & Expressive)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-AriaNeural", "name": "Aria (Neural, Crisp Assistant)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-GB-SoniaNeural", "name": "Sonia (Neural, British English)", "gender": "Female", "locale": "en-GB", "is_recommended": True},
                {"id": "en-US-ChristopherNeural", "name": "Christopher (Neural, Authoritative)", "gender": "Male", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-GuyNeural", "name": "Guy (Neural, Casual & Conversational)", "gender": "Male", "locale": "en-US", "is_recommended": True},
                {"id": "en-GB-RyanNeural", "name": "Ryan (Neural, British English)", "gender": "Male", "locale": "en-GB", "is_recommended": True},
            ]


tts_service = TTSService()
