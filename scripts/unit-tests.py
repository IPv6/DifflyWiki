#!/usr/bin/env python3
"""Basic tests of DifflyWiki's main features. Plain Python 3.8+, standard library only.

Runs the wiki in headless Chrome and, if installed, headless Firefox: a test script is
added to a temporary copy of the page, exercises the wiki from inside it and reports
back. Also checks the file with xmllint and xmlstarlet (if installed) and tests
scripts/tw2json.py. Missing browsers and tools are reported and their tests skipped.
The wiki file itself is never changed.

Usage: python3 scripts/unit-tests.py [-v] [path/to/diffly-wiki.html]
"""
import html
import http.server
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIKI = HERE.parent / 'diffly-wiki.html'
TW2JSON = HERE / 'tw2json.py'
SECTIONS = HERE / 'sections.py'
SERVE = HERE / 'serve.py'
for arg in sys.argv[1:]:
    if arg.endswith(('.html', '.htm')):
        WIKI = Path(arg).resolve()
        sys.argv.remove(arg)
SRC = WIKI.read_text(encoding='utf-8')


# === TOOLS ===

def find(*candidates):
    for c in candidates:
        path = c if os.path.isabs(c) and os.access(c, os.X_OK) else shutil.which(c)
        if path:
            return path
    return None

WINDOWS = os.name == 'nt'
if WINDOWS:
    os.environ['MSYS2_ARG_CONV_EXCL'] = '*'  # stop MSYS2 xmllint/xmlstarlet from mangling XPath args like //style
    os.environ['MSYS'] = 'noglob'  # stop MSYS2 from globbing * or [@id=...] when called from native Windows Python
CHROME = find('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
              '/Applications/Chromium.app/Contents/MacOS/Chromium',
              r'C:\Program Files\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
              'google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome')
FIREFOX = find('/Applications/Firefox.app/Contents/MacOS/firefox',
               r'C:\Program Files\Mozilla Firefox\firefox.exe',
               r'C:\Program Files (x86)\Mozilla Firefox\firefox.exe', 'firefox')
XMLLINT = find('xmllint')
XMLSTARLET = find('xmlstarlet', 'xml')  # some Linux packages call it "xml"


# === RUNNING THE PAGE IN A BROWSER ===
# The probe goes in <head>, runs after the wiki has started, and reports a JSON payload:
# Chrome through a <textarea> in --dump-dom output, Firefox through dump() to stdout.

PRELUDE = r'''
const R = {}, data = {};
const sleep = ms => new Promise(r => setTimeout(r, ms));
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b) || `got ${JSON.stringify(a)}, expected ${JSON.stringify(b)}`;
async function check(name, fn) {
  try { const v = await fn(); R[name] = v === true ? [true, ''] : [false, typeof v === 'string' ? v : JSON.stringify(v)]; }
  catch (e) { R[name] = [false, 'ERR ' + (e && e.stack || e)]; }
}
let lastAlert = null; window.alert = m => { lastAlert = String(m); }; window.confirm = () => true;
let downloads = []; download = (blob, name) => { downloads.push(name); };  // no real downloads
const note = id => db.find(n => n.id === id);
const titles = () => [...document.querySelectorAll('#note-list li')].map(li => li.textContent);
'''

def probe(suite_js):
    return ("<script id=\"diffly-test-probe\">document.addEventListener('DOMContentLoaded', () => setTimeout(async () => {"
            + PRELUDE + suite_js +
            "\nconst out = JSON.stringify({ results: R, data });"
            "const ta = document.createElement('textarea'); ta.id = 'diffly-test-result'; ta.textContent = out;"
            "document.body.appendChild(ta);"
            "if (typeof dump === 'function') dump('DIFFLY-TEST-RESULT ' + out + '\\n');"
            "}, 100));</script>")

def make_page(src, suite_js, head_start=''):
    """The wiki with an optional script at the very start of <head> and the probe before </head>."""
    if head_start:
        src = src.replace('<head>', '<head>' + head_start, 1)
    k = src.index('</head>')
    return src[:k] + probe(suite_js) + src[k:]

def strip_probe(text):
    return re.sub(r'<script id="diffly-test-probe">.*?</script>', '', text, flags=re.S)

def run_chrome(url, tmp):
    out = subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
                          f'--user-data-dir={tmp}/chrome-profile', '--virtual-time-budget=8000', '--dump-dom', url],
                         capture_output=True, text=True, encoding='utf-8', timeout=120).stdout
    m = re.search(r'<textarea id="diffly-test-result">(.*?)</textarea>', out, re.S)
    if not m:
        raise AssertionError('no result from Chrome; page output starts with:\n' + out[:500])
    return json.loads(html.unescape(m.group(1)))

def run_firefox(url, tmp):
    profile = Path(tmp) / 'firefox-profile'
    profile.mkdir(exist_ok=True)
    (profile / 'user.js').write_text('\n'.join(f'user_pref("{k}", {v});' for k, v in {
        'browser.dom.window.dump.enabled': 'true',  # dump() writes to stdout
        'browser.shell.checkDefaultBrowser': 'false',
        'datareporting.policy.dataSubmissionEnabled': 'false',
        'toolkit.telemetry.reportingpolicy.firstRun': 'false',
        'browser.aboutwelcome.enabled': 'false',
    }.items()) + '\n', newline='\n')
    proc = subprocess.Popen([FIREFOX, '--headless', '--no-remote', '--profile', str(profile), url],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                            start_new_session=not WINDOWS)  # own process group, stopped as a whole below
    found = []
    def read():
        for line in proc.stdout:
            if line.startswith('DIFFLY-TEST-RESULT '):
                found.append(line[len('DIFFLY-TEST-RESULT '):])
                return
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(120)
    try:
        if WINDOWS:
            proc.terminate()  # only the main process: Firefox's helper processes may stay running
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait(30)
    proc.stdout.close()
    if not found:
        raise AssertionError('no result from Firefox within 120 s')
    return json.loads(found[0])

