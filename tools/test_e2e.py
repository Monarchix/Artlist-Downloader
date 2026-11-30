"""
End-to-end tests: the real helper process, the real CLI module, and a fake
userscript (a thread that polls the way the script does).

Run:  python tools/test_e2e.py
"""
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from contextlib import redirect_stdout, redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


PORT = free_port()
DATA = tempfile.mkdtemp(prefix='artlist-e2e-')
os.environ['ARTLIST_DL_PORT'] = str(PORT)
os.environ['ARTLIST_DL_DATA_DIR'] = DATA
sys.path.insert(0, os.path.join(ROOT))
import artlist_cli  # noqa: E402  (reads the env vars above at import)


def raw_request(method, path, headers=None, body=None, host=None):
    """A request with full control of the headers, like a browser page would make."""
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=10)
    c.putrequest(method, path, skip_host=True)
    c.putheader('Host', host or '127.0.0.1:%d' % PORT)
    for k, v in (headers or {}).items():
        c.putheader(k, v)
    if body is not None:
        c.putheader('Content-Length', str(len(body)))
    c.endheaders(body)
    r = c.getresponse()
    data = r.read()
    out = (r.status, dict((k.lower(), v) for k, v in r.getheaders()), data)
    c.close()
    return out


class FakeScript(threading.Thread):
    """Polls like the userscript and answers with canned results."""

    def __init__(self, token, handlers, tab='tab-1'):
        super().__init__(daemon=True)
        self.token, self.handlers, self.tab = token, handlers, tab
        self.stop = False
        self.seen = []

    def close(self):
        """Stop polling and wait for the thread, so it cannot steal the next test's command."""
        self.stop = True
        self.join(5)

    def call(self, method, path, body=None, timeout=30):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (PORT, path), data=data, method=method)
        req.add_header('Authorization', 'Bearer ' + self.token)
        if data:
            req.add_header('Content-Type', 'application/json')
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b'{}')

    def run(self):
        while not self.stop:
            try:
                cmd = self.call('GET', '/bridge/poll?tab=%s&wait=1&url=u&visible=1&v=test' % self.tab)['cmd']
            except Exception:
                time.sleep(0.1)
                continue
            if not cmd:
                continue
            self.seen.append(cmd)
            handler = self.handlers.get(cmd['type'])
            try:
                out = handler(self, cmd) if handler else ('error', 'no handler for ' + cmd['type'])
            except Exception as e:  # a bug in a test handler must not hang the test
                out = ('error', str(e))
            if out == 'released':
                continue
            ok = out[0] == 'ok'
            self.call('POST', '/bridge/result', {'id': cmd['id'], 'tab': self.tab, 'ok': ok, 'payload': out[1]})


