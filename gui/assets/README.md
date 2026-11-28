# GUI art

All art is SVG so it stays sharp on Retina screens.

| File | Used for |
|---|---|
| `tiniglass.svg` | brand mark in the menu bar and the "Pick a game" panel (the splash draws its own animated copy inline in `index.html`) |
| `lemon.svg` | lemon wheel next to each game in the library |
| `olive.svg` | olive on a pick: search field icon and the Launch button |
| `deco.svg` | faint art-deco fan pattern behind every page |

Colours live as variables at the top of `../style.css` (`--olive`,
`--lemon`, `--pimento`, `--chrome`, ...), so the palette can be changed in
one place.

To use your own PNGs instead (for example the original `lemon.png` and
`tiniglass.png`), drop them in this folder and change the file name in
`renderer.js` (lemon) or in the three HTML files (glass). The CSS sizes the
images with `object-fit: contain`, so any square-ish image works.