class Server:
    """Serves a folder like a WebDAV / TiddlyStow v2 host: OPTIONS answers "dav", PUT writes the file.
    dav=False: a plain web server (no "dav" header); put_status: the answer to PUT."""
    def __init__(self, folder, dav=True, put_status=200):
        self.puts, self.options = [], 0
        server = self
        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(s, *a, **k):
                super().__init__(*a, directory=str(folder), **k)
            def log_message(s, *a):
                pass
            def do_OPTIONS(s):
                server.options += 1
                s.send_response(200)
                if dav:
                    s.send_header('dav', '0')
                s.send_header('Content-Length', '0')
                s.end_headers()
            def do_PUT(s):
                body = s.rfile.read(int(s.headers['Content-Length'])).decode('utf-8')
                server.puts.append(body)
                if put_status == 200:
                    (folder / s.path.lstrip('/')).write_text(body, encoding='utf-8', newline='\n')
                s.send_response(put_status)
                s.send_header('Content-Length', '0')
                s.end_headers()
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
    def close(self):
        self.httpd.shutdown()


# === IN-PAGE TESTS ===

MAIN_SUITE = r'''
data.exportUnchanged = buildExportHtml();   // before anything changes

await check('startup: index note is open', () => eq(currentId, I_ID));
await check('startup: nothing unsaved', () => !hasUnsavedChanges() || 'unsaved right after load');
await check('startup: index card hides delete and close', () =>
  document.getElementById('delete-btn').hidden && document.getElementById('close-btn').hidden || 'visible');
await check('strings: every marked element has its text', () => {
  const bad = [...document.querySelectorAll('[data-l10n],[data-l10n-html]')].filter(e => !e.textContent.trim() || e.textContent === '·');
  return bad.length ? bad.map(e => e.dataset.l10n || e.dataset.l10nHtml) : true;
});
await check('strings: tooltips and placeholders are set', () => {
  const bad = [...document.querySelectorAll('[data-l10n-title]')].filter(e => !e.title)
    .concat([...document.querySelectorAll('[data-l10n-placeholder]')].filter(e => !e.placeholder));
  return bad.length ? bad.map(e => e.id || e.name) : true;
});
await check('strings: English fills every key', () => eq(Object.keys(EN_STRINGS).filter(k => !(k in STRINGS)), []));
await check("tiddloid: version.title is the wiki's own title", () => eq(version.title, pristineRoot.querySelector('title').textContent));
await check('tab title: open note, then the wiki title', () => eq(document.title, t('pageTitle', { note: note(currentId).title, wiki: wikiTitle() })));

resetTags();  // the wiki may have been saved with a tag filter on; the tests need the full list

await check('notes: a new note opens in edit mode with a zz id', () => {
  createNewNote();
  const n = db[0];
  return isEditing && currentId === n.id && /^zz\d{10}_[0-9a-z]{5}$/.test(n.id) && n.content.includes('#draft') || n;
});
const aId = currentId;
await check('notes: editing title and text updates the note', () => {
  titleEl.value = 'Alpha';
  editorEl.value = '# Head\n**bold** *it* `#code` [[Beta]] #alpha';
  saveCurrentNote();
  const n = note(aId);
  return n.title === 'Alpha' && n.content.startsWith('# Head') || n;
});
await check('tab title: follows a renamed note', () => eq(document.title, 'Alpha - ' + wikiTitle()));
await check('notes: Enter in the title ends editing', () => {
  titleEl.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  return !isEditing || 'still editing';
});
await check('notes: unsaved changes turn Save red', () => hasUnsavedChanges() && exportBtn.classList.contains('dirty') || 'not flagged');
await check('markdown: heading, bold, italic, code, tag', () => {
  const h = viewerEl.innerHTML;
  const missing = ['<h1>Head</h1>', '<strong>bold</strong>', '<i>it</i>', '<code>#code</code>', '>#alpha</span>'].filter(w => !h.includes(w));
  return missing.length ? missing : true;
});

await check('wikilinks: [[Title]] creates a missing note and opens it', () => {
  viewerEl.querySelector('.wiki-link').click();
  const n = db.find(x => x.title === 'Beta');
  return n && currentId === n.id || 'Beta not opened';
});
await check('wikilinks: [[id:...]] shows the title, opens or creates by id', () => {
  db.push({ id: 'doc-02', updated: '2026-01-02T00:00:00Z', title: 'Setup', content: "[[id:doc-02]] [[id:doc-99]] [[It's here]] [[id=doc-02]]" });
  loadNote('doc-02');
  const labels = [...viewerEl.querySelectorAll('.wiki-link')].map(l => l.textContent);
  viewerEl.querySelectorAll('.wiki-link')[1].click();
  const created = currentId === 'doc-99' && note('doc-99')?.title === 'doc-99';
  loadNote('doc-02');
  viewerEl.querySelectorAll('.wiki-link')[2].click();
  const apostrophe = note(currentId)?.title === "It's here";
  return eq(labels, ['Setup', 'doc-99', "It's here", 'id=doc-02']) === true && created && apostrophe || { labels, created, apostrophe };
});

await check('tags: code and links are not tags', () => eq(tagsOf('`#a` [[C# b]] [x](https://e.com/#c) #d'), ['#d']));
await check('tags: # after other characters (URLs, words) is not a tag', () =>
  eq(tagsOf('https:a.b.com#u1 https:a.b.com/#u2 https:a.b.com?#u3 C#sharp\n#first (#paren #ok\t#tab'), ['#first', '#ok', '#tab']));
await check('tags: shown the same where markup surrounds them', () => {
  const text = '## #head\n**#bold** * #bullet\n[x](https://e.com/#c)#glued a.com/#url';
  const shown = [...new DOMParser().parseFromString(parseMarkdown(text), 'text/html').querySelectorAll('.wiki-tag')].map(e => e.textContent);
  return eq(shown, tagsOf(text)) === true && eq(shown, ['#head', '#bullet']) === true || { shown, counted: tagsOf(text) };
});
await check('tags: tag list is sorted and filters the note list', () => {
  renderList();
  const cloud = [...tagCloudEl.querySelectorAll('.tag-btn')].map(e => e.textContent);
  toggleTagFilter('#alpha');
  const shown = titles();
  const sorted = cloud.join() === [...cloud].sort(tagOrder).join();
  return sorted && cloud.includes('#alpha') && eq(shown, ['Alpha']) === true && settings.filterTags === '#alpha' || { cloud, shown, filter: settings.filterTags };
});
await check('tags: a toggled tag stays until untoggled, even when unused', () => {
  note(aId).content = note(aId).content.replace(' #alpha', '');
  renderList();
  const still = [...tagCloudEl.querySelectorAll('.tag-btn.active')].map(e => e.textContent);
  toggleTagFilter('#alpha');
  const gone = ![...tagCloudEl.querySelectorAll('.tag-btn')].some(e => e.textContent === '#alpha');
  return eq(still, ['#alpha']) === true && gone && settings.filterTags === '' || { still, gone };
});

await check('sort: five orders, ties by id', () => {
  const keepDb = db, keepSort = settings.sort, out = {};
  db = [{ id: 'b2', title: 'b', updated: '2026-01-03T00:00:00Z', content: '' },
        { id: 'a1', title: 'C', updated: '2026-01-01T00:00:00Z', content: '' },
        { id: 'c3', title: 'a', updated: '2026-01-02T00:00:00Z', content: '' }];
  for (const v of ['title-AZ', 'title-ZA', 'date-RO', 'date-OR', 'id-AZ']) { settings.sort = v; out[v] = listOrder().map(n => n.id).join(); }
  db = keepDb; settings.sort = keepSort;
  return eq(out, { 'title-AZ': 'c3,b2,a1', 'title-ZA': 'a1,b2,c3', 'date-RO': 'b2,c3,a1', 'date-OR': 'a1,c3,b2', 'id-AZ': 'a1,b2,c3' });
});
await check('settings: only values that differ from the default are written to <vault>', () => {
  const f = settingsForm().elements, vault = () => buildExportHtml().match(/<vault [^>]*>/)[0];
  const keep = { ...settings };
  Object.keys(SETTINGS).forEach(k => { settings[k] = SETTINGS[k][0]; });
  const defaults = vault();
  fillSettingsForm(); f.sort.value = 'id-AZ'; f.visitsCap.value = '7'; readSettingsForm();
  const changed = vault();
  f.sort.value = SETTINGS.sort[0]; f.visitsCap.value = SETTINGS.visitsCap[0]; readSettingsForm();
  const back = vault();
  Object.assign(settings, keep); fillSettingsForm(); applySettings();
  return defaults === '<vault version="1">' && changed === '<vault version="1" sort="id-AZ" visitsCap="7">'
    && back === defaults || { defaults, changed, back };
});
const vaultOf = xml => { const el = document.createElement('script'); el.textContent = xml; return loadVault(el); };
await check('settings: invalid values fall back to defaults', () => {
  const s = vaultOf('<vault version="1" sort="bogus" visitsCap="999" showTags="maybe"></vault>').settings;
  return eq([s.sort, s.visitsCap, s.showTags], [SETTINGS.sort[0], SETTINGS.visitsCap[0], SETTINGS.showTags[0]]);
});
await check('vault: missing id, date, title, content and repeated ids are filled in', () => {
  const n = vaultOf('<vault version="1"><note><title>T</title></note><note id="x" updated="2026-01-01T00:00:00Z"><content>c</content></note>'
    + '<note id="x"><title>Dup</title></note></vault>').notes;
  return n.length === 3 && /^zz/.test(n[0].id) && n[0].updated && n[0].content === '' && n[1].title === t('untitled') && n[2].id !== 'x' || n;
});
await check('vault: note text survives ]]>, <\/script>, </vault> and <\!--', () => {
  const text = 'a ]]> b <\/script> c\n</vault>\n<\!-- d -->';
  const xml = serializeVault([{ id: 'q', updated: '', title: 'Q & <R>', content: text }], settings);
  const back = vaultOf(xml).notes[0];
  const lines = xml.split('\n').filter(l => l === '</vault>').length;
  return back.content === text && back.title === 'Q & <R>' && !/<\/script/i.test(xml) && lines === 1 || { xml, back };
});
await check('file and JSON export: sorted by exact title (code points), then id', () => {
  const keepDb = db;
  db = [{ id: 'b', title: 'Same', updated: '2026-05-01T00:00:00Z', content: 'b' },
        { id: 'c', title: 'same', updated: '2026-01-01T00:00:00Z', content: 'c' },
        { id: 'a', title: 'Same', updated: '2026-03-01T00:00:00Z', content: 'a' },
        { id: 'd', title: 'apple', updated: '2026-04-01T00:00:00Z', content: 'd' }];
  const fileIds = [...serializeVault(db, settings).matchAll(/<note id="([^"]*)"/g)].map(m => m[1]);
  let json = null; const keepText = downloadText; downloadText = text => { json = text; };
  exportJson();
  downloadText = keepText; db = keepDb;
  const jsonIds = JSON.parse(json).map(x => x.id);
  return eq(fileIds, ['a', 'b', 'd', 'c']) === true && eq(jsonIds, fileIds) === true || { fileIds, jsonIds };  // Same < apple < same
});
await check('json import: replaces by id, adds new ids, skips $:/ tiddlers', () => {
  importJson(JSON.stringify([{ title: 'Imported', text: ' x ', id: aId, modified: '20260101120000000' },
                             { title: 'No id', text: 'y' }, { title: '$:/sys', text: 'z' }]));
  const a = note(aId), added = db.find(n => n.title === 'No id');
  return a.title === 'Imported' && a.content === 'x' && a.updated === '2026-01-01T12:00:00Z' && added && /^zz/.test(added.id)
    && /1\D+1\D+1/.test(lastAlert) || { a, lastAlert };
});

await check('tiddloid: $tw answers title, dirty state, shared text and files', () => {
  const w = $tw.wiki, count = db.length;
  w.makeWidget().children[0].children[0].dispatchEvent({ type: 'tm-new-tiddler', param: { text: 'shared' } });
  const shared = db.length === count + 1 && db[0].content.startsWith('shared #draft');  // through the {sel} template
  const tid = w.deserializeTiddlers('application/x-tiddler', 'title: T1\ntags: x\n\nbody', {});
  const png = w.deserializeTiddlers('image/png', 'xx', { title: 'p' });
  const txt = w.deserializeTiddlers('text/plain', 'hello', { title: 'note.txt' });
  return w.getTiddlerText('$:/SiteTitle') === note(I_ID).title && $tw.saverHandler.isDirty() === hasUnsavedChanges()
    && shared && tid[0].title === 'T1' && tid[0].text === 'body' && png.length === 0 && txt[0].title === 'note'
    && $tw.utils.parseFields('a: 1').a === '1' || { shared, tid, png, txt };
});
await check('tiddloid: "New tiddler" while editing (empty text) turns the selection into a link, like +', () => {
  if (isEditing) toggleEdit();
  db.unshift({ id: 'tl-src', updated: '2026-01-01T00:00:00Z', title: 'TL', content: 'one TWO three' });
  loadNote('tl-src'); toggleEdit(); editorEl.setSelectionRange(4, 7);
  $tw.wiki.makeWidget().children[0].children[0].dispatchEvent({ type: 'tm-new-tiddler', param: { text: '' } });
  const made = db[0], ok = note('tl-src').content === `one [[id:${made.id}]] three` && made.content.startsWith('TWO #draft');
  toggleEdit();
  return ok || { src: note('tl-src').content, made: made.content };
});
await check('tiddloid: Story.navigateTiddler opens by title', () => {
  new $tw.Story().navigateTiddler('Beta');
  return note(currentId)?.title === 'Beta' || currentId;
});

await check('visits: current note left out, stats when nothing else', () => {
  visits = []; loadNote(I_ID);
  const stats = document.querySelectorAll('#visits .stats').length > 0;
  loadNote(aId);
  const shown = [...document.querySelectorAll('#visits .visit')].map(e => e.textContent);
  return stats && eq(shown, [note(I_ID).title]) === true || { stats, shown };
});
await check('close: returns to the previous note', () => { closeNote(); return eq(currentId, I_ID); });
await check('new note: selected text goes into it; in the editor it becomes a link', () => {
  const r = {};
  if (isEditing) toggleEdit();
  db.unshift({ id: 'sel-src', updated: '2026-01-01T00:00:00Z', title: 'Sel source', content: 'alpha PICKME omega' });
  loadNote('sel-src');
  // read mode: a selection in the note view
  const text = [...viewerEl.childNodes].find(n => n.nodeType === 3 && n.data.includes('PICKME'));
  const range = document.createRange(), at = text.data.indexOf('PICKME');
  range.setStart(text, at); range.setEnd(text, at + 6);
  getSelection().removeAllRanges(); getSelection().addRange(range);
  createNewNote();
  r.fromView = db[0].content.startsWith('PICKME #draft') && note('sel-src').content === 'alpha PICKME omega' && isEditing;
  getSelection().removeAllRanges();
  // edit mode: the selection (with spaces around it) moves to the new note and becomes a link
  loadNote('sel-src');
  editorEl.setSelectionRange(5, 13);  // " PICKME "
  createNewNote();
  const made = db[0];
  r.fromEditor = note('sel-src').content === `alpha [[id:${made.id}]] omega` && made.content.startsWith('PICKME #draft')
    && currentId === made.id && isEditing;
  // nothing selected, and a note created by a link: "..."
  editorEl.setSelectionRange(0, 0);
  createNewNote();
  r.noSelection = db[0].content.startsWith('... #draft');
  toggleEdit(); navigateTo('Sel link target');
  r.fromLink = note(currentId).content.startsWith('... #draft for `Sel link target`');
  return Object.values(r).every(Boolean) || r;
});
await check('locked: read-only page without editing controls, notes cannot change', () => {
  const shown = id => $get(id).offsetParent !== null;
  if (isEditing) toggleEdit();
  loadNote(db.find(n => n.id !== I_ID).id);
  settings.locked = 'true'; applySettings();
  const r = {}, count = db.length;
  r.controlsHidden = !shown('edit-btn') && !shown('delete-btn') && !shown('export-btn') && !shown('settings-btn');
  r.closeStays = shown('close-btn');
  toggleEdit(); r.noEditing = !isEditing;
  createNewNote('x'); deleteCurrentNote(); navigateTo('No such note 123'); followWikiLink('id:no-such-id');
  importTiddlers([{ title: 'imported', text: 'x' }], { quiet: true });
  r.notesUnchanged = db.length === count;
  r.neverUnsaved = !hasUnsavedChanges();
  r.written = /<vault [^>]*locked="true"/.test(buildExportHtml());
  settings.locked = 'false'; applySettings();
  r.unlocked = shown('edit-btn') && shown('export-btn');
  return Object.values(r).every(Boolean) || r;
});
await check('buttons: edit and close when reading, done and delete when editing', () => {
  const visible = () => ['edit-btn', 'delete-btn', 'close-btn'].filter(id => $get(id).offsetParent !== null).join();
  if (isEditing) toggleEdit();
  loadNote(aId);
  const r = { reading: visible() };
  toggleEdit(); r.editing = visible(); toggleEdit();
  loadNote(I_ID); r.indexReading = visible();
  toggleEdit(); r.indexEditing = visible(); toggleEdit();
  return eq(r, { reading: 'edit-btn,close-btn', editing: 'edit-btn,delete-btn', indexReading: 'edit-btn', indexEditing: 'edit-btn' }) === true || r;
});
await check('delete: removes the note, opens the index note for reading', () => {
  loadNote(aId); toggleEdit(); deleteCurrentNote();
  return !note(aId) && currentId === I_ID && !isEditing || { currentId, isEditing };
});

await check('save: plain download, then saved and the toast shows', async () => {
  const picker = window.showOpenFilePicker; window.showOpenFilePicker = undefined;  // as in Firefox, Safari
  downloads = []; createNewNote('save me'); await downloadSelf();
  window.showOpenFilePicker = picker;
  return downloads.length === 1 && !hasUnsavedChanges() && !document.getElementById('save-toast').hidden || { downloads, dirty: hasUnsavedChanges() };
});
await check('save: Tiddloid twi bridge receives the page', async () => {
  let got = null; window.twi = { saveWiki: h => { got = h; } };
  createNewNote('twi'); await downloadSelf(); delete window.twi;
  return got === buildExportHtml() && !hasUnsavedChanges() && downloads.length === 1 || 'twi not used';
});
await check('save: TiddlyStow v1 customSaver, success and failure', async () => {
  let got = null;
  $tw.customSaver = { save(text, method, cb) { got = method; setTimeout(() => cb(null), 20); return true; } };
  createNewNote('stow'); downloadSelf();
  const waiting = hasUnsavedChanges();
  await sleep(100);
  const ok = got === 'save' && waiting && !hasUnsavedChanges();
  $tw.customSaver = { save(text, method, cb) { setTimeout(() => cb(new Error('disk full')), 20); return true; } };
  createNewNote('stow 2'); lastAlert = null; downloadSelf();
  await sleep(100);
  const failed = /disk full/.test(lastAlert) && hasUnsavedChanges();
  delete $tw.customSaver;
  return ok && failed && downloads.length === 1 || { got, waiting, lastAlert };
});

await check("save: into the chosen file (File System Access): chosen once, extra click, cancel", async () => {
  const fakeFile = (content, log) => ({
    content, permission: async () => 'granted',
    requestPermission: async function () { return this.permission(); },
    createWritable: async function () { return { write: async text => { log.push(text); this.content = text; }, close: async () => {} }; },
  });
  const picker = window.showOpenFilePicker, ask = window.confirm, r = {};
  let picks = 0, asked = 0, next;
  window.showOpenFilePicker = async () => { picks++; return [next]; };
  window.confirm = () => { asked++; return true; };
  // whatever file is chosen is written, without a question; later saves reuse it without the dialog
  const written = [];
  next = fakeFile('any other content', written);
  saveFileHandle = null; downloads = [];
  createNewNote('file 1'); downloadSelf(); await sleep(50);
  createNewNote('file 2'); downloadSelf(); await sleep(50);
  r.chosenOnce = written.length === 2 && picks === 1 && asked === 0 && next.content === buildExportHtml() && !hasUnsavedChanges();
  // the browser wants a fresh click before it asks for write permission: say so, keep the choice
  const late = [];
  next = fakeFile('', late);
  let fresh = false;
  next.permission = async () => { if (!fresh) throw new DOMException('User activation is required', 'SecurityError'); return 'granted'; };
  saveFileHandle = null; picks = 0; lastAlert = null;
  createNewNote('file 3'); downloadSelf(); await sleep(50);
  const firstClick = late.length === 0 && lastAlert === t('saveClickAgain') && saveFileHandle === next && hasUnsavedChanges();
  fresh = true; lastAlert = null;
  downloadSelf(); await sleep(50);
  r.extraClick = firstClick && late.length === 1 && picks === 1 && lastAlert === null && !hasUnsavedChanges();
  // dialog closed: nothing written, no message
  window.showOpenFilePicker = async () => { throw new DOMException('closed', 'AbortError'); };
  saveFileHandle = null; lastAlert = null;
  createNewNote('file 4'); downloadSelf(); await sleep(50);
  r.cancelled = lastAlert === null && hasUnsavedChanges();
  window.showOpenFilePicker = picker; window.confirm = ask; saveFileHandle = null;
  return Object.values(r).every(Boolean) && downloads.length === 0 || { ...r, downloads };
});

data.exportEdited = buildExportHtml();
'''

