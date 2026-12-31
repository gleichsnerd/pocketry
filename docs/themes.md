# Themes

![The four themes that come with Pocketry](images/themes.png)

Components never hard-code a colour, font or size. They name a style class,
classes are built from tokens, and both live in the theme. So there are
three ways to change the look, from broad to narrow:

1. **Tokens**: change `accent` and every focused thing changes.
2. **Classes**: change `param:focus` and every focused parameter row changes.
3. **Inline**: pass style props to one element, `Row(..., gap="lg", bg="surface")`.

A style class can have state variants, and a state on a box also applies to
everything inside it, so the label inside a focused row can react too:

```json
"param":             {"bg": "surface", "radius": "md"},
"param:focus":       {"border": "accent"},
"param.label":       {"color": "muted"},
"param.label:focus": {"color": "text"}
```

States are `focus`, `active` (set with `active=True`) and `disabled`.
Put a `theme.json` next to `main.py` (it is packaged with the app), pass
`App(..., theme="my.json")`, or try one without editing anything:

```sh
PK_THEME=themes/amber.json python3 examples/drift/main.py
```

A theme lists only what it changes:

```json
{
  "name": "amber",
  "colors": {"bg": "#100c04", "accent": "#ffb000"},
  "font": {"file": "fonts/DejaVuSansMono-Bold.ttf",
           "sizes": {"xs": 10, "sm": 11, "md": 13, "lg": 18, "xl": 44}},
  "radius": {"sm": 0, "md": 0, "lg": 0},
  "styles": {"param.label": {"upper": true}, "button": {"radius": "sm"}}
}
```

| Group | Contents |
|---|---|
| `colors` | `bg`, `surface`, `track`, `text`, `muted`, `accent`, `accent_alt`, `danger`, `on_accent`, plus any names of your own |
| `font` | `file` (TTF/OTF, relative to the theme file), `families` (more faces by name, `{"display": "fonts/X.ttf"}`, picked per class by `family`), `antialias`, `sizes` (`xs` `sm` `md` `lg` `xl`) |
| `backdrop` | Drawn once behind everything in place of a flat `bg`: `haze` (soft light from points: `color`, `x`, `y` as shares of the screen, `radius`, `alpha`), `rain` (slanting streaks, 0-255) and `scanlines` (0-255) |
| `space`, `radius`, `size` | Spacing steps, corner radii, and component sizes (`header`, `row`, `knob`, ...) |
| `styles` | Style classes. Layout: `direction` `gap` `padding` `width` `height` `max_width` `max_height` `flex` `align` `justify`. Paint: `bg` `border` `border_width` `radius` `underline` `corners` (four corner brackets in a colour) `corner_len` `glow` (a soft halo: round text, inside a box's edge) `color` `font` `family` `text_align` `upper` |

`themes/default.json` lists every token and class with its default. Classes
merge property by property, and `null` removes a property. A bad value is
rejected with the key named; the app then starts in the default theme and
logs why. Preview a theme and check its text contrast with:

```sh
python3 -m pocketry.core.gallery themes/paper.json out.png
```

Four themes ship as examples: `default`, `amber` (monospaced, square),
`paper` (light) and `dust` (amber readouts in a rainy neon night: VT323 for
values, Rajdhani for labels, Share Tech Mono for data, magenta corner
brackets on what has focus, a hazy backdrop; the fonts are under the SIL
Open Font License, their licences beside them in `themes/fonts`).
