#!/usr/bin/env python3
"""
Artlist DL Helper v2
- Auto-started at Windows login (setup_autostart.bat) and, as a fallback, via
  Tampermonkey through the artlist:// custom protocol
- Opens Windows Explorer / Finder at the exact download folder
- Stays running in the background for the whole login session — it used to
  shut itself down 5 s after the last Artlist tab closed, but that meant every
  fresh tab had to survive Chrome's "Allow artlist.io to open..." handshake
  again to restart it, which is the main reason auto-open was flaky. A stdlib
  HTTP server sitting idle costs nothing worth reclaiming.

Run silently (no window):  pythonw artlist_helper.py
Run with console:           python  artlist_helper.py
"""
import sys, os, subprocess, threading, time, json, hmac, secrets, socket
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

import artlist_broker

PORT = int(os.environ.get('ARTLIST_DL_PORT') or 7842)   # env override is for tests
HELPER_VERSION = 4

_tab_count = 0
_tab_lock  = threading.Lock()

# ---- CLI bridge state ---------------------------------------------------------
# The token gates everything under /cli/ and /bridge/. It lives in a per-user
# file the CLI reads directly; the userscript gets it once through /pair, which
# only answers while the user has run `artlist pair`.

DATA_DIR = os.environ.get('ARTLIST_DL_DATA_DIR') or os.path.join(
    os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), '.local', 'share'),
    'ArtlistDL')
TOKEN_FILE = os.path.join(DATA_DIR, 'token')
ROOTS_FILE = os.path.join(DATA_DIR, 'roots.json')

MAX_JSON_BODY = 16 * 1024 * 1024
MAX_SAVE_BYTES = 4 * 1024 ** 3
LONG_POLL_MAX_S = 25.0
CLI_WAIT_MAX_S = 120.0
PAIR_WINDOW_S = 120

BROKER = artlist_broker.Broker()
_roots = {}
_roots_lock = threading.Lock()


def _load_or_create_token():
    os.makedirs(DATA_DIR, exist_ok=True)
    try:
        with open(TOKEN_FILE, 'r') as f:
            tok = f.read().strip()
        if len(tok) >= 32:
            return tok
    except OSError:
        pass
    tok = secrets.token_hex(32)
    try:
        # O_EXCL: two helpers starting together cannot both write it, and the file
        # never exists with looser permissions than 0o600 (POSIX; on Windows the
        # per-user profile ACL applies).
        fd = os.open(TOKEN_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        for _ in range(20):              # the other helper is mid-write: wait for it
            try:
                with open(TOKEN_FILE, 'r') as f:
                    other = f.read().strip()
                if len(other) >= 32:
                    return other
            except OSError:
                pass
            time.sleep(0.1)
        raise
    with os.fdopen(fd, 'w') as f:
        f.write(tok)
    return tok


def _load_roots():
    try:
        with open(ROOTS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if k in artlist_broker.KINDS and isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}


def _set_roots(new):
    clean = {k: v.strip() for k, v in new.items()
             if k in artlist_broker.KINDS and artlist_broker.is_local_abs_path(v)}
    with _roots_lock:
        _roots.clear()
        _roots.update(clean)
        try:
            with open(ROOTS_FILE, 'w', encoding='utf-8') as f:
                json.dump(clean, f)
        except OSError:
            pass


def _get_roots():
    with _roots_lock:
        return dict(_roots)


TOKEN = _load_or_create_token()
_roots.update(_load_roots())

API_PREFIXES = ('/cli/', '/bridge/', '/pair')

# Some userscript managers stamp their requests with the page's own origin. The
# script runs on artlist.io, so that origin is the script talking, and it still
# needs the token. Any other website is refused outright.
TRUSTED_ORIGINS = ('https://artlist.io', 'https://www.artlist.io')

# The userscript sends this header on /open. A page with no Origin header (an
# <img src=...> pointed at /open) still gets past _from_a_web_page, but it
# cannot add a custom header without a CORS preflight, which is never granted.
OPEN_HEADER = 'X-Artlist-DL'

# ---- opening a folder --------------------------------------------------------

ASFW_ANY = -1


EXPLORER_CLASSES = ('CabinetWClass', 'ExploreWClass')
SW_RESTORE = 9
SPAWN_WAIT_S = 3.0

_user32 = None

# Folder -> the Explorer window this helper opened for it. Window titles only show
# the last folder name, and genre folders repeat it (Pop\Electronic and
# Cinematic\Electronic), so a title alone must never decide which window to reuse.
_opened_windows = {}


def _win32():
    """user32 with argtypes declared, or None off Windows.

    The argtypes matter: left undeclared, ctypes marshals window handles as
    32-bit ints and every one of these calls silently gets a truncated HWND on
    64-bit Python.
    """
    global _user32
    if _user32 is not None:
        return _user32
    if sys.platform != 'win32':
        return None
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsWindowVisible.restype = wintypes.BOOL
    u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.BringWindowToTop.argtypes = [wintypes.HWND]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32 = u
    return u


def _windows_showing(leaf):
    """Handles of visible Explorer windows displaying the folder named `leaf`.

    Explorer titles a folder window "<leaf> - File Explorer" (just "<leaf>" on
    some versions), which is all there is to match on short of dragging COM in.
    Splitting on the last " - " keeps a folder actually named "Music - Old" from
    being mistaken for "Music".
    """
    import ctypes
    from ctypes import wintypes

    u = _win32()
    if u is None or not leaf:
        return []

    leaf = leaf.lower()
    found = []
    buf = ctypes.create_unicode_buffer(512)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd, _lparam):
        if not u.IsWindowVisible(hwnd):
            return True
        u.GetClassNameW(hwnd, buf, 512)
        if buf.value not in EXPLORER_CLASSES:
            return True
        u.GetWindowTextW(hwnd, buf, 512)
        title = buf.value.lower()
        if title == leaf or title.rsplit(' - ', 1)[0] == leaf:
            found.append(hwnd)
        return True

    u.EnumWindows(collect, 0)
    return found


