"""
Command broker for the artlist CLI <-> userscript bridge.

Pure standard library, no HTTP: artlist_helper.py wires these classes to
endpoints, and tools/test_broker.py tests them directly.

Flow
  CLI      submit(type, args)  ---->  queue
  Script   poll(tab)           <----  claims the oldest command it may run
  Script   complete(id, ...)   ---->  result
  CLI      wait(id)            <----  result

A command that has to survive a page navigation (open a URL, then read the new
page) is handed back with release(); it stays pinned to the tab that had it, so
the freshly loaded page instance of that same tab picks it up and finishes it.
"""
import os
import re
import secrets
import threading
import time

# Seconds a claimed command may go without a progress note before it is given
# to someone else. A page navigation legitimately takes a few seconds.
LEASE_S = 30.0
# A tab that has not polled for this long is treated as closed.
TAB_TTL_S = 45.0
# How long a finished command is kept for the CLI to collect.
KEEP_DONE_S = 600.0
# Times one command may be handed back before we give up on it.
MAX_RESUMES = 6
# Default time a command may sit unclaimed before it fails.
DEFAULT_UNCLAIMED_TTL_S = 60.0
# Unfinished commands the queue holds at once, so a runaway caller cannot fill memory.
MAX_OPEN_COMMANDS = 200

NO_TAB_MESSAGE = (
    'no Artlist tab picked this up: open an artlist.io tab in Chrome with the '
    'Artlist DL script installed and paired (run: artlist pair)'
)


class Broker:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._cv = threading.Condition()
        self._cmds = {}
        self._tabs = {}
        self._pair_until = 0.0
        self._seq = 0

    # ---- helpers (call with the lock held) ---------------------------------

    def _now(self):
        return self._clock()

    def _snapshot(self, c):
        return {
            'id': c['id'], 'type': c['type'], 'args': c['args'],
            'status': c['status'], 'tab': c['tab'], 'resumes': c['resumes'],
            'notes': list(c['notes']), 'result': c['result'], 'error': c['error'],
        }

    def _finish(self, c, status, result=None, error=None):
        c['status'] = status
        c['result'] = result
        c['error'] = error
        c['finished'] = self._now()
        self._cv.notify_all()

    def _sweep(self):
        now = self._now()
        for tab in [t for t, i in self._tabs.items() if now - i['seen'] > TAB_TTL_S]:
            del self._tabs[tab]
        for c in list(self._cmds.values()):
            if c['status'] == 'queued' and now > c['deadline']:
                self._finish(c, 'error', error=NO_TAB_MESSAGE)
            elif c['status'] == 'claimed' and now > c['lease_until']:
                # The tab went away mid-command: let another one try, unpinned.
                c['status'] = 'queued'
                c['tab'] = None
                c['deadline'] = now + DEFAULT_UNCLAIMED_TTL_S
            elif c['status'] in ('done', 'error') and now - c['finished'] > KEEP_DONE_S:
                del self._cmds[c['id']]

    # ---- CLI side ----------------------------------------------------------

    def submit(self, ctype, args=None, tab=None, ttl=DEFAULT_UNCLAIMED_TTL_S):
        if not isinstance(ctype, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', ctype):
            raise ValueError('bad command type')
        with self._cv:
            self._sweep()
            open_now = sum(1 for c in self._cmds.values() if c['status'] in ('queued', 'claimed'))
            if open_now >= MAX_OPEN_COMMANDS:
                raise ValueError('too many commands waiting')
            self._seq += 1
            cid = '%d-%s' % (self._seq, secrets.token_hex(4))
            now = self._now()
            self._cmds[cid] = {
                'id': cid, 'type': ctype, 'args': args if args is not None else {},
                'status': 'queued', 'tab': tab, 'resumes': 0, 'notes': [],
                'result': None, 'error': None, 'created': now,
                'deadline': now + ttl, 'lease_until': 0.0, 'finished': 0.0,
            }
            self._cv.notify_all()
            return cid

    def wait(self, cid, timeout):
        """Block until the command finishes or `timeout` seconds pass."""
        end = self._now() + max(0.0, timeout)
        with self._cv:
            while True:
                self._sweep()
                c = self._cmds.get(cid)
                if c is None:
                    return None
                if c['status'] in ('done', 'error'):
                    return self._snapshot(c)
                remaining = end - self._now()
                if remaining <= 0:
                    return self._snapshot(c)
                self._cv.wait(min(remaining, 1.0))

    def status(self):
        with self._cv:
            self._sweep()
            now = self._now()
            return {
                'tabs': [
                    dict(tab=t, age_s=round(now - i['seen'], 1), url=i.get('url'),
                         visible=i.get('visible'), version=i.get('version'))
                    for t, i in self._tabs.items()
                ],
                'queued': sum(1 for c in self._cmds.values() if c['status'] == 'queued'),
                'running': sum(1 for c in self._cmds.values() if c['status'] == 'claimed'),
                'pairing_open': now < self._pair_until,
            }

    # ---- pairing -----------------------------------------------------------

    def open_pairing(self, seconds):
        with self._cv:
            self._pair_until = self._now() + seconds
            return seconds

    def pairing_open(self):
        with self._cv:
            return self._now() < self._pair_until

    def close_pairing(self):
        with self._cv:
            self._pair_until = 0.0

    # ---- userscript side ---------------------------------------------------

    def poll(self, tab, info, wait):
        """Return the next command this tab may run, or None after `wait` s."""
        end = self._now() + max(0.0, wait)
        with self._cv:
            while True:
                self._sweep()
                self._tabs[tab] = dict(info or {}, seen=self._now())
                for c in sorted(self._cmds.values(), key=lambda x: x['created']):
                    if c['status'] == 'queued' and c['tab'] in (None, tab):
                        c['status'] = 'claimed'
                        c['tab'] = tab
                        c['lease_until'] = self._now() + LEASE_S
                        return self._snapshot(c)
                remaining = end - self._now()
                if remaining <= 0:
                    return None
                self._cv.wait(min(remaining, 1.0))

    def _owned(self, cid, tab):
        c = self._cmds.get(cid)
        if c is None or c['status'] != 'claimed' or c['tab'] != tab:
            return None
        return c

    def progress(self, cid, tab, note):
        with self._cv:
            c = self._owned(cid, tab)
            if c is None:
                return False
            c['notes'].append(clean_text(note)[:300])
            c['notes'] = c['notes'][-20:]
            c['lease_until'] = self._now() + LEASE_S
            return True

    def release(self, cid, tab):
        """Hand a command back so the same tab's next page instance resumes it."""
        with self._cv:
            c = self._owned(cid, tab)
            if c is None:
                return False
            c['resumes'] += 1
            if c['resumes'] > MAX_RESUMES:
                self._finish(c, 'error', error='gave up after %d page reloads' % MAX_RESUMES)
                return False
            c['status'] = 'queued'
            c['deadline'] = self._now() + DEFAULT_UNCLAIMED_TTL_S
            self._cv.notify_all()
            return True

    def complete(self, cid, tab, ok, payload):
        with self._cv:
            c = self._owned(cid, tab)
            if c is None:
                return False
            if ok:
                self._finish(c, 'done', result=payload)
            else:
                self._finish(c, 'error', error=str(payload)[:2000])
            return True


# ---- saving files on behalf of the script -----------------------------------

# Only media the script produces. Never anything executable or scriptable.
ALLOWED_EXT = frozenset(
    ['.mp3', '.wav', '.aac', '.flac', '.m4a', '.ogg', '.opus', '.aiff', '.aif', '.ts', '.mp4', '.mov']
)
KINDS = ('music', 'sfx', 'footage')
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = frozenset(
    ['con', 'prn', 'aux', 'nul', 'conin$', 'conout$']
    + [p + n for p in ('com', 'lpt') for n in '123456789\u00b9\u00b2\u00b3']
)
MAX_SEGMENTS = 6


class SaveError(ValueError):
    pass


_CONTROL = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f]')


