import json, os, unittest
from unittest import mock
import ctl, server, hook
from fakes import FakeTmux, IDLE

TOKEN = "t" * 32
H = {"Host": "127.0.0.1:8770", "Authorization": f"Bearer {TOKEN}"}


class HookScriptTest(unittest.TestCase):
    def test_keeps_only_what_the_page_needs(self):
        e = hook.event({"hook_event_name": "StopFailure", "session_id": "s", "error": "rate_limit",
                        "error_details": "limit reached", "transcript_path": "/x", "tool_input": {"command": "secret"}})
        self.assertEqual(e, {"event": "StopFailure", "session_id": "s", "error": "rate_limit", "detail": "limit reached"})

    def test_stop_keeps_a_short_last_message(self):
        e = hook.event({"hook_event_name": "Stop", "session_id": "s", "last_assistant_message": "x" * 900})
        self.assertEqual(len(e["detail"]), 300)

    def test_never_raises(self):
        with mock.patch.object(hook.sys, "stdin", mock.Mock(read=lambda: "not json")):
            self.assertEqual(hook.main(), 0)


class HookEndpointTest(unittest.TestCase):
    def setUp(self):
        self.app = server.App(FakeTmux(IDLE, names=[]), None, TOKEN, 8770, log=lambda *a, **k: None)
        self.got = []
        self.app.on_hook = self.got.append

    def post(self, headers, body):
        return self.app.handle("POST", "/hook", headers, json.dumps(body).encode())[0]

    def test_needs_bearer_token(self):
        self.assertEqual(self.post({"Host": "127.0.0.1:8770"}, {"event": "Stop"}), 401)
        self.assertEqual(self.post({**H, "Authorization": "Bearer nope"}, {"event": "Stop"}), 401)
        self.assertEqual(self.got, [])

    def test_accepts_known_events(self):
        self.assertEqual(self.post(H, {"event": "Stop", "session_id": "s"}), 200)
        self.assertEqual(self.got[0]["event"], "Stop")

    def test_rejects_unknown_events(self):
        self.assertEqual(self.post(H, {"event": "Whatever"}), 400)


class LaunchTest(unittest.TestCase):
    def test_sessions_we_start_carry_the_hooks(self):
        t = FakeTmux(IDLE, names=[])
        with mock.patch.object(ctl, "load_state", return_value={}), mock.patch.object(ctl, "save_state"):
            ctl.recruit(t, "w1", "/tmp")
        self.assertIn(f"--settings {ctl.HOOK_SETTINGS}", t.sent[0][1])

    def test_hook_settings_file_is_valid(self):
        ctl.write_settings()
        d = json.loads(open(ctl.HOOK_SETTINGS).read())
        self.assertEqual(set(d["hooks"]), {"Stop", "StopFailure", "Notification", "PermissionRequest"})


if __name__ == "__main__":
    unittest.main()
