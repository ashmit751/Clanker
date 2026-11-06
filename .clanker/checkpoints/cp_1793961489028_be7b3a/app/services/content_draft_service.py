"""
Content Drafting Service — generates channel-specific captions, titles,
hashtags, and descriptions strictly aligned with the target channel identity:
- No Conclusions Today (Lore of Ambition / Building in Public)
- Unstable Conclusions (Challenges / Blender / Comedy / Experiments)
- Ashmit Exists (Personal Journal / Reflective Storytelling)

Generates structured post previews that require explicit user approval.
Never publishes or schedules automatically.
"""
import time
from typing import Optional
from pathlib import Path
from app.services.content_library_service import content_library_service
from app.services.ollama_service import ollama_service
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

PLATFORM_CONSTRAINTS = {
    "youtube_shorts": {
        "max_title_chars": 100,
        "max_description_chars": 5000,
        "max_tags": 15,
        "format": "Vertical 9:16 video (under 60 seconds)",
    },
    "instagram_reels": {
        "max_caption_chars": 2200,
        "max_hashtags": 30,
        "format": "Vertical 9:16 video (recommended under 90 seconds)",
    },
}


class ContentDraftService:
    def generate_post_draft(
        self,
        channel_query: str,
        platform: str = "both",
        topic_or_context: str = "",
        file_path: str = "",
        model: Optional[str] = None,
    ) -> dict:
        """
        Draft a high-hook title, caption, and hashtags tailored strictly to the channel identity.
        Returns a structured PostDraftPreview requiring explicit user confirmation.
        """
        model = model or settings.OLLAMA_MODEL
        channel = content_library_service.resolve_channel(channel_query)
        if not channel:
            channels = [c["name"] for c in content_library_service.list_channels()]
            return {
                "success": False,
                "error": f"Unknown channel '{channel_query}'. Available: {', '.join(channels)}",
            }

        # Resolve media metadata if file provided
        file_meta = {}
        if file_path:
            p = Path(file_path)
            if p.exists():
                file_meta = content_library_service.get_file_metadata(p)
        elif not file_path:
            # Look up the latest reel for this channel automatically
            latest = content_library_service.find_latest_asset(channel["id"])
            if latest.get("success"):
                file_meta = latest.get("file", {})
                file_path = file_meta.get("path", "")

        platform_clean = platform.lower().strip()
        if platform_clean not in ("youtube_shorts", "instagram_reels", "both"):
            platform_clean = "both"

        # Construct high-fidelity system prompt adhering strictly to channel identity
        system_prompt = (
            f"You are the senior social content strategist for the creator channel: '{channel['name']}'.\n"
            f"CHANNEL IDENTITY & PURPOSE:\n{channel['purpose']}\n"
            f"CONTENT THEMES:\n{channel['description']}\n"
            f"CREATOR VOICE & TONE:\n{channel['tone']}\n\n"
            "STRICT RULES:\n"
            f"- Stay 100% true to {channel['name']}'s identity. Do NOT blend it with other channels.\n"
            "- Create a high-converting hook in the first sentence.\n"
            "- Craft genuine, non-cringe captions that sound like a real creator, not generic marketing bot fluff.\n"
            "- Produce 5 to 8 hyper-relevant hashtags.\n"
            "- Output format:\n"
            "TITLE: [Catchy title under 80 chars]\n"
            "CAPTION: [Engaging caption text with hook, body, and subtle call-to-action]\n"
            "HASHTAGS: [Space-separated tags]\n"
            "NOTES: [Brief rationale or sound recommendation]"
        )

        user_prompt = (
            f"Prepare a post for {platform_clean.upper()} on channel '{channel['name']}'.\n"
            f"Video file: {file_meta.get('name', 'Latest Reel')} ({file_meta.get('size_mb', 'N/A')} MB)\n"
            f"Context / Topic / Notes: {topic_or_context or 'Latest finished development/reel export'}\n"
            f"Default channel tags to consider: {' '.join(channel.get('default_hashtags', []))}\n"
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        logger.info(f"Generating post draft for {channel['name']} on {platform_clean} via {model}")
        try:
            import httpx
            with httpx.Client(base_url=settings.OLLAMA_HOST, timeout=60.0) as client:
                resp = client.post(
                    "/api/chat",
                    json={
                        "model": model,
                        "messages": messages,
                        "stream": False,
                        "options": {"temperature": 0.7, "top_p": 0.9},
                    },
                )
                resp.raise_for_status()
                raw_response = resp.json().get("message", {}).get("content", "")
        except Exception as e:
            logger.error(f"Failed to generate draft: {e}")
            return {"success": False, "error": f"AI generation failed: {str(e)}"}

        parsed = self._parse_draft_output(raw_response, channel)

        draft_id = f"draft_{channel['id']}_{int(time.time())}"

        # Generate markdown preview card
        preview_text = self._build_preview_markdown(
            draft_id=draft_id,
            channel=channel,
            platform=platform_clean,
            file_meta=file_meta,
            parsed=parsed,
        )

        return {
            "success": True,
            "draft_id": draft_id,
            "status": "draft",
            "requires_approval": True,
            "approved": False,
            "channel": {
                "id": channel["id"],
                "name": channel["name"],
                "purpose": channel["purpose"],
            },
            "platform": platform_clean,
            "file": file_meta,
            "draft": parsed,
            "preview_markdown": preview_text,
        }

    def _parse_draft_output(self, text: str, channel: dict) -> dict:
        """Parse structured fields from LLM response."""
        title = ""
        caption = ""
        hashtags = ""
        notes = ""

        lines = text.strip().splitlines()
        current_section = "caption"
        caption_lines = []

        for line in lines:
            line_str = line.strip()
            if line_str.upper().startswith("TITLE:"):
                title = line_str[6:].strip()
                current_section = "none"
            elif line_str.upper().startswith("CAPTION:"):
                current_section = "caption"
                rest = line_str[8:].strip()
                if rest:
                    caption_lines.append(rest)
            elif line_str.upper().startswith("HASHTAGS:"):
                hashtags = line_str[9:].strip()
                current_section = "none"
            elif line_str.upper().startswith("NOTES:"):
                notes = line_str[6:].strip()
                current_section = "none"
            elif current_section == "caption":
                caption_lines.append(line)

        caption = "\n".join(caption_lines).strip()
        if not title:
            title = f"{channel['name']} - New Reel"
        if not hashtags:
            hashtags = " ".join(channel.get("default_hashtags", []))
        if not caption:
            caption = text.strip()

        return {
            "title": title,
            "caption": caption,
            "hashtags": hashtags,
            "notes": notes,
        }

    def _build_preview_markdown(
        self,
        draft_id: str,
        channel: dict,
        platform: str,
        file_meta: dict,
        parsed: dict,
    ) -> str:
        """Format a clean markdown preview card with explicit approval prompt."""
        fname = file_meta.get("name", "No file selected")
        fsize = f"{file_meta.get('size_mb', '0')} MB"
        fpath = file_meta.get("path", "N/A")
        plat_str = "YouTube Shorts & Instagram Reels" if platform == "both" else platform.replace("_", " ").title()

        return (
            f"### 📋 POST PREVIEW [{channel['name'].upper()}]\n\n"
            f"- **Channel:** `{channel['name']}` ({channel['purpose']})\n"
            f"- **Destination:** `{plat_str}`\n"
            f"- **Target Video:** `{fname}` ({fsize})\n"
            f"- **File Path:** `{fpath}`\n\n"
            f"#### 🎯 Proposed Title:\n**{parsed['title']}**\n\n"
            f"#### ✍ Caption:\n{parsed['caption']}\n\n"
            f"#### 🏷 Hashtags:\n`{parsed['hashtags']}`\n\n"
            f"{'#### 💡 Strategy Note:\n> ' + parsed['notes'] + '\n\n' if parsed.get('notes') else ''}"
            f"---\n"
            f"🔒 **STATUS: DRAFT — REQUIRES YOUR APPROVAL**\n"
            f"*To schedule or publish, confirm approval (e.g. 'Approve draft {draft_id}' or 'Schedule this for tomorrow at 7 PM').*"
        )


content_draft_service = ContentDraftService()
