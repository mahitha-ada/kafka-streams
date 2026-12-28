import unittest
from run import Trial, percentile


class Metrics(unittest.TestCase):
    def setUp(self):
        self.t = Trial("fixture")
        self.t.sent = {"a": 10, "b": 11}
        self.t.acks = {"a": 10.125, "b": 11.125}

    def stats(self):
        return self.t.report(10, 15, 20, 3)

    def test_buffered(self):
        self.t.record("b", 1, 16)
        self.t.record("a", 1, 17)
        r = self.stats()
        self.assertTrue(r["valid"])
        self.assertEqual(r["acknowledged_but_pending_at_window_end"], 2)
        self.assertEqual(r["peak_ack_minus_outputs"], 2)
        self.assertEqual(r["first_late_s"], 3)
        self.assertEqual(r["drain_ms"], 2000)
        self.assertEqual(r["output_p95_ms"], 7000)
        self.assertEqual(r["ack_p95_ms"], 125)

    def test_control(self):
        self.t.record("a", 1, 10.5)
        self.t.record("b", 1, 11.5)
        self.assertEqual(self.stats()["drain_ms"], 0)
        self.assertIsNone(self.stats()["first_late_s"])

    def test_missing(self):
        self.assertFalse(self.stats()["valid"])
        self.assertIsNone(self.stats()["drain_ms"])

    def test_bad_count(self):
        self.t.record("a", 2, 12)
        self.assertFalse(self.stats()["valid"])

    def test_duplicate(self):
        for k in "aba":
            self.t.record(k, 1, 12)
        self.assertFalse(self.stats()["valid"])

    def test_ack_failure(self):
        self.t.acks.pop("b")
        for k in "ab":
            self.t.record(k, 1, 12)
        self.assertFalse(self.stats()["valid"])

    def test_percentile(self):
        self.assertEqual(percentile(range(1, 101)), 95000)
        self.assertIsNone(percentile([]))


class Driver(unittest.TestCase):
    def test_real_process_pause_with_pipe_transport(self):
        import json
        import select
        import subprocess
        import sys
        from run import run_trial

        class Message:
            def __init__(self, line):
                self.line = line

            def value(self):
                return self.line

            def error(self):
                return None

        class Pipe:
            def poll(self, timeout):
                pass

            def produce(self, topic, key, value, on_delivery):
                self.assert_payload(key, value)
                child.stdin.write((key + "\n").encode())
                on_delivery(None, None)

            def assert_payload(self, key, value):
                assert json.loads(value)["content"] == key

        class Reader:
            def poll(self, timeout):
                if select.select([child.stdout], [], [], timeout)[0]:
                    return Message(child.stdout.readline())

        script = """import json, sys
for line in sys.stdin:
    print(json.dumps(dict(word=line.strip(), count=1)), flush=True)
"""
        with subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as child:
            try:
                baseline, fault = [run_trial(child, Pipe(), Reader(), "test", 2, 5, 1, paused)
                                   for paused in (False, True)]
                for result in (baseline, fault):
                    self.assertTrue(result["valid"])
                    self.assertEqual(result["unique_outputs"], 10)
                metric = "acknowledged_but_pending_at_window_end"
                self.assertEqual(baseline[metric], 0)
                self.assertEqual(fault[metric], 10)
            finally:
                child.kill()
