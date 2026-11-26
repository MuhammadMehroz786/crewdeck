import json, pathlib, tempfile, unittest
from unittest import mock
import ctl, server
from fakes import FakeTmux, IDLE

TOKEN = "t" * 32
GOOD = {"Host": "127.0.0.1:8770", "Cookie": f"ctl={TOKEN}"}
POST = {**GOOD, "X-Ctl": "1", "Origin": "http://127.0.0.1:8770"}


class TaskTest(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        for p in (mock.patch.object(ctl, "STATE", d / "state.json"), mock.patch.object(ctl, "actor", return_value="head")):
            p.start(); self.addCleanup(p.stop)

    def test_add_move_assign(self):
        tid = ctl.add_task("Write landing copy", detail="three bullets", assignee="writer-1")
        t = ctl.tasks()[0]
        self.assertEqual((t["id"], t["lane"], t["assignee"], t["by"]), (tid, "todo", "writer-1", "head"))
        ctl.move_task(tid, "doing"); ctl.assign_task(tid, "")
        t = ctl.tasks()[0]
        self.assertEqual((t["lane"], t["assignee"]), ("doing", None))

    def test_validation(self):
        for bad in ({"title": ""}, {"title": "x" * 121}, {"title": "two\nlines"}, {"title": "ok", "assignee": "Bad Name"}):
            with self.assertRaises(ctl.Refused):
                ctl.add_task(**bad)
        tid = ctl.add_task("ok")
        with self.assertRaises(ctl.Refused):
            ctl.move_task(tid, "someday")
        with self.assertRaises(ctl.Refused):
            ctl.move_task("nope", "done")

    def test_page_board(self):
        a = server.App(FakeTmux(IDLE, names=[]), None, TOKEN, 8770, log=lambda *a, **k: None)
        s, _, b = a.handle("POST", "/api/task-add", POST, json.dumps({"title": "Check copy"}).encode())
        tid = json.loads(b)["id"]
        a.handle("POST", "/api/task-move", POST, json.dumps({"id": tid, "lane": "review"}).encode())
        tasks = json.loads(a.handle("GET", "/api/tasks", GOOD, b"")[2])["tasks"]
        self.assertEqual((tasks[0]["lane"], tasks[0]["by"]), ("review", "you"))
        a.handle("POST", "/api/task-delete", POST, json.dumps({"id": tid}).encode())
        self.assertEqual(json.loads(a.handle("GET", "/api/tasks", GOOD, b"")[2])["tasks"], [])


if __name__ == "__main__":
    unittest.main()
