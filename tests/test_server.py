import json, unittest
from unittest import mock
import server, ctl
from screen import parse
from fakes import FakeTmux, IDLE, PERM, typed

TOKEN = "t" * 32
GOOD = {"Host": "127.0.0.1:8765", "Cookie": f"ctl={TOKEN}"}
POST = {**GOOD, "X-Ctl": "1", "Origin": "http://127.0.0.1:8765", "Content-Type": "application/json"}


def app(*screens, names=("s1",)):
    t = FakeTmux(*screens, names=list(names))
    return server.App(t, terminal=None, token=TOKEN, port=8765, log=lambda *a, **k: None), t


class SecurityTest(unittest.TestCase):
    def test_wrong_host_refused(self):  # DNS rebinding
        a, _ = app(IDLE)
        self.assertEqual(a.handle("GET", "/api/state", {**GOOD, "Host": "evil.example:8765"}, b"")[0], 403)

    def test_no_cookie_refused(self):
        a, _ = app(IDLE)
        self.assertEqual(a.handle("GET", "/api/state", {"Host": "127.0.0.1:8765"}, b"")[0], 401)
        self.assertEqual(a.handle("GET", "/api/state", {"Host": "127.0.0.1:8765", "Cookie": "ctl=wrong"}, b"")[0], 401)

    def test_token_link_sets_cookie(self):
        a, _ = app(IDLE)
        status, headers, _ = a.handle("GET", f"/?token={TOKEN}", {"Host": "localhost:8765"}, b"")
        self.assertEqual(status, 303)
        self.assertIn("HttpOnly", headers["Set-Cookie"]); self.assertIn("SameSite=Strict", headers["Set-Cookie"])

    def test_post_needs_header_and_same_origin(self):
        a, t = app(IDLE, typed("hi"), IDLE)
        body = json.dumps({"name": "s1", "text": "hi"}).encode()
        no_hdr = {k: v for k, v in POST.items() if k != "X-Ctl"}
        self.assertEqual(a.handle("POST", "/api/send", no_hdr, body)[0], 403)
        self.assertEqual(a.handle("POST", "/api/send", {**POST, "Origin": "http://evil.example"}, body)[0], 403)
        self.assertEqual(t.sent, [])


class ApiTest(unittest.TestCase):
    def post(self, a, path, data):
        s, _, b = a.handle("POST", path, POST, json.dumps(data).encode())
        return s, json.loads(b)

    def test_state_shows_prompt_with_widen_flags(self):
        a, _ = app(PERM)
        with mock.patch.object(ctl, "live_records", return_value={}), mock.patch.object(ctl, "session_id_of", return_value=None):
            s, _, b = a.handle("GET", "/api/state", GOOD, b"")
        p = json.loads(b)["sessions"][0]["prompt"]
        self.assertEqual(p["id"], parse(PERM).prompt_id)
        self.assertEqual([o["widen"] for o in p["options"]], [False, True, True, False])

    def test_send(self):
        a, t = app(IDLE, IDLE, typed("hello"), IDLE)
        with mock.patch.object(ctl, "mark_busy"):
            self.assertEqual(self.post(a, "/api/send", {"name": "s1", "text": "hello"})[0], 200)
        self.assertEqual(t.sent, [("paste", "hello"), "Enter"])

    def test_refusal_is_409_with_reason(self):
        a, t = app(IDLE, names=["s1"])
        s, b = self.post(a, "/api/send", {"name": "s1", "text": "/clear"})
        self.assertEqual(s, 409); self.assertIn("run commands", b["error"])

    def test_message_during_a_question_is_queued_not_typed(self):
        a, t = app(PERM)
        with mock.patch.object(ctl, "enqueue") as q:
            s, b = self.post(a, "/api/send", {"name": "s1", "text": "hello"})
        self.assertEqual((s, b["queued"]), (200, True)); q.assert_called_once()
        self.assertEqual(t.sent, [])

    def test_answer_widen_must_be_explicit(self):
        a, t = app(PERM)
        s, b = self.post(a, "/api/answer", {"name": "s1", "prompt_id": parse(PERM).prompt_id, "option": 2})
        self.assertEqual(s, 409); self.assertEqual(t.sent, [])

    def test_bad_json(self):
        a, _ = app(IDLE)
        self.assertEqual(a.handle("POST", "/api/send", POST, b"{nope")[0], 400)

    def test_unknown_route(self):
        a, _ = app(IDLE)
        self.assertEqual(a.handle("GET", "/api/nothing", GOOD, b"")[0], 404)


if __name__ == "__main__":
    unittest.main()


class StaticTest(unittest.TestCase):
    def test_app_js_needs_sign_in_and_csp_has_no_inline_scripts(self):
        a, _ = app(IDLE)
        self.assertEqual(a.handle("GET", "/app.js", {"Host": "127.0.0.1:8765"}, b"")[0], 401)
        s, h, body = a.handle("GET", "/app.js", GOOD, b"")
        self.assertEqual((s, h["Content-Type"]), (200, "text/javascript; charset=utf-8"))
        self.assertNotIn("'unsafe-inline'", server.CSP.split("script-src")[1].split(";")[0])
