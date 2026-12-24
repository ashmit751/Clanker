"""
Clanker V2 — Image Generation Intelligence Layer.

Runs before generation inside Clanker's existing DeepSeek Harness pipeline:
1. Classifies user intent into rendering methods:
   - `none` (normal chat: explanations, prompt-writing requests, code requests)
   - `analyze_only` (inspect/critique an uploaded image — never generate)
   - `mermaid` (flowcharts, sequence/architecture diagrams)
   - `svg_poster` / `svg_logo` / `svg_blueprint` (exact wording or precise vector layouts)
   - `diffusion` (artistic illustrations, scenery, 3D, characters, wallpapers, T-shirt art)
   - `reference_transform` (sketch-to-illustration, variation, "make previous image more cinematic")
2. Runs an internal 10-point visual checklist (never exposed to the user).
3. Enhances concise, model-compatible SD 1.5 prompts without overriding subject or constraints.
4. Renders deterministic SVG compositions for exact-text posters/logos/blueprints.
"""
from __future__ import annotations

import html
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

GENERATED_DIR = Path("data/generated_images")

VisualAction = Literal[
    "none",
    "analyze_only",
    "mermaid",
    "svg_poster",
    "svg_logo",
    "svg_blueprint",
    "diffusion",
    "reference_transform",
]

# Non-generation intent guards (never trigger diffusion just because "image/picture/drawing" appears)
_EXPLAIN_OR_META_PATTERNS = (
    r"\bhow\s+(?:does|do|can|is|are)\b.*\b(?:stable\s+diffusion|comfyui|imagen|dall[\s-]?e|midjourney|image\s+gen|diffusion)\b",
    r"\bwhich\s+(?:image\s+)?model\s+is\s+(?:best|better|recommended)\b",
    r"\b(?:give|write|suggest|craft|improve|refine|show)\s+(?:me\s+)?(?:a\s+)?(?:good\s+)?prompt\s+(?:for|to)\b",
    r"\b(?:describe|explain|caption)\s+(?:this|the|an?)\s+(?:image|picture|photo|drawing|visual|diagram)\b",
    r"\bwhat(?:'s| is)\s+(?:wrong\s+with|in|inside|shown\s+in|depicted\s+in)\s+(?:this|the)\s+(?:image|picture|photo|screenshot|diagram)\b",
    r"\b(?:analyse|analyze|inspect|review|critique|read|ocr|extract\s+text\s+from)\s+(?:this|the|my|uploaded)\s*(?:uploaded\s+)?(?:image|picture|photo|screenshot|diagram|sketch)?\b",
    r"\bfeedback\s+on\s+(?:this|the|my)\s+(?:image|picture|design|logo|poster)\b",
    r"\b(?:write|give|show)\s+(?:me\s+)?(?:(?:python|js|javascript|html|css|c\+\+|rust|go)\s+)?(?:code|a\s+script)\s+(?:to|that)\s+(?:generate|create|draw|render)\b",
)

_DIAGRAM_PATTERNS = (
    r"\bflow\s*chart\b",
    r"\bsequence\s+diagram\b",
    r"\barchitecture\s+diagram\b",
    r"\bstate\s+diagram\b",
    r"\bclass\s+diagram\b",
    r"\ber\s+diagram\b",
    r"\bdecision\s+tree\b",
    r"\bmermaid\b",
    r"\b(?:draw|create|make|show|generate)\s+(?:a\s+)?diagram\b",
)

_BLUEPRINT_PATTERNS = (
    r"\btechnical\s+blueprint\b",
    r"\bblueprint\s+of\b",
    r"\bschematic\s+diagram\b",
    r"\bwireframe\s+(?:layout|diagram)\b",
)

