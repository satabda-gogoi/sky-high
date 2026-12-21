# Architecture & Streaming Pipeline (Windows Deep Dive)

> **Verification Note:** OpenAI has not open-sourced the ChatGPT desktop client or internal wire schemas for Skydive. Throughout this document, **Confirmed** denotes details explicitly documented in OpenAI announcements, Help Center requirements, or system card disclosures; **Observed/Reported** denotes third-party technical inspections and demos; and **Architectural Analysis** denotes engineering mappings to standard Windows and macOS OS primitives.

---

## 1. The Paradigm Shift: From Turn-Based Screenshots to Continuous Streaming

Traditional computer-use agents operate on a synchronous, high-latency **poll-and-act loop**:

1. Harness captures a static screenshot and encodes it (PNG/JPEG).
2. Model ingests the image, runs a full forward/reasoning pass, and emits one action.
3. Harness executes the action, waits for UI settle, and captures the next screenshot.

**OpenAI Skydive** (launched **December 14, 2026**, powered by **GPT-6.1 Terra**) replaces discrete polling with a **continuous multimodal streaming loop**:

- **Live Video Uplink (Confirmed/Reported):** Continuous desktop video encoded as **H.264** streams to the cloud inference backend over **WebRTC** (reportedly utilizing LiveKit WebRTC libraries).
- **Native Audio Token Ingestion (Confirmed):** Microphone audio streams as raw audio tokens rather than batch speech-to-text transcripts, enabling **mid-sentence voice interruptions (barge-in)** and simultaneous listen-observe-act execution.
- **Continuous Observation–Action Stream (Confirmed):** Rather than blocking between turns, the model perceives motion and elapsed time across the live stream while emitting structured cursor, scroll, keystroke, and visual-overlay commands at up to **300+ clicks/minute**.

```mermaid
sequenceDiagram
    autonumber
    participant User as User (Voice / Mouse / Esc)
    participant Win as Windows Desktop Client (Privileged Hub)
    participant RTC as WebRTC Media + Data Channel
    participant Terra as GPT-6.1 Terra + Two-Tier Safety

    User->>Win: Spoken instruction / text prompt
    loop Continuous Uplink (H.264 + Raw Audio)
        Win->>RTC: Live desktop frames + microphone audio tokens
        RTC->>Terra: Streaming multimodal context
    end
    Terra-->>RTC: Action payload (e.g., click x,y / type / scroll)
    Terra-->>RTC: Overlay directive (highlight box / pointer / annotation)
    RTC-->>Win: Low-latency downlink commands
    Win->>Win: Render click-through overlay + dispatch OS input
    opt Mid-Sentence Barge-In or Override
        User->>Win: Speaks correction OR moves physical mouse / double-Esc
        Win->>Terra: Audio token stream updates intent OR local loop halts immediately
    end
```

---

## 2. Transport & Media Layer

| Layer | Mechanism | Confidence | Technical Role |
| :--- | :--- | :--- | :--- |
| **Media Transport** | Bidirectional **WebRTC** (LiveKit-style WebRTC stack) | Reported | Low-latency UDP/ICE media transport for screen video + audio, avoiding HTTP request/response overhead per frame. |
| **Video Codec** | Hardware-accelerated **H.264** | Reported | Minimizes CPU overhead on client capture while sustaining fluid motion perception for dynamic UIs (dragging, scrolling, video editors). |
| **Audio Input** | Raw streaming **audio tokens** | Confirmed | Eliminates ASR-then-LLM waterfall latency; allows Skydive to start acting while the user is still finishing a sentence. |
| **Action Downlink** | Structured action payloads (e.g., coordinate click, button, scroll, keystroke) | Confirmed/Reported | Dispatched asynchronously as soon as the model + safety stack emit a valid step, enabling 17× (Default) to 26× (Fastest) speedups. |

---

## 3. Windows Client Architecture (Prioritized Deep Dive)

### 3.1 Platform Baseline & Rollout Requirements (Confirmed)

OpenAI initially launched Skydive on macOS (requiring **macOS 26 or later**), followed by **Windows** support in the ChatGPT desktop app requiring:

- **Minimum OS:** **Windows 10 version 2004 (OS Build 19041) or later**, including **Windows 11**.
- **Eligibility:** ChatGPT Pro tiers (Pro 100, Pro 200, Pro 500) and Business Premium (subject to regional availability at rollout).

### 3.2 Why Windows 10 Build 19041 Is the Technical Floor (Architectural Analysis)

Requiring **Windows 10 2004 (Build 19041)** aligns directly with the APIs needed for a low-latency, GPU-backed capture + overlay + modern desktop host stack:

1. **Windows Graphics Capture (`Windows.Graphics.Capture` / WGC):**
   - Introduced in Win10 1803/1903 and hardened by Build 19041 (including border-toggle control APIs added in 2004/2104+ era builds and mature `Direct3D11CaptureFramePool` behavior).
   - Captures specific windows or entire monitors directly from the Desktop Window Manager (DWM) compositor in GPU memory (`ID3D11Texture2D`), feeding hardware H.264 encoders (NVENC / Quick Sync / AMF / Media Foundation) with minimal CPU copy overhead.
   - Alternative fallback for full-display capture is **DXGI Desktop Duplication (`IDXGIOutputDuplication`)**, though WGC offers cleaner per-display/per-window scoping and avoids fullscreen-exclusive blackouts in many modern apps.
