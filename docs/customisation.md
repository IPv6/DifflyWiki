# Themes, translations and options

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

## Options

Options are attributes of the `<vault>` element at the top of the file. Only values that differ from the default are written, so a wiki with default options has just `<vault version="1">`. A missing or invalid value is the default.

| Option | Values | Default | Set in |
|---|---|---|---|
| `sort` | `title-AZ`, `title-ZA`, `date-RO`, `date-OR`, `id-AZ` | `date-RO` | Settings |
| `showTags` | `true`, `false` | `true` | Settings |
| `showSearch` | `true`, `false` | `true` | Settings |
| `visitsCap` | 1 to 100 | `20` | Settings |
| `visitsPlace` | `below`, `above` | `below` | Settings |
| `newTitle` | title format with `{YYYY}` `{MM}` `{DD}` `{H}` `{M}` `{S}` | `{YYYY}-{MM}-{DD} Untitled` | Settings |
| `dateFormat` | same placeholders; empty is the browser's format | empty | Settings |
| `filterTags` | toggled tags, space-separated | empty | the tag list |
| `locked` | `true`, `false` | `false` | the file or the address |
| `start` | a note id: the note shown first (if it exists) | `.index` | the file or the address |

### Options in the page address

Any option can also be given in the page address, after `#`, as `name=value` pairs joined with `&`:

```
diffly-wiki.html#start=setup
diffly-wiki.html#start=setup&locked=true&sort=title-AZ
```

They apply to that visit only. Saving keeps the file's own values, unless the option was changed in Settings afterwards. Unknown names and invalid values are ignored. Values are URL-encoded, so a note id with spaces or `&` is written with `%20` or `%26`.

### Locked: a read-only wiki

With `locked="true"` the wiki is for reading only, for example as embedded or shipped documentation:

* the +, settings and Save controls and the note's edit and delete icons are hidden
* notes can't be created, edited, deleted or imported, and links to missing notes do nothing
* reading works as usual: the note list, search, tags, links, visits and Close

`locked` isn't in the Settings panel. Give it in a link (`#locked=true`, as above), or set or remove it in the file, by hand or from the command line:

```
xmlstarlet ed -L -O -P -i '//vault' -t attr -n locked -v true diffly-wiki.html   # lock
xmlstarlet ed -L -O -P -d '//vault/@locked' diffly-wiki.html                     # unlock
```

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
