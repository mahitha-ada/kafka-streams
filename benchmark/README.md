# Kafka Chaos Engineering Benchmark

Can Kafka acknowledge every input while the stream processor produces no visible results? This experiment compares a normal run with a controlled JVM pause in the existing Micronaut word-count application.

## Quick start

From the repository root, use Docker with Compose v2 supporting `up --wait`, Linux containers, a POSIX shell and internet access for dependencies. The first build downloads Gradle, images and libraries. Allow several minutes. No separate demo startup is needed.

```sh
sh benchmark/run.sh
# Longer comparison with alternating order across five pairs
sh benchmark/run.sh --repeat 5 --seconds 15 --rate 25 --late 3
```

The runner prints trial summaries to stderr and saves raw events and settings in `benchmark/results/<run>/report.json`. A nonzero exit means the build or experiment failed or a trial was invalid. Check stderr before interpreting results. The GitHub Actions workflow runs a short experiment on pushes affecting benchmark files on the branch `benchmark/kafka-chaos`. It also supports manual runs once on the default branch.

## Protocol

1. Start one disposable KRaft broker with three partitions per topic and replication factor one. The JVM and probe share the broker's network namespace. No host ports, external clusters or employer data are used. Cleanup removes only this Compose project's resources.
2. Build the repo's Java 17 demo. Send two warm-up messages and wait for both outputs before measuring. The independent producer writes JSON directly to `text-messages` so the output processor can stop without also stopping ingress. This bypasses the demo REST endpoint.
3. In each condition send 20 events per second for 10 seconds by default. Use one distinct lowercase token per event so every committed `word-counts` result should have count one, even with aggregation caching. Read all three partitions with read_committed isolation.
4. In the fault condition suspend only the child JVM with SIGSTOP during the send window. Resume with SIGCONT in a finally block. The broker, producer and observer keep running. Stop new input at the window boundary in both conditions. Observe for up to 90 seconds, ending after complete delivery and two extra seconds of observation.
5. Alternate control-first and pause-first across pairs. A pair shares a broker and state store, with disjoint keys. Start a fresh command for independent environments. Record hardware, Docker limits, architecture, commit and CLI flags with any published results.

## Reading the report

| Field | Interpretation |
| --- | --- |
| ack_p95_ms | Send to producer delivery callback, nearest rank |
| output_p95_ms | Send to first valid observed output, nearest rank |
| acknowledged_but_pending_at_window_end | Inputs acknowledged before the boundary whose output was still unseen |
| peak_ack_minus_outputs | Largest cumulative acknowledgment count minus observed unique outputs. This is an application backlog proxy, distinct from Kafka consumer-group offset lag. |
| first_late_s | Earliest elapsed time an input exceeded the chosen output deadline, reconstructed from timestamps. Null if none. |
| drain_ms | Window end to last expected output, zero if already drained and null if incomplete |
| valid | All sent keys acknowledged and observed once at count one, with no recorded errors in the observation period |

Compare the pending count and output p95 against the matched control. If acknowledgment latency stays similar while pending counts and output latency rise, that supports the buffering hypothesis for this workload. A slow control may indicate batching, transaction commit delays or host contention. Report every pair and exclude invalid trials from latency comparisons, documenting why. A missing result by the deadline does not prove permanent loss.

Times are monotonic relative to each window. Delivery callbacks include polling overhead. The deadline defaults to 3 seconds. Allowed ranges are 1–200 events/s, 2–30 seconds, 1–10 pairs and 1–60 seconds for the deadline. The smoke test checks delivery, without imposing a required effect size.

## Research context

This is a focused extension of the failure-masking question in [Adapa and Singi Reddy, Quantifying Chaos Engineering Effectiveness in Event-Driven Microservices](https://doi.org/10.63278/jicrcr.vi.3334). Table 2 motivates following queued work beyond the injection window. The lab uses a single Kafka topology and a process pause. It cannot reproduce the paper's REST comparison, tool rankings or reported effect sizes. See also [Mahitha Adapa's Micronaut and Kafka Streams tutorial](https://devops.com/developing-real-time-event-processing-with-micronaut-and-kafka-streams-a-step-by-step-guide/).

## Local checks

```sh
python3 -m unittest discover -s benchmark -v
```

The tests use the Python standard library on POSIX. A child process connected through pipes verifies pause and recovery independently of Kafka. Only the Docker command runs the actual demo. No benchmark numbers are bundled.

## Example from a live run

[GitHub Actions run 52405975725](https://github.com/mahitha-ada/kafka-streams/actions/runs/52405975725) used revision `11324f4` with a six-second window and ten messages per second on an Ubuntu hosted runner.

| Observation | Control | JVM paused |
| --- | ---: | ---: |
| Acknowledgments | 60/60 | 60/60 |
| Acknowledged inputs awaiting output at window end | 14 | 60 |
| Producer acknowledgment p95 | 10.72 ms | 10.14 ms |
| Committed output p95 | 2,134.40 ms | 7,776.99 ms |
| Time to drain after window | 1,764.56 ms | 2,076.91 ms |
| Final unique outputs | 60 | 60 |

The producer saw similar acknowledgment times while the paused processor left every input awaiting output at the boundary. Both conditions ultimately produced all expected counts. This single pair illustrates the metric distinction. Repeat the experiment to estimate variability before drawing performance conclusions.