def cli(*argv):
    """Run the CLI in-process; returns (exit_code, parsed_stdout)."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = artlist_cli.main(list(argv))
    text = out.getvalue()
    return code, (json.loads(text) if text.strip() else None), err.getvalue()


class E2E(unittest.TestCase):
    proc = None
    token = None
    roots = None

    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, 'artlist_helper.py')],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        token_file = os.path.join(DATA, 'token')
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                urllib.request.urlopen('http://127.0.0.1:%d/ping' % PORT, timeout=1).read()
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError('helper did not start')
        cls.token = open(token_file).read().strip()
        cls.roots = tempfile.mkdtemp(prefix='artlist-e2e-roots-')

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def auth(self):
        return {'Authorization': 'Bearer ' + self.token}

    # ---- security ------------------------------------------------------------

    def test_token_is_required(self):
        self.assertEqual(raw_request('GET', '/cli/status')[0], 401)
        self.assertEqual(raw_request('GET', '/cli/status', {'Authorization': 'Bearer nope'})[0], 401)
        self.assertEqual(raw_request('GET', '/bridge/poll?tab=x&wait=0')[0], 401)
        self.assertEqual(raw_request('POST', '/bridge/save?kind=music&name=x.mp3', body=b'x')[0], 401)

    def test_token_file_is_long_and_random(self):
        self.assertGreaterEqual(len(self.token), 64)

    def test_web_page_origins_are_refused_even_with_the_token(self):
        for origin in ('https://evil.example', 'http://localhost:3000', 'null', 'http://artlist.io',
                       'https://artlist.io.evil.example', 'https://evilartlist.io'):
            h = dict(self.auth(), Origin=origin)
            self.assertEqual(raw_request('GET', '/cli/status', h)[0], 403, origin)

    def test_the_script_may_be_stamped_with_artlist_dot_io_but_still_needs_the_token(self):
        for origin in ('https://artlist.io', 'https://www.artlist.io'):
            self.assertEqual(raw_request('GET', '/cli/status', dict(self.auth(), Origin=origin))[0], 200, origin)
            self.assertEqual(raw_request('GET', '/cli/status', {'Origin': origin})[0], 401, origin)
        # and even then a page reading the response is impossible: no CORS headers are ever sent
        status, headers, _ = raw_request('GET', '/cli/status', dict(self.auth(), Origin='https://artlist.io'))
        self.assertFalse([h for h in headers if h.startswith('access-control')])

    def test_rebound_host_header_is_refused(self):
        for host in ('evil.example', 'evil.example:%d' % PORT, '127.0.0.1.evil.example:%d' % PORT):
            self.assertEqual(raw_request('GET', '/cli/status', self.auth(), host=host)[0], 403, host)

    def test_preflight_is_refused_and_gives_no_cors_permission(self):
        status, headers, _ = raw_request('OPTIONS', '/cli/submit', {
            'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'POST'})
        self.assertEqual(status, 403)
        self.assertNotIn('access-control-allow-origin', headers)

    def test_api_responses_never_carry_cors_headers(self):
        status, headers, _ = raw_request('GET', '/cli/status', self.auth())
        self.assertEqual(status, 200)
        self.assertFalse([h for h in headers if h.startswith('access-control')])
        self.assertEqual(headers.get('cache-control'), 'no-store')

    def test_existing_endpoints_still_work_and_send_no_cors_headers(self):
        status, headers, body = raw_request('GET', '/ping')
        self.assertEqual((status, body), (200, b'artlist-dl-helper'))
        self.assertFalse([h for h in headers if h.startswith('access-control')])

    def test_open_is_refused_for_web_pages_and_for_network_paths(self):
        real = tempfile.gettempdir()
        q = '/open?path=' + urllib.request.quote(real)
        self.assertEqual(raw_request('GET', q, {'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(raw_request('GET', q, host='evil.example')[0], 403)
        self.assertEqual(raw_request('GET', q)[0], 403)   # no script header: refused
        ok = {'X-Artlist-DL': '1'}                         # what the script sends
        status, _, body = raw_request('GET', '/open?path=' + urllib.request.quote(r'\\evil\share'), ok)
        self.assertEqual(status, 404)
        self.assertNotIn(b'evil', body)          # the path is not echoed back
        status, _, body = raw_request('GET', '/open?path=' + urllib.request.quote(os.path.join(real, 'no-such-dir-xyz')), ok)
        self.assertEqual((status, body), (404, b'Folder not found'))

    # ---- pairing ---------------------------------------------------------------

    PAIR = {'X-Artlist-Pair': '1'}

    def test_pairing_hands_out_the_token_once_per_window(self):
        self.assertEqual(raw_request('GET', '/pair', self.PAIR)[0], 403)
        self.assertEqual(raw_request('POST', '/cli/pair', self.auth(), b'{}')[0], 200)
        status, _, body = raw_request('GET', '/pair', self.PAIR)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['token'], self.token)
        self.assertEqual(raw_request('GET', '/pair', self.PAIR)[0], 403)

    def test_a_web_page_cannot_pair_even_while_the_window_is_open(self):
        raw_request('POST', '/cli/pair', self.auth(), b'{}')
        status, headers, body = raw_request('GET', '/pair', dict(self.PAIR, Origin='https://evil.example'))
        self.assertEqual(status, 403)
        self.assertNotIn(self.token.encode(), body)
        self.assertNotIn('access-control-allow-origin', headers)
        # the window is still open for the real script
        self.assertEqual(raw_request('GET', '/pair', self.PAIR)[0], 200)

    def test_a_plain_cross_site_request_cannot_use_up_the_pairing_window(self):
        # <script src="http://127.0.0.1:PORT/pair"> carries no Origin and no custom header.
        raw_request('POST', '/cli/pair', self.auth(), b'{}')
        for _ in range(3):
            status, _, body = raw_request('GET', '/pair', {'Sec-Fetch-Site': 'cross-site', 'Referer': 'https://evil.example/'})
            self.assertEqual(status, 403)
            self.assertNotIn(self.token.encode(), body)
        self.assertEqual(raw_request('GET', '/pair', self.PAIR)[0], 200)   # window untouched

    # ---- commands ----------------------------------------------------------------

    def test_ping_round_trip_through_the_cli(self):
        script = FakeScript(self.token, {'ping': lambda s, c: ('ok', {'version': '9.9', 'url': 'x'})})
        script.start()
        try:
            code, out, _ = cli('ping')
        finally:
            script.close()
        self.assertEqual(code, 0)
        self.assertEqual(out['version'], '9.9')

    def test_script_errors_come_back_as_exit_4(self):
        script = FakeScript(self.token, {'ping': lambda s, c: ('error', 'kaboom')})
        script.start()
        try:
            code, out, _ = cli('ping')
        finally:
            script.close()
        self.assertEqual(code, 4)
        self.assertIn('kaboom', out['error'])

    def test_no_tab_gives_a_helpful_error(self):
        # Nobody is polling, and a short timeout keeps the test fast.
        code, out, _ = cli('--timeout', '3', 'ping')
        self.assertEqual(code, 4)
        self.assertTrue('timed out' in out['error'] or 'artlist.io tab' in out['error'], out)

    def test_search_output_drops_raw_and_download_uses_the_cache(self):
        raw = [{'artistId': 1, 'albumId': 2, 'songId': 3, 'songName': 'Harp Song', 'sitePlayableFilePath': 'u'}]
        items = [{'id': '1.2.3', 'title': 'Harp Song', 'downloaded': False}]
        got = {}

        def search(s, c):
            return 'ok', {'kind': 'music', 'query': c['args']['query'], 'page': 1, 'items': items, 'raw': raw}

        def download(s, c):
            got['args'] = c['args']
            return 'ok', {'results': [{'id': '1.2.3', 'status': 'saved'}]}

        script = FakeScript(self.token, {'search': search, 'download': download})
        script.start()
        try:
            code, out, _ = cli('search', 'music', 'harp', 'song', '--take', '5')
            self.assertEqual(code, 0)
            self.assertNotIn('raw', out)
            self.assertEqual(out['items'][0]['id'], '1.2.3')
            self.assertEqual(script.seen[0]['args']['query'], 'harp song')
            self.assertEqual(script.seen[0]['args']['take'], 5)

            code, out, _ = cli('download', 'music', '1.2.3')
            self.assertEqual(code, 0)
            self.assertEqual(got['args']['items'], raw)     # the cached raw object was sent
            self.assertEqual(out['results'][0]['status'], 'saved')

            code, out, _ = cli('download', 'music', '9.9.9')  # never searched
            self.assertEqual(code, 4)
            self.assertIn('search', out['error'])
        finally:
            script.close()

    def test_a_command_survives_a_page_reload(self):
        state = {'calls': 0}

        def open_(s, c):
            state['calls'] += 1
            if state['calls'] == 1:
                s.call('POST', '/bridge/release', {'id': c['id'], 'tab': s.tab})   # "navigating"
                return 'released'
            return 'ok', {'url': c['args']['url'], 'resumed': c['resumes']}

        script = FakeScript(self.token, {'open': open_})
        script.start()
        try:
            code, out, _ = cli('open', 'https://artlist.io/sfx')
        finally:
            script.close()
        self.assertEqual(code, 0)
        self.assertEqual(out['resumed'], 1)

    def test_a_current_helper_is_not_mistaken_for_an_old_one(self):
        # An old helper answers /cli/status with 404; ours answers 401 without a token.
        self.assertFalse(artlist_cli.helper_is_old())

    def test_an_old_helper_is_detected_without_needing_a_token(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Old(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'artlist-dl-helper' if self.path == '/ping' else b'Not found'
                self.send_response(200 if self.path == '/ping' else 404)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        srv = HTTPServer(('127.0.0.1', 0), Old)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        saved_port, saved_token = artlist_cli.PORT, artlist_cli.TOKEN_FILE
        artlist_cli.PORT = srv.server_address[1]
        artlist_cli.TOKEN_FILE = os.path.join(DATA, 'no-such-token-file')   # the old helper never had one
        try:
            self.assertTrue(artlist_cli.helper_is_old())
        finally:
            artlist_cli.PORT, artlist_cli.TOKEN_FILE = saved_port, saved_token
            srv.shutdown()

    def test_status_lists_the_polling_tab(self):
        script = FakeScript(self.token, {})
        script.start()
        try:
            time.sleep(1.5)
            code, out, _ = cli('status')
        finally:
            script.close()
        self.assertEqual(code, 0)
        self.assertIn('tab-1', [t['tab'] for t in out['tabs']])

    # ---- saving --------------------------------------------------------------------

    def save(self, kind, rel, name, data, token=True):
        q = '/bridge/save?kind=%s&rel=%s&name=%s' % (kind, urllib.request.quote(rel), urllib.request.quote(name))
        return raw_request('POST', q, self.auth() if token else {}, data)

    def set_roots(self, roots):
        return raw_request('POST', '/bridge/roots', self.auth(), json.dumps(roots).encode())

    def test_save_writes_the_file_where_the_settings_say(self):
        self.set_roots({'music': self.roots})
        payload = os.urandom(3 * 1024 * 1024 + 17)   # bigger than one read chunk
        status, _, body = self.save('music', 'Cinematic/Ambient', 'Song (1.2.3).mp3', payload)
        self.assertEqual(status, 200, body)
        path = json.loads(body)['path']
        self.assertEqual(path, os.path.join(os.path.realpath(self.roots), 'Cinematic', 'Ambient', 'Song (1.2.3).mp3'))
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), payload)
        self.assertFalse(os.path.exists(path + '.part'))

    def test_save_refuses_traversal_bad_types_and_missing_folders(self):
        self.set_roots({'music': self.roots})
        self.assertEqual(self.save('music', '..', 'x.mp3', b'x')[0], 400)
        self.assertEqual(self.save('music', '', '../x.mp3', b'x')[0], 400)
        self.assertEqual(self.save('music', '', 'x.exe', b'x')[0], 400)
        self.assertEqual(self.save('sfx', '', 'x.mp3', b'x')[0], 400)        # no sfx folder set
        self.assertEqual(self.save('video', '', 'x.mp3', b'x')[0], 400)
        self.assertEqual(self.save('music', '', 'x.mp3', b'x', token=False)[0], 401)
        self.assertFalse(os.path.exists(os.path.join(self.roots, 'x.exe')))

    def test_save_overwrites_atomically(self):
        self.set_roots({'music': self.roots})
        self.save('music', '', 'same.mp3', b'first')
        status, _, body = self.save('music', '', 'same.mp3', b'second!')
        self.assertEqual(status, 200)
        with open(json.loads(body)['path'], 'rb') as f:
            self.assertEqual(f.read(), b'second!')

    def test_roots_survive_a_restart_of_the_broker_state(self):
        self.set_roots({'music': self.roots, 'sfx': ''})
        with open(os.path.join(DATA, 'roots.json')) as f:
            saved = json.load(f)
        self.assertEqual(saved, {'music': self.roots})

    def test_roots_reject_network_and_relative_paths(self):
        self.set_roots({'music': self.roots})
        self.set_roots({'music': '\\evil\share', 'sfx': 'relative', 'footage': '//evil/share'})
        with open(os.path.join(DATA, 'roots.json')) as f:
            self.assertEqual(json.load(f), {})
        self.set_roots({'music': self.roots})   # leave a good root for the tests that follow

    def test_the_queue_refuses_to_grow_without_bound(self):
        h = dict(self.auth(), **{'Content-Type': 'application/json'})
        body = json.dumps({'type': 'ping', 'ttl': 5, 'tab': 'nobody'}).encode()   # pinned to a tab that never polls
        codes = set()
        for _ in range(230):
            codes.add(raw_request('POST', '/cli/submit', h, body)[0])
        self.assertIn(400, codes)                # the ceiling kicked in
        self.assertIn(200, codes)

    def test_malformed_json_is_a_400_not_a_hang(self):
        h = dict(self.auth(), **{'Content-Type': 'application/json'})
        self.assertEqual(raw_request('POST', '/cli/submit', h, b'{not json')[0], 400)
        self.assertEqual(raw_request('POST', '/cli/submit', h, b'[1,2]')[0], 400)
        self.assertEqual(raw_request('POST', '/cli/submit', h, json.dumps({'type': '../x'}).encode())[0], 400)


if __name__ == '__main__':
    unittest.main(verbosity=2)