def _force_foreground(hwnd):
    """Raise `hwnd` over everything else, foreground lock included.

    A background service calling SetForegroundWindow is ignored outright.
    Attaching to the input state of the thread that currently owns the
    foreground is what makes the call legal.
    """
    u = _win32()
    if u is None or not hwnd:
        return False
    import ctypes
    kernel32 = ctypes.windll.kernel32
    this_thread = kernel32.GetCurrentThreadId()
    fg_thread = u.GetWindowThreadProcessId(u.GetForegroundWindow(), None)
    attached = bool(fg_thread) and fg_thread != this_thread and bool(
        u.AttachThreadInput(this_thread, fg_thread, True))
    try:
        u.ShowWindow(hwnd, SW_RESTORE)
        u.BringWindowToTop(hwnd)
        return bool(u.SetForegroundWindow(hwnd))
    finally:
        if attached:
            u.AttachThreadInput(this_thread, fg_thread, False)


def open_folder(folder):
    """Show `folder` in the OS file manager, in front of whatever is on screen.

    Windows deliberately avoids os.startfile here. os.startfile is
    ShellExecute, which opens the window *behind* the browser, and when a window
    for that folder is already open it does nothing visible at all -- the
    request returns 200, the userscript reports success, and the user sees
    nothing happen. So: reuse the window we opened for this exact folder if it
    is still there, otherwise spawn explorer.exe and pull the new window forward.
    """
    folder = os.path.normpath(folder)

    if sys.platform != 'win32':
        subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', folder])
        return

    import ctypes
    leaf = os.path.basename(folder.rstrip('\\/'))

    key = os.path.normcase(folder)
    try:
        existing = _windows_showing(leaf)
        known = _opened_windows.get(key)
        if known in existing and _force_foreground(known):
            return
    except Exception:
        existing = []   # never let the reuse path stop the folder from opening

    try:
        ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
    except Exception:
        pass

    # explorer.exe exits 1 even on success, so its return code says nothing
    # worth checking -- launch, then hunt down the window it made.
    before = set(existing)
    subprocess.Popen(['explorer.exe', folder], close_fds=True)

    deadline = time.monotonic() + SPAWN_WAIT_S
    while time.monotonic() < deadline:
        time.sleep(0.2)
        try:
            fresh = [h for h in _windows_showing(leaf) if h not in before]
        except Exception:
            return
        if fresh:
            _opened_windows[key] = fresh[-1]
            _force_foreground(fresh[-1])
            return

# ---- request handler ---------------------------------------------------------

