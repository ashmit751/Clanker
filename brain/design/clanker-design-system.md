# Clanker 2.0 Design System Specification

## Core Visual Identity
Clanker's design system preserves its signature deep dark-slate visual direction while establishing a refined, cohesive, desktop-first design language.

### Color Tokens
- **Background Root**: `#0b0f19` (Deep Void Navy)
- **Secondary Surface**: `#151b2d` (Card & Panel Surface)
- **Elevated Surface**: `#1b2238` (Modal, Flyout & Dropdown Surface)
- **Subtle Surface / Hover**: `#222b45` (Hover & Interactive Accent)
- **Primary Accent Blue**: `#4d8bff` (Interactive CTA & Primary Highlights)
- **Deep Blue Accent**: `#395cd0` (Active States & Focus Glows)
- **Cyan Secondary / Telemetry**: `#00f0ff` (Telemetry & Code Signals)
- **Text Primary**: `#ffffff` (High Contrast Headings & Body)
- **Text Secondary**: `#94a3b8` (Muted Labels & Metadata)
- **Text Tertiary**: `#64748b` (Dividers & Sub-captions)
- **Border Default**: `rgba(255, 255, 255, 0.08)`
- **Border Active / Focus**: `rgba(77, 139, 255, 0.5)`
- **Status Success**: `#10b981`
- **Status Warning**: `#f59e0b`
- **Status Error**: `#ef4444`

### Depth & Material Hierarchy
- **Base Layer (0dp)**: `#0b0f19` solid.
- **Structural Chrome / Navbars**: `rgba(21, 27, 45, 0.75)` + `backdrop-filter: blur(16px) saturate(160%)`.
- **Card Panels (1dp)**: `rgba(21, 27, 45, 0.95)` with 1px border `rgba(255, 255, 255, 0.08)`.
- **Floating Modals & Drawers (2dp)**: `rgba(27, 34, 56, 0.92)` + `backdrop-filter: blur(24px)` + Box Shadow `0 20px 40px rgba(0, 0, 0, 0.5)`.

### Typography Scale
- **Display**: `clamp(1.75rem, 3vw, 2.25rem)`, line-height `1.1`, tracking `-0.025em`, weight `700`.
- **Heading 1**: `1.5rem` (24px), line-height `1.2`, tracking `-0.02em`, weight `650`.
- **Heading 2**: `1.25rem` (20px), line-height `1.25`, tracking `-0.015em`, weight `600`.
- **Heading 3**: `1.05rem` (17px), line-height `1.3`, tracking `-0.01em`, weight `600`.
- **Body**: `0.875rem` (14px), line-height `1.5`, tracking `0`, weight `400`.
- **Caption / Meta**: `0.75rem` (12px), line-height `1.4`, tracking `+0.01em`, weight `500`.
- **Code / Mono**: `0.8125rem` (13px), line-height `1.5`, font-family `ui-monospace, SFMono-Regular, "Cascadia Code", monospace`.

### Standard Component Primitives
1. **Buttons**:
   - `btn-primary`: `#4d8bff` bg, `#ffffff` text, 6px border-radius, instant pointer-down scale `0.97`.
   - `btn-secondary`: `rgba(255, 255, 255, 0.06)` bg, subtle border, hover `#222b45`.
   - `btn-danger`: `rgba(239, 68, 68, 0.15)` bg, `#ef4444` text.
2. **Inputs**:
   - Background `#0f1422`, border `rgba(255, 255, 255, 0.12)`, padding `8px 12px`, focus ring `0 0 0 2px rgba(77, 139, 255, 0.35)`.
3. **Empty States**:
   - Consistent icon, clear headline, contextual secondary explanation, and primary action CTA.
4. **Loading States**:
   - Non-blocking skeleton pulses or subtle telemetry spinners, never freezing interaction.