2. **Modern App Host & WebRTC Stack:**
   - Build 19041 is a widely standardized baseline for modern WinUI / WebView2 / native C++ & Rust audio-video pipelines and WASAPI loopback/microphone capture.

### 3.3 Input Injection & Coordinate Mapping on Windows (Architectural Analysis)

To translate cloud-emitted logical coordinates (`x, y`) and keyboard events at up to **~5 actions/second**, a Windows desktop agent harness interacts with the Win32 input subsystem:

- **Synthetic Input Dispatch (`SendInput`):**
  - Mouse moves, clicks, wheel events, and keystrokes are injected via Win32 `SendInput` (`INPUT_MOUSE`, `INPUT_KEYBOARD`).
  - **Coordinate Normalization:** `SendInput` with `MOUSEEVENTF_ABSOLUTE` expects coordinates normalized to `[0, 65535]` across the primary monitor (or virtual desktop when combined with `MOUSEEVENTF_VIRTUALDESK`).
  - **Per-Monitor DPI Awareness (`DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2`):** If the capture stream encodes physical framebuffer pixels while the host window operates in logical DIPs, any DPI mismatch (e.g., 125%, 150%, 200% scaling on mixed-DPI monitors) shifts click targets. The client hub must normalize video-frame pixel coordinates back into virtual-screen physical coordinates before calling `SendInput`.
- **Semantic Inspection vs. Pure Vision:**
  - Skydive's core innovation is vision-first execution over live H.264 frames, avoiding brittle DOM-only or accessibility-tree-only polling.
  - On Windows, optional supplementary context (active window title, foreground HWND bounds, or **UI Automation (UIA)** metadata for focus/text verification) can complement visual coordinates without replacing the streaming loop.

### 3.4 Windows Privilege & Isolation Boundaries (UIPI and UAC)

A critical architectural constraint on Windows compared to macOS is **User Interface Privilege Isolation (UIPI)**:

- **Standard Integrity Level:** A ChatGPT desktop app running at **Medium integrity** cannot use `SendInput` to control windows running at **High integrity** (e.g., an elevated Administrator PowerShell, Task Manager, or installer), nor can it interact with the **UAC Secure Desktop** (`Winlogon` desktop).
- **Capture vs. Control Asymmetry:** Even if DWM captures a visible elevated window on the user's desktop, injected clicks/keystrokes sent to that HWND are silently dropped by Windows unless the agent process runs elevated or holds a signed **`uiAccess="true"`** manifest installed in a trusted location (`Program Files`).
- **Practical Impact:** This acts as an OS-enforced safety boundary on Windows—preventing Skydive from silently clicking through UAC elevation prompts unless the user manually intervenes or explicitly runs elevated workflows.

### 3.5 Visual Overlay Engine on Windows (Architectural Analysis)

Skydive projects live markers, bounding boxes, cursor trails, and instructional annotations directly onto the user's desktop without blocking underlying clicks. On Windows, this requires:

- **Topmost Click-Through Transparent Surface:** A borderless `HWND_TOPMOST` window styled with `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` (or a **DirectComposition** / swap-chain visual layer) so mouse/keyboard events—including Skydive's own synthetic `SendInput` clicks—pass straight through the overlay to the target app beneath.
- **Capture Feedback Loop Prevention (`WDA_EXCLUDEFROMCAPTURE`):**
  - If the overlay draws a bright red box around a button and the screen capture pipeline re-captures that overlay, the model can confuse its own annotations with real UI state.
  - On Windows 10 **Build 19041+**, `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` explicitly hides the overlay window from screen capture while keeping it visible to the human user—another strong technical reason **Build 19041** serves as Windows' clean minimum floor!

### 3.6 Windows vs. macOS Client Architecture Comparison

| Capability | Windows (Build 19041+ / Win 11) | macOS (macOS 26+) |
| :--- | :--- | :--- |
| **Screen Capture** | Windows Graphics Capture (`WGC`) / DXGI Desktop Duplication | **ScreenCaptureKit** (confirmed for Skydive launch) |
| **Capture Exclusion for Overlays** | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` (Win10 2004+) | `SCContentFilter` window exclusion list |
| **Input Injection** | Win32 `SendInput` (subject to UIPI & UAC boundaries) | `CGEventPost` / Accessibility (`AXUIElement`) |
| **Permissions Model** | Microphone privacy toggle + standard desktop session (UIPI limits admin apps) | Explicit **Screen Recording**, **Accessibility**, and **Microphone** TCC grants |
| **Click-Through Overlay** | `WS_EX_LAYERED` + `WS_EX_TRANSPARENT` + `HWND_TOPMOST` / DirectComposition | Transparent `NSWindow` (`ignoresMouseEvents = true`, floating level) |

---

## 4. Human-in-the-Loop Interlocks (Confirmed)

Operating at up to **300 actions/minute** requires deterministic local overrides that do not wait on a cloud round-trip:

1. **Physical Mouse Hijack:** Moving the physical mouse immediately yields cursor control back to the human user, preventing "cursor tug-of-war."
2. **Double-`Esc` Kill Switch:** Pressing the `Escape` key twice within one second immediately terminates the active Skydive execution loop locally and stops downlink dispatch.
3. **UI Stop & Voice Barge-In:** Clicking the floating **Stop** control halts execution immediately; speaking mid-action redirects the model via the live audio-token stream.
