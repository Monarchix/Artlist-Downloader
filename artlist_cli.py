#!/usr/bin/env python3
"""
artlist - command line control of the Artlist DL userscript running in your Chrome.

    python artlist_cli.py status
    python artlist_cli.py pair
    python artlist_cli.py search music "cinematic piano" --take 10
    python artlist_cli.py download music 614.1460.9203
    python artlist_cli.py get sfx "door slam" --take 3

Every command prints one JSON document on stdout, so it is as easy for a script
or an AI assistant to read as for a person. Progress goes to stderr.
Exit codes: 0 ok, 2 usage, 3 helper not reachable, 4 the command failed.

How it works: the local helper (artlist_helper.py) keeps a queue. This tool puts
a command on it; the script, running inside an artlist.io tab, picks it up, does
the work inside the real page (so it is exactly what the site would do for you),
and posts the result back. Nothing here talks to Artlist directly.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

import artlist_broker

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get('ARTLIST_DL_PORT') or 7842)
DATA_DIR = os.environ.get('ARTLIST_DL_DATA_DIR') or os.path.join(
    os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), '.local', 'share'),
    'ArtlistDL')
TOKEN_FILE = os.path.join(DATA_DIR, 'token')
CACHE_FILE = os.path.join(DATA_DIR, 'cache.json')
CACHE_PER_KIND = 500
KINDS = ('music', 'sfx', 'footage')

EXIT_OK, EXIT_USAGE, EXIT_NO_HELPER, EXIT_FAILED = 0, 2, 3, 4
WAIT_SLICE_S = 25.0


class CliError(Exception):
    def __init__(self, message, code=EXIT_FAILED):
        super().__init__(message)
        self.code = code


# ---- talking to the helper ---------------------------------------------------

def _system32(name):
    """Full path, so a same-named file in the current folder is never run."""
    return os.path.join(os.environ.get('SystemRoot') or r'C:\Windows', 'System32', name)


def read_token():
    try:
        with open(TOKEN_FILE, 'r') as f:
            tok = f.read().strip()
    except OSError:
        tok = ''
    if not tok:
        raise CliError('no token yet: the helper creates it on first start (%s)' % TOKEN_FILE, EXIT_NO_HELPER)
    return tok


# The token must go to the helper and nowhere else. urlopen would honour a system
# proxy, and one whose bypass list ever lost 127.0.0.1 would receive it.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http(method, path, body=None, timeout=35.0):
    """One request to the helper. Returns (status, parsed_json)."""
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (PORT, path), data=data, method=method)
    req.add_header('Authorization', 'Bearer ' + read_token())
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8') or '{}')
        except ValueError:
            return e.code, {'error': 'HTTP %d' % e.code}
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        raise CliError('helper not reachable on 127.0.0.1:%d (%s)' % (PORT, getattr(e, 'reason', e)), EXIT_NO_HELPER)


def start_helper():
    """Launch the helper the same way Windows startup does, then wait for it."""
    launcher = os.path.join(HERE, 'artlist_launcher.vbs')
    if os.name == 'nt' and os.path.isfile(launcher):
        subprocess.Popen([_system32('wscript.exe'), launcher], close_fds=True)
    else:
        subprocess.Popen([sys.executable, os.path.join(HERE, 'artlist_helper.py')],
                         close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def helper_is_old():
    """True when something answers /ping as our helper but has no CLI API (a helper
    started before this feature existed and never restarted)."""
    try:
        with _OPENER.open('http://127.0.0.1:%d/ping' % PORT, timeout=2) as r:
            if r.read() != b'artlist-dl-helper':
                return False
    except (urllib.error.URLError, OSError):
        return False
    # Ask without a token: a helper from before the CLI existed never made one, so
    # asking properly would fail for exactly the case we are trying to detect. It
    # answers 404 (no such route); a current helper answers 401 (token required).
    try:
        _OPENER.open('http://127.0.0.1:%d/cli/status' % PORT, timeout=3)
        return False
    except urllib.error.HTTPError as e:
        return e.code == 404
    except (urllib.error.URLError, OSError):
        return False


def stop_old_helper():
    """Stop the process listening on our port, but only after it proved to be our helper."""
    if os.name != 'nt':
        raise CliError('an old helper is running on port %d: stop it and run this again' % PORT, EXIT_NO_HELPER)
    ps = ("Get-NetTCPConnection -LocalPort %d -State Listen -ErrorAction SilentlyContinue | "
          "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }" % PORT)
    subprocess.run([_system32(r'WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile', '-Command', ps], capture_output=True, timeout=20)
    time.sleep(1)


def ensure_helper():
    try:
        http('GET', '/cli/status', timeout=3)
        return
    except CliError:
        pass
    if helper_is_old():
        note('the running helper is from before the command line existed, restarting it...')
        stop_old_helper()
    else:
        note('helper is not running, starting it...')
    start_helper()
    deadline = time.time() + 12
    while time.time() < deadline:
        time.sleep(0.6)
        try:
            http('GET', '/cli/status', timeout=3)
            return
        except CliError:
            continue
    raise CliError('could not start the helper: run artlist_launcher.vbs and look for errors', EXIT_NO_HELPER)


def note(msg):
    # Titles come from the network: no terminal escape sequences from them.
    print(artlist_broker.clean_text(msg), file=sys.stderr, flush=True)


def run_command(ctype, args, timeout, tab=None):
    """Queue a command, wait for the script to finish it, return its result."""
    ensure_helper()
    status, res = http('POST', '/cli/submit', {'type': ctype, 'args': args, 'tab': tab, 'ttl': min(timeout, 60)})
    if status != 200:
        raise CliError('submit failed: %s' % res.get('error', status))
    cid, deadline, seen_notes = res['id'], time.time() + timeout, 0
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            raise CliError('timed out after %ds waiting for the script (command %s)' % (timeout, cid))
        status, snap = http('GET', '/cli/wait?id=%s&timeout=%d' % (cid, min(WAIT_SLICE_S, remaining)),
                            timeout=WAIT_SLICE_S + 10)
        if status != 200:
            raise CliError('lost track of the command: %s' % snap.get('error', status))
        for n in snap.get('notes', [])[seen_notes:]:
            note('  ' + n)
        seen_notes = len(snap.get('notes', []))
        if snap['status'] == 'done':
            return snap['result']
        if snap['status'] == 'error':
            raise CliError(snap.get('error') or 'command failed')


# ---- result cache (so `download <id>` can find what `search` returned) ---------

def load_cache():
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(kind, raws):
    """Keep the raw objects the script needs to download an id later."""
    cache = load_cache()
    bucket = cache.get(kind) if isinstance(cache.get(kind), dict) else {}
    for raw in raws:
        key = raw_id(kind, raw)
        if key:
            bucket.pop(key, None)   # re-insert so the newest stay at the end
            bucket[key] = raw
    while len(bucket) > CACHE_PER_KIND:
        bucket.pop(next(iter(bucket)))
    cache[kind] = bucket
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = CACHE_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cache, f)
    os.replace(tmp, CACHE_FILE)


def raw_id(kind, raw):
    """The id `search` prints for this raw object (must match the script's)."""
    if kind == 'footage':
        return 'f.%s' % raw['id'] if raw.get('id') is not None else None
    parts = [raw.get('artistId'), raw.get('albumId'), raw.get('songId')]
    parts = [str(p) for p in parts if p is not None]
    return '.'.join(parts) if parts else None


# ---- commands ------------------------------------------------------------------

def cmd_status(a):
    ensure_helper()
    _, st = http('GET', '/cli/status')
    return st


def cmd_pair(a):
    ensure_helper()
    http('POST', '/cli/pair', {})
    note('Pairing is open for 2 minutes. Reload (or open) an artlist.io tab in Chrome.')
    deadline = time.time() + 120
    while time.time() < deadline:
        _, st = http('GET', '/cli/status')
        if st.get('tabs'):
            return {'paired': True, 'tabs': st['tabs']}
        time.sleep(2)
    raise CliError('no tab paired within 2 minutes: is the Artlist DL script (v1.4.0 or newer) '
                   'installed and an artlist.io tab open?')


def cmd_search(a):
    args = {'kind': a.kind, 'query': ' '.join(a.query), 'page': a.page, 'take': a.take,
            'sort': a.sort, 'categories': a.category or []}
    res = run_command('search', args, a.timeout, a.tab)
    raws = res.pop('raw', [])
    remember(a.kind, raws)
    return res


def _raws_for(kind, ids):
    bucket = load_cache().get(kind) or {}
    missing = [i for i in ids if i not in bucket]
    if missing:
        raise CliError('not in the search cache: %s. Run `search` first, then download those ids.'
                       % ', '.join(missing))
    return [bucket[i] for i in ids]


def cmd_download(a):
    args = {'kind': a.kind, 'items': _raws_for(a.kind, a.ids), 'force': a.force,
            'resolution': a.resolution}
    return run_command('download', args, a.timeout, a.tab)


def cmd_get(a):
    """search + download the first N results that are not already downloaded."""
    found = cmd_search(argparse.Namespace(kind=a.kind, query=a.query, page=1, take=max(a.take * 3, 20),
                                          sort=a.sort, category=[], timeout=60, tab=a.tab))
    fresh = [i for i in found['items'] if a.force or not i.get('downloaded')][:a.take]
    if not fresh:
        return {'searched': found['query'], 'downloaded': [], 'note': 'everything found is already downloaded'}
    done = cmd_download(argparse.Namespace(kind=a.kind, ids=[i['id'] for i in fresh], force=a.force,
                                           resolution=a.resolution, timeout=a.timeout, tab=a.tab))
    return {'searched': found['query'], 'picked': [i['id'] for i in fresh], **done}


def cmd_simple(ctype):
    def run(a):
        return run_command(ctype, {}, a.timeout, a.tab)
    return run


def cmd_open(a):
    return run_command('open', {'url': a.url}, a.timeout, a.tab)


def cmd_eval(a):
    code = open(a.file, encoding='utf-8').read() if a.file else a.code
    if not code:
        raise CliError('give the JavaScript as an argument or with --file', EXIT_USAGE)
    return run_command('eval', {'code': code}, a.timeout, a.tab)


def cmd_settings(a):
    if a.action == 'set':
        if a.key is None or a.value is None:
            raise CliError('usage: settings set <key> <value>', EXIT_USAGE)
        try:
            value = json.loads(a.value)
        except ValueError:
            value = a.value
        return run_command('settings-set', {'key': a.key, 'value': value}, a.timeout, a.tab)
    return run_command('settings-get', {'key': a.key}, a.timeout, a.tab)


def cmd_history(a):
    return run_command('history', {'limit': a.limit, 'failed': a.failed}, a.timeout, a.tab)


def cmd_raw(a):
    args = json.loads(a.json) if a.json else {}
    return run_command(a.type, args, a.timeout, a.tab)


# ---- argument parsing ------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(prog='artlist', description=__doc__.split('\n\n')[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--tab', help='send to one specific browser tab (see `status`)')
    p.add_argument('--timeout', type=int, default=None, help='seconds to wait for the script')
    sub = p.add_subparsers(dest='command', required=True)

    def add(name, fn, help_, timeout=60):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(fn=fn, default_timeout=timeout)
        return sp

    add('status', cmd_status, 'helper, connected tabs, download folders')
    add('pair', cmd_pair, 'connect the script to this tool (once)', 130)
    add('ping', cmd_simple('ping'), 'check the script answers; shows its version and page')
    add('page', cmd_simple('page'), 'what the browser tab is showing')

    sp = add('search', cmd_search, 'find music, sound effects or footage')
    sp.add_argument('kind', choices=KINDS)
    sp.add_argument('query', nargs='+')
    sp.add_argument('--page', type=int, default=1)
    sp.add_argument('--take', type=int, default=20, help='results per page (music only; sfx/footage pages are fixed)')
    sp.add_argument('--sort', help='music: STAFF_PICKS|NEWEST|TOP_DOWNLOADS  sfx: STAFF_PICKS|...  footage: 1..')
    sp.add_argument('--category', type=int, action='append', help='category id (repeatable)')

    sp = add('download', cmd_download, 'download items from a previous search by id', 600)
    sp.add_argument('kind', choices=KINDS)
    sp.add_argument('ids', nargs='+')
    sp.add_argument('--force', action='store_true', help='download even if already downloaded')
    sp.add_argument('--resolution', help='footage: 720p, 1080p, ... (default: the script setting)')

    sp = add('get', cmd_get, 'search, then download the first N new results', 600)
    sp.add_argument('kind', choices=KINDS)
    sp.add_argument('query', nargs='+')
    sp.add_argument('--take', type=int, default=1)
    sp.add_argument('--sort')
    sp.add_argument('--force', action='store_true')
    sp.add_argument('--resolution')

    sp = add('open', cmd_open, 'navigate the tab to an artlist.io URL')
    sp.add_argument('url')

    sp = add('eval', cmd_eval, 'run JavaScript in the page (needs "CLI may run JavaScript" in the script settings)')
    sp.add_argument('code', nargs='?')
    sp.add_argument('--file')

    sp = add('settings', cmd_settings, 'read or change script settings')
    sp.add_argument('action', choices=('get', 'set'), nargs='?', default='get')
    sp.add_argument('key', nargs='?')
    sp.add_argument('value', nargs='?')

    sp = add('history', cmd_history, 'what the script has downloaded (and what failed)')
    sp.add_argument('--limit', type=int, default=20)
    sp.add_argument('--failed', action='store_true')

    add('retry', cmd_simple('retry-failed'), 'retry every failed download', 600)

    sp = add('raw', cmd_raw, 'send any command type with JSON arguments')
    sp.add_argument('type')
    sp.add_argument('json', nargs='?')
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.timeout is None:
        args.timeout = args.default_timeout
    try:
        out = args.fn(args)
    except CliError as e:
        print(json.dumps({'error': str(e)}, indent=2))
        return e.code
    # Titles come from the web: escape terminal control and text-direction characters
    # (still the same JSON once parsed).
    text = json.dumps(out, indent=2, ensure_ascii=False)
    print(re.sub('[\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]',
                 lambda m: '\\u%04x' % ord(m.group()), text))
    return EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
