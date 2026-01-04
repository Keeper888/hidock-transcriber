# Whisper Transcribe

HiDock audio extraction and transcription pipeline with professional GUI.

## Features

- **HiDock USB Extraction** - Direct access via reverse-engineered Jensen protocol
- **Whisper Large V3** - High-quality speech-to-text (CPU/int8 on ARM64)
- **Qwen 2.5 72B Analysis** - Intelligent summary and insights
- **Professional GUI** - Real-time streaming, dark theme, auto-detection

## Quick Start

```bash
# Launch GUI
./hidock-transcriber.sh

# Or use CLI
./venv/bin/python transcribe.py recordings/file.mp3
./venv/bin/python transcribe.py hidock  # Download from device
```

## Files

| File | Description |
|------|-------------|
| `hidock_gui.py` | Main GUI application |
| `hidock_extract.py` | HiDock USB protocol implementation |
| `transcribe.py` | CLI transcription pipeline |
| `hidock-transcriber.sh` | Launcher script |
| `hidock-transcriber.desktop` | Desktop shortcut |
| `99-hidock.rules` | udev rule for USB permissions |
| `99-hidock-autolaunch.rules` | udev rule for auto-launch |

## Setup

```bash
# Install udev rules
sudo cp 99-hidock.rules /etc/udev/rules.d/
sudo cp 99-hidock-autolaunch.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

## Requirements

- Python 3.12 (in venv)
- Ollama with qwen2.5:72b model
- HiDock P1 recorder

## Session Log

See [[Sessions/2026-01-03/hidock-transcriber_2026-01-03/README]]