HASH_SUITE = r'''
const header = () => buildExportHtml().match(/<vault [^>]*>/)[0];
Object.assign(data, { currentId, sort: settings.sort, locked: isLocked(), unsaved: hasUnsavedChanges(), header: header() });
if (!isLocked()) {  // a setting from the address, then changed in the form: the change is saved
  const f = settingsForm().elements; f.sort.value = 'id-AZ'; readSettingsForm();
  data.headerAfterForm = header();
}
'''

HOST_SUITE = r'''
data.lang = document.documentElement.lang;
data.save = document.getElementById('export-btn').textContent;
data.editTitle = document.getElementById('edit-btn').title;
data.exported = buildExportHtml();
'''

PUT_SUITE = r'''
await sleep(500);  // the OPTIONS request that turns PUT saving on
createNewNote('via put');
data.expected = buildExportHtml();
downloadSelf();
await sleep(800);
data.downloads = downloads.length;
data.dirty = hasUnsavedChanges();
'''

WEBDAV_SUITE = r'''
for (const step of ['first', 'second']) {
  createNewNote(step); downloads = []; lastAlert = null;
  await downloadSelf();
  data[step] = { downloads: downloads.length, dirty: hasUnsavedChanges(), alert: lastAlert };
}
'''

LOCK_SUITE = r'''
data.locked = isLocked();
data.controls = getComputedStyle(document.querySelector('.page-controls')).display;
data.exported = buildExportHtml();
'''

