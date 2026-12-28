"""Cross-check a five-pair report against its event timestamps."""
import json
import sys
from pathlib import Path

from run import Trial


def verify(report):
    trials = report["trials"]
    settings = report["settings"]
    count = settings["seconds"] * settings["rate"]
    expected = {f"{name}{i}" for i in range(5) for name in ("control", "paused")}
    if len(trials) != 10 or {t["trial"] for t in trials} != expected:
        raise ValueError("Expected exactly five paired trials")
    for t in trials:
        name = t["trial"]
        audit = Trial(name)
        if not t["valid"] or len(t["events"]) != count:
            raise ValueError(f"{name}: invalid or incomplete trial")
        for e in t["events"]:
            key = e["key"]
            if not (0 <= e["sent_s"] < t["window_s"] and
                    e["sent_s"] <= min(e["ack_s"], e["output_s"]) and
                    max(e["ack_s"], e["output_s"]) <= t["observed_s"]):
                raise ValueError(f"{key}: inconsistent timestamps")
            audit.sent[key] = e["sent_s"]
            audit.acks[key] = e["ack_s"]
            audit.record(key, 1, e["output_s"])
        if set(audit.sent) != {f"{name}x{i}" for i in range(count)}:
            raise ValueError(f"{name}: missing or unexpected keys")
        rebuilt = audit.report(0, t["window_s"], t["observed_s"], settings["late"])
        for field, value in rebuilt.items():
            if field in ("events", "first_late_s"):
                continue
            if t[field] != value:
                raise ValueError(f"{name}: inconsistent {field}")
        print("VERIFIED", json.dumps({k: v for k, v in t.items() if k != "events"}))


if __name__ == "__main__":
    verify(json.loads(Path(sys.argv[1]).read_text()))
