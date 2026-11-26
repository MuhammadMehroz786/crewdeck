import json, unittest
from unittest import mock
import ctl, server
from screen import parse, Screen
from fakes import FakeTmux, IDLE, WORKING, PERM, UNKNOWN


class ReconcileTest(unittest.TestCase):
    def test_parsed_dialog_wins(self):
        s = server.reconcile(parse(PERM), {"status": "busy"})
        self.assertEqual((s["state"], bool(s.get("prompt"))), ("dialog", True))

    def test_official_waiting_without_parsed_dialog(self):
        s = server.reconcile(parse(UNKNOWN), {"status": "waiting", "waitingFor": "permission prompt"})
        self.assertEqual((s["state"], s["waiting"]), ("dialog", "permission prompt"))
        self.assertNotIn("prompt", s)

    def test_official_busy_rescues_unrecognised_screen(self):
        self.assertEqual(server.reconcile(parse(UNKNOWN), {"status": "busy"})["state"], "working")

    def test_background_work_does_not_hide_an_idle_input_box(self):
        # Claude reports busy while a background shell runs, but the session takes input (seen live 2026-11-26)
        self.assertEqual(server.reconcile(parse(IDLE), {"status": "busy"})["state"], "idle")

    def test_official_idle_rescues_unrecognised_screen(self):
        self.assertEqual(server.reconcile(parse(UNKNOWN), {"status": "idle"})["state"], "idle")

    def test_no_official_keeps_screen(self):
        self.assertEqual(server.reconcile(parse(WORKING), None)["state"], "working")


class OfficialStatusTest(unittest.TestCase):
    def test_parses_claude_agents_json_and_caches(self):
        out = json.dumps([{"sessionId": "a", "status": "busy", "kind": "interactive"}, {"kind": "background", "id": "x"}])
        with mock.patch.object(ctl.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=out)) as run:
            ctl._official_cache.clear()
            self.assertEqual(ctl.official_status()["a"]["status"], "busy")
            ctl.official_status()
            self.assertEqual(run.call_count, 1)

    def test_failure_returns_empty(self):
        with mock.patch.object(ctl.subprocess, "run", side_effect=FileNotFoundError):
            ctl._official_cache.clear()
            self.assertEqual(ctl.official_status(), {})


if __name__ == "__main__":
    unittest.main()
