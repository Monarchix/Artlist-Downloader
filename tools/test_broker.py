"""
Tests for artlist_broker.py.   Run:  python -m unittest tools.test_broker -v
(from the project folder), or:     python tools/test_broker.py
"""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import artlist_broker as ab  # noqa: E402


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def make():
    clock = FakeClock()
    return ab.Broker(clock=clock), clock


class QueueTests(unittest.TestCase):
    def test_poll_returns_none_when_empty(self):
        b, _ = make()
        self.assertIsNone(b.poll('t1', {}, wait=0))

    def test_submit_then_poll_then_complete_then_wait(self):
        b, _ = make()
        cid = b.submit('ping', {'x': 1})
        cmd = b.poll('t1', {'url': 'u'}, wait=0)
        self.assertEqual(cmd['id'], cid)
        self.assertEqual(cmd['type'], 'ping')
        self.assertEqual(cmd['args'], {'x': 1})
        self.assertTrue(b.complete(cid, 't1', True, {'ok': 1}))
        got = b.wait(cid, timeout=0)
        self.assertEqual(got['status'], 'done')
        self.assertEqual(got['result'], {'ok': 1})

    def test_error_result(self):
        b, _ = make()
        cid = b.submit('search')
        b.poll('t1', {}, 0)
        b.complete(cid, 't1', False, 'boom')
        got = b.wait(cid, 0)
        self.assertEqual(got['status'], 'error')
        self.assertEqual(got['error'], 'boom')

    def test_commands_are_served_oldest_first(self):
        b, clock = make()
        first = b.submit('a')
        clock.advance(1)
        second = b.submit('b')
        self.assertEqual(b.poll('t1', {}, 0)['id'], first)
        self.assertEqual(b.poll('t1', {}, 0)['id'], second)

    def test_a_claimed_command_is_not_served_twice(self):
        b, _ = make()
        b.submit('a')
        self.assertIsNotNone(b.poll('t1', {}, 0))
        self.assertIsNone(b.poll('t2', {}, 0))

    def test_only_the_owning_tab_can_complete(self):
        b, _ = make()
        cid = b.submit('a')
        b.poll('t1', {}, 0)
        self.assertFalse(b.complete(cid, 't2', True, {}))
        self.assertEqual(b.wait(cid, 0)['status'], 'claimed')

    def test_targeted_command_only_goes_to_that_tab(self):
        b, _ = make()
        cid = b.submit('a', tab='t2')
        self.assertIsNone(b.poll('t1', {}, 0))
        self.assertEqual(b.poll('t2', {}, 0)['id'], cid)

    def test_bad_command_type_is_rejected(self):
        b, _ = make()
        for bad in ('', 'Has Space', '../x', 'A', 'x' * 40, None, 5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                b.submit(bad)

    def test_wait_unknown_id(self):
        b, _ = make()
        self.assertIsNone(b.wait('nope', 0))

    def test_wait_times_out_with_current_status(self):
        b, _ = make()
        cid = b.submit('a')
        self.assertEqual(b.wait(cid, 0)['status'], 'queued')


class ExpiryTests(unittest.TestCase):
    def test_unclaimed_command_fails_with_a_helpful_message(self):
        b, clock = make()
        cid = b.submit('a', ttl=10)
        clock.advance(11)
        got = b.wait(cid, 0)
        self.assertEqual(got['status'], 'error')
        self.assertIn('artlist.io tab', got['error'])

    def test_claimed_command_is_requeued_when_its_tab_vanishes(self):
        b, clock = make()
        cid = b.submit('a')
        b.poll('t1', {}, 0)
        clock.advance(ab.LEASE_S + 1)
        cmd = b.poll('t2', {}, 0)
        self.assertEqual(cmd['id'], cid)
        self.assertEqual(cmd['tab'], 't2')

    def test_progress_extends_the_lease(self):
        b, clock = make()
        cid = b.submit('a')
        b.poll('t1', {}, 0)
        clock.advance(ab.LEASE_S - 5)
        self.assertTrue(b.progress(cid, 't1', 'still going'))
        clock.advance(ab.LEASE_S - 5)
        self.assertIsNone(b.poll('t2', {}, 0))
        self.assertEqual(b.wait(cid, 0)['notes'], ['still going'])

    def test_finished_commands_are_forgotten_after_a_while(self):
        b, clock = make()
        cid = b.submit('a')
        b.poll('t1', {}, 0)
        b.complete(cid, 't1', True, 1)
        clock.advance(ab.KEEP_DONE_S + 1)
        self.assertIsNone(b.wait(cid, 0))

    def test_silent_tabs_drop_out_of_status(self):
        b, clock = make()
        b.poll('t1', {'url': 'https://artlist.io/sfx'}, 0)
        self.assertEqual(len(b.status()['tabs']), 1)
        clock.advance(ab.TAB_TTL_S + 1)
        self.assertEqual(b.status()['tabs'], [])


class ResumeTests(unittest.TestCase):
    def test_released_command_returns_to_the_same_tab_only(self):
        b, _ = make()
        cid = b.submit('open', {'url': 'x'})
        b.poll('t1', {}, 0)
        self.assertTrue(b.release(cid, 't1'))
        self.assertIsNone(b.poll('t2', {}, 0))
        again = b.poll('t1', {}, 0)
        self.assertEqual(again['id'], cid)
        self.assertEqual(again['resumes'], 1)

    def test_a_command_that_keeps_reloading_eventually_fails(self):
        b, _ = make()
        cid = b.submit('open')
        for _ in range(ab.MAX_RESUMES):
            b.poll('t1', {}, 0)
            self.assertTrue(b.release(cid, 't1'))
        b.poll('t1', {}, 0)
        self.assertFalse(b.release(cid, 't1'))
        self.assertEqual(b.wait(cid, 0)['status'], 'error')

    def test_only_the_owner_can_release(self):
        b, _ = make()
        cid = b.submit('open')
        b.poll('t1', {}, 0)
        self.assertFalse(b.release(cid, 't2'))


class BlockingTests(unittest.TestCase):
    def test_poll_wakes_up_when_a_command_arrives(self):
        b = ab.Broker()  # real clock: this exercises the condition variable
        out = {}

        def poller():
            out['cmd'] = b.poll('t1', {}, wait=5)

        th = threading.Thread(target=poller)
        th.start()
        b.submit('ping')
        th.join(6)
        self.assertFalse(th.is_alive())
        self.assertEqual(out['cmd']['type'], 'ping')

    def test_wait_wakes_up_when_the_command_completes(self):
        b = ab.Broker()
        cid = b.submit('ping')
        out = {}

        def waiter():
            out['res'] = b.wait(cid, timeout=5)

        th = threading.Thread(target=waiter)
        th.start()
        cmd = b.poll('t1', {}, 0)
        b.complete(cmd['id'], 't1', True, 'hi')
        th.join(6)
        self.assertFalse(th.is_alive())
        self.assertEqual(out['res']['result'], 'hi')


class PairingTests(unittest.TestCase):
    def test_pairing_window_opens_and_closes(self):
        b, clock = make()
        self.assertFalse(b.pairing_open())
        b.open_pairing(120)
        self.assertTrue(b.pairing_open())
        clock.advance(121)
        self.assertFalse(b.pairing_open())

    def test_close_pairing(self):
        b, _ = make()
        b.open_pairing(120)
        b.close_pairing()
        self.assertFalse(b.pairing_open())


class HardeningTests(unittest.TestCase):
    def test_clean_text_removes_terminal_escapes_and_control_codes(self):
        self.assertEqual(ab.clean_text('a\x1b[31mred\x07b\x00c'), 'a[31mredbc')
        self.assertEqual(ab.clean_text('tab\tand\nnewline'), 'tab\tand\nnewline')   # ordinary whitespace stays
        self.assertEqual(ab.clean_text('\x9b31mcsi'), '31mcsi')                       # 8-bit CSI too
        self.assertEqual(ab.clean_text(12), '12')

    def test_progress_notes_are_cleaned(self):
        b, _ = make()
        cid = b.submit('a')
        b.poll('t1', {}, 0)
        b.progress(cid, 't1', 'evil \x1b]0;pwned\x07 title')
        self.assertNotIn('\x1b', b.wait(cid, 0)['notes'][0])

    def test_the_queue_has_a_ceiling(self):
        b, _ = make()
        for _ in range(ab.MAX_OPEN_COMMANDS):
            b.submit('a')
        with self.assertRaises(ValueError):
            b.submit('a')

    def test_finished_commands_do_not_count_against_the_ceiling(self):
        b, _ = make()
        for _ in range(ab.MAX_OPEN_COMMANDS):
            cid = b.submit('a')
            b.poll('t1', {}, 0)
            b.complete(cid, 't1', True, 1)
        b.submit('a')   # must not raise

    @unittest.skipUnless(os.name == 'nt', 'drive-letter rules are Windows rules')
    def test_local_absolute_paths_windows(self):
        for good in ('C:\\Music', 'd:/x/y', 'E:\\'):
            self.assertTrue(ab.is_local_abs_path(good), good)
        for bad in ('\\\\host\\share', '//host/share', '\\\\?\\C:\\x', 'relative', 'C:', 'C:folder', '', ' ', None, 5, 'C:\\x\x00'):
            self.assertFalse(ab.is_local_abs_path(bad), repr(bad))

    def test_a_unc_or_relative_root_is_never_written_to(self):
        for root in ('\\\\evil\\share', '//evil/share', 'relative-dir'):
            with self.assertRaises(ab.SaveError, msg=root):
                ab.resolve_save_path({'music': root}, 'music', '', 'x.mp3')


class SavePathTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self._tmp.name)
        self.roots = {'music': self.root}

    def tearDown(self):
        self._tmp.cleanup()

    def test_plain_file(self):
        p = ab.resolve_save_path(self.roots, 'music', '', 'song.mp3')
        self.assertEqual(p, os.path.join(self.root, 'song.mp3'))

    def test_subfolders(self):
        p = ab.resolve_save_path(self.roots, 'music', 'Cinematic/Ambient', 'a.wav')
        self.assertEqual(p, os.path.join(self.root, 'Cinematic', 'Ambient', 'a.wav'))

    def test_empty_segments_are_ignored(self):
        p = ab.resolve_save_path(self.roots, 'music', '/a//b/', 'x.mp3')
        self.assertEqual(p, os.path.join(self.root, 'a', 'b', 'x.mp3'))

    def test_parent_traversal_is_refused(self):
        for rel in ('..', '../x', 'a/../..', 'a/..'):
            with self.assertRaises(ab.SaveError, msg=rel):
                ab.resolve_save_path(self.roots, 'music', rel, 'x.mp3')

    def test_absolute_and_drive_paths_are_refused(self):
        for rel in ('C:/Windows', 'C:', '/etc'.replace('/etc', 'D:\\x'), 'a\\b'):
            with self.assertRaises(ab.SaveError, msg=rel):
                ab.resolve_save_path(self.roots, 'music', rel, 'x.mp3')

    def test_file_name_must_be_a_bare_name(self):
        for name in ('../x.mp3', 'a/b.mp3', 'a\\b.mp3', 'C:x.mp3', '', ' x.mp3', '.hidden.mp3', 'x.mp3.'):
            with self.assertRaises(ab.SaveError, msg=repr(name)):
                ab.resolve_save_path(self.roots, 'music', '', name)

    def test_dangerous_extensions_are_refused(self):
        for name in ('x.exe', 'x.bat', 'x.ps1', 'x.js', 'x.html', 'x.lnk', 'x.dll', 'x', 'x.mp3.exe', 'x.MP3.EXE'):
            with self.assertRaises(ab.SaveError, msg=name):
                ab.resolve_save_path(self.roots, 'music', '', name)

    def test_allowed_extensions_any_case(self):
        for name in ('x.MP3', 'x.Wav', 'x.ts', 'x.flac', 'x.m4a'):
            ab.resolve_save_path(self.roots, 'music', '', name)

    def test_reserved_windows_names_are_refused(self):
        for name in ('CON.mp3', 'nul.wav', 'com1.mp3', 'LPT9.ts'):
            with self.assertRaises(ab.SaveError, msg=name):
                ab.resolve_save_path(self.roots, 'music', '', name)
        with self.assertRaises(ab.SaveError):
            ab.resolve_save_path(self.roots, 'music', 'aux', 'x.mp3')

    def test_unknown_kind_and_missing_root(self):
        with self.assertRaises(ab.SaveError):
            ab.resolve_save_path(self.roots, 'video', '', 'x.mp3')
        with self.assertRaises(ab.SaveError):
            ab.resolve_save_path(self.roots, 'sfx', '', 'x.mp3')
        with self.assertRaises(ab.SaveError):
            ab.resolve_save_path({'music': os.path.join(self.root, 'nope')}, 'music', '', 'x.mp3')

    def test_too_deep(self):
        with self.assertRaises(ab.SaveError):
            ab.resolve_save_path(self.roots, 'music', '/'.join('d%d' % i for i in range(ab.MAX_SEGMENTS + 1)), 'x.mp3')

    @unittest.skipUnless(os.name == 'nt', 'directory junctions are a Windows feature')
    def test_a_junction_cannot_lead_out_of_the_root(self):
        outside = tempfile.TemporaryDirectory()
        try:
            link = os.path.join(self.root, 'link')
            import subprocess
            r = subprocess.run(['cmd', '/c', 'mklink', '/J', link, outside.name], capture_output=True)
            if r.returncode != 0:
                self.skipTest('could not create a junction')
            with self.assertRaises(ab.SaveError):
                ab.resolve_save_path(self.roots, 'music', 'link', 'x.mp3')
        finally:
            outside.cleanup()


if __name__ == '__main__':
    unittest.main(verbosity=2)