class Handler(BaseHTTPRequestHandler):

    timeout = 30   # idle sockets are dropped, so half-open connections cannot pile up

    def do_OPTIONS(self):
        # Preflight for the token-gated API is refused outright: no web page is
        # ever allowed to call it, so there is nothing to negotiate.
        if urlparse(self.path).path.startswith(API_PREFIXES):
            self._json(403, {'error': 'not available to web pages'})
            return
        self._respond(204, b'')

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith(API_PREFIXES):
            self._api('POST', path, parse_qs(urlparse(self.path).query))
        else:
            self._respond(404, b'Not found')

    def do_GET(self):
        global _tab_count
        path = urlparse(self.path).path
        qs   = parse_qs(urlparse(self.path).query)

        if path.startswith(API_PREFIXES):
            self._api('GET', path, qs)
            return

        if path == '/ping':
            self._respond(200, b'artlist-dl-helper')

        elif path in ('/start', '/connect'):
            # Informational tab ref-count only; no longer drives a shutdown.
            with _tab_lock:
                _tab_count += 1
            self._respond(200, b'OK')

        elif path == '/disconnect':
            with _tab_lock:
                _tab_count = max(0, _tab_count - 1)
            self._respond(200, b'OK')

        elif path == '/open':
            if self._from_a_web_page() or self.headers.get(OPEN_HEADER) != '1':
                self._respond(403, b'Forbidden'); return
            folder = unquote(qs.get('path', [''])[0])
            if not folder:
                self._respond(400, b'No path'); return
            # Local drives only (a UNC path makes Windows open a network connection),
            # and the path is not echoed back.
            if not artlist_broker.is_local_abs_path(folder) or not os.path.isdir(folder):
                self._respond(404, b'Folder not found')
                return
            try:
                open_folder(folder)
                self._respond(200, b'OK')
            except Exception as e:
                self._respond(500, str(e).encode())

        else:
            self._respond(404, b'Not found')

    def _respond(self, code, body):
        self.send_response(code)
        # No CORS headers: the script reaches these through Tampermonkey's request
        # channel, not the page, so nothing legitimate needs them. Without them a web
        # page cannot read what these endpoints answer.
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- token-gated CLI bridge API --------------------------------------------
    # Deliberately no Access-Control-* headers anywhere below: the caller is the
    # CLI (plain HTTP client) or the userscript (Tampermonkey's own request
    # channel), and neither needs CORS. Leaving it off is what stops a web page
    # from reading a response, even one it managed to trigger.

    def _json(self, code, obj):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _from_a_web_page(self):
        """True for a request that a browser page made (or a DNS-rebinding trick).

        A page always carries an http(s) Origin on anything that is not a plain
        navigation, and a rebound hostname arrives with the wrong Host header.
        The CLI sends neither an Origin nor anything but the loopback host.
        """
        host = (self.headers.get('Host') or '').lower()
        if host not in ('127.0.0.1:%d' % PORT, 'localhost:%d' % PORT):
            return True
        origin = (self.headers.get('Origin') or '').lower()
        if origin in TRUSTED_ORIGINS:
            return False
        return origin.startswith(('http://', 'https://')) or origin == 'null'

    def _token_ok(self):
        auth = self.headers.get('Authorization') or ''
        given = auth[7:] if auth.lower().startswith('bearer ') else ''
        return bool(given) and hmac.compare_digest(given.encode(), TOKEN.encode())

    def _read_json(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_JSON_BODY:
            raise ValueError('bad body size')
        raw = self.rfile.read(n) if n else b'{}'
        data = json.loads(raw.decode('utf-8') or '{}')
        if not isinstance(data, dict):
            raise ValueError('body must be an object')
        return data

    def _api(self, method, path, qs):
        try:
            if self._from_a_web_page():
                self._json(403, {'error': 'not available to web pages'})
                return
            if path == '/pair':
                self._pair(method)
                return
            if not self._token_ok():
                self._json(401, {'error': 'missing or wrong token'})
                return
            self._route(method, path, qs)
        except (ValueError, KeyError, TypeError) as e:
            self._json(400, {'error': str(e)})
        except Exception as e:   # never leave the caller hanging on a bug of ours
            self._json(500, {'error': '%s: %s' % (type(e).__name__, e)})

    def _pair(self, method):
        # The custom header is what keeps web pages out: a page cannot add it without a
        # CORS preflight, which this server always refuses. Without it a page could
        # still fire a plain request (<script src=...>) that eats the pairing window.
        if self.headers.get('X-Artlist-Pair') != '1' or method != 'GET' or not BROKER.pairing_open():
            self._json(403, {'error': 'pairing is closed: run `artlist pair` first'})
            return
        BROKER.close_pairing()   # one hand-out per window; the token is shared by all tabs
        self._json(200, {'token': TOKEN})

    def _route(self, method, path, qs):
        q = lambda k, d='': (qs.get(k) or [d])[0]
        if method == 'GET' and path == '/cli/status':
            st = BROKER.status()
            st.update(helper_version=HELPER_VERSION,
                      roots={k: bool(v) for k, v in _get_roots().items()})
            self._json(200, st)
        elif method == 'POST' and path == '/cli/pair':
            self._json(200, {'open_for_s': BROKER.open_pairing(PAIR_WINDOW_S)})
        elif method == 'POST' and path == '/cli/submit':
            b = self._read_json()
            ttl = min(float(b.get('ttl') or artlist_broker.DEFAULT_UNCLAIMED_TTL_S), 600.0)
            cid = BROKER.submit(b.get('type'), b.get('args') or {}, tab=b.get('tab') or None, ttl=ttl)
            self._json(200, {'id': cid})
        elif method == 'GET' and path == '/cli/wait':
            res = BROKER.wait(q('id'), min(float(q('timeout', '30')), CLI_WAIT_MAX_S))
            self._json(200 if res else 404, res or {'error': 'unknown command id'})
        elif method == 'GET' and path == '/bridge/poll':
            tab = q('tab')
            if not tab or len(tab) > 64:
                raise ValueError('tab id required')
            info = {'url': q('url')[:300], 'visible': q('visible') == '1', 'version': q('v')[:20]}
            cmd = BROKER.poll(tab, info, min(float(q('wait', '20')), LONG_POLL_MAX_S))
            self._json(200, {'cmd': cmd})
        elif method == 'POST' and path == '/bridge/result':
            b = self._read_json()
            self._json(200, {'accepted': BROKER.complete(b['id'], b['tab'], bool(b.get('ok')), b.get('payload'))})
        elif method == 'POST' and path == '/bridge/progress':
            b = self._read_json()
            self._json(200, {'accepted': BROKER.progress(b['id'], b['tab'], b.get('note', ''))})
        elif method == 'POST' and path == '/bridge/release':
            b = self._read_json()
            self._json(200, {'accepted': BROKER.release(b['id'], b['tab'])})
        elif method == 'POST' and path == '/bridge/roots':
            _set_roots(self._read_json())
            self._json(200, {'roots': {k: bool(v) for k, v in _get_roots().items()}})
        elif method == 'POST' and path == '/bridge/save':
            self._save(q('kind'), q('rel'), q('name'))
        else:
            self._json(404, {'error': 'no such endpoint'})

    def _save(self, kind, rel, name):
        """Write the request body under the user's download folder for `kind`."""
        try:
            target = artlist_broker.resolve_save_path(_get_roots(), kind, rel, name)
        except artlist_broker.SaveError as e:
            self._json(400, {'error': str(e)})
            return
        try:
            n = int(self.headers.get('Content-Length') or -1)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_SAVE_BYTES:
            self._json(400, {'error': 'missing or oversized Content-Length'})
            return
        os.makedirs(os.path.dirname(target), exist_ok=True)
        part = target + '.part'
        got = 0
        try:
            with open(part, 'wb') as f:
                while got < n:
                    chunk = self.rfile.read(min(1 << 20, n - got))
                    if not chunk:
                        raise ValueError('connection closed after %d of %d bytes' % (got, n))
                    f.write(chunk)
                    got += len(chunk)
            os.replace(part, target)   # a half-written file never has the final name
        except Exception:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
        self._json(200, {'path': target, 'bytes': got})

    def log_message(self, *_):
        pass   # stay silent

# ---- entry point -------------------------------------------------------------

class ExclusiveServer(ThreadingHTTPServer):
    """On Windows, http.server's SO_REUSEADDR lets a second process bind the same port
    and share it. That defeats the "already running" check (two helpers, two queues)
    and lets another account take the port over while the helper is down. An exclusive
    bind fixes both."""
    allow_reuse_address = False

    def server_bind(self):
        if sys.platform == 'win32':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


if __name__ == '__main__':
    try:
        # Threaded: a shell call that takes a second must not hold up the next
        # /ping, which the userscript times out after 1 s.
        _httpd = ExclusiveServer(('127.0.0.1', PORT), Handler)
        _httpd.serve_forever()
    except OSError as e:
        # Port already in use → another instance is running, that's fine.
        # (10048 = address in use; 10013 = refused by the exclusive bind.)
        if getattr(e, 'winerror', None) in (10048, 10013) or 'Address already in use' in str(e):
            pass
        else:
            raise
    except KeyboardInterrupt:
        pass
