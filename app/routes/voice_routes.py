"""
Audio and TTS API routes.
"""
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from app.services.tts_service import tts_service
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/voice", tags=["voice"])


class SpeakRequest(BaseModel):
    text: str
    voice: str | None = None
    rate: str | None = "+20%"


@router.post("/speak")
async def speak(req: SpeakRequest):
    """Synthesize text to MP3 audio response."""
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    try:
        audio_bytes = await tts_service.synthesize(req.text, req.voice, rate=req.rate or "+20%")
        return Response(content=audio_bytes, media_type="audio/mpeg")
    except Exception as e:
        logger.error(f"Voice generation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