_EXACT_TEXT_PATTERNS = (
    r"\bexact\s+text\b",
    r"\bwith\s+(?:the\s+)?text\b",
    r"\bwith\s+(?:the\s+)?words?\b",
    r"\bsaying\s+[\"']?[^\"'\n]{2,60}[\"']?",
    r"\bposter\s+with\b",
    r"\blogo\s+(?:that\s+says|with\s+(?:the\s+)?(?:text|name|word))\b",
)

_REFERENCE_PATTERNS = (
    r"\bbased\s+on\s+(?:this|the)\s+(?:uploaded\s+)?(?:photo|image|picture|sketch|drawing|reference)\b",
    r"\bturn\s+(?:this|the)\s+(?:sketch|drawing|photo|image|doodle)\s+into\b",
    r"\bvariation\s+of\s+(?:this|the|previous)\s+(?:image|picture|design)\b",
    r"\buse\s+this\s+reference\b",
    r"\bmake\s+(?:the\s+)?(?:previous|last|that|this)\s+(?:image|picture|render|illustration|poster|design)\b",
    r"\b(?:edit|refine|improve|restyle)\s+(?:the\s+)?(?:previous|last)\s+(?:image|picture|render)\b",
)

_DIRECT_GEN_PATTERNS = (
    r"\b(?:generate|create|make|render|paint|sketch|draw|produce|craft|illustrate|visuali[sz]e|depict)\b"
    r".{0,45}\b(?:image|picture|photo|photograph|illustration|artwork|art|wallpaper|poster|logo|cover|thumbnail|"
    r"concept|mockup|render|scene|city|sunset|sunrise|dragon|motorcycle|car|character|landscape|portrait|street|"
    r"forest|space|robot|castle|mountain|ocean|cat|dog|t[\s-]?shirt(?:\s+design)?|graphic|emblem|icon|banner|avatar)\b",
    r"\bdesign\s+(?:a|an|me\s+a|my)\s+(?:logo|t[\s-]?shirt|poster|product\s+concept|book\s+cover|thumbnail|wallpaper|banner|emblem|icon|ui\s+mockup)\b",
    r"\b(?:turn|convert)\s+(?:this|that|it|the\s+concept|what\s+we\s+just\s+discussed)\s+into\s+(?:an?\s+)?(?:image|picture|illustration|visual|artwork)\b",
    r"\bvisuali[sz]e\s+(?:what\s+we\s+(?:just\s+)?discussed|this\s+concept|that\s+idea|this\s+description)\b",
    r"\b(?:make|generate|create)\s+(?:an?\s+)?(?:image|picture|visual)\s+(?:based\s+on|of|from)\b",
    r"\bcan\s+you\s+(?:make|generate|create|draw)\s+(?:an?\s+)?(?:image|picture|illustration)\s+of\b",
)

_STYLE_MAP = {
    "3d": "high-detail 3D render, octane render, physically based materials, studio reflections",
    "futuristic": "futuristic sci-fi concept art, sleek architectural details",
    "cyberpunk": "cyberpunk aesthetic, neon reflections, rainy urban atmosphere",
    "minimalist": "minimalist graphic design, clean geometric lines, balanced negative space, flat vector feel",
    "philosophical": "symbolic minimalist composition, contemplative mood, clean timeless aesthetic",
    "cinematic": "cinematic film still, anamorphic depth of field, dramatic rim lighting, rich color grading",
    "anime": "detailed anime illustration, expressive linework, vibrant cel shading",
    "watercolor": "delicate watercolor painting, soft organic washes, textured paper feel",
    "photorealistic": "photorealistic photography, natural lens depth, authentic surface textures, crisp focus",
    "realistic": "photorealistic detail, natural lighting, sharp focus",
    "sketch": "clean artistic illustration, confident ink linework, subtle shading",
    "logo": "clean iconic vector emblem, centered composition, sharp edges, minimal palette",
    "t-shirt": "isolated centered t-shirt graphic design, bold clean silhouette, high contrast, print-ready",
    "poster": "striking poster composition, strong focal hierarchy, dramatic atmosphere",
    "book cover": "professional book cover illustration, evocative focal subject, balanced framing",
    "wallpaper": "high-resolution scenic composition, clean breathing room, atmospheric depth",
    "thumbnail": "bold eye-catching focal subject, high contrast, clear silhouette",
}


