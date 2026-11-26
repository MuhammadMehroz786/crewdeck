import unittest
import server


class TeamFeedTest(unittest.TestCase):
    def test_merges_in_time_order_with_speaker_and_target(self):
        log = [{"ts": "2026-11-26T20:00:00+0500", "actor": "you", "action": "send", "name": "head", "text": "plan the launch"},
               {"ts": "2026-11-26T20:01:00+0500", "actor": "head", "action": "send", "name": "web", "text": "build the page"},
               {"ts": "2026-11-26T20:01:30+0500", "actor": "you", "action": "answer", "name": "web", "option": 1}]
        msgs = {"head": [{"role": "assistant", "text": "On it.", "ts": "2026-11-26T15:00:30Z"}],
                "web": [{"role": "assistant", "text": "Page built.", "ts": "2026-11-26T15:05:00Z"},
                        {"role": "tool", "text": "Bash: npm run build", "ts": "2026-11-26T15:04:00Z"},
                        {"role": "user", "text": "build the page", "ts": "2026-11-26T15:01:01Z"}]}
        feed = server.team_feed(log, msgs)
        self.assertEqual([(f["from"], f["to"], f["text"]) for f in feed], [
            ("you", "head", "plan the launch"),
            ("head", "you", "On it."),
            ("head", "web", "build the page"),
            ("you", "web", "answered option 1"),
            ("web", None, "Page built."),
        ])

    def test_old_log_lines_without_timezone(self):
        feed = server.team_feed([{"ts": "2026-11-26 20:00:00", "actor": "you", "action": "send", "name": "a", "text": "x"}], {})
        self.assertEqual(feed[0]["text"], "x")

    def test_long_text_is_shortened(self):
        feed = server.team_feed([], {"a": [{"role": "assistant", "text": "y" * 2000, "ts": "2026-11-26T15:00:00Z"}]})
        self.assertLess(len(feed[0]["text"]), 800)
        self.assertTrue(feed[0]["more"])


if __name__ == "__main__":
    unittest.main()


class DoingTest(unittest.TestCase):
    def test_working_session_shows_latest_step(self):
        from unittest import mock
        import ctl
        from fakes import FakeTmux, WORKING
        a = server.App(FakeTmux(WORKING, names=["web"]), None, "t" * 32, 8770, log=lambda *a, **k: None)
        steps = [{"role": "assistant", "text": "Let me build it", "ts": "x"}, {"role": "tool", "text": "Bash: npm run build", "ts": "y"}]
        with mock.patch.object(ctl, "session_id_of", return_value="s"), mock.patch.object(ctl, "live_records", return_value={}), \
             mock.patch.object(server, "conversation_file", return_value="f"), \
             mock.patch.object(server.transcript, "messages", return_value=steps), mock.patch.object(server.transcript, "title", return_value=None):
            s = a.state()["sessions"][0]
        self.assertEqual(s["doing"], "Bash: npm run build")
