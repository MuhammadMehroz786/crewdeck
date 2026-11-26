import json, os, tempfile, pathlib, unittest
from unittest import mock
import ctl, server
from screen import parse
from fakes import FakeTmux, IDLE, PERM, perm_at, typed

PID = parse(PERM).prompt_id
HEAD_ENV = {"CTL_ACTOR": "head"}


class SendWordsTest(unittest.TestCase):
    def test_quit_words_and_trailing_backslash(self):
        for m in ("exit", " quit ", ":q", "Exit", "hello \\"):
            t = FakeTmux(IDLE)
            with self.assertRaises(ctl.Refused):
                ctl.send(t, "s1", m)
            self.assertEqual(t.sent, [])

    def test_head_cannot_message_itself(self):
        with mock.patch.dict(os.environ, HEAD_ENV):
            with self.assertRaises(ctl.Refused):
                ctl.send(FakeTmux(IDLE), "head", "hello")


class HeadContainmentTest(unittest.TestCase):
    def test_no_widening_answers_on_the_head(self):
        t = FakeTmux(PERM)
        with self.assertRaisesRegex(ctl.Refused, "head"):
            ctl.answer(t, "head", PID, 2, widen=True)
        self.assertEqual(t.sent, [])

    def test_name_head_is_reserved(self):
        t = FakeTmux(IDLE, names=[])
        with self.assertRaises(ctl.Refused):
            ctl.start(t, "head", "/tmp", "claude")
        self.assertEqual(t.made, [])

    def test_head_recruits_in_auto_mode_never_bypass(self):
        t = FakeTmux(IDLE, names=[])
        with mock.patch.dict(os.environ, HEAD_ENV), mock.patch.object(ctl, "load_state", return_value={}), mock.patch.object(ctl, "save_state"):
            ctl.recruit(t, "w1", "/tmp")
        self.assertEqual(t.sent[0], ("text", ctl.with_hooks("claude --permission-mode auto", guarded=True)))
        self.assertNotIn("bypass", t.sent[0][1])

    def test_head_cannot_recruit_into_control_folders(self):
        for cwd in (str(pathlib.Path(ctl.__file__).parent), str(pathlib.Path(ctl.__file__).parent / "head"),
                    str(pathlib.Path.home() / ".claude"), str(pathlib.Path.home() / ".claude" / "projects")):
            t = FakeTmux(IDLE, names=[])
            with mock.patch.dict(os.environ, HEAD_ENV):
                with self.assertRaises(ctl.Refused):
                    ctl.recruit(t, "w1", cwd)
            self.assertEqual(t.made, [])


class SessionLockTest(unittest.TestCase):
    def test_second_action_on_same_session_refused(self):
        d = pathlib.Path(tempfile.mkdtemp())
        with ctl.session_lock("s1", d):
            with self.assertRaisesRegex(ctl.Refused, "another"):
                with ctl.session_lock("s1", d):
                    pass
            with ctl.session_lock("s2", d):
                pass


class RecordsTest(unittest.TestCase):
    def test_reused_pid_or_foreign_process_is_ignored(self):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "1.json").write_text(json.dumps({"pid": 111, "sessionId": "a"}))
        (d / "2.json").write_text(json.dumps({"pid": 222, "sessionId": "b"}))
        (d / "3.json").write_text(json.dumps({"pid": 333, "sessionId": "c"}))
        def kill(pid, sig):
            if pid == 111: raise PermissionError
        with mock.patch.object(ctl, "SESSIONS", d), mock.patch.object(ctl.os, "kill", side_effect=kill), \
             mock.patch.object(ctl, "processes", return_value={222: (1, "claude --enable-auto-mode"), 333: (1, "vim notes.txt")}):
            self.assertEqual(list(ctl.live_records()), ["b"])


class ServerRobustnessTest(unittest.TestCase):
    def app(self, *screens, names=("s1",)):
        return server.App(FakeTmux(*screens, names=list(names)), None, "t" * 32, 8770, log=self.logged.append and (lambda *a, **k: self.logged.append((a, k))))

    def setUp(self):
        self.logged = []

    def test_non_ascii_cookie(self):
        a = self.app(IDLE)
        self.assertEqual(a.handle("GET", "/api/state", {"Host": "127.0.0.1:8770", "Cookie": "ctl=é"}, b"")[0], 401)

    def test_unexpected_error_is_500(self):
        a = self.app(IDLE)
        with mock.patch.object(a, "state", side_effect=AttributeError("boom")):
            self.assertEqual(a.handle("GET", "/api/state", {"Host": "127.0.0.1:8770", "Cookie": "ctl=" + "t" * 32}, b"")[0], 500)

    def test_answer_log_names_what_was_approved(self):
        a = self.app(PERM, perm_at(4), IDLE)
        with mock.patch.object(ctl, "mark_busy"):
            a.act("answer", {"name": "s1", "prompt_id": PID, "option": 4})
        _, k = self.logged[-1]
        self.assertEqual((k["label"], k["prompt_id"]), ("No", PID))
        self.assertIn("touch", k["prompt"])

    def test_control_prompts_are_flagged(self):
        a = self.app(PERM.replace("touch /private", "python3 /Users/you/app/ctl.py answer head x 1 # /private"))
        with mock.patch.object(ctl, "live_records", return_value={}), mock.patch.object(ctl, "session_id_of", return_value=None):
            p = a.state()["sessions"][0]["prompt"]
        self.assertTrue(p["danger"])

    def test_new_by_page_cannot_be_named_head(self):
        a = self.app(IDLE, names=[])
        with self.assertRaises(ctl.Refused):
            a.act("new", {"name": "head", "cwd": "/tmp"})


if __name__ == "__main__":
    unittest.main()


class OddLinesTest(unittest.TestCase):
    def test_transcript_odd_shapes(self):
        import transcript
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        for line in ({"type": "user", "message": "just a string"}, {"type": "assistant", "message": {"content": [{"type": "text", "text": None}]}},
                     ["a list"], {"type": "ai-title", "aiTitle": "ok"}, '["x", "-title\\""]'):
            f.write((line if isinstance(line, str) else json.dumps(line)) + "\n")
        f.close()
        self.assertEqual(transcript.messages(f.name), [])
        self.assertEqual(transcript.title(f.name), "ok")

    def test_team_feed_skips_non_dict_log_lines(self):
        self.assertEqual(server.team_feed(["oops", 3, None], {}), [])
