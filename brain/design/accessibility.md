# Accessibility Standards & User Preferences in Clanker 2.0

## 1. Respect System Preferences
- **`prefers-reduced-motion: reduce`**: Disables transitions and transforms; substitutes subtle opacity cross-fades (150ms).
- **`prefers-reduced-transparency: reduce`**: Disables all `backdrop-filter: blur(...)` effects and sets opaque solid backgrounds for toolbars, sidebars, and modals.
- **`prefers-contrast: more`**: Increases border contrast to `rgba(255, 255, 255, 0.35)` and elevates text contrast.

## 2. Keyboard Navigation & Focus
- All interactive controls (buttons, links, inputs, file tree nodes, terminal triggers) have visible focus indicators (`outline: 2px solid #4d8bff`, `outline-offset: 2px`).
- Escape key universally closes top-level modals, command palettes, and context flyouts.
- Standard shortcut mappings:
  - `Ctrl + P`: Quick Open file palette.
  - `Ctrl + Shift + P`: Command Palette.
  - `Ctrl + \``: Toggle integrated terminal.
  - `Ctrl + B`: Toggle file explorer sidebar.

## 3. Contrast Ratios
- Text on surfaces meets minimum WCAG AA contrast ratio of 4.5:1.
- Status indicators combine both distinct color hue and iconography / text labels to prevent color-only dependency.