@dataclass
class VisualChecklist:
    """Internal 10-point visual planning checklist (not shown to users unless asked)."""
    subject: str
    purpose: str
    style: str
    composition: str
    environment: str
    lighting: str
    colors: str
    details: str
    aspect_ratio: str
    constraints: str


@dataclass
class VisualPlan:
    action: VisualAction
    renderer: str
    reason: str
    enhanced_prompt: str = ""
    negative_prompt: str = "blurry, low quality, distorted, watermark, deformed, ugly, extra limbs, cropped"
    size: str = "512x512"
    steps: int = 20
    cfg: float = 7.0
    exact_text: str = ""
    uses_reference: bool = False
    checklist: Optional[VisualChecklist] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_internal_directive(self) -> str:
        """Compact internal guidance injected for DeepSeek Harness (never leaks full checklist)."""
        if self.action == "mermaid":
            return "[Visual routing: use a valid ```mermaid diagram block. Do NOT call generate_image.]"
        if self.action == "analyze_only":
            return "[Visual routing: analyze the attached/referenced image only. Do NOT call generate_image.]"
        if self.action in ("diffusion", "reference_transform"):
            return (
                "[Internal image plan — execute directly via mcp__clanker__generate_image; "
                "do NOT expose the internal checklist or enhanced prompt unless the user asks.]\n"
                f"- prompt: {self.enhanced_prompt}\n"
                f"- negative_prompt: {self.negative_prompt}\n"
                f"- size: {self.size}\n"
                f"- steps: {self.steps}\n"
                "- Return the generated markdown image embed verbatim in your response."
            )
        return ""


def _extract_exact_text(prompt: str) -> str:
    """Extract exact requested text (quoted or uppercase phrase after 'exact text' / 'text')."""
    quoted = re.search(r'["“”\']([^"“”\']{2,60})["“”\']', prompt)
    if quoted:
        return quoted.group(1).strip()
    m = re.search(r"\b(?:exact\s+text|with\s+(?:the\s+)?(?:text|words?)|saying)\s+[:\-]?\s*([A-Za-z0-9][A-Za-z0-9 !&._\-]{1,48})", prompt, re.I)
    if m:
        phrase = m.group(1).strip().rstrip(".,;:")
        phrase = re.sub(r"\s+(?:on|in|with|for|at|style|poster|logo|background)\b.*$", "", phrase, flags=re.I).strip()
        if phrase:
            return phrase
    return ""


def _detect_aspect_ratio(prompt: str) -> tuple[str, str]:
    """Choose VRAM-safe SD 1.5 dimensions matching requested orientation/purpose."""
    low = prompt.lower()
    if any(k in low for k in ("portrait", "vertical", "tall", "phone wallpaper", "mobile wallpaper", "book cover", "poster")):
        return "portrait", "512x768"
    if any(k in low for k in ("landscape", "wide", "widescreen", "panoramic", "desktop wallpaper", "thumbnail", "banner", "cinema")):
        return "landscape", "768x512"
    return "square", "512x512"


def _detect_styles(prompt: str) -> list[str]:
    low = prompt.lower()
    matched = [desc for key, desc in _STYLE_MAP.items() if key in low]
    return matched[:3]


def _clean_subject(prompt: str) -> str:
    s = prompt.strip().rstrip(".")
    s = re.sub(
        r"^(?:please\s+|can\s+you\s+|could\s+you\s+)?(?:generate|create|make|render|paint|draw|produce|illustrate|visuali[sz]e|design)\s+"
        r"(?:me\s+)?(?:an?\s+)?(?:image|picture|photo|illustration|artwork|render|wallpaper)?\s*(?:of\s+)?",
        "",
        s,
        flags=re.I,
    ).strip()
    s = re.sub(r",?\s*\b(?:portrait|landscape|square)\s*(?:orientation|aspect\s+ratio)?\b", "", s, flags=re.I).strip()
    return s or prompt.strip()


