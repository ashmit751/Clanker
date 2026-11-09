# Clanker 2.0 Frontend Conventions

## 1. Modular Organization
- **Design Tokens**: Centralized in CSS custom properties (`:root`).
- **Component Primitives**: Reusable classes (`.btn`, `.input`, `.card`, `.badge`, `.modal`, `.toast`, `.empty-state`).
- **State Management**: Centralized store with single source of truth for active project, active conversation, terminal state, and execution events.
- **Event Handling**: Consistent error handling with user-facing toasts and non-intrusive notification banners.

## 2. Desktop-First Responsiveness
- Scalable flexbox & grid layouts.
- Resizable multi-pane IDE splitters with persistent sizes stored in `localStorage`.
- Mobile fallback via bottom navigation / side-drawer rail.

