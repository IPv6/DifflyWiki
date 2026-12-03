# Using the wiki from the command line

The wiki file is also well-formed XML, so popular XML tools can read and change notes directly, without a browser.
For example, a script or service can write periodic summaries straight into `diffly-wiki.html`, out of the box.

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

The page's theme and UI strings can be swapped from the command line too: see [customisation.md](customisation.md).
How the file stays valid XML is described in [internals.md](internals.md#the-file-is-also-xml).