def build_visual_checklist(
    prompt: str,
    *,
    previous_prompt: str = "",
    reference_description: str = "",
    cinematic_boost: bool = False,
) -> VisualChecklist:
    """Populate the internal 10-point visual checklist."""
    low = prompt.lower()
    subject = _clean_subject(prompt)
    if previous_prompt and any(k in low for k in ("previous image", "last image", "that image", "make it more", "previous render")):
        subject = f"{previous_prompt}, enhanced variation ({prompt.strip()})"
    elif reference_description:
        subject = f"{subject}. Reference elements to preserve: {reference_description[:280]}"

    purpose = "artistic visual"
    for p_key, p_val in (
        ("t-shirt", "apparel graphic design"),
        ("logo", "brand identity emblem"),
        ("poster", "promotional poster"),
        ("book cover", "book cover art"),
        ("wallpaper", "desktop/mobile wallpaper"),
        ("thumbnail", "video thumbnail"),
        ("product concept", "product concept visualization"),
        ("ui mockup", "interface concept visual"),
    ):
        if p_key in low:
            purpose = p_val
            break

    styles = _detect_styles(prompt)
    if cinematic_boost and "cinematic" not in " ".join(styles).lower():
        styles.insert(0, _STYLE_MAP["cinematic"])
    style_str = ", ".join(styles) if styles else "detailed digital concept art, crisp focus"

    aspect_label, _size = _detect_aspect_ratio(prompt)
    composition = {
        "portrait": "vertical portrait framing, balanced central focal subject",
        "landscape": "wide-angle cinematic framing, strong foreground-to-background depth",
        "square": "centered balanced composition, clean subject separation",
    }[aspect_label]

    env = "atmospheric depth and cohesive background"
    if "sunset" in low or "sunrise" in low:
        env = "expansive horizon, warm glowing clouds, atmospheric perspective"
    elif "snow" in low or "forest" in low:
        env = "dense snowy evergreen forest, drifting frost particles, cold misty depth"
    elif "city" in low or "street" in low:
        env = "layered urban architecture, reflective surfaces, atmospheric haze"
    elif "moon" in low or "space" in low:
        env = "vast starfield cosmos, luminous planetary horizon"

    lighting = "dramatic natural lighting, soft shadows, subtle rim light"
    if "sunset" in low:
        lighting = "warm golden-hour backlighting, glowing horizon reflections, soft long shadows"
    elif "cyberpunk" in low or "neon" in low:
        lighting = "vivid neon rim lighting, deep contrast shadows, wet surface bounce light"
    elif "3d" in low or "motorcycle" in low or "product" in low:
        lighting = "crisp studio key light, realistic specular highlights, subtle ambient occlusion"
    elif cinematic_boost:
        lighting = "dramatic volumetric lighting, deep cinematic contrast, warm-cool rim highlights"

    colors = "harmonious balanced color palette"
    if "blue" in low and "snow" in low:
        colors = "rich sapphire and icy blue focal tones against crisp white and silver-slate winter hues"
    elif "sunset" in low:
        colors = "warm amber, orange, magenta, and deep twilight blue accents"
    elif "minimalist" in low:
        colors = "restrained high-contrast palette with generous negative space"

    details = "fine surface textures, coherent anatomy and geometry, crisp focal details"
    constraints = "preserve requested subject, colors, and orientation; avoid text artifacts, watermarks, or distortions"

    return VisualChecklist(
        subject=subject,
        purpose=purpose,
        style=style_str,
        composition=composition,
        environment=env,
        lighting=lighting,
        colors=colors,
        details=details,
        aspect_ratio=aspect_label,
        constraints=constraints,
    )


