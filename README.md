# Sky High

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](./pyproject.toml)
[![Base Model](https://img.shields.io/badge/Base%20Model-Qwen3--VL--2B-6366F1.svg)](./training/train_unsloth_vision.py)
[![Latest Adapter](https://img.shields.io/badge/Release-v0.7.0%20LoRA-10B981.svg)](https://github.com/satabda-gogoi/sky-high/releases/tag/v0.7.0)

**Sky High** is an open-source **Windows GUI coordinate-grounding model, automated dataset pipeline, and low-latency inference stack**. Built around **Qwen3-VL-2B** fine-tuned via **Unsloth QLoRA**, Sky High turns a raw desktop or window screenshot plus a short target prompt into exact normalized `[0, 1000]` screen coordinates:

```text
(Screenshot JPEG/WebP + "Target: Click the 'Confirm Order' button")  --->  {"x": 291, "y": 576}
```

Originally started from our architectural research into continuous real-time desktop agents ([`docs/`](./docs/architecture-and-streaming.md)), Sky High provides the specialized **eyes and clicking precision** (`87.03%` v7 validation accuracy across `9` Windows executables / `12+` UIs, **`262.1 ms`** steady GPU inference on a T4) designed to plug directly into an external Planner/Executor AI agent.

---

## Key Highlights

- **Zero-Manual-Labeling Dataset Pipeline (`v1` -> `v7`):** Harvests interactive Windows UI Automation (`UIA`) bounding boxes and human pre-click demonstrations cleanly into normalized `[0, 1000]` JSONL splits (`train: 4,510` / `val: 925` in `v7`), complete with visibility quality gating (`--min-box-stddev`), ambiguous duplicate filtering (`--dedup-ambiguous`), shifted sub-crop augmentation (`--augment-shifts`), and per-app balancing (`--max-per-app`).
- **Strong Cross-App & Zero-Shot Generalization:** Trained across File Explorer, Desktop & Windows Taskbar, Windows Search, Start Menu, Notepad, Calculator (all 5 modes), Windows Settings, Control Panel, Character Map, Microsoft Edge, Google Chrome, and Opera GX (`87.03%` overall / `35.77` mean normalized distance on `v7`). Live `v6` testing on held-out unseen apps scored **`14 / 14` functional hits** across Character Map, Snipping Tool, Taskbar Search app launching, and an unseen HTML checkout UI.
- **Low-Latency Windows Capture & Serving Stack:** Asynchronous `dxcam` Desktop Duplication ring-buffer capture + OpenCV JPEG encoding (`22.1 ms` median locally) streaming over a persistent binary WebSocket (`/ws`) to an FP16-merged **vLLM** backend on Google Colab T4 via Cloudflare Tunnel (`262.1 ms` steady GPU / `787.8 ms` steady end-to-end).
- **Live Visual Debugger (`sky-high-eval`):** Flashes a non-activating translucent Win32 target ring on screen before clicking, verifies UIA `ControlFromPoint` hits automatically, and exports annotated step PNGs alongside a dark-mode `report.html` visual gallery.

---

## System Architecture

Sky High intentionally separates **GUI coordinate grounding** from **multi-step reasoning**:
- A separate **Planner / Brain LLM** decides *what* step to take next (`click`, `type_text`, `hotkey`, `drag`, `scroll`, `done`) and supplies concrete visible target names.
- **Sky High** acts as the fast specialist grounding tool (`ground(screenshot, prompt) -> (x, y)`), eliminating coordinate hallucination without slowing down general reasoning.

```mermaid
flowchart LR
    subgraph Win["Windows 10/11 Local Client (Low-Spec Friendly)"]
        Cap["FastScreenCapturer<br/>(DXcam Ring Buffer + OpenCV JPEG, ~22 ms)"]
        CLI["sky-high-ground / sky-high-eval<br/>(Overlay Marker + Esc Kill Switch)"]
        Exec["Win32 SendInput<br/>(Physical DPI-Mapped Click)"]
        Planner["Optional External Planner Agent"]
    end

    subgraph Server["GPU Inference Host (Colab T4 / Local GPU)"]
        Proxy["FastAPI + Binary WebSocket (/ws, /ground)<br/>training/serve_colab.py"]
        VLLM["vLLM FP16 Server<br/>Merged Qwen3-VL-2B (sky_high_v7)"]
    end

    Planner -->|"Target description"| CLI
    Cap -->|"JPEG + JSON prompt header"| Proxy
    Proxy -->|"OpenAI Vision Chat"| VLLM
    VLLM -->|"{x: 0..1000, y: 0..1000}"| Proxy
    Proxy -->|"Coordinates + infer_ms"| CLI
    CLI -->|"--execute"| Exec
```

---

## Model Progression & Benchmarks

### Iterative Evolution (`v1` -> `v7`)

All models fine-tune `Qwen3-VL-2B-Instruct-bnb-4bit` with `UnslothVisionDataCollator(..., train_on_responses_only=True)` and are evaluated deterministically (`do_sample=False`) on session-held-out `val.jsonl` splits (`valid_json_pct = 100.0%` across every version):

| Version | Training Setup & Dataset Changes | Val Samples | In-BBox Accuracy | Mean Norm Dist |
|---|---|---:|---:|---:|
| **v1** | Initial `Qwen2.5-VL` / `768px` baseline (`max_steps=60`, `4` apps) | `318` | `25.47%` | `213.09` |
| **v2** | Switched to `Qwen3-VL-2B` (`[0, 1000]` native), `train_on_responses_only=True`, `2` epochs, `r=32` | `318` | `73.90%` | `113.62` |
| **v3** | `compact_960_webp75` + `--rslora` (`5.66x` scaling destabilized vision layers -> regression) | `451` | `35.25%` | `143.55` |
| **v4** | Reverted to standard `1.0x` LoRA (`r=32, lora_alpha=32`), `2` epochs on `960px` | `451` | `73.61%` | `123.26` |
| **v5** | Visibility gate (`--min-box-stddev 3.0 --min-visible-ratio 0.5`), `3` epochs (`4` core apps) | `488` | **`88.32%`** | `37.50` |
| **v6** | Multi-app expansion (`8` apps: added Edge, Chrome, Opera GX, Calculator, Settings, Control Panel) + `--dedup-ambiguous` | `755` | `84.11%` | `47.04` |
| **v7** | Fixed Taskbar vs. foreground metadata, added icon/taskbar aliases + 6 rich web form/icon/dark-media UIs + all Calculator modes + Character Map | **`925`** | **`87.03%`** | **`35.77`** |

### v7 Validation Breakdown by Application (`925` samples)

| Executable / UI Scope | Val Samples | Valid JSON | In-BBox Accuracy | Mean Norm Dist |
|---|---:|---:|---:|---:|
| `notepad.exe` | `50` | `100.0%` | **`100.00%`** | `4.31` |
| `SearchApp.exe` *(Windows Search)* | `163` | `100.0%` | **`98.77%`** | `4.14` |
| `chrome.exe` *(Google Chrome + DOM)* | `127` | `100.0%` | **`94.49%`** | `29.21` |
| `ApplicationFrameHost.exe` *(Calculator + Settings)* | `149` | `100.0%` | **`92.62%`** | `45.40` |
| `explorer.exe` *(Explorer, Control Panel, Desktop, Taskbar)* | `205` | `100.0%` | **`83.90%`** | `46.34` |
| `charmap.exe` *(Character Map)* | `26` | `100.0%` | **`80.77%`** | `61.71` |
| `opera.exe` *(Opera GX + DOM)* | `41` | `100.0%` | **`73.17%`** | `28.37` |
| `StartMenuExperienceHost.exe` *(Start Menu)* | `48` | `100.0%` | `70.83%` | `68.94` |
| `msedge.exe` *(Microsoft Edge + DOM)* | `116` | `100.0%` | `68.10%` | `53.01` |

### Live Latency & Unseen-App Verification (`Windows 10` <-> `Colab T4`)

- **Steady-State Repeated-Resolution Benchmark (`sky-high-ground --benchmark 5` via `vLLM` FP16 + `DXcam` async JPEG):**
  - Local Capture + JPEG (`cap+enc`): **`22.1 ms`** median (`~83.8 KB` payload)
  - Colab T4 GPU Inference (`gpu`): **`262.1 ms`** median
  - Cloudflare Tunnel Round-Trip + Inference (`rtt+infer`): **`766.7 ms`** median (`732.1 ms` best)
  - **End-to-End Total:** **`787.8 ms`** median (`753.2 ms` best)
- **Live Zero-Shot Unseen Workflow Evaluation (`sky-high-eval` on `sky_high_v6`):**
  - **`charmap.exe` (unseen Win32 dialog):** `3 / 3` exact UIA hits (`Advanced view`, `Select`, `Copy`)
  - **`SnippingTool.exe` (unseen toolbar):** `3 / 3` exact UIA hits across all 3 runs (`Mode`, `Delay`, `Cancel`)
  - **`search-open` (Taskbar Search -> Open & Use Character Map):** `3 / 3` functional hits (`Type here to search` -> clicked Character Map preview card -> toggled `Advanced view`)
  - **`unseen-web` (zero-shot checkout studio HTML):** `5 / 5` functional visual hits (`Annual Plan` tab -> `Promo Code` input + typed `SKYHIGH6` -> checked `Enable Priority Support` -> `Apply Coupon` -> `Confirm Order`)
  - **Combined (`14` unseen steps):** **`14 / 14` functional hits** (`12 / 14` strict UIA keyword matches), **`563.0 ms`** median GPU inference across mixed window sizes, **`1,205.8 ms`** median end-to-end.

---

## Installation (Windows 10/11)

Requires **Python 3.10–3.13** (tested on Python `3.12`) and works smoothly on standard laptops without a local GPU (GPU inference runs remotely on Google Colab or any `vLLM` host).

```powershell
# 1. Create and activate virtual environment
uv venv .venv --python 3.12
.\.venv\Scripts\Activate.ps1

# 2. Install core dataset pipeline + dev tests + live DXcam/WebSocket runtime
uv pip install -e ".[dev,live]"
```

---

## Quick Start 1: Host v7 on Google Colab & Test Live

### 1. Get the v7 LoRA Adapter
Download `sky_high_lora_v7.zip` (`169.53 MB`) from **[GitHub Release `v0.7.0`](https://github.com/satabda-gogoi/sky-high/releases/tag/v0.7.0)** and place it in your Google Drive root (`MyDrive/sky_high_lora_v7.zip`), or train your own via [`notebooks/sky_high_unsloth_v7.ipynb`](./notebooks/sky_high_unsloth_v7.ipynb).

### 2. Start `vLLM` FP16 + Cloudflare Tunnel on Colab T4
Open **[`notebooks/sky_high_merge_and_serve_colab.ipynb`](https://colab.research.google.com/github/satabda-gogoi/sky-high/blob/main/notebooks/sky_high_merge_and_serve_colab.ipynb)** on a **T4 GPU** runtime and run Cells 1–5:
- Merges `sky_high_lora_v7.zip` into `merged_16bit` FP16 (`/content/drive/MyDrive/sky_high_merged_v7`, reused automatically on future sessions).
- Optionally uploads the merged model to Hugging Face Hub (Cell 4).
- Launches an isolated `vLLM` FP16 server + [`training/serve_colab.py`](./training/serve_colab.py) + `cloudflared` and prints `TUNNEL_URL` and `TOKEN`.

### 3. Run Live Grounding & Visual Evaluation on Windows

```powershell
# Interactive visual debugger: shows translucent on-screen crosshair, logs UIA hit, builds report.html
sky-high-eval --url <TUNNEL_URL> --token <TOKEN> --delay 3 --interactive --execute --open-report

# Automated multi-step unseen workflow suite (Character Map, Snipping Tool, Search Open, Unseen Web)
sky-high-eval --url <TUNNEL_URL> --token <TOKEN> --suite unseen --execute --open-report

# Single safe dry-run crosshair preview (saves PNG to data/live_test/ without clicking)
sky-high-ground --url <TUNNEL_URL> --token <TOKEN> --delay 3 --prompt "Click 'File'"

# Measure steady-state capture + network + GPU inference latency (5 runs)
sky-high-ground --url <TUNNEL_URL> --token <TOKEN> --benchmark 5 --scope screen --prompt "Click the 'Start' button"
```

---

## Quick Start 2: Build Datasets & Fine-Tune (`v7` Pipeline)

All dataset commands keep raw screenshots inside gitignored `data/` folders and sandbox browsers/editors inside temporary `--user-data-dir` directories so personal history, logins, and repositories stay untouched.

### 1. Collect Training Data

```powershell
# Harvest a single focused window or desktop + taskbar cleanly
sky-high-harvest --target foreground --delay 3

# Or record human pre-click demonstrations interactively (F9 pause, F10 stop)
sky-high-record

# Or run the automated multi-app Batch 4 collector (Chromium forms/icons, Calculator, Settings, Desktop/Start)
python -m sky_high.dataset.collect_batch4_v7 --output-dir data/raw_v7 --seed-from data/raw_v6
```

### 2. Preprocess, Quality-Gate & Visually Verify

Available profiles in [`src/sky_high/dataset/preprocessor.py`](./src/sky_high/dataset/preprocessor.py):
- `compact_960_webp75` *(recommended for training)*: max edge `960px`, WebP q=`75`, min box `8px`
- `compact_768_webp65`: max edge `768px`, WebP q=`65`, min box `8px`
- `small_640_jpeg60`: max edge `640px`, JPEG q=`60`, min box `8px`
- `roi_512_webp70`: native `512x512` RoI crop around tiny controls, min box `10px`

```powershell
# Resize, add 2 shifted 82% sub-crops, filter blank/unrendered UIA controls, and drop same-name screen collisions
sky-high-preprocess `
  --raw-dir data/raw_v7 `
  --processed-dir data/processed_v7 `
  --profile compact_960_webp75 `
  --augment-shifts 2 `
  --min-box-stddev 3.0 `
  --min-visible-ratio 0.5 `
  --dedup-ambiguous

# Render green bbox + red crosshair overlays into data/preview/ for visual inspection
sky-high-verify --processed-dir data/processed_v7 --preview-dir data/preview_v7 --max-images 24
```

### 3. Export Session-Stratified Unsloth Splits & Train

```powershell
# Split by session_id (preventing screenshot leakage), stratify by app, and cap dominant labels/apps
sky-high-export `
  --processed-dir data/processed_v7 `
  --export-dir data/unsloth_v7 `
  --val-ratio 0.15 `
  --max-per-label 25 `
  --max-per-app 1200
```

Zip `data/unsloth_v7/` with POSIX forward-slash paths (`images/...`) and train via [`notebooks/sky_high_unsloth_v7.ipynb`](https://colab.research.google.com/github/satabda-gogoi/sky-high/blob/main/notebooks/sky_high_unsloth_v7.ipynb) or [`training/train_unsloth_vision.py`](./training/train_unsloth_vision.py):

```bash
python training/train_unsloth_vision.py \
  --data-dir data/unsloth_v7 \
  --model-name unsloth/Qwen3-VL-2B-Instruct-bnb-4bit \
  --output-dir outputs/sky_high_lora_v7 \
  --max-steps 0 --num-epochs 3 --learning-rate 1.5e-4 \
  --lora-r 32 --lora-alpha 32 --batch-size 2 --grad-accum 4
```

---

## Agent Integration Notes

When connecting Sky High as the grounding tool inside a multi-model agent:

1. **System & Prompt Formatting:** Always format instructions with `SYSTEM_INSTRUCTION` and `format_grounding_prompt()` from [`src/sky_high/protocol.py`](./src/sky_high/protocol.py) (`"Target: <action>. Return only normalized [0-1000] JSON coordinates."`).
2. **Foreground Window Readiness Guard:** When capturing `--scope foreground`, verify the active window width/height is non-trivial (`>= 120x80` px) and non-blank before calling Sky High — newly launched apps or closing Windows Search popups briefly expose `1px` or unpainted splash frames; fall back to `--scope screen` or wait `~1.5–2.5s` during app transitions.
3. **Dragging Support:** Sky High predicts a single target center per call. Agents can implement `drag(from_target, to_target)` by calling Sky High twice on the same screenshot (`start_xy`, `end_xy`) and dispatching interpolated `SendInput` move events between `LEFTDOWN` and `LEFTUP`.
4. **Visible Targets Only:** Because Sky High is a non-reasoning specialist, the outer Planner LLM should inspect screen state/UIA text first to handle scrolling, app launching, or hidden menus, passing only currently visible target descriptions to Sky High.

---

## Repository Structure & Model Weights Policy

```text
sky-high/
├── src/sky_high/
│   ├── capture.py                   # DXcam async ring buffer, MSS fallback, OpenCV JPEG/WebP encoding, DPI awareness
│   ├── protocol.py                  # Shared prompt formatting, JSON coord parser, binary WebSocket frame packing
│   ├── live_client.py               # `sky-high-ground` low-latency CLI, SendInput executor, Esc kill switch, benchmarks
│   ├── unseen_eval.py               # `sky-high-eval` live overlay marker, UIA hit checker, multi-step suites, HTML report
│   └── dataset/
│       ├── schema.py                # Pydantic models (BoundingBox, NormalizedPoint, RawSample, ProcessedSample)
│       ├── uia_harvester.py         # Automated BFS Windows UIA harvester + Taskbar separation + Unicode cleanup
│       ├── recorder.py              # Pre-click rolling-buffer human demonstration recorder (F9/F10)
│       ├── prompts.py               # Deterministic action/app/icon/taskbar prompt templates + Gemini paraphraser
│       ├── preprocessor.py          # Resizing, shifted sub-crops, visibility gating, ambiguous duplicate filtering
│       ├── export_unsloth.py        # App-stratified session train/val splitter & per-label/per-app capping
│       ├── verify_dataset.py        # QA bbox + crosshair visual overlay renderer
│       ├── collect_batch1.py        # Batch 1–4 Windows multi-state/multi-geometry collectors
│       ├── collect_batch2.py
│       ├── collect_batch2_5.py
│       ├── collect_batch3_v6.py
│       ├── collect_batch4_v7.py
│       ├── v6_sandbox_pages.py      # Offline sandboxed HTML5 fixtures for v6
│       └── v7_sandbox_pages.py      # Offline multi-column forms, SVG/ARIA icon toolbars, dark media & modal HTML5 UIs
├── training/
│   ├── train_unsloth_vision.py      # Unsloth QLoRA fine-tuning + deterministic per-app eval & worst_misses diagnostics
│   └── serve_colab.py               # FastAPI + /ws WebSocket + vLLM proxy + chunked adapter upload server
├── notebooks/
│   ├── sky_high_unsloth_v7.ipynb    # Current v7 Colab QLoRA training & eval notebook
│   ├── sky_high_merge_and_serve_colab.ipynb  # Merge LoRA -> FP16 (Drive/HF) + launch vLLM + Cloudflare Tunnel
│   └── sky_high_unsloth_v1..v6.ipynb         # Historical experiment notebooks (`v1`–`v6`)
├── tests/                           # 29 pytest unit tests (schema, capture, UIA extractor, pipeline, client, eval)
└── docs/                            # Background desktop-agent architecture research dossier
```

> **Why weights & datasets are not committed to Git:** `.gitignore` blocks `data/`, `outputs/`, `models/`, `*.zip`, `*.safetensors`, and `*.gguf` so private desktop captures never enter Git history and `git clone` stays lightweight. Compiled LoRA archives (`sky_high_lora_v7.zip`, `169.53 MB`) are distributed cleanly via **[GitHub Releases](https://github.com/satabda-gogoi/sky-high/releases)**, and merged FP16 models can be pushed to Google Drive or Hugging Face Hub via [`sky_high_merge_and_serve_colab.ipynb`](./notebooks/sky_high_merge_and_serve_colab.ipynb).

---

## Safety & Privacy

- **Dry-run by default:** Both `sky-high-ground` and `sky-high-eval` default to saving visual previews without sending mouse events; real clicks require explicit `--execute`.
- **Hardware kill switch:** Holding/pressing `Esc` (`GetAsyncKeyState`) aborts pending clicks between steps.
- **Sandboxed collection:** Automated collectors launch isolated browser/IDE profiles (`--user-data-dir`) over local synthetic HTML pages and clean sandbox directories rather than user profiles.

---

## Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

Currently verified at **29 passed** across [`tests/test_schema_and_capture.py`](./tests/test_schema_and_capture.py), [`tests/test_uia_extractor.py`](./tests/test_uia_extractor.py), [`tests/test_pipeline.py`](./tests/test_pipeline.py), [`tests/test_training_eval.py`](./tests/test_training_eval.py), [`tests/test_live_client.py`](./tests/test_live_client.py), and [`tests/test_unseen_eval.py`](./tests/test_unseen_eval.py).

---

## Background Architecture Research (`docs/`)

Sky High's design grew out of our primary-source technical analysis of **OpenAI Skydive** (continuous multimodal desktop-agent architecture and safety boundaries):

| Document | Focus |
| :--- | :--- |
| [Architecture & Streaming Pipeline](./docs/architecture-and-streaming.md) | WebRTC media/data transport, continuous capture loops, Windows `WGC` / `SendInput` / DPI / UIPI / `WDA_EXCLUDEFROMCAPTURE` overlays, and macOS comparison. |
| [Model Engine & Benchmarks](./docs/benchmarks-and-model.md) | **GPT-6.1 Terra** specs, `17x`/`26x` speed tiers, and **OSWorld 2.1** (`~11 min -> ~2 min`) analysis. |
| [Security, Threat Model & Guardrails](./docs/security-and-guardrails.md) | High-velocity blast radius, pixel-based prompt injection, Windows integrity boundaries, and two-tier guardrail architectures. |

---

## License

Licensed under the [Apache License, Version 2.0](./LICENSE). See [NOTICE](./NOTICE) for attribution details.
