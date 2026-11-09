# Clanker 2.0 Interaction Principles

## 1. Instant Response
- Touch/click elements register feedback on `pointerdown` via active states.
- Actions trigger immediate visual indicators (status badge, progress bar, or skeleton) before asynchronous network operations complete.

## 2. Critically Damped Spring Dynamics
- Primary UI transitions (tabs, page changes, panel toggles) use critically damped motion (`damping: 1.0`, `response: 0.3s - 0.4s`).
- No unnatural oscillations or spring bounces during routine desktop navigation.
- Subtle spring momentum (`damping: 0.8`) is reserved exclusively for interactive drag releases and gestures.

## 3. Spatial Consistency
- Overlays, slide-out panels, and modals must enter and exit along symmetric paths.
- Resizable splitters maintain proportional bounds and persist layout configurations.
- Dropdown menus and context actions originate from their triggering controls.

## 4. Direct Manipulation
- Panes (File Explorer, Editor, Terminal, Live Preview) support direct 1:1 mouse dragging and resizer tracking.
- Splitters utilize `setPointerCapture` to prevent cursor loss during rapid cursor movements.