def enhance_sd15_prompt(checklist: VisualChecklist) -> tuple[str, str]:
    """Assemble a concise, SD 1.5-friendly positive and negative prompt from the internal checklist."""
    # Emphasize the primary subject so environment modifiers never drown it out on SD 1.5
    subj = checklist.subject.strip().rstrip(",")
    pos_parts = [
        f"({subj}:1.2)" if subj else "",
        checklist.style,
        checklist.composition,
        checklist.environment,
        checklist.lighting,
        checklist.colors,
        checklist.details,
    ]
    positive = ", ".join(p.strip().rstrip(",") for p in pos_parts if p and p.strip())
    # Keep SD 1.5 prompt concise (CLIP token sweet spot ~75 tokens)
    if len(positive) > 460:
        positive = positive[:457].rsplit(",", 1)[0].strip()
    negative = (
        "blurry, low quality, lowres, distorted, deformed, ugly, bad anatomy, extra limbs, "
        "watermark, signature, garbled text, jpeg artifacts, cropped, out of frame"
    )
    if "minimalist" in checklist.style.lower() or "t-shirt" in checklist.purpose.lower():
        negative += ", cluttered background, photographic noise"
    return positive, negative


def classify_visual_request(
    prompt: str,
    *,
    has_image_attachment: bool = False,
    previous_image_prompt: str = "",
    reference_description: str = "",
) -> VisualPlan:
    """Determine whether and HOW to fulfill a visual request inside Clanker V2."""
    text = (prompt or "").strip()
    low = text.lower()
    if not text:
        return VisualPlan(action="none", renderer="chat", reason="Empty prompt")

    # 1. Explicit analysis / non-generation questions take precedence
    if any(re.search(pat, low) for pat in _EXPLAIN_OR_META_PATTERNS):
        if has_image_attachment:
            return VisualPlan(action="analyze_only", renderer="vision", reason="User asked to analyze/describe the uploaded image.")
        return VisualPlan(action="none", renderer="chat", reason="Meta, educational, prompt-writing, or code request — do not generate.")

    # 2. Precise diagrams/flowcharts → Mermaid renderer (never waste diffusion on boxes & arrows)
    if any(re.search(pat, low) for pat in _DIAGRAM_PATTERNS):
        return VisualPlan(action="mermaid", renderer="mermaid", reason="Flowchart/architecture diagram belongs in Mermaid renderer.")

    # 3. Technical blueprints → deterministic SVG
    if any(re.search(pat, low) for pat in _BLUEPRINT_PATTERNS):
        return VisualPlan(
            action="svg_blueprint",
            renderer="svg",
            reason="Technical blueprint requires precise deterministic vector rendering.",
            exact_text=_extract_exact_text(text) or _clean_subject(text)[:42].upper(),
            size="768x512",
        )

    # 4. Exact-text poster or exact-text logo → deterministic SVG composer (avoids SD 1.5 garbled text)
    if any(re.search(pat, low) for pat in _EXACT_TEXT_PATTERNS):
        exact = _extract_exact_text(text)
        if exact:
            is_logo = "logo" in low or "emblem" in low or "icon" in low
            return VisualPlan(
                action="svg_logo" if is_logo else "svg_poster",
                renderer="svg",
                reason="Exact wording requested; deterministic SVG preserves legible text accurately.",
                exact_text=exact,
                size="512x512" if is_logo else "512x768",
            )

    # 5. Reference-based transformation ("turn this sketch...", "make previous image more cinematic")
    is_ref = any(re.search(pat, low) for pat in _REFERENCE_PATTERNS)
    if is_ref and (has_image_attachment or previous_image_prompt):
        cinematic_boost = "cinematic" in low
        aspect_label, size = _detect_aspect_ratio(text if not previous_image_prompt else (text + " " + previous_image_prompt))
        cl = build_visual_checklist(
            text,
            previous_prompt=previous_image_prompt,
            reference_description=reference_description,
            cinematic_boost=cinematic_boost,
        )
        pos, neg = enhance_sd15_prompt(cl)
        return VisualPlan(
            action="reference_transform",
            renderer="comfyui",
            reason="Reference-based image transformation using prior/uploaded visual context.",
            enhanced_prompt=pos,
            negative_prompt=neg,
            size=size,
            steps=24 if cinematic_boost else 20,
            cfg=7.0,
            uses_reference=True,
            checklist=cl,
            metadata={"aspect_ratio": aspect_label},
        )

    # 6. Direct artistic / design / contextual creation requests → ComfyUI diffusion
    if any(re.search(pat, low) for pat in _DIRECT_GEN_PATTERNS):
        # Plain "generate me a sunset" also matches concisely
        aspect_label, size = _detect_aspect_ratio(text)
        cl = build_visual_checklist(text)
        pos, neg = enhance_sd15_prompt(cl)
        return VisualPlan(
            action="diffusion",
            renderer="comfyui",
            reason="Visual creation request suited for local ComfyUI SD 1.5 diffusion.",
            enhanced_prompt=pos,
            negative_prompt=neg,
            size=size,
            steps=20,
            cfg=7.0,
            checklist=cl,
            metadata={"aspect_ratio": aspect_label},
        )

    # Short direct phrase fallback like "generate me a sunset" / "draw a cat"
    if re.match(r"^(?:please\s+)?(?:generate|draw|paint|sketch|render|illustrate)\s+(?:me\s+)?(?:a|an|the)\s+\w+", low):
        aspect_label, size = _detect_aspect_ratio(text)
        cl = build_visual_checklist(text)
        pos, neg = enhance_sd15_prompt(cl)
        return VisualPlan(
            action="diffusion",
            renderer="comfyui",
            reason="Short direct visual generation request.",
            enhanced_prompt=pos,
            negative_prompt=neg,
            size=size,
            steps=20,
            cfg=7.0,
            checklist=cl,
            metadata={"aspect_ratio": aspect_label},
        )

    return VisualPlan(action="none", renderer="chat", reason="Normal conversational request.")


