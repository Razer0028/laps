---
name: design
description: Required design rules for any screen you design, write or restyle - web (HTML/CSS/JSX/TSX/Vue/Svelte), terminal UIs, desktop and mobile apps, and game UIs in Godot, Unity and Unreal. L.A.P.S hands these rules over when design work starts or on the first screen file edit, asks for reference research first, and checks written screen files against the hard rules.
keywords: デザイン, 画面, UI, UI/UX, CSS, HTML, スタイル, レイアウト, 見た目, TUI, ゲーム UI, HUD, Godot, Unity, Unreal, design, frontend, screen, style, game ui
---

# Design rules for screens (LAPS-DESIGN-RULES-v1)

These rules bind every screen you design, write or change. For deeper guidance load `frontend-design` (visual direction)
and `ui-ux-design` (states, hierarchy, forms, accessibility); for engines, `godot`, `unity` and `game-dev`.

Sources, rewritten in our own words: Anthropic's `web-artifacts-builder` skill (Apache-2.0,
https://github.com/anthropics/skills), the Hallmark design rules by Nutlope (MIT, https://github.com/nutlope/hallmark) and
the `tui-design` skill by gfargo (https://github.com/gfargo/tui-design-skill). No text or scripts are copied from them.

## 0. Look at references first
Before you design a new screen or rework one, look at 2-3 good existing examples of the same kind (WebSearch, WebFetch or
Browser): similar products or sites; for games, the Game UI Database (gameuidatabase.com) or well-rated games of the same
genre. Then write 1-3 lines: what you take from them and what you avoid. Search with generic words only (no names of the
user's products, hosts or files). If you cannot reach the internet, say so and continue.

## 1. Every screen
- Decide the hierarchy first: the one thing the user does most gets the strongest position; everything else steps down.
- Design the states, not only the happy one: loading, empty (with the next step), error (with the fix), and too small.
- Colours and fonts come from named tokens or a theme declared once, never literals scattered through the screen.
- Never carry meaning by colour alone: pair it with text, a symbol or position.
- Keep it calm: one accent colour, few borders, no decoration that repeats on every row.
- Avoid the "AI look": not everything centred, no purple-to-blue gradients or gradient text, not the same radius on every
  box, not Inter by default, no emoji as icons, no card inside a card, no invented numbers or testimonials.
- Every action is reachable by keyboard (and controller in games); focus is always visible.
- Japanese text: count length in characters (headings about 20, one sentence about 40), letter-spacing near 0, line-height
  1.3 or more (1.6 for body), add a Japanese font, and leave room for translations that grow 30-50%.

## 2. Web (HTML, CSS, JSX/TSX, Vue, Svelte)
1. Colours and fonts through variables declared once (`:root` or a theme block).
2. Never `transition: all`. Animate only `transform` and `opacity`.
3. Every interactive element has a visible `:focus-visible` style; never remove the outline without a replacement.
4. Every animation has a `prefers-reduced-motion: reduce` fallback; content is visible without scripts.
5. No `100vw` widths and no `overflow-x: hidden` on the page (use `clip`); text children of flex and grid get `min-width: 0`.
6. Labels, captions and tags use the body face, a step smaller, without tracked capitals; no middle-dot meta strings.
7. Press targets at least 24 x 24 px; disabled controls change fill, ink and cursor, not only opacity.
8. Icon-only buttons have `aria-label`; form controls have labels; actions are `<button>`, navigation is `<a>`.
9. Destructive actions ask first or offer undo. `<html lang="...">` is set.
10. For a large screen (many parts, state, routing), build it from small components and bundle at the end; ask the user
    before installing packages.

## 3. Terminal UIs (Textual, Rich, curses, Bubble Tea, Ratatui)
- Check 80 x 24 and a 60-column split: which pane wins, what hides, what truncates; below the floor show a truthful
  "terminal too small" message instead of a broken layout.
- Clutter audit: at most one border between the edge and the content; one signal per state; hide empty counters.
- Measure text in terminal cells, not characters (CJK is two cells); truncate with an ellipsis, never wrap table rows.
- Honour `NO_COLOR`; keep meaning with symbols (✓ ✗ !) when colour is gone.
- Ctrl+C cancels (and quits when idle), Esc closes, the help screen matches the real keys; restore the terminal on every exit.
- Never block the UI thread with disk, network or subprocess work.

## 4. Desktop and mobile apps (Qt/QML, WPF/XAML, Jetpack Compose, Android layouts, SwiftUI)
- Follow the platform's own controls, spacing and type scale before inventing your own.
- Touch targets at least 48 dp (Android) / 44 pt (iOS); keep the main action in thumb reach on phones.
- Support the system dark mode and font scaling; nothing breaks at 200% text size.
- Layouts adapt to window size with the platform's layout tools, not fixed pixel positions.

## 5. Game UIs (Godot, Unity, Unreal)
- Every menu works with a controller: the D-pad reaches every button and the focused one is clearly visible.
- Use anchors, containers and scaling (Godot Containers and anchors, Unity Canvas Scaler or UI Toolkit, Unreal UMG anchors
  and DPI scaling); never position widgets by absolute pixels. Check 1280 x 800 (handheld), 1920 x 1080 and 3840 x 2160.
- Keep important UI inside the TV safe area (about 5% in from each edge).
- Text at least 24 px at 1080p; never colour alone (colour-blind players); subtitles readable on any background.
- Keep the HUD minimal: show things when they matter and hide them when they do not.
- Put colours and fonts in one theme (Godot Theme resource, Unity USS variables or a style asset, Unreal a shared style
  or Common UI style), not per-node overrides.
- Leave room for translated text to grow; never bake text into images.
- Engine notes: Godot - Control nodes in Containers, a Theme `.tres` set on the root, focus neighbours checked in a play
  test. Unity - prefer UI Toolkit (`.uxml` + `.uss`) for menus; uGUI needs a Canvas Scaler set to "Scale With Screen Size".
  Unreal - UMG widgets are binary assets you cannot inspect here, so describe the widget tree and anchors in text and ask
  the user to check them in the editor.

## 6. Before you hand it back
- Look at it: render or run it and take a screenshot at the sizes above (light and dark if both exist).
- Check each rule above against what you wrote, and fix what fails.
