"""
Audio and TTS service using edge-tts.
Produces natural voice synthesis for Clanker.
"""
import io
import edge_tts
from app.core.logging import get_logger

logger = get_logger(__name__)

# Expressive neural voices — Jenny is warm, clear, dynamic & lifelike (no robotic deadpan)
DEFAULT_VOICE = "en-US-JennyNeural"
DEFAULT_RATE = "+0%"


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
            "en-US-JennyNeural",           # Warm, expressive, conversational female (Flagship)
            "en-US-EmmaNeural",            # Gentle, friendly, engaging female
            "en-GB-SoniaNeural",           # Sophisticated, crisp British female
            "en-GB-LibbyNeural",           # Expressive, lively British female
            "en-US-AriaNeural",            # Confident, crisp assistant female
            "en-US-MichelleNeural",        # Calm, natural professional female
            "en-US-AvaNeural",             # Smooth neural female
            "en-CA-ClaraNeural",           # Clear Canadian female
            "en-AU-NatashaNeural",         # Natural Australian female
            "en-IN-NeerjaExpressiveNeural",# Expressive Indian female
            "en-US-GuyNeural",             # Natural conversational male
            "en-US-ChristopherNeural",     # Authoritative male
            "en-GB-RyanNeural",            # Warm British male
            "en-US-BrianNeural",           # Dynamic male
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
                {"id": "en-US-JennyNeural", "name": "Jenny (Neural, Expressive & Lifelike)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-EmmaNeural", "name": "Emma (Neural, Warm & Friendly)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-GB-SoniaNeural", "name": "Sonia (Neural, Sophisticated British)", "gender": "Female", "locale": "en-GB", "is_recommended": True},
                {"id": "en-GB-LibbyNeural", "name": "Libby (Neural, Expressive British)", "gender": "Female", "locale": "en-GB", "is_recommended": True},
                {"id": "en-US-AriaNeural", "name": "Aria (Neural, Crisp Assistant)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-MichelleNeural", "name": "Michelle (Neural, Calm & Natural)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-AvaNeural", "name": "Ava (Neural, Smooth)", "gender": "Female", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-GuyNeural", "name": "Guy (Neural, Casual & Conversational)", "gender": "Male", "locale": "en-US", "is_recommended": True},
                {"id": "en-US-ChristopherNeural", "name": "Christopher (Neural, Authoritative)", "gender": "Male", "locale": "en-US", "is_recommended": True},
                {"id": "en-GB-RyanNeural", "name": "Ryan (Neural, British English)", "gender": "Male", "locale": "en-GB", "is_recommended": True},
            ]


tts_service = TTSService()