def render_structured_svg(
    plan: VisualPlan,
    user_prompt: str,
    *,
    conversation_id: Optional[int] = None,
    output_dir: Path = GENERATED_DIR,
) -> dict[str, Any]:
    """Render a crisp deterministic SVG for exact-text posters, logos, or technical blueprints."""
    label = (plan.exact_text or "CLANKER").strip()[:60]
    esc_label = html.escape(label)
    esc_sub = html.escape(_clean_subject(user_prompt)[:90])

    if plan.action == "svg_logo":
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0b1020"/>
      <stop offset="100%" stop-color="#13223b"/>
    </linearGradient>
    <linearGradient id="acc" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38bdf8"/>
      <stop offset="100%" stop-color="#6366f1"/>
    </linearGradient>
  </defs>
  <rect width="512" height="512" rx="36" fill="url(#bg)"/>
  <circle cx="256" cy="215" r="96" fill="none" stroke="url(#acc)" stroke-width="10"/>
  <polygon points="256,142 320,252 192,252" fill="none" stroke="#e0f2fe" stroke-width="8" stroke-linejoin="round"/>
  <circle cx="256" cy="222" r="14" fill="#38bdf8"/>
  <text x="256" y="388" font-family="Segoe UI, Arial, sans-serif" font-size="{44 if len(label) <= 12 else 30}" font-weight="700" fill="#f8fafc" text-anchor="middle" letter-spacing="4">{esc_label}</text>
