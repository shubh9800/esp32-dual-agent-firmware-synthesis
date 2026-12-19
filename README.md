# Cross-Model Dual-Agent ESP32 Firmware Synthesis with Sequential HITL Safety Interlocks

Official implementation and raw physical hardware-in-the-loop (HIL) trial logs (`N = 121`) for zero-config embedded firmware synthesis on ESP32-WROOM-32 microcontrollers.

## Architecture Overview
- **Agent 1 (Firmware Synthesizer):** `openai/gpt-oss-120b` (via Groq API) — zero-config English and code-mixed Hinglish natural language to ESP32 Arduino Core 3.x C++ synthesis.
- **Agent 2 (Silicon Safety Auditor):** `qwen/qwen3.8-27b` — independent cross-model hardware safety verification blocking restricted SPI flash pins (`GPIO 6–11`), input-only pins (`GPIO 34–39` as outputs), and physical actuator bound violations (`SG90 0°–180°`), governed by Sequential Human-in-the-Loop (HITL) constraint negotiation.
- **Closed-Loop Verification:** Automated library dependency resolution via headless `arduino-cli` and single-pulse RTS-synchronized UART serial telemetry (`HW_EXECUTION_COMPLETE` @ 115,200 baud).

## Repository Contents
- `main.py` — Complete dual-agent orchestration pipeline, Sequential HITL state machine, headless `arduino-cli` compiler/uploader, and `pyserial` closed-loop UART verifier.
- `experiment_results.csv` — Complete unedited raw hardware telemetry log (123 logged entries, comprising the `N = 121` evaluated benchmark trials analyzed in the paper alongside 2 post-benchmark validation runs).

## Quick Setup
1. Install Python dependencies:
   ```bash
   pip install groq pyserial SpeechRecognition pyaudio
   ```
2. Install `arduino-cli` with ESP32 Arduino Core 3.x (`esp32:esp32`), and set your `GROQ_API_KEY`, `COM_PORT`, and workspace directory paths inside `main.py`.
3. Connect an ESP32-WROOM-32 board over USB and run:
   ```bash
   python main.py
   ```
