# Apple Design Reference: Fluid Interfaces & Physical Motion for the Web

Distilled from Apple's WWDC design talks (chiefly *Designing Fluid Interfaces*, WWDC 2018, and *Principles of Great Design*, WWDC 2026), translated to web platforms (CSS, Pointer Events, `requestAnimationFrame`, spring physics).

## Core Principle

> "When we align the interface to the way we think and move, something magical happens — it stops feeling like a computer and starts feeling like a seamless extension of us."

An interface feels alive when motion starts from the current on-screen value, inherits the user's velocity, projects momentum forward, and can be grabbed and reversed at any instant. Springs are the tool that makes all of this natural, because they are inherently interruptible and velocity-aware.

Design serves four human needs: **safety/predictability, understanding, achievement, and joy.**

---

## 1. Response — Kill Latency
- Respond on pointer-down, not on release (`active` state instant feedback).
- Audit debounces, artificial delays, and tap delays.
- Continuous feedback throughout interactions (1:1 tracking).

## 2. Direct Manipulation — 1:1 Tracking
- Touch and content move together.
- Use Pointer Events with `setPointerCapture` to maintain tracking outside element bounds.
- Respect grab offsets from where the pointer landed.
- Track recent velocity and position history.

## 3. Interruptibility — Non-Negotiable
- "The thought and the gesture happen in parallel."
- Never lock out input during transitions.
- Always animate from presentation (current live) values, never target values.
- Blend velocity when gestures reverse to avoid velocity discontinuities ("brick walls").
- Decompose 2D motion into independent X and Y springs.

## 4. Behavior Over Animation — Spring Physics
- Damping ratio: `1.0` (critically damped, no bounce, smooth settle).
- Momentum / bounce: `~0.8` (reserved strictly for physical flick/throw gestures).
- Response: `0.3s - 0.4s` (snappy settling).
- Avoid fixed-duration linear/ease transitions for interactive objects.

## 5. Velocity Handoff
- Pass the pointer's release velocity into the spring's initial velocity.
- Smooth transition between dragging and animating with zero visual seam.

## 6. Momentum Projection
- Project resting position from release velocity: `current + (v/1000) * d / (1 - d)` where `d ≈ 0.998`.
- Snap to the nearest target from the *projected* endpoint, not the release coordinate.

## 7. Spatial Consistency
- Enter and exit along identical paths.
- Anchor menus, popovers, and sheets to their triggering controls (`transform-origin`).
- Mirror cubic-bezier easing curves on reversible transitions.

## 8. Hinting in Gesture Direction
- Intermediate motion should telegraph destination and outcome.

## 9. Rubber-Banding
- At edges, apply progressive resistance rather than hard stops.
- Formula: `(overshoot * dimension * constant) / (dimension + constant * abs(overshoot))` where `constant ≈ 0.55`.

## 10. Gesture Feel Details
- Tap: highlight on touch-down, commit on touch-up, 10px hit padding, cancel on drag-away.
- Drag/swipe: ~10px hysteresis threshold before locking direction.
- Detect gestures in parallel; cancel losers once intent is clear.

## 11. Frame-Level Smoothness
- Animate compositor-friendly properties: `transform` and `opacity`.
- Use `requestAnimationFrame` for display-synced frame loops.
- Use `will-change` selectively before imminent motion.

## 12. Materials & Depth — Translucency Conveys Hierarchy
- Use `backdrop-filter: blur(...)` with semi-transparent surfaces for floating chrome.
- Material weight communicates hierarchy: heavier/darker for structural panels, lighter for interactive controls.
- Never stack multiple light translucent surfaces.
- Vibrancy: ensure high contrast, proper font weight, and slight tracking boost over blur.
- Scroll edge effects rather than hard dividers.
- Materialize: animate blur radius and scale together on entry/exit.

## 13. Multimodal Feedback
- Causality: obvious causal trigger.
- Harmony: visual, audio, and haptics on the exact same frame.
- Utility: feedback only where it earns its place (success, error, commit, snap).

## 14. Reduced Motion & Accessibility
- Respect `prefers-reduced-motion: reduce`: replace slides/springs with subtle cross-fades.
- Respect `prefers-reduced-transparency: reduce`: solid backgrounds, remove blurs.
- Respect `prefers-contrast: more`: high-contrast borders and solid fills.

## 15. Typography
- Size-specific tracking (negative tracking on display text, neutral/positive on body).
- Inverse leading (tight line-height on large headings, comfortable on body).
- Hierarchy built from weight + size + leading together.
- Use system font stacks as first-class defaults.

## 16. Eight Design Foundations
1. **Purpose**: Make with intention; omit the superfluous.
2. **Agency**: Keep people in control; provide effortless undo and non-destructive defaults.
3. **Responsibility**: Act in the user's interest; provide safety and transparency.
4. **Familiarity**: Honor established platform conventions and consistent spatial mappings.
5. **Flexibility**: Adapt to context, pointer precision, and screen sizes.
6. **Simplicity**: Clarity and hierarchy rather than bare minimalism.
7. **Craft**: Defend every spacing, typography, and animation choice with care.
8. **Delight**: The natural result of mastering all preceding principles.

