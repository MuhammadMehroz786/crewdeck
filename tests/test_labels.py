import unittest
from unittest import mock
import ctl, server
from fakes import FakeTmux, IDLE


class LabelTest(unittest.TestCase):
    def setUp(self):
        self.store = {}
        p = [mock.patch.object(ctl, "load_state", side_effect=lambda: dict(self.store)),
             mock.patch.object(ctl, "save_state", side_effect=lambda k, v: self.store.__setitem__(k, v))]
        for x in p:
            x.start(); self.addCleanup(x.stop)

    def test_set_and_read(self):
        ctl.set_label("billing", "  Billing page  ")
        self.assertEqual(ctl.labels(), {"billing": "Billing page"})

    def test_clear(self):
        ctl.set_label("a", "x"); ctl.set_label("a", "")
        self.assertEqual(ctl.labels(), {})

    def test_rejects_bad_labels(self):
        for bad in ("x" * 61, "two\nlines", "tab\there", "\x1b[31mred"):
            with self.assertRaises(ctl.Refused):
                ctl.set_label("a", bad)
        with self.assertRaises(ctl.Refused):
            ctl.set_label("Bad Name", "ok")
        self.assertEqual(self.store, {})

    def test_server_shows_label_and_can_set_it(self):
        a = server.App(FakeTmux(IDLE, names=["s1"]), None, "t" * 32, 8770, log=lambda *a, **k: None)
        with mock.patch.object(ctl, "session_id_of", return_value=None), mock.patch.object(ctl, "live_records", return_value={}):
            a.act("label", {"name": "s1", "label": "Landing page"})
            self.assertEqual(a.state()["sessions"][0]["label"], "Landing page")


if __name__ == "__main__":
    unittest.main()


class RoleTest(LabelTest):
    def test_role_set_and_cleared(self):
        ctl.set_role("web", " Builder ")
        self.assertEqual(ctl.roles(), {"web": "Builder"})
        ctl.set_role("web", "")
        self.assertEqual(ctl.roles(), {})

    def test_role_limits(self):
        for bad in ("x" * 31, "a\nb"):
            with self.assertRaises(ctl.Refused):
                ctl.set_role("web", bad)

    def test_recruit_starts_names_and_roles(self):
        from fakes import FakeTmux, IDLE
        t = FakeTmux(IDLE, names=[])
        ctl.recruit(t, "writer-1", "/tmp", role="Writer", label="Landing page copy")
        self.assertEqual(t.made, [("writer-1", "/tmp")])
        self.assertEqual((ctl.roles(), ctl.labels()), ({"writer-1": "Writer"}, {"writer-1": "Landing page copy"}))

    def test_recruit_checks_role_before_starting(self):
        from fakes import FakeTmux, IDLE
        t = FakeTmux(IDLE, names=[])
        with self.assertRaises(ctl.Refused):
            ctl.recruit(t, "w", "/tmp", role="x" * 40)
        self.assertEqual(t.made, [])

    def test_server_state_has_role(self):
        a = server.App(FakeTmux(IDLE, names=["s1"]), None, "t" * 32, 8770, log=lambda *a, **k: None)
        with mock.patch.object(ctl, "session_id_of", return_value=None), mock.patch.object(ctl, "live_records", return_value={}):
            a.act("role", {"name": "s1", "role": "Reviewer"})
            self.assertEqual(a.state()["sessions"][0]["role"], "Reviewer")
