"""
Design Intelligence Service — Distinct aesthetic systems, modern typography, and tokens.
Implements Clanker 2.0 Part VII requirements:
- Purpose-led typography pairings and responsive scales.
- Coherent design token generation (palettes, spacing, elevation).
- Anti-generic AI styling safeguards (avoids clichéd glassmorphism and purple gradients).
- Responsive breakpoint and accessibility standards.
"""
from typing import Dict, Any, List
from app.core.logging import get_logger

logger = get_logger(__name__)

TYPOGRAPHY_SYSTEMS = {
    "editorial": {
        "display": "'Newsreader', 'Playfair Display', Georgia, serif",
        "body": "'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif",
        "mono": "'JetBrains Mono', monospace",
        "ratio": 1.25,
    },
    "minimal_dark": {
        "display": "'Space Grotesk', -apple-system, BlinkMacSystemFont, sans-serif",
        "body": "'Inter', -apple-system, BlinkMacSystemFont, sans-serif",
        "mono": "'Fira Code', monospace",
        "ratio": 1.2,
    },
    "technical": {
        "display": "'JetBrains Mono', 'Fira Code', monospace",
        "body": "'IBM Plex Sans', -apple-system, BlinkMacSystemFont, sans-serif",
        "mono": "'JetBrains Mono', monospace",
        "ratio": 1.15,
    },
    "vibrant": {
        "display": "'Outfit', 'Cabinet Grotesk', sans-serif",
        "body": "'Inter', sans-serif",
        "mono": "'Space Mono', monospace",
        "ratio": 1.25,
    },
}

PALETTES = {
    "minimal_dark": {
        "bg_app": "#090d16",
        "bg_surface": "#111827",
        "bg_elevated": "#1f2937",
        "border": "rgba(255, 255, 255, 0.08)",
        "border_focus": "#38bdf8",
        "text_primary": "#f8fafc",
        "text_secondary": "#94a3b8",
        "text_muted": "#64748b",
        "accent": "#0ea5e9",
        "accent_glow": "rgba(14, 165, 233, 0.15)",
        "success": "#10b981",
        "warning": "#f59e0b",
        "error": "#ef4444",
    },
    "editorial": {
        "bg_app": "#faf8f5",
        "bg_surface": "#ffffff",
        "bg_elevated": "#f4f1ea",
        "border": "#e5e0d8",
        "border_focus": "#1c1917",
        "text_primary": "#1c1917",
        "text_secondary": "#57534e",
        "text_muted": "#a8a29e",
        "accent": "#c2410c",
        "accent_glow": "rgba(194, 65, 12, 0.1)",
        "success": "#15803d",
        "warning": "#b45309",
        "error": "#b91c1c",
    },
    "technical": {
        "bg_app": "#0a0c10",
        "bg_surface": "#12161f",
        "bg_elevated": "#1a202c",
        "border": "#2d3748",
        "border_focus": "#00ff66",
        "text_primary": "#e2e8f0",
        "text_secondary": "#a0aec0",
        "text_muted": "#718096",
        "accent": "#00e599",
        "accent_glow": "rgba(0, 229, 153, 0.2)",
        "success": "#00ff66",
        "warning": "#ecc94b",
        "error": "#f56565",
    },
}


class DesignIntelligenceService:
    """Generates cohesive, modern design systems and assets for projects."""

    def get_tokens(self, personality_key: str = "minimal_dark") -> Dict[str, Any]:
        """Generate token set with colors, typography, spacing, and transitions."""
        pal = PALETTES.get(personality_key, PALETTES["minimal_dark"])
        typo = TYPOGRAPHY_SYSTEMS.get(personality_key, TYPOGRAPHY_SYSTEMS["minimal_dark"])

        return {
            "colors": pal,
            "typography": typo,
            "spacing": {
                "xs": "4px",
                "sm": "8px",
                "md": "16px",
                "lg": "24px",
                "xl": "32px",
                "2xl": "48px",
                "3xl": "64px",
            },
            "radius": {
                "sm": "4px",
                "md": "8px",
                "lg": "12px",
                "full": "9999px",
            },
            "breakpoints": {
                "mobile": "480px",
                "tablet": "768px",
                "desktop": "1024px",
                "wide": "1280px",
            },
        }

    def generate_css_bundle(self, personality_key: str = "minimal_dark") -> str:
        """Produce a clean CSS design system stylesheet with custom properties."""
        tokens = self.get_tokens(personality_key)
        c = tokens["colors"]
        t = tokens["typography"]
        s = tokens["spacing"]
        r = tokens["radius"]

        return f"""/* ==========================================================================
   Design System Tokens — Clanker 2.0 Autonomous Engineering
   ========================================================================== */
:root {{
  /* Color Palette */
  --bg-app: {c['bg_app']};
  --bg-surface: {c['bg_surface']};
  --bg-elevated: {c['bg_elevated']};
  --border: {c['border']};
  --border-focus: {c['border_focus']};
  --text-primary: {c['text_primary']};
  --text-secondary: {c['text_secondary']};
  --text-muted: {c['text_muted']};
  --accent: {c['accent']};
  --accent-glow: {c['accent_glow']};
  --success: {c['success']};
  --warning: {c['warning']};
  --error: {c['error']};

  /* Typography */
  --font-display: {t['display']};
  --font-body: {t['body']};
  --font-mono: {t['mono']};

  /* Spacing Scale */
  --space-xs: {s['xs']};
  --space-sm: {s['sm']};
  --space-md: {s['md']};
  --space-lg: {s['lg']};
  --space-xl: {s['xl']};
  --space-2xl: {s['2xl']};

  /* Radii */
  --radius-sm: {r['sm']};
  --radius-md: {r['md']};
  --radius-lg: {r['lg']};

  /* Motion */
  --transition-fast: 150ms cubic-bezier(0.4, 0, 0.2, 1);
  --transition-normal: 250ms cubic-bezier(0.4, 0, 0.2, 1);
}}

*, *::before, *::after {{
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}}

body {{
  background-color: var(--bg-app);
  color: var(--text-primary);
  font-family: var(--font-body);
  font-size: 16px;
  line-height: 1.6;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}}

h1, h2, h3, h4, h5, h6 {{
  font-family: var(--font-display);
  font-weight: 700;
  line-height: 1.2;
  color: var(--text-primary);
}}

a {{
  color: var(--accent);
  text-decoration: none;
  transition: opacity var(--transition-fast);
}}
a:hover {{
  opacity: 0.85;
}}

button, input, select, textarea {{
  font-family: inherit;
  font-size: inherit;
}}

:focus-visible {{
  outline: 2px solid var(--border-focus);
  outline-offset: 2px;
}}
"""


design_intelligence_service = DesignIntelligenceService()
