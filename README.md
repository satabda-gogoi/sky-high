# Sky High

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

**Sky High** is an open-source technical research and architecture exploration project focused on real-time multimodal desktop AI agents. Its initial dossier presents a Windows-prioritized, primary-source-verified technical breakdown of **OpenAI Skydive** (launched December 14, 2026).

---

## Executive Summary

**OpenAI Skydive** replaces legacy, turn-based screenshot-loop computer-use agents with a **continuous multimodal streaming harness** inside the ChatGPT desktop app, powered by **GPT-6.1 Terra**:

- **Live Streaming Pipeline:** Streams continuous **H.264 desktop video** and **raw microphone audio tokens** over **WebRTC**, supporting mid-sentence voice interruptions (barge-in) and live on-screen visual overlays.
- **Throughput & Benchmarks:** Achieves **17× (Default)** to **26× (Fastest)** action speedups (up to **300+ clicks/minute**), compressing **OSWorld 2.1** average task durations from **~11 minutes** down to **~2 minutes** at comparable accuracy.
- **Windows Client Floor:** Supports **Windows 10 version 2004 (Build 19041) or later** (including Windows 11), aligning with modern GPU-backed capture (`Windows.Graphics.Capture`), overlay capture exclusion (`WDA_EXCLUDEFROMCAPTURE`), and UIPI/UAC privilege boundaries (following the initial macOS 26+ launch).
- **Safety Stack:** Pairs **GPT-6.1 Terra** with a synchronous two-tier guardrail system (**Tier-1 real-time activation probes** + **Tier-2 fast reasoning reviewer**) alongside local kill switches (**physical mouse override**, **double-`Esc`**, and UI **Stop**).

```mermaid
flowchart LR
    subgraph Local["Local Privileged Client (Windows Build 19041+ / macOS 26+)"]
        Cap["Live Screen Capture (H.264)"]
        Mic["Microphone Raw Audio"]
        Exec["OS Input Injector (SendInput / CGEvent)"]
        Overlay["Click-Through Visual Overlay"]
        Kill["Local Kill Switches (Mouse Override / Double-Esc)"]
    end

    subgraph Cloud["OpenAI Cloud Inference & Safety"]
        RTC["Bidirectional WebRTC Media + Data Stream"]
        Terra["GPT-6.1 Terra Continuous Observation-Action Loop"]
        Guard["Two-Tier Safety Stack (Tier-1 Probes + Tier-2 Reviewer)"]
    end

    Cap --> RTC
    Mic --> RTC
    RTC --> Terra
    Terra --> Guard
    Guard -->|"Structured Action Payloads (up to 300+ clicks/min)"| Exec
    Terra -->|"Overlay Highlights & Annotations"| Overlay
    Kill -.->|"Immediate Local Halt"| Exec
```

---

## Technical Research Dossier

| Document | Focus |
| :--- | :--- |
| [Architecture & Streaming Pipeline](./docs/architecture-and-streaming.md) | WebRTC media/data transport, continuous H.264 + raw audio token loop, **Windows deep dive** (`WGC`, `SendInput`, DPI scaling, UIPI/UAC, `WDA_EXCLUDEFROMCAPTURE` overlays), and macOS comparison. |
| [Model Engine & Benchmarks](./docs/benchmarks-and-model.md) | **GPT-6.1 Terra** specs (`1.05M` context, `$1/$5` per 1M tokens), `17×`/`26×` speed tiers, and **OSWorld 2.1** (~11 min $\rightarrow$ ~2 min) performance analysis. |
| [Security, Threat Model & Guardrails](./docs/security-and-guardrails.md) | High-velocity blast radius, indirect prompt injection via rendered pixels, Windows integrity isolation, and the **two-tier activation probe + reasoning reviewer** safety stack. |

---

## Epistemic Standards

OpenAI has not open-sourced Skydive's desktop client or internal wire protocols. Across this repository:
- **Confirmed** facts come directly from OpenAI announcements, Help Center system requirements, and the *GPT-6.1 Terra* system card addendum.
- **Reported** details reflect third-party technical inspections and demos.
- **Architectural Analysis** clearly labels engineering mappings to standard Windows (Win32/WinRT) and macOS OS primitives.

---

## Phase 1: Coordinate Fine-Tuning Dataset Pipeline (Windows)

Sky High includes a Windows UI Automation (UIA) assisted dataset pipeline to build normalized `[0, 1000]` coordinate training datasets for tiny VLMs (**Qwen2.5-VL-3B** / **Qwen3-VL-2B** via **Unsloth**) without manual screenshot labeling:

```powershell
# 1. Create and activate venv (Python 3.10-3.13 recommended)
uv venv .venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -e ".[dev]"

# 2. Harvest controls from Desktop, File Explorer, Windows Search, or Notepad
sky-high-harvest --target foreground --delay 3

# Or interactively record pre-click screenshots while using Windows apps (F9 pause, F10 stop)
sky-high-record

# 3. Resize/compress safely with [0..1000] coordinate normalization & tiny-icon filtering
sky-high-preprocess --profile compact_768_webp65

# 4. Visually verify crosshairs on compressed images (outputs to data/preview/)
sky-high-verify

# 5. Export session-split train/val JSONL for Unsloth Vision on Google Colab
sky-high-export
```

See [training/train_unsloth_vision.py](./training/train_unsloth_vision.py) for the Google Colab QLoRA fine-tuning script. Note that `data/` is gitignored so personal desktop screenshots are never pushed to GitHub.

---

## License

Licensed under the [Apache License, Version 2.0](./LICENSE). See [NOTICE](./NOTICE) for attribution details.
