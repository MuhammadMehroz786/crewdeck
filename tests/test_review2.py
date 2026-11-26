import json, os, pathlib, tempfile, threading, unittest
from unittest import mock
import ctl, server, transcript
from fakes import FakeTmux, IDLE, WORKING, PERM, typed

TOKEN = "t" * 32
POST = {"Host": "127.0.0.1:8770", "Cookie": f"ctl={TOKEN}", "X-Ctl": "1", "Origin": "http://127.0.0.1:8770"}


class RealStateFile(unittest.TestCase):
    """These tests use a real state file in a temp folder, not the in-memory stand-in."""
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        for p in (mock.patch.object(ctl, "STATE", d / "state.json"),
                  mock.patch.object(ctl, "official_status", return_value={}),
                  mock.patch.object(ctl, "live_records", return_value={}),
                  mock.patch.object(ctl, "actor", return_value="you")):
            p.start(); self.addCleanup(p.stop)


class StateLockTest(RealStateFile):
    def test_parallel_writers_lose_nothing(self):
        def work(i):
            for j in range(25):
                ctl.enqueue("s1", f"m{i}-{j}")
                ctl.set_label(f"n{i}", f"label {j}")
        ts = [threading.Thread(target=work, args=(i,)) for i in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ctl.queued()), 100)
        self.assertEqual(len(ctl.labels()), 4)

    def test_damaged_state_is_not_overwritten_with_nothing(self):
        ctl.set_label("a", "keep me")
        ctl.STATE.write_text('{"labels": {"a": "keep me"')  # cut short
        with self.assertRaises(ctl.Refused):
            ctl.set_label("b", "x")
        self.assertIn("keep me", ctl.STATE.read_text())


class QueueFixesTest(RealStateFile):
    def app(self, *screens, names=("s1",)):
        return server.App(FakeTmux(*screens, names=list(names)), None, TOKEN, 8770, log=lambda *a, **k: None)

    def test_our_own_stuck_text_is_cleared_and_retried(self):
        ctl.enqueue("s1", "hello there")
        a = self.app(typed("hello there"))
        with mock.patch.object(ctl, "session_id_of", return_value=None):
            a.deliver_queue()
        self.assertEqual(a.tmux.sent, ["C-u"])
        self.assertEqual(ctl.queued()[0]["tries"], 1)

    def test_someone_elses_draft_is_left_alone(self):
        ctl.enqueue("s1", "hello there")
        a = self.app(typed("my own words"))
        with mock.patch.object(ctl, "session_id_of", return_value=None):
            a.deliver_queue()
        self.assertEqual(a.tmux.sent, [])

    def test_message_does_not_follow_a_name_to_a_new_conversation(self):
        with mock.patch.object(ctl, "session_id_of", return_value="old-conv"):
            ctl.enqueue("s1", "for the old one", session_id="old-conv")
        a = self.app(IDLE)
        with mock.patch.object(ctl, "session_id_of", return_value="new-conv"):
            a.deliver_queue()
        self.assertEqual(a.tmux.sent, [])
        self.assertEqual(ctl.queued(), [])
        self.assertEqual(a.notifications()[-1]["kind"], "failed")

    def test_close_purges_the_queue(self):
        ctl.enqueue("s1", "never mind")
        ctl.close(FakeTmux(IDLE, typed("/exit"), commands=("zsh",)), "s1")
        self.assertEqual(ctl.queued(), [])

    def test_cancel(self):
        qid = ctl.enqueue("s1", "oops")
        a = self.app(IDLE)
        s, _, _ = a.handle("POST", "/api/queue-cancel", POST, json.dumps({"id": qid}).encode())
        self.assertEqual((s, ctl.queued()), (200, []))

    def test_direct_send_does_not_overtake_the_queue(self):
        ctl.enqueue("s1", "first")
        a = self.app(IDLE)
        with mock.patch.object(ctl, "session_id_of", return_value=None):
            s, _, b = a.handle("POST", "/api/send", POST, json.dumps({"name": "s1", "text": "second"}).encode())
        self.assertTrue(json.loads(b)["queued"])
        self.assertEqual([q["text"] for q in ctl.queued()], ["first", "second"])

    def test_lock_contention_is_not_a_failed_try(self):
        ctl.enqueue("s1", "hello")
        a = self.app(IDLE)
        with mock.patch.object(ctl, "session_id_of", return_value=None), \
             mock.patch.object(ctl, "send", side_effect=ctl.Refused("another action on s1 is in progress; nothing sent")):
            for _ in range(4):
                a.deliver_queue()
        self.assertEqual(len(ctl.queued()), 1)
        self.assertFalse(ctl.queued()[0].get("tries"))


class NotifyKeyTest(unittest.TestCase):
    def test_two_different_prompts_close_together_are_both_reported(self):
        with mock.patch.object(server, "NOTES", pathlib.Path(tempfile.mkdtemp()) / "n.json"):
            a = server.App(FakeTmux(IDLE, names=[]), None, TOKEN, 8770, log=lambda *a, **k: None)
            a.notify("needs_you", "s1", "is waiting", key="p1")
            a.notify("needs_you", "s1", "is waiting", key="p2")
            a.notify("needs_you", "s1", "is waiting", key="p2")
            self.assertEqual(len(a.notifications()), 2)


class UsageThreadsTest(unittest.TestCase):
    def test_parallel_reads_count_once(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        for i in range(3000):
            f.write(json.dumps({"type": "assistant", "message": {"id": f"m{i}", "model": "claude-opus-5-5",
                                "usage": {"output_tokens": 1000}}}) + "\n")
        f.close()
        out = []
        ts = [threading.Thread(target=lambda: out.append(transcript.usage(f.name)["output"])) for _ in range(6)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(transcript.usage(f.name)["output"], 3_000_000)

    def test_file_vanishing_mid_read(self):
        with mock.patch.object(transcript.os.path, "getsize", return_value=10), \
             mock.patch("builtins.open", side_effect=FileNotFoundError):
            self.assertIsNone(transcript.usage("/gone.jsonl"))


class HookBodyTest(unittest.TestCase):
    def test_non_string_event_is_rejected_cleanly(self):
        a = server.App(FakeTmux(IDLE, names=[]), None, TOKEN, 8770, log=lambda *a, **k: None)
        s = a.handle("POST", "/hook", {"Host": "127.0.0.1:8770", "Authorization": f"Bearer {TOKEN}"}, b'{"event": ["Stop"]}')[0]
        self.assertEqual(s, 400)

    def test_hook_ignores_proxies_even_when_one_is_configured(self):
        import hook
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://proxy.example:3128", "http_proxy": "http://proxy.example:3128"}):
            opener = hook.make_opener()
        self.assertFalse(any(isinstance(h, hook.urllib.request.ProxyHandler) and h.proxies for h in opener.handlers))
        # control: the default opener would have used it
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://proxy.example:3128", "http_proxy": "http://proxy.example:3128"}):
            default = hook.urllib.request.build_opener()
        self.assertTrue(any(isinstance(h, hook.urllib.request.ProxyHandler) and h.proxies for h in default.handlers))


if __name__ == "__main__":
    unittest.main()
