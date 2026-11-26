import unittest
import ctl
from screen import parse, Screen
from fakes import IDLE, WORKING, UNKNOWN, PERM

def run_seq(*snapshots):
    """Feed snapshots through events(); return the events from each poll."""
    state, out = {}, []
    for snap in snapshots:
        ev, state = ctl.events(state, {n: parse(t) for n, t in snap.items()})
        out.append(ev)
    return out


class EventsTest(unittest.TestCase):
    def test_new_prompt_once(self):
        out = run_seq({"a": PERM}, {"a": PERM})
        self.assertEqual(len(out[0]), 1)
        self.assertIn("a", out[0][0]); self.assertIn(parse(PERM).prompt_id, out[0][0])
        self.assertEqual(out[1], [])

    def test_second_prompt(self):
        out = run_seq({"a": PERM}, {"a": PERM.replace("fixture-perm.txt", "other.txt")})
        self.assertEqual(len(out[1]), 1)

    def test_finished_needs_two_idle_polls(self):
        out = run_seq({"a": WORKING}, {"a": IDLE}, {"a": IDLE}, {"a": IDLE})
        self.assertEqual([len(e) for e in out], [0, 0, 1, 0])
        self.assertIn("finished", out[2][0])

    def test_idle_blip_is_not_finished(self):
        out = run_seq({"a": WORKING}, {"a": IDLE}, {"a": WORKING})
        self.assertEqual(out, [[], [], []])

    def test_unknown_once(self):
        out = run_seq({"a": IDLE}, {"a": UNKNOWN}, {"a": UNKNOWN})
        self.assertEqual([len(e) for e in out], [0, 1, 0])

    def test_gone_once(self):
        out = run_seq({"a": IDLE}, {}, {})
        self.assertEqual([len(e) for e in out], [0, 1, 0])
        self.assertIn("gone", out[1][0])

    def test_idle_quiet(self):
        self.assertEqual(run_seq({"a": IDLE}, {"a": IDLE}, {"a": IDLE}), [[], [], []])


if __name__ == "__main__":
    unittest.main()


class WatchFixesTest(unittest.TestCase):
    def test_ignores_own_session(self):
        state, out = {}, []
        for snap in ({"head": WORKING, "a": WORKING}, {"head": IDLE, "a": IDLE}, {"head": IDLE, "a": IDLE}):
            ev, state = ctl.events(state, {n: parse(t) for n, t in snap.items()}, ignore={"head"})
            out += ev
        self.assertEqual(out, ["a: finished"])

    def test_second_watcher_is_refused(self):
        import tempfile, pathlib
        d = pathlib.Path(tempfile.mkdtemp())
        first = ctl.watch_lock("head", d)
        with self.assertRaises(ctl.Refused):
            ctl.watch_lock("head", d)
        other = ctl.watch_lock("cli", d)  # a different actor may watch
        first.close(); other.close()
        ctl.watch_lock("head", d).close()  # free again once the first ends
