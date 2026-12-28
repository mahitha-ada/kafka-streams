# Kafka Chaos Engineering Benchmark

Can Kafka acknowledge every input while the stream processor produces no visible results? This experiment compares a normal run with a controlled JVM pause in the existing Micronaut word-count application.

## Quick start

From the repository root, use Docker with Compose v2 supporting `up --wait`, Linux containers, a POSIX shell and internet access for dependencies. The first build downloads Gradle, images and libraries. Allow several minutes. No separate demo startup is needed.

```sh
sh benchmark/run.sh
# Longer comparison with alternating order across five pairs
sh benchmark/run.sh --repeat 5 --seconds 15 --rate 25 --late 3
```

The runner prints trial summaries to stderr and saves raw events and settings in `benchmark/results/<run>/report.json`. A nonzero exit means the build or experiment failed or a trial was invalid. Check stderr before interpreting results. The GitHub Actions workflow runs five pairs and checks the event timestamps on pushes affecting benchmark files on the branch `benchmark/kafka-chaos`. It also supports manual runs once on the default branch.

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

Times are monotonic relative to each window. Delivery callbacks include polling overhead. The deadline defaults to 3 seconds. Allowed ranges are 1–200 events/s, 2–30 seconds, 1–10 pairs and 1–60 seconds for the deadline. The workflow checks delivery, without imposing a required effect size.

## Research context

This is a focused extension of the failure-masking question in [Adapa and Singi Reddy, Quantifying Chaos Engineering Effectiveness in Event-Driven Microservices](https://doi.org/10.63278/jicrcr.vi.3334). Table 2 motivates following queued work beyond the injection window. The lab uses a single Kafka topology and a process pause. It cannot reproduce the paper's REST comparison, tool rankings or reported effect sizes. See also [Mahitha Adapa's Micronaut and Kafka Streams tutorial](https://devops.com/developing-real-time-event-processing-with-micronaut-and-kafka-streams-a-step-by-step-guide/).

## Local checks

```sh
python3 -m unittest discover -s benchmark -v
```

The tests use the Python standard library on POSIX. A child process connected through pipes verifies pause and recovery independently of Kafka. Only the Docker command runs the actual demo.

## Results

![Control and paused latency with separate scales for acknowledgments and committed output](latency.svg)

### Five paired trials

In [five paired trials](https://github.com/mahitha-ada/kafka-streams/actions/runs/52406733411), Kafka acknowledged all 600 inputs. During the pause, 300 of 300 inputs were still awaiting output at the end of the send window, compared with 78 of 300 in the control. All 600 expected outputs eventually arrived. Median trial p95 output latency was **3.65× as high** during the pause.

| Median across five trials | Control | Processor paused |
| --- | ---: | ---: |
| Producer acknowledgment p95 (ms) | 10.19 | 10.15 |
| Committed output p95 (ms) | 2,122.69 | 7,756.12 |
| Acknowledged inputs still pending out of 60 | 16 | 60 |
| Time to drain after sending stopped (ms) | 1,545.65 | 2,056.27 |

Each pair below shows **control / paused**. All times are milliseconds. Pending counts are measured at the end of the six-second send window.

| Pair | First condition | Ack p95 | Output p95 | Pending | Drain |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Control | 10.88 / 10.15 | 2,134.09 / 7,809.52 | 14 / 60 | 1,755.11 / 2,109.86 |
| 2 | Paused | 10.19 / 10.15 | 2,123.66 / 7,770.96 | 16 / 60 | 1,547.57 / 2,068.57 |
| 3 | Control | 10.17 / 10.15 | 2,122.69 / 7,756.12 | 16 / 60 | 1,540.30 / 2,056.27 |
| 4 | Paused | 10.20 / 10.15 | 2,120.20 / 7,739.66 | 16 / 60 | 1,545.65 / 2,039.68 |
| 5 | Control | 10.18 / 10.16 | 2,120.66 / 7,737.92 | 16 / 60 | 1,541.93 / 2,037.72 |

#### Reproduce this comparison

[Revision fa86d54](https://github.com/mahitha-ada/kafka-streams/commit/fa86d54f02933bfffa0b6939428be69ad2b64659) ran on one GitHub-hosted Ubuntu runner. The ten trials shared a warmed broker and JVM, with a different key for every message. The initial single-pair smoke test is excluded.

```sh
sh benchmark/run.sh --seconds 6 --rate 10 --repeat 5
# Set RUN_ID to the directory name printed under benchmark/results
python3 benchmark/verify.py "benchmark/results/$RUN_ID/report.json"
```

The workflow uploads the event report as the kafka-chaos artifact. [Trial summaries](results-five-pairs.json) are retained in the repository. Each p95 is computed within a trial using nearest rank. The comparison divides the two medians of trial p95s. These observations illustrate how acknowledgments can obscure a stalled processor in this configuration. They do not establish a general performance ratio for other deployments.

[Paper and software citations](../README.md#citation) · [Report a reproduction](https://github.com/mahitha-ada/kafka-streams/issues/new?template=reproduction.yml)