</svg>"""
    elif plan.action == "svg_blueprint":
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 768 512" width="768" height="512">
  <defs>
    <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">
      <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#1e3a5f" stroke-width="1"/>
    </pattern>
  </defs>
  <rect width="768" height="512" fill="#081a30"/>
  <rect width="768" height="512" fill="url(#grid)"/>
  <rect x="24" y="24" width="720" height="464" fill="none" stroke="#38bdf8" stroke-width="2.5"/>
  <rect x="110" y="130" width="548" height="220" fill="none" stroke="#7dd3fc" stroke-width="2" stroke-dasharray="6,4"/>
  <line x1="110" y1="240" x2="658" y2="240" stroke="#38bdf8" stroke-width="1.2"/>
  <line x1="384" y1="130" x2="384" y2="350" stroke="#38bdf8" stroke-width="1.2"/>
  <circle cx="384" cy="240" r="64" fill="none" stroke="#e0f2fe" stroke-width="2.2"/>
  <text x="48" y="68" font-family="Consolas, monospace" font-size="22" font-weight="700" fill="#e0f2fe">{esc_label}</text>
  <text x="48" y="458" font-family="Consolas, monospace" font-size="13" fill="#7dd3fc">BLUEPRINT // {esc_sub}</text>
  <rect x="540" y="416" width="184" height="52" fill="#0d2544" stroke="#38bdf8" stroke-width="1.2"/>
  <text x="632" y="446" font-family="Consolas, monospace" font-size="12" fill="#bae6fd" text-anchor="middle">CLANKER SVG SPEC</text>
</svg>"""
    else:  # svg_poster
        font_sz = 64 if len(label) <= 12 else (46 if len(label) <= 20 else 32)
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 768" width="512" height="768">
  <defs>
    <linearGradient id="sky" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#050816"/>
      <stop offset="55%" stop-color="#0f1f40"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
    <radialGradient id="glow" cx="50%" cy="42%" r="48%">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.38"/>
      <stop offset="100%" stop-color="#38bdf8" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect width="512" height="768" fill="url(#sky)"/>
  <rect width="512" height="768" fill="url(#glow)"/>
  <rect x="28" y="28" width="456" height="712" fill="none" stroke="rgba(56,189,248,0.45)" stroke-width="2"/>
  <line x1="88" y1="210" x2="424" y2="210" stroke="#38bdf8" stroke-width="2" stroke-opacity="0.6"/>
  <circle cx="256" cy="340" r="110" fill="none" stroke="#38bdf8" stroke-width="3" stroke-opacity="0.65"/>
  <circle cx="256" cy="340" r="78" fill="none" stroke="#818cf8" stroke-width="2" stroke-dasharray="10,8"/>
  <text x="256" y="358" font-family="Segoe UI, Arial, sans-serif" font-size="{font_sz}" font-weight="800" fill="#f8fafc" text-anchor="middle" letter-spacing="5">{esc_label}</text>
  <line x1="88" y1="490" x2="424" y2="490" stroke="#38bdf8" stroke-width="2" stroke-opacity="0.6"/>
  <text x="256" y="646" font-family="Consolas, monospace" font-size="13" fill="#94a3b8" text-anchor="middle" letter-spacing="3">STRUCTURED VECTOR POSTER</text>
  <text x="256" y="676" font-family="Consolas, monospace" font-size="12" fill="#64748b" text-anchor="middle">EXACT TEXT PRESERVED // SVG</text>
</svg>"""

    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"conv{conversation_id}_" if conversation_id else "svg_"
    filename = f"{prefix}{uuid.uuid4().hex[:10]}.svg"
    out_path = (output_dir / filename).resolve()
    if not out_path.is_relative_to(output_dir.resolve()):
        raise ValueError("Invalid SVG output path.")
    out_path.write_text(svg, encoding="utf-8")
    url = f"/api/media/generated/{filename}"
    alt = f"{label} ({plan.action.replace('_', ' ')})"
    return {
        "success": True,
        "provider": "svg_composer",
        "filename": filename,
        "path": str(out_path),
        "url": url,
        "markdown": f"![{alt}]({url})",
        "exact_text": label,
    }
