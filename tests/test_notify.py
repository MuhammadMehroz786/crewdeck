import json, pathlib, tempfile, unittest
from unittest import mock
import ctl, server
from fakes import FakeTmux, IDLE, WORKING, PERM

TOKEN = "t" * 32
GOOD = {"Host": "127.0.0.1:8770", "Cookie": f"ctl={TOKEN}"}
POST = {**GOOD, "X-Ctl": "1", "Origin": "http://127.0.0.1:8770"}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        for p in (mock.patch.object(server, "NOTES", self.dir / "notifications.json"),
                  mock.patch.object(ctl, "official_status", return_value={}),
                  mock.patch.object(ctl, "session_id_of", side_effect=lambda t, n: "sid-" + n),
                  mock.patch.object(ctl, "live_records", return_value={})):
            p.start(); self.addCleanup(p.stop)
        self.clock = [1000.0]
        p = mock.patch.object(server.time, "time", side_effect=lambda: self.clock[0]); p.start(); self.addCleanup(p.stop)

    def app(self, *screens, names=("w1",)):
        return server.App(FakeTmux(*screens, names=list(names)), None, TOKEN, 8770, log=lambda *a, **k: None)

    def ticks(self, a, n):
        for _ in range(n):
            a.monitor_tick(); self.clock[0] += 3

    def kinds(self, a):
        return [(x["kind"], x["name"]) for x in a.notifications()]


class MonitorTest(Base):
    def test_finished_after_work(self):
        a = self.app(WORKING, IDLE, IDLE, IDLE)
        self.ticks(a, 4)
        self.assertEqual(self.kinds(a), [("finished", "w1")])

    def test_needs_you_once_per_prompt(self):
        a = self.app(PERM)
        self.ticks(a, 3)
        self.assertEqual(self.kinds(a), [("needs_you", "w1")])

    def test_hook_failure_is_a_notification_with_the_reason(self):
        a = self.app(IDLE)
        a.monitor_tick()
        a.on_hook({"event": "StopFailure", "session_id": "sid-w1", "error": "rate_limit", "detail": "limit reached"})
        n = a.notifications()[-1]
        self.assertEqual((n["kind"], n["name"]), ("failed", "w1"))
        self.assertIn("rate_limit", n["text"])

    def test_stop_hook_and_screen_finish_are_not_doubled(self):
        a = self.app(WORKING, IDLE, IDLE, IDLE)
        a.monitor_tick(); self.clock[0] += 3
        a.on_hook({"event": "Stop", "session_id": "sid-w1", "detail": "All done."})
        self.ticks(a, 3)
        self.assertEqual(self.kinds(a), [("finished", "w1")])
        self.assertIn("All done.", a.notifications()[0]["text"])

    def test_read_and_persisted(self):
        a = self.app(PERM)
        a.monitor_tick()
        s, _, b = a.handle("GET", "/api/notifications", GOOD, b"")
        self.assertEqual(json.loads(b)["unread"], 1)
        a.handle("POST", "/api/notifications-read", POST, b"{}")
        self.assertEqual(json.loads(a.handle("GET", "/api/notifications", GOOD, b"")[2])["unread"], 0)
        self.assertTrue((self.dir / "notifications.json").exists())


if __name__ == "__main__":
    unittest.main()
