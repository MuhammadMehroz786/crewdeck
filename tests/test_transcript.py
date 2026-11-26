import json, os, tempfile, unittest
import transcript

def write(lines):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    for l in lines:
        f.write((json.dumps(l) if not isinstance(l, str) else l) + "\n")
    f.close()
    return f.name

U = lambda t, **k: {"type": "user", "timestamp": "2026-11-26T10:00:00Z", "message": {"role": "user", "content": t}, **k}
A = lambda c, **k: {"type": "assistant", "timestamp": "2026-11-26T10:00:05Z", "message": {"role": "assistant", "content": c}, **k}


class MessagesTest(unittest.TestCase):
    def test_user_and_assistant_text(self):
        p = write([U("hello"), A([{"type": "text", "text": "hi there"}])])
        self.assertEqual([(m["role"], m["text"]) for m in transcript.messages(p)],
                         [("user", "hello"), ("assistant", "hi there")])

    def test_skips_noise(self):
        p = write([U("<command-name>/clear</command-name>"), U("x", isMeta=True), U("y", isSidechain=True),
                   U([{"type": "tool_result", "content": "secret output"}]), "not json",
                   A([{"type": "thinking", "thinking": "hmm"}])])
        self.assertEqual(transcript.messages(p), [])

    def test_tool_use_is_summarised(self):
        p = write([A([{"type": "tool_use", "name": "Bash", "input": {"command": "ls -la", "description": "List files"}}])])
        self.assertEqual(transcript.messages(p), [{"role": "tool", "text": "Bash: List files", "ts": "2026-11-26T10:00:05Z"}])

    def test_limit_keeps_latest(self):
        p = write([U(f"m{i}") for i in range(10)])
        self.assertEqual([m["text"] for m in transcript.messages(p, limit=3)], ["m7", "m8", "m9"])

    def test_reads_only_the_tail_of_big_files(self):
        p = write([U("old " + "x" * 5000)] + [U(f"new{i}") for i in range(5)])
        got = transcript.messages(p, tail_bytes=800)
        self.assertEqual([m["text"] for m in got], [f"new{i}" for i in range(5)])

    def test_missing_file(self):
        self.assertEqual(transcript.messages("/no/such.jsonl"), [])

    def test_no_conversation_yet(self):
        self.assertEqual(transcript.messages(None), [])


if __name__ == "__main__":
    unittest.main()