VIEW_SUITE = r'''
data.titles = db.map(n => n.title);
data.exported = buildExportHtml();
'''

def after_vault(text):
    """Everything after the vault: the page itself."""
    return text[text.index('</vault>'):]

def first_other_id(src):
    return next((i for i in re.findall(r'<note id="([^"]*)"', src) if i != '.index'), None)


class BrowserTests:
    """Run by ChromeTests and FirefoxTests below."""
    browse = None  # run_chrome or run_firefox

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='diffly-test-'))
        cls.page = make_page(SRC, MAIN_SUITE)
        cls.result = cls.open(cls.page)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def open(cls, page, name='wiki.html', suffix='', url=None):
        path = cls.tmp / name
        path.write_text(page, encoding='utf-8', newline='\n')
        return cls.browse(url or path.as_uri() + suffix, str(cls.tmp))

    def test_in_page_checks(self):
        for name, (ok, detail) in self.result['results'].items():
            with self.subTest(name):
                self.assertTrue(ok, detail)

    def test_unchanged_export_is_byte_identical(self):
        self.assertEqual(self.result['data']['exportUnchanged'], self.page)

    def test_export_after_edits_is_well_formed_xml(self):
        ET.fromstring(strip_probe(self.result['data']['exportEdited']))

    def test_settings_from_the_page_address(self):
        note_id = first_other_id(SRC)
        if not note_id:
            self.skipTest('the wiki has no note besides the index note')
        header = re.search(r'<vault [^>]*>', SRC).group(0)
        visit = lambda h: self.open(make_page(SRC, HASH_SUITE), 'hash.html', h)['data']
        # start note and sort for this visit only: nothing unsaved, the file keeps its own values
        d = visit(f'#start={note_id}&sort=title-AZ')
        self.assertEqual((d['currentId'], d['sort'], d['unsaved'], d['header']), (note_id, 'title-AZ', False, header))
        self.assertIn('sort="id-AZ"', d['headerAfterForm'], 'a change made in the form is saved')
        self.assertNotIn('start=', d['headerAfterForm'])
        # locked from the address; a missing start note, unknown names and invalid values are ignored
        d = visit('#start=no-such-note&locked=true&bogus=1&sort=sideways&visitsCap=%E0%A4')
        file_sort = (re.search(r'sort="([^"]*)"', header) or [None, 'date-RO'])[1]
        self.assertEqual((d['currentId'], d['locked'], d['sort'], d['header']), ('.index', True, file_sort, header))

    def test_host_strings_fill_and_stay_out_of_the_file(self):
        host = "<script>window.STRINGS = { lang: 'de', export: 'Speichern' };</script>"
        page = make_page(SRC, HOST_SUITE, head_start=host)
        d = self.open(page, 'host.html')['data']
        self.assertEqual((d['lang'], d['save']), ('de', 'Speichern'))
        self.assertTrue(d['editTitle'], 'English fallback missing')
        block = lambda s: re.search(r'<script id="wiki-i18n">.*?</script>', s, re.S).group(0)
        self.assertEqual(block(d['exported']), block(SRC))

    def test_put_saving_like_tiddlystow_v2(self):
        server = Server(self.tmp)
        try:
            (self.tmp / 'put.html').write_text(make_page(SRC, PUT_SUITE), encoding='utf-8', newline='\n')
            d = self.browse(f'http://127.0.0.1:{server.port}/put.html', str(self.tmp))['data']
        finally:
            server.close()
        self.assertEqual(len(server.puts), 1, 'expected one PUT')
        self.assertEqual(server.puts[0], d['expected'])
        self.assertEqual((d['downloads'], d['dirty']), (0, False))

    def test_webdav_passes_without_dav_and_reports_a_failed_put(self):
        for dav, status in ((False, 200), (True, 500)):
            with self.subTest(dav=dav, put_status=status):
                server = Server(self.tmp, dav=dav, put_status=status)
                try:
                    (self.tmp / 'dav.html').write_text(make_page(SRC, WEBDAV_SUITE), encoding='utf-8', newline='\n')
                    d = self.browse(f'http://127.0.0.1:{server.port}/dav.html', str(self.tmp))['data']
                finally:
                    server.close()
                self.assertEqual(server.options, 1, 'WebDAV is checked once, on the first Save')
                for step in ('first', 'second'):
                    if dav:  # failed PUT: error shown, no download, still unsaved
                        self.assertEqual((d[step]['downloads'], d[step]['dirty']), (0, True))
                        self.assertIn('500', d[step]['alert'] or '')
                    else:    # no WebDAV: passes on to a download
                        self.assertEqual(d[step], {'downloads': 1, 'dirty': False, 'alert': None})
                self.assertEqual(len(server.puts), 2 if dav else 0)


