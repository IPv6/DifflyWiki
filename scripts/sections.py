#!/usr/bin/env python3
r"""Extract or replace the theme (CSS) or the UI strings (JavaScript) of a DifflyWiki file.

Both are sections in the page's <head>, wrapped in CDATA so the file stays valid XML:
  theme    <style id="wiki_theme">/*<![CDATA[*/ ... /*]]>*/</style>
  strings  <script id="wiki_i18n">//<![CDATA[ ... //]]></script>
Extract writes the code between the wrapper lines; replace puts it back, leaving the
rest of the file byte for byte as it was. Python 3.8+, standard library only.

Usage:
  python3 scripts/sections.py extract WIKI.html theme|strings [OUT]   (default OUT: stdout)
  python3 scripts/sections.py replace WIKI.html theme|strings IN

Examples:
  # take the theme out, edit it, put it back
  python3 scripts/sections.py extract diffly-wiki.html theme theme.css
  python3 scripts/sections.py replace diffly-wiki.html theme theme.css

  # give another wiki the same translation
  python3 scripts/sections.py extract translated-wiki.html strings strings.js
  python3 scripts/sections.py replace other-wiki.html strings strings.js

Before writing, replace checks that the new code can't break the page:
  - no "]]>" (it would end the CDATA section, and the file would no longer be XML)
  - no "</style" in the theme or "</script" / "<!--" in the strings (the browser would
    end or misread the section there, whatever the CDATA says)
  - the strings still define EN_STRINGS, which the wiki reads its texts from
  - the whole file still parses as XML
If a check fails, the file is left unchanged.

Without Python, from the command line only (xmllint + sed; macOS sed shown, on Linux
use "sed -i" without the ''):
  # extract: sed drops the first and last line, which belong to the CDATA wrapper
  xmllint --xpath 'string(//style[@id="wiki_theme"])' diffly-wiki.html | sed '1d;$d' > theme.css
  xmllint --xpath 'string(//script[@id="wiki_i18n"])' diffly-wiki.html | sed '1d;$d' > strings.js

  # replace: keeps the section's first and last line, swaps everything in between
  sed -i '' -e '/^<style id="wiki_theme">/,/^\/\*\]\]>\*\/<\/style>$/{' -e '/^<style id="wiki_theme">/r theme.css' \
    -e '/^<style id="wiki_theme">/b' -e '/^\/\*\]\]>\*\/<\/style>$/b' -e d -e '}' diffly-wiki.html
  sed -i '' -e '/^<script id="wiki_i18n">/,/^\/\/\]\]><\/script>$/{' -e '/^<script id="wiki_i18n">/r strings.js' \
    -e '/^<script id="wiki_i18n">/b' -e '/^\/\/\]\]><\/script>$/b' -e d -e '}' diffly-wiki.html

Warning: this way has none of the checks above. Code containing "]]>", "</style",
"</script" or "<!--" breaks the page or the XML, and nothing stops it. Keep a copy.
Don't use xmlstarlet for these sections: it escapes <, > and & in what it prints and
writes, even inside CDATA ("a > b" becomes "a &gt; b"), which breaks CSS and JavaScript.
"""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SECTIONS = {
    'theme': (r'<style id="wiki_theme">/\*<!\[CDATA\[\*/\n', r'\n/\*\]\]>\*/</style>', ['</style']),
    'strings': (r'<script id="wiki_i18n">//<!\[CDATA\[\n', r'\n//\]\]></script>', ['</script', '<!--']),
}


def find(page, name):
    """The section's code as a match; group 2 is the code between the wrapper lines."""
    start, end, _ = SECTIONS[name]
    found = list(re.finditer('(' + start + ')(.*?)(' + end + ')', page, re.S))
    if len(found) != 1:
        sys.exit(f'{name}: expected one section, found {len(found)} (is this a DifflyWiki file?)')
    return found[0]


def check(name, code, page):
    problems = [f'contains "{bad}"' for bad in [']]>'] + SECTIONS[name][2] if bad.lower() in code.lower()]
    if name == 'strings' and 'EN_STRINGS' not in code:
        problems.append('does not define EN_STRINGS')
    if not problems:
        try:
            ET.fromstring(page)
        except ET.ParseError as e:
            problems.append(f'the file would not be valid XML: {e}')
    if problems:
        sys.exit(f'{name}: not replaced, the new code ' + '; '.join(problems))


def main(args):
    if len(args) not in (3, 4) or args[0] not in ('extract', 'replace') or args[2] not in SECTIONS \
            or (args[0] == 'replace' and len(args) != 4):
        sys.exit(__doc__.strip())
    action, wiki, name = args[:3]
    # bytes in and out, so line endings and everything else stay exactly as they are
    page = Path(wiki).read_bytes().decode('utf-8')
    m = find(page, name)
    if action == 'extract':
        code = m.group(2) + '\n'
        if len(args) == 4:
            Path(args[3]).write_bytes(code.encode('utf-8'))
        else:
            sys.stdout.write(code)
        return
    code = Path(args[3]).read_bytes().decode('utf-8')
    code = code[:-1] if code.endswith('\n') else code  # the closing wrapper line starts after it
    new_page = page[:m.start(2)] + code + page[m.end(2):]
    check(name, code, new_page)
    if new_page != page:
        tmp = Path(wiki + '.tmp')  # written whole first, so an interrupted run can't leave half a wiki
        tmp.write_bytes(new_page.encode('utf-8'))
        tmp.replace(wiki)
    print(f'{name}: {"replaced" if new_page != page else "unchanged"} in {wiki}', file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1:])
