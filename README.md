# DifflyWiki

A tiny, git-diff-friendly single-file wiki - an empty wiki is less then 60 KB.

## Why

* Git-diff-friendly file format
  * Notes are stored at the beginning of the file; saving without changes gives a byte-identical file
  * Saving preserves note formatting and keeps notes sorted alphabetically (A-Z by title, then by id)
* Single, self-contained HTML file in vanilla JS with no external imports
* Bare-bones functionality: notes (title, content, update date), recent notes, visit history, search (title and content), tag filter
* Bare-bones tag support: tags are auto-discovered from note content
* Basic import/export in TiddlyWiki 5 JSON format
* Very slim - the HTML file is basically just your wiki content plus a minimum of vanilla JS

## Tradeoffs
* Saving in place needs Chrome/Edge or a small helper (see Saving); otherwise Save downloads a copy
* Basic Markdown only
* Basic set of settings
* Default theme only (TiddlyWiki 5-like)
* No plugins or add-ons - hack the source if needed

## Getting started

* Download the [empty wiki](diffly-wiki.html) file and open it in any browser, or work with it from the command line using XML tools like xmlstarlet

## Saving

Save writes the wiki back into its own file when it can, and downloads a copy otherwise:
* Chrome, Edge, Opera (desktop), wiki opened from disk: the first Save shows an Open dialog; choose the wiki file itself, and later saves go straight into it. After a browser restart, the browser asks once to allow editing the file again
* Otherwise - for example Firefox or Safari opening the file directly - Save downloads a copy
* Also works with [TiddlyStow](https://btheado.github.io/tiddlystow/v2), [Tiddloid](https://github.com/donmor/Tiddloid) and WebDAV servers (see below)
* Small helper for any browser: run [scripts/serve.py](scripts/serve.py) (Python 3, no dependencies) on the wiki's folder and open the wiki through it; Save then writes into the file, optionally keeping backups. See its header for usage

## More details

* Visit history for fast navigation (instead of a TiddlyWiki-style story river)
* New notes: customizable title format
* Markdown: basic support for formatting, links, fenced code blocks and inline HTML
* WikiLinks: `[[Title]]` links by title by default; `[[id=...]]` links by note id, which can be handy for hand-written documentation. Clicking a link to a missing note creates it
* Tags: filter the note list by tags (always sorted A-Z); the selected filter is saved in the file
* Tags: tag-like words inside code and links are not counted as tags
* Index note: the note with the fixed id `.index`; it opens at start (unless the page address ends with `#id=...` of an existing note, which then opens instead) and is recreated if missing
* Internals: unlike TiddlyWiki 5 and FeatherWiki (which store content as a JSON string), DifflyWiki uses an XML vault inside XHTML file
  * The wiki HTML file is also well-formed XML (XHTML-style), and saving keeps it that way
  * Note content is wrapped in CDATA when saved, so file source stays readable (no escaped entities)
  * In some ways it resembles TiddlyWiki Classic, with improvements
* Internals: all UI strings are collected in one table (`<script id="wiki-i18n">` in the head) for easy localization
* Internals: the page style (including icons) is in `<style id="wiki-theme">` in the head for theming
* Internals: everything that talks to the outside of the page (the TiddlyWiki 5 compatibility layer for Tiddloid and TiddlyStow, and all ways of saving) is in its own `<script id="wiki-hooks">` at the end of the page
* Works with [TiddlyStow v1](https://btheado.github.io/tiddlystow/) and [TiddlyStow v2](https://btheado.github.io/tiddlystow/v2)
  * Tested with v1: in-place save (open the wiki file there; Save writes straight back into that file)
  * v1 requires a browser with the File System Access API, e.g. Chrome, Edge
  * Tested with v2: in-place save. Save sends an HTTP PUT to the wiki's own URL, like TiddlyWiki's PUT saver (so WebDAV servers work too)
* Works in [Tiddloid](https://github.com/donmor/Tiddloid) (Android)
  * Tested with v2.5.4: in-place save, exit warning, share-to-wiki
  * Reports the Index note's title and content as the wiki name and description

---

## Side benefits of XML

The wiki file is also well-formed XML, which makes editing from the command line possible: popular XML tools can read and change notes directly, without a browser.
For example, a script or service can write periodic summaries straight into diffly-wiki.html, out of the box.

```
# xmllint: read only; comes with macOS and most Linux distros
# list titles / print one note
xmllint --xpath '//note/title/text()' diffly-wiki.html
xmllint --xpath 'string(//note[title="Index"]/content)' diffly-wiki.html

# xmlstarlet: read and edit
# -L edits the file in place, -O skips the <?xml?> line, -P keeps the file's layout
xmlstarlet sel -t -m '//note' -v 'title' -n diffly-wiki.html
xmlstarlet ed -L -O -P -d '//note[title="Old note"]' diffly-wiki.html
xmlstarlet ed -L -O -P -u '//note[title="Index"]/title' -v 'Home' diffly-wiki.html
xmlstarlet ed -L -O -P -s '//vault' -t elem -n note \
  -s '//vault/note[last()]' -t elem -n title -v 'From CLI' \
  -s '//vault/note[last()]' -t elem -n content -v 'Some text #cli' diffly-wiki.html

# yq (mikefarah/yq): read only, with JSON or YAML output; don't write with it (see below)
# [...] | flatten: yq returns a single note as an object and several as a list
yq -p xml -oy '[.html.head.script.vault.note] | flatten | .[].title' diffly-wiki.html
yq -p xml -oy '[.html.head.script.vault.note] | flatten | .[] | select(.title == "Index") | .content' diffly-wiki.html
yq -p xml -oj '[.html.head.script.vault.note] | flatten | map({"id": .["+@id"], "title": .title})' diffly-wiki.html
```

* A new note needs only `<title>` and `<content>`; a missing `id` or `updated` is filled in when the wiki is opened, and a missing title becomes "Untitled"
* Order and layout don't matter: the next Save in the browser writes the file back in its usual sorted form
* xmlstarlet: always pass `-P`. Without it the whole page is re-indented, and the indentation stays in the file after browser saves
* xmlstarlet: a `&` in a `-v` value must be written as `&amp;`
* yq: read-only. When writing XML, it drops the CDATA around the page's script and style, so the page stops working
* Don't reformat the file with `xmllint --format` or `xmlstarlet fo`

### Theme and strings sections

The page style (`wiki-theme`) and the UI strings (`wiki-i18n`) are separate sections in the head, so they can be swapped from the command line, for example to apply a theme or a translation to an existing wiki.
[scripts/sections.py](scripts/sections.py) (Python 3, no dependencies) extracts them and puts them back, refusing code that would break the page.
Its header has usage examples, and also a command-line-only way (xmllint + sed) without those checks.

A host page can set its own `window.STRINGS` before the wiki loads, and missing entries fall back to English.

## Moving notes from an old TiddlyWiki

[scripts/tw2json.py](scripts/tw2json.py) (Python 3, no dependencies) extracts notes from a TiddlyWiki Classic or TiddlyWiki 5 HTML file into TiddlyWiki 5 JSON:

```
python3 scripts/tw2json.py old-wiki.html
```

## Tests

[scripts/unit-tests.py](scripts/unit-tests.py) (Python 3.8+, no dependencies) runs basic tests of the main features: it opens a temporary copy of the wiki in headless Chrome and Firefox and checks notes, Markdown, WikiLinks, tags, sorting, settings, saving (download, Tiddloid, TiddlyStow v1 and v2 / WebDAV), JSON import/export and byte-identical export. It also checks the file with xmllint and xmlstarlet and tests `tw2json.py`, `sections.py` and `serve.py`. Missing browsers and tools are listed at the start and their tests are skipped. Made on macOS, should work on Linux; on Windows it is untested, and Firefox's helper processes may stay running after the tests.

```
python3 scripts/unit-tests.py             # tests diffly-wiki.html next to the scripts folder
python3 scripts/unit-tests.py -v my.html  # another wiki file, one line per test
```

## Inspired by
* Teddy Wiki Lite from https://github.com/crystal-world-project/crystal-world
* TiddlyWiki: https://github.com/TiddlyWiki/TiddlyWiki5 [discussion](https://talk.tiddlywiki.org/t/a-slim-wiki-inspired-by-tiddlywiki/15994)

## License
This project is licensed under the MIT License - see the LICENSE file for details.