def clean_text(value):
    """Text that is safe to print to a terminal: no escape sequences or control codes."""
    return _CONTROL.sub('', str(value))


def is_local_abs_path(path):
    """An absolute path on a local drive. UNC (two leading slashes) and device paths are
    refused: touching one makes Windows open a network connection."""
    if not isinstance(path, str):
        return False
    p = path.strip()
    if not p or p.startswith('\\\\') or p.startswith('//') or '\x00' in p:
        return False
    if os.name == 'nt':
        return len(p) >= 3 and p[0].isalpha() and p[1] == ':' and p[2] in '\\/'
    return os.path.isabs(p)


def _check_component(text, what):
    if not isinstance(text, str) or not text.strip():
        raise SaveError('empty %s' % what)
    if text != text.strip() or text.endswith('.') or text.startswith('.'):
        raise SaveError('bad %s: %r' % (what, text))
    if _ILLEGAL.search(text):
        raise SaveError('illegal character in %s: %r' % (what, text))
    if text.split('.')[0].rstrip().lower() in _RESERVED:
        raise SaveError('reserved name in %s: %r' % (what, text))
    if len(text) > 200:
        raise SaveError('%s too long' % what)


def resolve_save_path(roots, kind, rel, name):
    """Absolute path for a file the script wants written, or raise SaveError.

    `roots` maps kind -> the folder the user set in the script's settings; the
    result is always inside it. `rel` is a '/'-joined sub-path (genre folders).
    """
    if kind not in KINDS:
        raise SaveError('unknown kind: %r' % (kind,))
    root = roots.get(kind)
    if not root or not is_local_abs_path(root) or not os.path.isdir(root):
        raise SaveError('no download folder set for %s (set it in the script settings)' % kind)

    _check_component(name, 'file name')
    if os.path.splitext(name)[1].lower() not in ALLOWED_EXT:
        raise SaveError('file type not allowed: %r' % name)

    segments = [s for s in (rel or '').split('/') if s != '']
    if len(segments) > MAX_SEGMENTS:
        raise SaveError('folder path too deep')
    for seg in segments:
        _check_component(seg, 'folder name')

    real_root = os.path.realpath(root)
    target_dir = os.path.realpath(os.path.join(real_root, *segments))
    # realpath resolves junctions/symlinks, so a link inside the root cannot lead
    # the write somewhere else.
    if os.path.commonpath([real_root, target_dir]) != real_root:
        raise SaveError('path escapes the download folder')
    return os.path.join(target_dir, name)
