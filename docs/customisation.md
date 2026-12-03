# Themes and translations

The page style and the UI strings are separate sections in the head of the wiki file:

| Section | What it holds |
|---|---|
| `<style id="wiki-theme">` | All CSS, including the icons (SVG data URIs used as CSS masks) |
| `<script id="wiki-i18n">` | All UI strings, in one table (`EN_STRINGS`) |

## Theme

Edit the CSS in `wiki-theme` directly, or take it out of one wiki and put it into another to give it the same look.
Colours are CSS variables at the top (`:root { --page: …; --card: …; --text: … }`), so a simple recolouring only changes those.

## Translation

Every interface string is in `EN_STRINGS`. `{name}` marks a value filled in at runtime: keep it, but move it anywhere in the sentence.
The HTML itself holds no interface text, so translating `EN_STRINGS` translates the whole page.

A host page (an app or a page that loads the wiki) can also set its own `window.STRINGS` before the wiki loads: its entries win, and missing ones fall back to English. Those strings are never written into the file.

## Swapping sections from the command line

[scripts/sections.py](../scripts/sections.py) (Python 3, no dependencies) extracts either section and puts it back, keeping the CDATA wrapping intact and refusing code that would break the page:

```
python3 scripts/sections.py extract diffly-wiki.html theme theme.css
python3 scripts/sections.py replace diffly-wiki.html theme theme.css
```

Its header has more examples, such as copying a translation from one wiki to another.

### Without Python: xmllint and sed

```
# extract: sed drops the first and last line, which belong to the CDATA wrapper
xmllint --xpath 'string(//style[@id="wiki-theme"])' diffly-wiki.html | sed '1d;$d' > theme.css
xmllint --xpath 'string(//script[@id="wiki-i18n"])' diffly-wiki.html | sed '1d;$d' > strings.js

# replace: keeps the section's first and last line, swaps everything in between
# (macOS sed shown; on Linux use "sed -i" without the '')
sed -i '' -e '/^<style id="wiki-theme">/,/^\/\*\]\]>\*\/<\/style>$/{' -e '/^<style id="wiki-theme">/r theme.css' \
  -e '/^<style id="wiki-theme">/b' -e '/^\/\*\]\]>\*\/<\/style>$/b' -e d -e '}' diffly-wiki.html
sed -i '' -e '/^<script id="wiki-i18n">/,/^\/\/\]\]><\/script>$/{' -e '/^<script id="wiki-i18n">/r strings.js' \
  -e '/^<script id="wiki-i18n">/b' -e '/^\/\/\]\]><\/script>$/b' -e d -e '}' diffly-wiki.html
```

* This way has none of the checks of `sections.py`: code containing `]]>`, `</style`, `</script` or `<!--` breaks the page or the XML, and nothing stops it. Keep a copy
* Don't use xmlstarlet for these sections: it escapes `<`, `>` and `&` in what it prints and writes, even inside CDATA (`a > b` becomes `a &gt; b`), which breaks CSS and JavaScript

More command-line tools for notes: [xml-cli.md](xml-cli.md).
