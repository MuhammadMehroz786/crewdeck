import json, unittest
from unittest import mock
import ctl, server
from fakes import FakeTmux, IDLE, WORKING, PERM, typed

TOKEN = "t" * 32
POST = {"Host": "127.0.0.1:8770", "Cookie": f"ctl={TOKEN}", "X-Ctl": "1", "Origin": "http://127.0.0.1:8770"}


class Store(unittest.TestCase):
    def setUp(self):
        self.store = {}
        for p in (mock.patch.object(ctl, "load_state", side_effect=lambda: json.loads(json.dumps(self.store))),
                  mock.patch.object(ctl, "save_state", side_effect=lambda k, v: self.store.__setitem__(k, v)),
                  mock.patch.object(ctl, "official_status", return_value={}),
                  mock.patch.object(ctl, "session_id_of", return_value=None),
                  mock.patch.object(ctl, "live_records", return_value={})):
            p.start(); self.addCleanup(p.stop)


class EnterRetryTest(Store):
    def test_presses_enter_again_once_if_text_is_still_there(self):
        t = FakeTmux(IDLE, typed("hello"), typed("hello"), WORKING)
        ctl.send(t, "s1", "hello")
        self.assertEqual(t.sent, [("paste", "hello"), "Enter", "Enter"])

    def test_gives_up_after_one_retry(self):
        t = FakeTmux(IDLE, typed("hello"), typed("hello"), typed("hello"))
        with self.assertRaisesRegex(ctl.Refused, "not sent"):
            ctl.send(t, "s1", "hello")
        self.assertEqual(t.sent, [("paste", "hello"), "Enter", "Enter"])


class QueueTest(Store):
    def test_enqueue_validates_like_send(self):
        for bad in ("/clear", "!ls", "exit", "a\nb"):
            with self.assertRaises(ctl.Refused):
                ctl.enqueue("s1", bad)
        self.assertEqual(ctl.queued(), [])

    def test_page_send_to_busy_session_is_queued_then_delivered_in_order(self):
        t = FakeTmux(WORKING, names=["s1"])
        a = server.App(t, None, TOKEN, 8770, log=lambda *a, **k: None)
        for text in ("first", "second"):
            s, _, b = a.handle("POST", "/api/send", POST, json.dumps({"name": "s1", "text": text}).encode())
            self.assertEqual((s, json.loads(b)["queued"]), (200, True))
        self.assertEqual(t.sent, [])
        self.assertEqual({q["actor"] for q in ctl.queued()}, {"you"})
        a.deliver_queue()  # still working: nothing goes
        self.assertEqual(t.sent, [])
        t.screens = [IDLE, IDLE, typed("first"), WORKING]
        a.deliver_queue()
        self.assertEqual(t.sent, [("paste", "first"), "Enter"])
        self.assertEqual([q["text"] for q in ctl.queued()], ["second"])

    def test_dialog_holds_the_queue(self):
        t = FakeTmux(PERM, names=["s1"])
        a = server.App(t, None, TOKEN, 8770, log=lambda *a, **k: None)
        ctl.enqueue("s1", "hello")
        a.deliver_queue()
        self.assertEqual(t.sent, [])
        self.assertEqual(len(ctl.queued()), 1)


if __name__ == "__main__":
    unittest.main()
