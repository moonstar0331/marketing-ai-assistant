# Apple-Inspired Web Tokens

## Source Map

- Apple HIG: https://developer.apple.com/design/human-interface-guidelines
- Color: https://developer.apple.com/design/human-interface-guidelines/color
- Materials: https://developer.apple.com/design/human-interface-guidelines/materials
- React glass UI reference: https://github.com/mawtechsolutions/react-glass-ui
- Apple HIG Designer reference: https://github.com/axiaoge2/Apple-Hig-Designer

## Minimal Token Set

```css
:root {
  color-scheme: light dark;
  --font-system: -apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", "Helvetica Neue", Arial, sans-serif;
  --font-mono: "SF Mono", SFMono-Regular, ui-monospace, Menlo, monospace;

  --accent: #007aff;
  --success: #34c759;
  --warning: #ff9500;
  --danger: #ff3b30;

  --bg-primary: #ffffff;
  --bg-secondary: #f2f2f7;
  --bg-elevated: rgba(255, 255, 255, 0.82);
  --label-primary: #111111;
  --label-secondary: rgba(60, 60, 67, 0.68);
  --separator: rgba(60, 60, 67, 0.22);

  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-6: 24px;
  --space-8: 32px;

  --radius-sm: 8px;
  --radius-md: 12px;
  --radius-lg: 16px;
  --radius-xl: 22px;
  --radius-pill: 999px;

  --focus-ring: 0 0 0 3px color-mix(in srgb, var(--accent), transparent 72%);
  --glass-bg: rgba(255, 255, 255, 0.7);
  --glass-border: rgba(255, 255, 255, 0.36);
  --glass-blur: 22px;
}

@media (prefers-color-scheme: dark) {
  :root {
    --accent: #0a84ff;
    --success: #30d158;
    --warning: #ff9f0a;
    --danger: #ff453a;
    --bg-primary: #000000;
    --bg-secondary: #1c1c1e;
    --bg-elevated: rgba(28, 28, 30, 0.82);
    --label-primary: #f5f5f7;
    --label-secondary: rgba(235, 235, 245, 0.68);
    --separator: rgba(84, 84, 88, 0.62);
    --glass-bg: rgba(28, 28, 30, 0.66);
    --glass-border: rgba(255, 255, 255, 0.14);
  }
}
```

## Component Rules

- Buttons: at least 44px tall on mobile, clear focus state, disabled state, pressed state, and loading state.
- Inputs: visible labels, error text connected with `aria-describedby`, and a focus ring that survives dark mode.
- Lists: use separators and grouped backgrounds rather than heavy borders everywhere.
- Toolbars: make actions icon-based only when icons are familiar; add tooltips on desktop and accessible labels always.
- Glass: combine translucent background, `backdrop-filter`, border, and fallback solid color. Do not place low-contrast text directly over noisy imagery.

## React Glass UI Notes

`@mawtech/glass-ui` provides glass cards, buttons, inputs, modals, navigation, tabs, toasts, progress, and command palette components. If the dependency is present, use it as a component layer and adapt the surrounding layout to HIG behavior. If it is not present, do not add it unless the user wants that dependency.
