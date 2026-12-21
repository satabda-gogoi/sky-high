# Model Engine & Benchmarks: GPT-6.1 Terra and OSWorld 2.1

## 1. Model Foundation: GPT-6.1 Terra

**OpenAI Skydive** is an execution harness and real-time desktop interface powered by **GPT-6.1 Terra** (rather than a separate model family).

| Attribute | Specification (Confirmed / Reported) |
| :--- | :--- |
| **Underlying Model** | **GPT-6.1 Terra** (GPT-6 family, released October 26, 2026) |
| **Role** | Cost-efficient, low-latency multimodal model tuned for high-volume agentic, visual reasoning, and computer-use workloads |
| **Context Window** | ~**1.05M tokens** |
| **API Token Pricing** | **$1 / 1M input tokens**, **$5 / 1M output tokens** |
| **System Card** | Evaluated in the *Addendum to the GPT-6 Astra System Card for GPT-6.1 Terra* |
| **Skydive Launch** | December 14, 2026 (macOS ChatGPT desktop app first, followed by Windows) |
| **Plan Availability** | ChatGPT Pro (Pro 100, Pro 200, Pro 500) and Business Premium (regional rollout constraints apply) |

### Why Continuous Streaming Matters for Inference Efficiency

In legacy screenshot-loop computer-use harnesses, every click or keystroke incurred a full cold or semi-cold round-trip:

1. Wait for OS UI to settle $\rightarrow$ capture static PNG $\rightarrow$ upload image $\rightarrow$ prefill/reason $\rightarrow$ emit one tool call $\rightarrow$ block until execution finishes.

With Skydive, **GPT-6.1 Terra** maintains a **continuous observation–action loop** inside an active multimodal session:

- **Continuous Time & Motion Perception:** Live H.264 video frames stream alongside raw audio tokens, allowing the model to track scrolling inertia, drag-and-drop state, progress bars, and animations without explicit "wait" polling turns.
- **Overlapped Planning & Execution:** The model can emit sequences of high-confidence UI actions while receiving immediate visual feedback from the next streamed frames—and pivot mid-stream if the user speaks a correction.

---

## 2. Speed Tiers & Throughput

OpenAI exposes configurable operating speed tiers inside Skydive depending on subscription level:

| Speed Tier | Relative Speedup vs. Legacy Screenshot Loop | Peak Action Rate | Tier Notes |
| :--- | :--- | :--- | :--- |
| **Default** | **~17× faster** | High-speed streaming | Standard real-time computer-use speed across eligible Pro / Business Premium plans |
| **Fastest** | **~26× faster** | **300+ clicks / minute** (~5 actions/sec) | Available on higher Pro tiers (such as Pro 500); maximizes throughput on repetitive or multi-step UI workflows |

> **Engineering Tradeoff:** At ~5 actions/second, input dispatch and video feedback approach closed-loop real-time control. Any lag in frame capture, encoder buffering, or DPI coordinate calibration causes missed clicks on fast-changing UIs (e.g., dropdowns, modal dialogs, or timeline scrubbers).

---

## 3. OSWorld 2.1 Benchmark Performance

OpenAI benchmarked Skydive on **OSWorld 2.1**, an evaluation suite of **108 long-horizon, multistep desktop workflows** spanning productivity applications, file management, browsers, and native OS tooling (where median human completion time is reported around **1.6 hours** per task).

```mermaid
xychart-beta
    title "Average OSWorld 2.1 Task Completion Time (Minutes)"
    x-axis ["Legacy Screenshot Loop (GPT-6.1 Terra)", "Skydive Streaming Loop (GPT-6.1 Terra)"]
    y-axis "Minutes per Task" 0 --> 12
    bar [11, 2]
```

### Benchmark Summary

| Metric | Legacy Screenshot Loop (`GPT-6.1 Terra`) | Skydive Streaming (`GPT-6.1 Terra`) | Notes |
| :--- | :--- | :--- | :--- |
| **Average Task Duration** | **~11 minutes / task** | **~2 minutes / task** | **~5.5×** wall-clock reduction on OSWorld 2.1 |
| **Task Completion Accuracy** | Baseline (`74.2%` reported on offline desktop interaction subset) | **Similar accuracy** to legacy screenshot loop | OpenAI did not publish a separate Skydive-only percentage in the launch disclosure, reporting accuracy parity at dramatically lower latency |
| **Reaction / Action Loop** | 1× (turn-based polling) | **17× (Default) – 26× (Fastest)** | Driven by continuous video/audio tokens replacing discrete screenshot-wait cycles |

### Key Takeaway

The primary breakthrough of Skydive is **not** a jump in static single-step visual accuracy over GPT-6.1 Terra's screenshot harness—it is **maintaining equivalent multi-step accuracy while compressing end-to-end wall-clock execution from ~11 minutes to ~2 minutes** and unlocking live human-in-the-loop voice steering.
