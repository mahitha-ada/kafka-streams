"""Local single-broker experiment. Only signal our own Java child."""
import argparse
import json
import math
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

INPUT, OUTPUT = "text-messages", "word-counts"
CLOCK = time.monotonic


def percentile(values, fraction=.95):
    return round(1000 * sorted(values)[math.ceil(len(values) * fraction) - 1], 2) if values else None


class Trial:
    def __init__(self, prefix):
        self.prefix = prefix
        self.sent, self.acks, self.outputs = {}, {}, {}
        self.duplicates, self.errors = [], []

    def record(self, key, count, now):
        if key not in self.sent or key in self.outputs or count != 1:
            self.duplicates.append([key, count])
        else:
            self.outputs[key] = now

    def report(self, start, end, stop, late):
        rows = []
        for k, t in self.sent.items():
            ack, out = self.acks.get(k), self.outputs.get(k)
            rows.append(dict(key=k, sent_s=t-start, ack_s=None if ack is None else ack-start,
                             output_s=None if out is None else out-start))
        window = [k for k, t in self.sent.items() if start <= t < end]
        masked = [k for k in window if self.acks.get(k, math.inf) < end
                  and self.outputs.get(k, math.inf) >= end]
        missing = sorted(self.sent.keys() - self.outputs.keys())
        events = [(v, 1) for v in self.acks.values()] + [(v, -1) for v in self.outputs.values()]
        pending, peak = 0, 0
        for _, change in sorted(events):
            pending += change
            peak = max(pending, peak)
        return dict(
            trial=self.prefix, window_s=end-start, observed_s=stop-start,
            sent=len(rows), acknowledged=len(self.acks), unique_outputs=len(self.outputs),
            window_sent=len(window), acknowledged_but_pending_at_window_end=len(masked),
            peak_ack_minus_outputs=peak, missing_at_deadline=missing,
            unexpected_or_repeated=self.duplicates, errors=self.errors,
            ack_p95_ms=percentile([v-self.sent[k] for k,v in self.acks.items()]),
            output_p95_ms=percentile([v-self.sent[k] for k,v in self.outputs.items()]),
            first_late_s=next((t+late-start for k,t in self.sent.items()
                               if t+late <= stop and self.outputs.get(k, math.inf) > t+late), None),
            drain_ms=None if missing else round(1000*max(0, max(self.outputs.values(), default=end)-end),2),
            valid=bool(window) and not (missing or self.duplicates or self.errors)
                  and self.sent.keys() == self.acks.keys(), events=rows)


def run_trial(app, producer, consumer, name, seconds, rate, late, pause):
    trial = Trial(name)

    def pump(wait):
        if app.poll() is not None:
            raise RuntimeError("Demo JVM exited. Check stderr.")
        producer.poll(0)
        msg = consumer.poll(max(0, min(.01, wait)))
        if msg is not None:
            if msg.error():
                raise RuntimeError(msg.error())
            value = json.loads(msg.value())
            trial.record(value["word"], value["count"], CLOCK())

    def delivery(key):
        def done(error, msg):
            if error:
                trial.errors.append(str(error))
            else:
                trial.acks[key] = CLOCK()
        return done

    if pause:
        app.send_signal(signal.SIGSTOP)
    try:
        start = CLOCK()
        deadline = start + seconds
        for i in range(seconds * rate):
            target = start + i / rate
            while CLOCK() < target:
                pump(target - CLOCK())
            if CLOCK() >= deadline:
                trial.errors.append("Generator missed target rate")
                break
            key = f"{name}x{i}"
            payload = json.dumps(dict(id=key, content=key, userId="benchmark"))
            trial.sent[key] = CLOCK()
            producer.produce(INPUT, key=key, value=payload, on_delivery=delivery(key))
            pump(0)
        while CLOCK() < deadline:
            pump(deadline - CLOCK())
    finally:
        if pause:
            app.send_signal(signal.SIGCONT)
    end = CLOCK()
    complete = None
    while CLOCK() < end + 90:
        pump(.01)
        if len(trial.outputs) == len(trial.acks) == len(trial.sent):
            complete = complete or CLOCK()
            if CLOCK() - complete >= 2:
                break
    return trial.report(start, end, CLOCK(), late)


def main(args):
    from confluent_kafka import Consumer, Producer, TopicPartition, OFFSET_BEGINNING
    from confluent_kafka.admin import AdminClient, NewTopic
    config = {"bootstrap.servers": "localhost:9092"}
    admin = AdminClient(config)
    for future in admin.create_topics([NewTopic(t, 3, 1) for t in (INPUT, OUTPUT)]).values():
        future.result(timeout=30)
    producer = Producer({**config, "acks": "all", "enable.idempotence": True, "message.timeout.ms": 30000})
    consumer = Consumer({**config, "group.id": "benchmark-reader", "enable.auto.commit": False,
                         "isolation.level": "read_committed", "fetch.wait.max.ms": 25})
    consumer.assign([TopicPartition(OUTPUT, p, OFFSET_BEGINNING) for p in range(3)])
    cmd = ["/opt/java/openjdk/bin/java", "-XX:ActiveProcessorCount=2", "-jar", "demo.jar"]
    app = subprocess.Popen(cmd, stdout=sys.stderr)
    results = []
    try:
        warm = run_trial(app, producer, consumer, "warm", 1, 2, args.late, False)
        if not warm["valid"]:
            raise RuntimeError(f"Warm-up failed: {warm}")
        for i in range(args.repeat):
            for pause in ([False, True] if i % 2 == 0 else [True, False]):
                name = ("paused" if pause else "control") + str(i)
                result = run_trial(app, producer, consumer, name, args.seconds, args.rate, args.late, pause)
                results.append(result)
                print(json.dumps({k:v for k,v in result.items() if k != "events"}, indent=2), file=sys.stderr)
                if not result["valid"]:
                    break
            if not results[-1]["valid"]:
                break
    finally:
        app.terminate()
        try:
            app.wait(timeout=10)
        except subprocess.TimeoutExpired:
            app.kill()
            app.wait()
        consumer.close()
    print(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(), settings=vars(args),
                          broker="apache/kafka:3.9.1", trials=results), indent=2))
    return 0 if all(t["valid"] for t in results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rate", type=int, default=20, choices=range(1, 201), metavar="1..200")
    parser.add_argument("--seconds", type=int, default=10, choices=range(2, 31))
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 11))
    parser.add_argument("--late", type=int, default=3, choices=range(1, 61), metavar="1..60")
    sys.exit(main(parser.parse_args()))
