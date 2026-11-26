import json, tempfile, unittest
import transcript

def write(lines):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    for l in lines:
        f.write(json.dumps(l) + "\n")
    f.close()
    return f.name

def turn(mid, model, i=0, o=0, cr=0, w5=0, w1=0):
    return {"type": "assistant", "message": {"id": mid, "model": model, "usage": {
        "input_tokens": i, "output_tokens": o, "cache_read_input_tokens": cr, "cache_creation_input_tokens": w5 + w1,
        "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1}}}}


class UsageTest(unittest.TestCase):
    def test_prices_each_message_once(self):
        t = turn("m1", "claude-opus-5-5", i=1_000_000, o=100_000)
        u = transcript.usage(write([t, t, t]))  # one message written as three lines
        self.assertAlmostEqual(u["cost"], 4.00 + 2.00)
        self.assertEqual((u["input"], u["output"]), (1_000_000, 100_000))

    def test_cache_prices(self):
        u = transcript.usage(write([turn("m1", "claude-sonnet-5-5", cr=1_000_000, w5=1_000_000, w1=1_000_000)]))
        self.assertAlmostEqual(u["cost"], 0.10 + 2 * 1.25 + 2 * 2)

    def test_models_priced_separately(self):
        u = transcript.usage(write([turn("a", "claude-haiku-5-5", o=1_000_000), turn("b", "claude-fable-5-2", o=1_000_000)]))
        self.assertAlmostEqual(u["cost"], 0.50 + 40)

    def test_context_is_the_last_turn(self):
        u = transcript.usage(write([turn("a", "claude-opus-5-5", i=10, cr=90_000), turn("b", "claude-opus-5-5", i=10, cr=250_000)]))
        self.assertEqual(u["context_pct"], 25)
        self.assertEqual(u["model"], "claude-opus-5-5")

    def test_unknown_model_counts_tokens_but_flags_cost(self):
        u = transcript.usage(write([turn("a", "some-other-model", o=500)]))
        self.assertEqual(u["output"], 500)
        self.assertTrue(u["unpriced"])

    def test_incremental_reads(self):
        p = write([turn("a", "claude-opus-5-5", o=1_000_000)])
        transcript.usage(p)
        with open(p, "a") as f:
            f.write(json.dumps(turn("b", "claude-opus-5-5", o=1_000_000)) + "\n")
        self.assertAlmostEqual(transcript.usage(p)["cost"], 40)

    def test_no_file(self):
        self.assertIsNone(transcript.usage(None))


if __name__ == "__main__":
    unittest.main()