@unittest.skipUnless(CHROME, 'Chrome/Chromium not found')
class ChromeTests(BrowserTests, unittest.TestCase):
    browse = staticmethod(run_chrome)


@unittest.skipUnless(FIREFOX, 'Firefox not found')
class FirefoxTests(BrowserTests, unittest.TestCase):
    browse = staticmethod(run_firefox)


class FileTests(unittest.TestCase):
    """The file as XML, with Python's own parser and the command-line tools."""

    def test_file_is_well_formed_xml(self):
        root = ET.fromstring(SRC)
        vault = root.find('./head/script[@id="diffly-vault"]/vault')
        self.assertIsNotNone(vault)
        self.assertTrue(vault.findall('note'))
        for section in ('style', 'script'):
            self.assertIsNotNone(root.find(f"./head/{section}[@id='wiki-{'theme' if section == 'style' else 'i18n'}']"))

    @unittest.skipUnless(XMLLINT, 'xmllint not found')
    def test_xmllint_reads_notes_and_sections(self):
        subprocess.run([XMLLINT, '--noout', str(WIKI)], check=True)
        count = subprocess.run([XMLLINT, '--xpath', 'count(//note)', str(WIKI)], capture_output=True, text=True, encoding='utf-8', check=True).stdout
        self.assertEqual(int(count), len(ET.fromstring(SRC).findall('.//note')))
        css = subprocess.run([XMLLINT, '--xpath', "string(//style[@id = 'wiki-theme'])", str(WIKI)], capture_output=True, text=True, encoding='utf-8', check=True).stdout # spaces around '=' are essential for Windows+MSYS2
        self.assertIn('.icon-btn', css)

    @unittest.skipUnless(XMLSTARLET, 'xmlstarlet not found')
    def test_xmlstarlet_locks_and_unlocks_the_wiki(self):
        with tempfile.TemporaryDirectory(prefix='diffly-test-') as tmp:
            copy = Path(tmp) / 'wiki.html'
            copy.write_text(SRC, encoding='utf-8', newline='\n')
            ed = lambda *args: subprocess.run([XMLSTARLET, 'ed', '-L', '-O', '-P', *args, str(copy)], check=True)
            ed('-i', '//vault', '-t', 'attr', '-n', 'locked', '-v', 'true')  # as in docs/customisation.md
            locked = copy.read_text(encoding='utf-8')
            self.assertIn('locked="true"', locked[:locked.index('</vault>')])
            if CHROME:
                copy.write_text(make_page(locked, LOCK_SUITE), encoding='utf-8', newline='\n')
                d = run_chrome(copy.as_uri(), tmp)['data']
                self.assertEqual((d['locked'], d['controls']), (True, 'none'))
                self.assertIn('locked="true"', d['exported'][:d['exported'].index('</vault>')])
                copy.write_text(locked, encoding='utf-8', newline='\n')
            ed('-d', '//vault/@locked')
            self.assertNotIn('locked=', copy.read_text(encoding='utf-8').split('</vault>')[0])

    @unittest.skipUnless(XMLSTARLET, 'xmlstarlet not found')
    def test_xmlstarlet_edits_keep_the_page_working(self):
        with tempfile.TemporaryDirectory(prefix='diffly-test-') as tmp:
            copy = Path(tmp) / 'wiki.html'
            copy.write_text(SRC, encoding='utf-8', newline='\n')
            ed = lambda *args: subprocess.run([XMLSTARLET, 'ed', '-L', '-O', '-P', *args, str(copy)], check=True)
            ed('-u', '//note[@id = ".index"]/title', '-v', 'Home') # spaces around '=' are essential for Windows+MSYS2
            ed('-s', '//vault', '-t', 'elem', '-n', 'note',
               '-s', '//vault/note[last()]', '-t', 'elem', '-n', 'title', '-v', 'From CLI',
               '-s', '//vault/note[last()]', '-t', 'elem', '-n', 'content', '-v', 'Some text #cli')
            edited = copy.read_text(encoding='utf-8')
            ET.fromstring(edited)
            if not CHROME:
                self.skipTest('Chrome not found: edit checked as XML only')
            page = make_page(edited, VIEW_SUITE)
            copy.write_text(page, encoding='utf-8', newline='\n')
            d = run_chrome(copy.as_uri(), tmp)['data']
            self.assertIn('Home', d['titles'])
            self.assertIn('From CLI', d['titles'])
            # the browser's next save puts the page back exactly as it was
            self.assertEqual(after_vault(strip_probe(d['exported'])), after_vault(SRC))


