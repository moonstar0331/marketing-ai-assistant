# HIG Audit Checklist

## Source Map

- Apple HIG: https://developer.apple.com/design/human-interface-guidelines
- Layout: https://developer.apple.com/design/human-interface-guidelines/layout
- Accessibility: https://developer.apple.com/design/human-interface-guidelines/accessibility
- Color: https://developer.apple.com/design/human-interface-guidelines/color
- Typography: https://developer.apple.com/design/human-interface-guidelines/typography
- Materials: https://developer.apple.com/design/human-interface-guidelines/materials
- Community extras: https://github.com/sindresorhus/human-interface-guidelines-extras

## Checklist

### Product Fit

- Primary task is visible without explanatory copy.
- Navigation matches the app model: tabs for peers, stacks for drill-in, sheets for focused tasks.
- Empty, loading, error, permission, offline, and destructive states exist.

### Layout

- Content respects safe areas, bars, Dynamic Island, keyboard, and iPad resizing.
- Related content is grouped by spacing, separators, background, or section headers.
- Important content appears in reading order near top/leading positions.
- Scrollable content extends naturally to screen edges while controls remain reachable.

### Typography

- Uses semantic type styles or a faithful system-font scale.
- Body and control text remain legible at large accessibility sizes.
- Text does not truncate critical meaning after localization expansion.

### Color and Materials

- Uses semantic colors and supports light/dark mode.
- Color does not carry meaning alone.
- Materials and glass have sufficient contrast and a solid fallback where needed.

### Controls

- Touch targets are at least 44pt/44px for iOS-style surfaces.
- Icon-only controls have accessible labels and tooltips on pointer platforms.
- Destructive controls require clear confirmation when consequences are meaningful.
- Settings sheets use an expected dismissal action, usually right-side `Done`.

### Accessibility

- VoiceOver can identify every control, value, selected state, and destructive action.
- Keyboard and pointer focus are visible where relevant.
- Motion respects Reduce Motion.
- Contrast survives light/dark, transparency, and high-contrast settings.
