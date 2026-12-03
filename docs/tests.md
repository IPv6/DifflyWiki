# Tests

[scripts/unit-tests.py](../scripts/unit-tests.py) (Python 3.8+, no dependencies) runs basic tests of the main features.

```
python3 scripts/unit-tests.py             # tests diffly-wiki.html next to the scripts folder
python3 scripts/unit-tests.py -v my.html  # another wiki file, one line per test
```

## What it checks

* In headless Chrome and Firefox, on a temporary copy of the wiki: notes, Markdown, WikiLinks, tags, sorting, settings, strings, the tab title, saving (download, Tiddloid, TiddlyStow v1, the wiki's own file, WebDAV / TiddlyStow v2), JSON import/export, and that an unchanged save gives a byte-identical file
* The file as XML: with Python's own parser, xmllint and xmlstarlet (an xmlstarlet edit must keep the page working)
* The scripts: `tw2json.py`, `sections.py` and `serve.py`

The wiki file itself is never changed.

## Requirements

* Chrome or Chromium, and Firefox: missing browsers and tools are listed at the start, and their tests are skipped
* Made on macOS, should work on Linux. On Windows it is untested, and Firefox's helper processes may stay running after the tests
