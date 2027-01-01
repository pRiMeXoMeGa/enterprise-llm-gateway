# Design concepts: versions 2 to 7

> **These six versions are only concepts.** They are kept for possible use in the future, not for now. None of them has been chosen. The product is built from [version 1](../README.md), and the build plan does not use anything in this folder.

Each one shows 100 pages for a computer and a phone: the 99 pages of version 1 in another style, and a page to find anything. They are drawings, not part of the product. All names and figures in them are made up.

| Version | Theme | What it is | Movement |
|---|---|---|---|
| [Version 2](version-2/README.md) | The Loom | The gateway as a weaving loom: every request is a stitch. Bold colours with a lot of pink and purple, and pixel letters. | Nothing moves. |
| [Version 3](version-3/README.md) | The Loom, calmer colours | Version 2 with navy, cobalt blue, forest green, steel, brick and amber in place of pink. The letters are heavier. | Nothing moves. |
| [Version 4](version-4/README.md) | The Loom in motion | Version 3 with movement: cloth weaves itself, charts grow, and the thread is cut on the emergency stop page. | Flat animation. |
| [Version 5](version-5/README.md) | The Loom in 3D | Version 4 with 3D pictures: a loom on the sign-in pages, budget spools, and scissors on the emergency stop page. | 3D and flat animation. |
| [Version 6](version-6/README.md) | The Loom in three colours | Version 5 with only blue, amber and red, each in a few shades. | 3D and flat animation. |
| [Version 7](version-7/README.md) | The Sorter | A new theme. Every request is a ball that rolls through one gate into the tube of its model. White and silver, graphite, and orange for what needs attention. | 3D and flat animation. |

## Look at a version

1. Download or clone this branch. GitHub shows these pages only as text.
2. Open `version-7/html/index.html`, or the same file of another version, in a browser.
3. Choose a page. Links and some buttons work, for example on the emergency stop page.

Nothing has to be installed. The letters come from Google Fonts. Without internet, the pages use the letters of your computer.

## Change a version

- **`editable/`** holds the drawings. They open in the design canvas of Claude, like the files of version 1.
- **`html/`** is made from `editable/`. Do not change it by hand. After a change, run `python3 make_html.py` in this folder.
- **`viewer.js`** draws the pages in `html/` in a browser.

The 3D pictures of versions 5, 6 and 7 use [three.js](https://threejs.org) (MIT license). Its code is already inside the files, so this is only needed after a change to `scenes.js`:

```sh
npm install
npm run build
```
