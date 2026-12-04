# DifflyWiki internals

Notes on how `diffly-wiki.html` works and why. The code comments stay short and point here.

## File layout

In page order:

| Section | What it is |
|---|---|
| `<script id="diffly-vault" type="application/xml">` | The notes and settings, as XML |
| `<style id="wiki-theme">` | All CSS, including the icons (SVG data URIs used as CSS masks) |
| `<script id="wiki-i18n">` | UI strings (`EN_STRINGS`) |
| `<script>` (main) | The wiki itself |
| `<script id="wiki-hooks">` | Everything that talks to the outside: the TW5 compatibility layer and saving |

The vault comes right after `<meta charset>`: the charset tag must stay within the first 1024 bytes of the file, or browsers may guess the encoding wrong.

## The vault

- `<script type="application/xml">` content is raw text to the HTML parser, so it survives `outerHTML` byte for byte. The page parses it with `DOMParser` as XML.
- **Untouched copy.** On load (`DOMContentLoaded`, so the whole page is parsed) the page clones `document.documentElement` into `pristineRoot`. Saving builds the file from that copy with a fresh vault, so nothing added while the page runs (list items, rendered notes, inline styles, the tab title, host strings) ever reaches the file.
- **Canonical form.** Loading and saving again gives the identical string:
  - notes are written sorted by title, then id, comparing code points (not `localeCompare`), so every browser and locale writes the same order;
  - note content is trimmed on load and on save;
  - settings given in the page address (`#start=setup&locked=true`) apply to that visit only: one that isn't changed afterwards is saved with its value from the file;
  - settings are `<vault>` attributes in the fixed `SETTINGS` order, written only when they differ from the default, so a wiki with default settings has just `<vault version="1">`. Each setting has a default and its allowed values or a check; a missing or invalid value is the default.
- **CDATA.** Note content is written as CDATA, so HTML and Markdown stay readable in the file. Some sequences are split across two CDATA sections:
  - the CDATA end marker (`]]` followed by `>`), which would end the section;
  - `</script` and `<!--`, which the HTML parser would act on inside the vault `<script>`, CDATA or not;
  - `</vault`, so tools that cut the vault out by its lines (from `<vault ` to `</vault>`) never stop inside a note.

  Characters XML 1.0 can't hold are dropped, and `\r` in attributes is written as `&#13;`.
- **Hand-written notes** (an editor, xmlstarlet …) may lack parts. A missing or repeated `id` gets a new one, a missing `updated` is now, a missing title is "Untitled", missing content is empty. The next save writes them out complete.
- **Ids** of new notes: `zzz_<seconds since 1970>_<5 random characters from 0-9a-z>`. Dates are ISO 8601 UTC.

## The file is also XML

So XML tools can read and edit it (commands and pitfalls: [xml-cli.md](xml-cli.md)):

- empty tags are written `<meta ... />`. `outerHTML` drops the slash, so the exporter puts it back outside scripts and styles;
- CSS and JavaScript are wrapped in `/*<![CDATA[*/ … /*]]>*/` and `//<![CDATA[ … //]]>`, which browsers read as comments. The JavaScript never contains the CDATA end marker itself (it writes `]]\x3E`);
- elements filled at runtime contain a `·` instead of nothing. XML tools would write an empty element as `<div/>`, which HTML reads as an opening tag, so the rest of the page would end up inside it;
- the file ends with a newline after `</html>`, as XML tools write it. The HTML parser moves that newline into `<body>`, so the exporter resets the end of the body to one fixed form.

## Strings

- `EN_STRINGS` holds every UI string. `{name}` marks a value filled in at runtime.
- A host page can set `window.STRINGS` before the wiki loads: its entries win, missing ones come from `EN_STRINGS`.
- HTML elements carry `data-l10n`, `data-l10n-html`, `data-l10n-title` or `data-l10n-placeholder`. They're filled after the untouched copy is taken, so the file keeps only the keys.
- Translating and theming: [customisation.md](customisation.md).

## Saving

Save tries the savers in `SAVERS`, in order. Each answers:

- `'ok'`: saved;
- `'stop'`: nothing saved, on purpose (dialog closed, permission refused); no message;
- `'pass'`: doesn't apply to this page, so the next saver is tried;
- or it throws: saving failed, the error is shown and the changes stay unsaved.

When every saver passes, the page is downloaded.

1. **Tiddloid** (Android): the app injects `window.twi`; `twi.saveWiki(html)` writes the opened file in place. It reports nothing back, so a call counts as saved.
2. **Custom saver** (TiddlyStow v1): TiddlyWiki's hook `$tw.customSaver.save(text, method, callback)`, looked up on the page and on its parent frame. TiddlyStow v1 sets it, then writes the wiki into its own window with `document.write`, so the window (and `$tw`) stays.
3. **The wiki's own file** (File System Access API: Chrome, Edge, Opera desktop; `file://` pages only):
   - the first Save shows an **Open** dialog to choose the wiki's own file; later saves write straight into it;
   - an Open dialog, not a Save dialog: the Save dialog opens in some default folder (a new copy there is easy to make by mistake), and Chrome empties a chosen existing file at once, before anything is written;
   - whichever file is chosen is overwritten: choosing the right one is up to the user;
   - the choice is remembered per page address in IndexedDB, so after a browser restart the browser only asks once to allow editing the file again;
   - write permission needs a recent click. When the time spent in the dialog makes the browser refuse to ask, the page says to click Save once more, and that click finishes the save.
4. **HTTP PUT** (TiddlyStow v2, WebDAV servers, `scripts/serve.py`), like TiddlyWiki's PUT saver: on the first Save the page sends `OPTIONS` to its own address. If the answer has a `dav` header, Save sends the page there with `PUT`; the answer is remembered.

JSON export goes through Tiddloid's `twi.saveDownload` when present (Tiddloid can't take blob downloads), else it's a download.

## TW5 compatibility (Tiddloid)

Tiddloid opens TiddlyWiki files and drives them through TiddlyWiki 5 globals.

- **Detection:** a page counts as a wiki if it defines `version.title`. It must not define `version.major`, which would mean TiddlyWiki Classic.
- **What the minimal `$tw` answers:**
  - `$tw.wiki.getTiddlerText()` for the toolbar: the site title and subtitle (the index note's title and text) and the page colour;
  - `$tw.saverHandler.isDirty()` and `.saveWiki()`;
  - `makeWidget(...)` with a widget that receives `tm-new-tiddler` (shared text becomes a note) and `tm-import-tiddlers` (shared files);
  - `deserializeTiddlers()` for TW5 JSON, `.tid` and plain text (binary files are skipped);
  - `$tw.Story` for links between windows.
- **The plugin:** Tiddloid imports its own `$:/` plugin tiddler on every load. System tiddlers (`$:/…`) are never imported as notes, and that import is reported only if something was really imported.
- **TiddlyStow v1** may have set `$tw` first, so the layer extends an existing `$tw` instead of replacing it.

## Tests

See [tests.md](tests.md).