class SectionsTests(unittest.TestCase):
    """scripts/sections.py: theme and strings out and back in."""

    def sections(self, *args):
        return subprocess.run([sys.executable, str(SECTIONS), *args], capture_output=True, text=True, encoding='utf-8')

    def test_round_trip_and_edit(self):
        with tempfile.TemporaryDirectory(prefix='diffly-test-') as tmp:
            wiki, css, js = Path(tmp) / 'wiki.html', Path(tmp) / 'theme.css', Path(tmp) / 'strings.js'
            wiki.write_text(SRC, encoding='utf-8', newline='\n')
            for name, out in (('theme', css), ('strings', js)):
                self.assertEqual(self.sections('extract', str(wiki), name, str(out)).returncode, 0)
            self.assertIn('.icon-btn', css.read_text(encoding='utf-8'))
            self.assertIn('EN_STRINGS', js.read_text(encoding='utf-8'))
            for name, src in (('theme', css), ('strings', js)):
                self.assertEqual(self.sections('replace', str(wiki), name, str(src)).returncode, 0)
            self.assertEqual(wiki.read_text(encoding='utf-8'), SRC, 'unchanged sections must give the same file')
            js.write_text(re.sub(r"export: '[^']*'", "export: 'Speichern'", js.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
            self.assertEqual(self.sections('replace', str(wiki), 'strings', str(js)).returncode, 0)
            edited = wiki.read_text(encoding='utf-8')
            ET.fromstring(edited)
            self.assertEqual(edited.replace("export: 'Speichern'", ''), re.sub(r"export: '[^']*'", '', SRC, count=1))
            if CHROME:
                wiki.write_text(make_page(edited, "data.save = document.getElementById('export-btn').textContent;"), encoding='utf-8', newline='\n')
                self.assertEqual(run_chrome(wiki.as_uri(), tmp)['data']['save'], 'Speichern')

    def test_unsafe_code_is_refused(self):
        with tempfile.TemporaryDirectory(prefix='diffly-test-') as tmp:
            wiki, bad = Path(tmp) / 'wiki.html', Path(tmp) / 'bad.txt'
            wiki.write_text(SRC, encoding='utf-8', newline='\n')
            for name, code in (('theme', 'a { content: "]]>"; }'), ('theme', '</style><b>'),
                               ('strings', 'const X = 1;'), ('strings', "const EN_STRINGS = {}; '</script>'")):
                with self.subTest(code):
                    bad.write_text(code, encoding='utf-8', newline='\n')
                    r = self.sections('replace', str(wiki), name, str(bad))
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn('not replaced', r.stderr)
            self.assertEqual(wiki.read_text(encoding='utf-8'), SRC)


class ServeTests(unittest.TestCase):
    """scripts/serve.py: saving by PUT into existing wiki files, and what it refuses."""

    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix='diffly-test-'))
        cls.tmp = cls.root / 'site'  # the served folder; outside.html sits next to it
        cls.tmp.mkdir()
        (cls.tmp / 'wiki.html').write_text(make_page(SRC, PUT_SUITE), encoding='utf-8', newline='\n')
        (cls.tmp / 'notes.txt').write_text('not a wiki', encoding='utf-8', newline='\n')
        (cls.root / 'outside.html').write_text('outside', encoding='utf-8', newline='\n')
        cls.proc = subprocess.Popen([sys.executable, str(SERVE), str(cls.tmp), '--port', '0', '--backups'],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        cls.port = int(re.search(r'127\.0\.0\.1:(\d+)/', cls.proc.stdout.readline()).group(1))

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        cls.proc.stdout.close()
        shutil.rmtree(cls.root, ignore_errors=True)

    def request(self, method, path, body=None, headers=None):
        import http.client
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        conn.request(method, path, body=body, headers=headers or {})
        r = conn.getresponse()
        r.read()
        conn.close()
        return r

    def test_serves_and_offers_put(self):
        r = self.request('GET', '/wiki.html')
        self.assertEqual((r.status, r.getheader('Cache-Control')), (200, 'no-store'))
        self.assertIsNotNone(self.request('OPTIONS', '/wiki.html').getheader('dav'))

    def test_refuses_unsafe_saves(self):
        before = (self.tmp / 'wiki.html').read_bytes()
        cases = [('/notes.txt', {}, 403), ('/new.html', {}, 404), ('/../outside.html', {}, 404), ('/%2e%2e/outside.html', {}, 404),
                 ('/wiki.html', {'Origin': 'http://evil.example'}, 403), ('/wiki.html', {'Host': 'evil.example'}, 403)]
        for path, headers, status in cases:
            with self.subTest(path=path, headers=headers):
                self.assertEqual(self.request('PUT', path, b'<html>x</html>', headers).status, status)
        self.assertEqual((self.tmp / 'wiki.html').read_bytes(), before)
        self.assertEqual((self.tmp / 'notes.txt').read_text(), 'not a wiki')
        self.assertEqual((self.root / 'outside.html').read_text(), 'outside')
        self.assertFalse((self.tmp / 'new.html').exists())

    @unittest.skipUnless(CHROME, 'Chrome/Chromium not found')
    def test_wiki_saves_into_the_file(self):
        d = run_chrome(f'http://127.0.0.1:{self.port}/wiki.html', str(self.tmp))['data']
        self.assertEqual((d['downloads'], d['dirty']), (0, False))
        self.assertEqual((self.tmp / 'wiki.html').read_text(encoding='utf-8'), d['expected'])
        self.assertTrue(list((self.tmp / 'backups').glob('wiki-*.html')), 'no backup kept')


class Tw2JsonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('tw2json', TW2JSON)
        cls.tw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.tw)

    def test_classic_and_old_tw5_store(self):
        page = ('<div id="storeArea">\n'
                '<div title="Old &quot;note&quot;" created="200901021530" modified="201002031645" tags="[[my tag]]">\n'
                '<pre>\n  Line &lt;b&gt;html&lt;/b&gt; &amp; "q"  \n\n</pre>\n</div>\n'
                '<div title="Plugin" tags="systemConfig" created="200901021530"><pre>x</pre></div>\n'
                '<div title="$:/config/x"><pre>y</pre></div>\n'
                '<div title="Empty" created="20200101120000000">\n</div>\n</div>')
        out = self.tw.convert(page)
        self.assertEqual([t['title'] for t in out], ['Old "note"', 'Empty'])
        self.assertEqual(out[0]['text'], 'Line <b>html</b> & "q"')
        self.assertEqual((out[0]['created'], out[0]['modified']), ('20090102153000000', '20100203164500000'))
        self.assertEqual(out[1]['text'], '')

    def test_tw5_json_store(self):
        page = ('<script class="tiddlywiki-tiddler-store" type="application/json">'
                '[{"title":"New","text":" a \\u003C b ","created":"20240101120000000"},{"title":"$:/sys","text":"x"}]</script>')
        self.assertEqual(self.tw.convert(page), [{'title': 'New', 'text': 'a < b', 'created': '20240101120000000'}])


if __name__ == '__main__':
    log = lambda text='': print(text, file=sys.stderr)  # same stream as unittest's report
    log(f'Wiki: {WIKI}')
    for name, path, skipped in (('Chrome', CHROME, 'Chrome tests'), ('Firefox', FIREFOX, 'Firefox tests'),
                                ('xmllint', XMLLINT, 'xmllint test'), ('xmlstarlet', XMLSTARLET, 'xmlstarlet test')):
        log(f'{name:10} {path}' if path else f'{name:10} not found: {skipped} skipped')
    if WINDOWS:
        log('Windows: Warning: helper firefox.exe processes may stay running (end them in Task Manager).')
    log()
    unittest.main()
