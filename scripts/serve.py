#!/usr/bin/env python3
"""Serve a folder of wikis on this computer so Save writes straight into the files.

Open a wiki through this server instead of as a file, and its Save button sends the page
back with an HTTP PUT, which this server writes into the same file (the way WebDAV
servers and TiddlyStow v2 work). Works in every browser. Python 3.8+, standard library only.

Usage:
  python3 scripts/serve.py [FOLDER] [--port PORT] [--backups]
    FOLDER     folder with the wiki files (default: the current folder)
    --port     port to listen on (default: 8000; 0 picks a free one)
    --backups  before each save, keep the previous version in FOLDER/backups/
               as NAME-YYYYMMDD-HHMMSS.html

Example:
  python3 scripts/serve.py ~/notes --backups
  # then open http://127.0.0.1:8000/diffly-wiki.html and use Save as usual; Ctrl+C stops

Safety:
  - listens on 127.0.0.1 only, so other computers can't reach it
  - saves only into .html/.htm files that already exist inside FOLDER, and never
    creates new files
  - refuses saves sent from other web pages (Origin check) and requests that don't
    address this server by its local name (Host check, against DNS rebinding)
"""
import argparse
import http.server
import sys
import time
from pathlib import Path

MAX_SIZE = 100 * 1024 * 1024  # a wiki bigger than 100 MB is more likely a mistake


def make_handler(folder, backups):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(folder), **kwargs)

        def end_headers(self):
            self.send_header('Cache-Control', 'no-store')  # a reload always shows the saved file
            super().end_headers()

        def local_host(self):
            port = self.server.server_address[1]
            return self.headers.get('Host', '') in (f'127.0.0.1:{port}', f'localhost:{port}')

        def refuse(self, code, why):
            self.send_response(code, why)
            self.send_header('Content-Length', '0')
            self.end_headers()
            self.log_message('%s refused: %s', self.command, why)

        def do_GET(self):
            if not self.local_host():
                return self.refuse(403, 'unknown Host')
            super().do_GET()

        def do_HEAD(self):
            if not self.local_host():
                return self.refuse(403, 'unknown Host')
            super().do_HEAD()

        def do_OPTIONS(self):
            # The wiki looks for a "dav" header here before it saves by PUT
            self.send_response(200)
            self.send_header('dav', '1')
            self.send_header('Allow', 'OPTIONS, GET, HEAD, PUT')
            self.send_header('Content-Length', '0')
            self.end_headers()

        def do_PUT(self):
            if not self.local_host():
                return self.refuse(403, 'unknown Host')
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers['Host']:
                return self.refuse(403, 'save from another site')
            target = Path(self.translate_path(self.path)).resolve()
            if folder not in target.parents or target.suffix.lower() not in ('.html', '.htm'):
                return self.refuse(403, 'not a wiki file in the served folder')
            if not target.is_file():
                return self.refuse(404, 'no such file (new files are not created)')
            size = int(self.headers.get('Content-Length') or 0)
            if not 0 < size <= MAX_SIZE:
                return self.refuse(413, 'empty or too large')
            body = self.rfile.read(size)
            if backups:
                stamp = time.strftime('%Y%m%d-%H%M%S')
                backup_dir = folder / 'backups'
                backup_dir.mkdir(exist_ok=True)
                (backup_dir / f'{target.stem}-{stamp}{target.suffix}').write_bytes(target.read_bytes())
            tmp = target.with_name(target.name + '.tmp')  # written whole first, then swapped in
            tmp.write_bytes(body)
            tmp.replace(target)
            self.send_response(200)
            self.send_header('Content-Length', '0')
            self.end_headers()
            self.log_message('saved %s (%d bytes)', target.name, size)

    return Handler


def main():
    parser = argparse.ArgumentParser(description='Serve wikis so Save writes into the files.')
    parser.add_argument('folder', nargs='?', default='.')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--backups', action='store_true')
    args = parser.parse_args()
    folder = Path(args.folder).resolve()
    if not folder.is_dir():
        sys.exit(f'not a folder: {folder}')
    server = http.server.ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(folder, args.backups))
    port = server.server_address[1]
    print(f'Serving {folder} on http://127.0.0.1:{port}/' + ('  (backups in backups/)' if args.backups else ''), flush=True)
    for wiki in sorted(folder.glob('*.htm*')):
        print(f'  http://127.0.0.1:{port}/{wiki.name}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('stopped')


if __name__ == '__main__':
    main()
