"""
Audio and TTS API routes.
"""
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from app.services.tts_service import tts_service
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/voice", tags=["voice"])


class SpeakRequest(BaseModel):
    text: str
    voice: str | None = None
    rate: str | None = "+10%"


@router.get("/voices")
async def get_available_voices():
    """Return top premium neural female assistant voices."""
    return {
        "current": tts_service.voice,
        "voices": [
            {"id": "en-US-AvaNeural", "name": "Ava (Neural, Smooth & Natural)", "gender": "Female"},
            {"id": "en-US-JennyNeural", "name": "Jenny (Neural, Clear & Expressive)", "gender": "Female"},
            {"id": "en-US-AriaNeural", "name": "Aria (Neural, Crisp Assistant)", "gender": "Female"},
            {"id": "en-GB-SoniaNeural", "name": "Sonia (Neural, British English)", "gender": "Female"},
        ],
    }


@router.get("/stream")
async def stream_voice_get(
    text: str = Query(...),
    voice: str | None = Query(None),
    rate: str = Query("+10%"),
):
    """Stream audio response directly in real time using chunked transfer."""
    if not text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    return StreamingResponse(
        tts_service.stream_chunks(text, voice, rate=rate or "+10%"),
        media_type="audio/mpeg",
        headers={
            "Cache-Control": "no-cache",
            "Content-Type": "audio/mpeg",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/stream")
async def stream_voice_post(req: SpeakRequest):
    """Stream audio response directly via POST."""
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    return StreamingResponse(
        tts_service.stream_chunks(req.text, req.voice, rate=req.rate or "+10%"),
        media_type="audio/mpeg",
        headers={
            "Cache-Control": "no-cache",
            "Content-Type": "audio/mpeg",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/speak")
async def speak(req: SpeakRequest):
    """Synthesize text to MP3 audio response."""
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    try:
        audio_bytes = await tts_service.synthesize(req.text, req.voice, rate=req.rate or "+10%")
        return Response(content=audio_bytes, media_type="audio/mpeg")
    except Exception as e:
        logger.error(f"Voice generation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
