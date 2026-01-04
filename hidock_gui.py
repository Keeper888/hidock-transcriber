#!/usr/bin/env python3
"""
HiDock Transcriber - Professional GUI for HiDock audio extraction and transcription
"""

import customtkinter as ctk
import threading
import json
import os
import time
import queue
import subprocess
from pathlib import Path
from datetime import datetime
from typing import Optional, Callable
import usb.core

# App configuration
APP_NAME = "HiDock Transcriber"
APP_VERSION = "1.0"
RECORDINGS_DIR = Path(__file__).parent / "recordings"
HISTORY_FILE = Path(__file__).parent / "download_history.json"
HIDOCK_VID = 0x10d6
HIDOCK_PID = 0xb00e

# Theme
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class StreamingTextbox(ctk.CTkTextbox):
    """Textbox that supports streaming text character by character"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.configure(state="disabled", wrap="word")
        self._queue = queue.Queue()
        self._streaming = False

    def clear(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")

    def append_text(self, text: str, instant: bool = False):
        """Append text, optionally streaming character by character"""
        if instant:
            self.configure(state="normal")
            self.insert("end", text)
            self.see("end")
            self.configure(state="disabled")
        else:
            for char in text:
                self._queue.put(char)
            if not self._streaming:
                self._streaming = True
                self._stream_next()

    def _stream_next(self):
        try:
            chars_per_tick = 3  # Speed up streaming
            for _ in range(chars_per_tick):
                if not self._queue.empty():
                    char = self._queue.get_nowait()
                    self.configure(state="normal")
                    self.insert("end", char)
                    self.see("end")
                    self.configure(state="disabled")

            if not self._queue.empty():
                self.after(10, self._stream_next)
            else:
                self._streaming = False
        except Exception:
            self._streaming = False


class FileCard(ctk.CTkFrame):
    """Card representing a single recording file"""

    def __init__(self, parent, filename: str, size: int, on_device: bool = True,
                 downloaded: bool = False, transcribed: bool = False,
                 on_click: callable = None, **kwargs):
        super().__init__(parent, **kwargs)

        self.filename = filename
        self.on_device = on_device
        self.downloaded = downloaded
        self.transcribed = transcribed
        self.selected = ctk.BooleanVar(value=False)
        self._on_click = on_click

        self.configure(fg_color=("gray85", "gray20"), corner_radius=8)

        # Make clickable
        self.bind("<Button-1>", self._handle_click)
        self.bind("<Enter>", lambda e: self.configure(fg_color=("gray75", "gray25")))
        self.bind("<Leave>", lambda e: self.configure(fg_color=("gray85", "gray20")))

        # Checkbox for selection
        self.checkbox = ctk.CTkCheckBox(self, text="", variable=self.selected,
                                         width=24, checkbox_width=20, checkbox_height=20)
        self.checkbox.grid(row=0, column=0, padx=(10, 5), pady=10)

        # File info
        info_frame = ctk.CTkFrame(self, fg_color="transparent")
        info_frame.grid(row=0, column=1, sticky="w", padx=5, pady=10)

        # Parse filename for display
        display_name = filename.replace(".mp3", "").replace(".hda", "")
        ctk.CTkLabel(info_frame, text=display_name, font=("", 13, "bold")).pack(anchor="w")

        size_kb = size / 1024
        size_text = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb/1024:.1f} MB"
        ctk.CTkLabel(info_frame, text=size_text, font=("", 11),
                     text_color=("gray50", "gray60")).pack(anchor="w")

        # Status indicators
        status_frame = ctk.CTkFrame(self, fg_color="transparent")
        status_frame.grid(row=0, column=2, sticky="e", padx=10, pady=10)

        if downloaded:
            ctk.CTkLabel(status_frame, text="✓", font=("", 14),
                        text_color=("#2ecc71", "#27ae60")).pack(side="left", padx=2)
        if transcribed:
            ctk.CTkLabel(status_frame, text="📝", font=("", 12)).pack(side="left", padx=2)
        if on_device:
            ctk.CTkLabel(status_frame, text="📱", font=("", 12)).pack(side="left", padx=2)

        self.grid_columnconfigure(1, weight=1)

        # Progress bar (hidden by default)
        self.progress = ctk.CTkProgressBar(self, mode="determinate", height=4)
        self.progress.set(0)

    def _handle_click(self, event):
        if self._on_click and (self.downloaded or self.transcribed):
            self._on_click(self.filename)

    def show_progress(self, value: float = 0):
        self.progress.grid(row=1, column=0, columnspan=3, sticky="ew", padx=10, pady=(0, 8))
        self.progress.set(value)

    def hide_progress(self):
        self.progress.grid_forget()

    def set_progress(self, value: float):
        self.progress.set(value)


class StepPanel(ctk.CTkFrame):
    """Panel for each step in the pipeline"""

    def __init__(self, parent, step_num: int, title: str, icon: str, **kwargs):
        super().__init__(parent, **kwargs)

        self.configure(fg_color=("gray95", "gray14"), corner_radius=12)

        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=15, pady=(15, 10))

        step_badge = ctk.CTkLabel(header, text=f"{step_num}", width=28, height=28,
                                   fg_color=("gray80", "gray30"), corner_radius=14,
                                   font=("", 13, "bold"))
        step_badge.pack(side="left")

        ctk.CTkLabel(header, text=f"  {icon} {title}", font=("", 15, "bold")).pack(side="left")

        # Status indicator
        self.status_label = ctk.CTkLabel(header, text="", font=("", 12))
        self.status_label.pack(side="right")

        # Progress bar (indeterminate mode for processing)
        self.progress = ctk.CTkProgressBar(self, mode="indeterminate", height=3)
        self._progress_visible = False

        # Content area
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.pack(fill="both", expand=True, padx=15, pady=(0, 15))

    def set_status(self, text: str, color: str = "gray"):
        colors = {
            "gray": ("gray50", "gray60"),
            "blue": ("#3498db", "#2980b9"),
            "green": ("#2ecc71", "#27ae60"),
            "orange": ("#f39c12", "#e67e22")
        }
        self.status_label.configure(text=text, text_color=colors.get(color, colors["gray"]))

    def show_progress(self):
        if not self._progress_visible:
            self.progress.pack(fill="x", padx=15, pady=(0, 5), before=self.content)
            self.progress.start()
            self._progress_visible = True

    def hide_progress(self):
        if self._progress_visible:
            self.progress.stop()
            self.progress.pack_forget()
            self._progress_visible = False


class HiDockTranscriberApp(ctk.CTk):
    """Main application window"""

    def __init__(self):
        super().__init__()

        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1400x800")
        self.minsize(1200, 600)

        # State
        self.device_connected = False
        self.processing = False
        self.file_cards = []
        self.download_history = self._load_history()
        self.current_file = None

        # Message queues for thread communication
        self.ui_queue = queue.Queue()

        self._build_ui()
        self._start_device_monitor()
        self._process_ui_queue()

    def _load_history(self) -> dict:
        if HISTORY_FILE.exists():
            try:
                return json.loads(HISTORY_FILE.read_text())
            except:
                pass
        return {"downloaded": [], "transcribed": []}

    def _save_history(self):
        HISTORY_FILE.write_text(json.dumps(self.download_history, indent=2))

    def _build_ui(self):
        # Header bar
        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), height=60)
        header.pack(fill="x", padx=0, pady=0)
        header.pack_propagate(False)

        # Logo/Title
        title_frame = ctk.CTkFrame(header, fg_color="transparent")
        title_frame.pack(side="left", padx=20, pady=10)

        ctk.CTkLabel(title_frame, text="🎙️", font=("", 28)).pack(side="left")
        ctk.CTkLabel(title_frame, text=f" {APP_NAME}", font=("", 20, "bold")).pack(side="left")

        # Device status
        self.device_status_frame = ctk.CTkFrame(header, fg_color="transparent")
        self.device_status_frame.pack(side="right", padx=20, pady=10)

        self.device_indicator = ctk.CTkLabel(self.device_status_frame, text="●",
                                              font=("", 16), text_color=("gray50", "gray60"))
        self.device_indicator.pack(side="left")

        self.device_label = ctk.CTkLabel(self.device_status_frame, text="HiDock: Disconnected",
                                          font=("", 13))
        self.device_label.pack(side="left", padx=(5, 0))

        # Main content - 3 panels
        main_container = ctk.CTkFrame(self, fg_color="transparent")
        main_container.pack(fill="both", expand=True, padx=20, pady=20)

        # Step 1: Download
        self.step1 = StepPanel(main_container, 1, "Download", "📥")
        self.step1.pack(side="left", fill="both", expand=True, padx=(0, 10))

        # File list (scrollable)
        self.file_list_frame = ctk.CTkScrollableFrame(self.step1.content, fg_color="transparent")
        self.file_list_frame.pack(fill="both", expand=True)

        # Download controls
        download_controls = ctk.CTkFrame(self.step1.content, fg_color="transparent")
        download_controls.pack(fill="x", pady=(10, 0))

        self.select_all_btn = ctk.CTkButton(download_controls, text="Select New", width=100,
                                             command=self._select_new_files)
        self.select_all_btn.pack(side="left")

        self.download_btn = ctk.CTkButton(download_controls, text="▶ Start Pipeline",
                                           width=140, fg_color=("#2ecc71", "#27ae60"),
                                           hover_color=("#27ae60", "#1e8449"),
                                           command=self._start_pipeline)
        self.download_btn.pack(side="right")

        # Step 2: Transcribe
        self.step2 = StepPanel(main_container, 2, "Transcribe", "✍️")
        self.step2.pack(side="left", fill="both", expand=True, padx=10)

        self.transcript_text = StreamingTextbox(self.step2.content, font=("", 13))
        self.transcript_text.pack(fill="both", expand=True)

        # Step 3: Analyze
        self.step3 = StepPanel(main_container, 3, "Analyze", "🧠")
        self.step3.pack(side="left", fill="both", expand=True, padx=(10, 0))

        self.analysis_text = StreamingTextbox(self.step3.content, font=("", 13))
        self.analysis_text.pack(fill="both", expand=True)

        # Bottom bar
        bottom_bar = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), height=50)
        bottom_bar.pack(fill="x", padx=0, pady=0)
        bottom_bar.pack_propagate(False)

        bottom_content = ctk.CTkFrame(bottom_bar, fg_color="transparent")
        bottom_content.pack(fill="x", padx=20, pady=8)

        # Offload button
        self.offload_btn = ctk.CTkButton(bottom_content, text="🗑️ Offload Selected",
                                          width=160, fg_color=("#e74c3c", "#c0392b"),
                                          hover_color=("#c0392b", "#a93226"),
                                          command=self._offload_selected)
        self.offload_btn.pack(side="left")

        # Status
        self.status_label = ctk.CTkLabel(bottom_content, text="Ready",
                                          font=("", 12), text_color=("gray50", "gray60"))
        self.status_label.pack(side="right")

        # Refresh button
        self.refresh_btn = ctk.CTkButton(bottom_content, text="🔄 Refresh", width=100,
                                          command=self._refresh_file_list)
        self.refresh_btn.pack(side="right", padx=10)

    def _update_device_status(self, connected: bool):
        self.device_connected = connected
        if connected:
            self.device_indicator.configure(text_color=("#2ecc71", "#27ae60"))
            self.device_label.configure(text="HiDock: Connected")
            self._refresh_file_list()
        else:
            self.device_indicator.configure(text_color=("#e74c3c", "#c0392b"))
            self.device_label.configure(text="HiDock: Disconnected")
            self._clear_file_list()

    def _start_device_monitor(self):
        """Monitor for device connection in background"""
        def monitor():
            was_connected = False
            while True:
                try:
                    # Check via sysfs instead of pyusb to avoid holding device
                    import subprocess
                    result = subprocess.run(['lsusb', '-d', f'{HIDOCK_VID:04x}:{HIDOCK_PID:04x}'],
                                          capture_output=True, timeout=2)
                    is_connected = result.returncode == 0

                    if is_connected != was_connected:
                        self.ui_queue.put(("device_status", is_connected))
                        was_connected = is_connected
                except:
                    pass
                time.sleep(2)

        thread = threading.Thread(target=monitor, daemon=True)
        thread.start()

    def _process_ui_queue(self):
        """Process UI updates from background threads"""
        try:
            while True:
                msg = self.ui_queue.get_nowait()
                cmd = msg[0]

                if cmd == "device_status":
                    self._update_device_status(msg[1])
                elif cmd == "populate_files":
                    self._populate_files(msg[1])
                elif cmd == "status":
                    self.status_label.configure(text=msg[1])
                elif cmd == "step1_status":
                    self.step1.set_status(msg[1], msg[2])
                elif cmd == "step2_status":
                    self.step2.set_status(msg[1], msg[2])
                elif cmd == "step3_status":
                    self.step3.set_status(msg[1], msg[2])
                elif cmd == "step1_progress":
                    self.step1.show_progress() if msg[1] else self.step1.hide_progress()
                elif cmd == "step2_progress":
                    self.step2.show_progress() if msg[1] else self.step2.hide_progress()
                elif cmd == "step3_progress":
                    self.step3.show_progress() if msg[1] else self.step3.hide_progress()
                elif cmd == "transcript_clear":
                    self.transcript_text.clear()
                elif cmd == "transcript_append":
                    self.transcript_text.append_text(msg[1], instant=msg[2] if len(msg) > 2 else False)
                elif cmd == "analysis_clear":
                    self.analysis_text.clear()
                elif cmd == "analysis_append":
                    self.analysis_text.append_text(msg[1], instant=msg[2] if len(msg) > 2 else False)
                elif cmd == "file_progress":
                    self._update_file_progress(msg[1], msg[2])
                elif cmd == "refresh_files":
                    self._refresh_file_list()
                elif cmd == "processing_done":
                    self.processing = False
                    self.download_btn.configure(state="normal")

        except queue.Empty:
            pass

        self.after(50, self._process_ui_queue)

    def _clear_file_list(self):
        for card in self.file_cards:
            card.destroy()
        self.file_cards = []

    def _refresh_file_list(self):
        if not self.device_connected:
            return

        self._clear_file_list()
        self.step1.set_status("Loading...", "blue")

        def fetch_files():
            from hidock_extract import HiDockExtractor
            extractor = None
            try:
                print("[refresh] Creating extractor...", flush=True)
                extractor = HiDockExtractor()
                print("[refresh] Connecting...", flush=True)
                extractor.connect()
                print("[refresh] Getting file list...", flush=True)
                files = extractor.get_file_list()
                print(f"[refresh] Got {len(files)} files", flush=True)
                extractor.disconnect()
                self.ui_queue.put(("populate_files", files))
            except Exception as e:
                print(f"[refresh] ERROR: {e}", flush=True)
                if extractor:
                    try:
                        extractor.disconnect()
                    except:
                        pass
                self.ui_queue.put(("step1_status", "Unplug & replug device", "orange"))

        threading.Thread(target=fetch_files, daemon=True).start()

    def _populate_files(self, files):
        """Create file cards in main thread"""
        RECORDINGS_DIR.mkdir(exist_ok=True)
        for f in files:
            filename = f["name"].replace(".hda", ".mp3")
            is_downloaded = filename in self.download_history.get("downloaded", [])
            is_transcribed = filename in self.download_history.get("transcribed", [])

            card = FileCard(self.file_list_frame, filename, f["length"],
                           on_device=True, downloaded=is_downloaded,
                           transcribed=is_transcribed,
                           on_click=self._view_file)
            card.pack(fill="x", pady=4)
            card._device_name = f["name"]
            card._file_length = f["length"]
            self.file_cards.append(card)

        self.step1.set_status(f"{len(files)} files", "gray")

    def _select_new_files(self):
        for card in self.file_cards:
            is_new = card.filename not in self.download_history.get("downloaded", [])
            card.selected.set(is_new)

    def _view_file(self, filename: str):
        """Load and display existing transcript/analysis for a file"""
        filepath = RECORDINGS_DIR / filename
        stem = filepath.stem

        # Clear panels
        self.transcript_text.clear()
        self.analysis_text.clear()

        # Load transcript
        transcript_file = RECORDINGS_DIR / f"{stem}_transcript.json"
        if transcript_file.exists():
            try:
                data = json.loads(transcript_file.read_text())
                text = data.get("full_text", "")
                if text:
                    self.transcript_text.append_text(text, instant=True)
                    self.step2.set_status("✓ Loaded", "green")
                else:
                    self.step2.set_status("No transcript", "gray")
            except Exception as e:
                self.step2.set_status(f"Error: {str(e)[:20]}", "orange")
        else:
            self.step2.set_status("Not transcribed", "gray")

        # Load analysis
        analysis_file = RECORDINGS_DIR / f"{stem}_analysis.txt"
        if analysis_file.exists():
            try:
                text = analysis_file.read_text()
                if text:
                    self.analysis_text.append_text(text, instant=True)
                    self.step3.set_status("✓ Loaded", "green")
                else:
                    self.step3.set_status("No analysis", "gray")
            except Exception as e:
                self.step3.set_status(f"Error: {str(e)[:20]}", "orange")
        else:
            self.step3.set_status("Not analyzed", "gray")

        self.status_label.configure(text=f"Viewing: {stem}")

    def _update_file_progress(self, filename: str, progress: float):
        for card in self.file_cards:
            if card.filename == filename:
                if progress < 1:
                    card.show_progress(progress)
                else:
                    card.hide_progress()
                break

    def _start_pipeline(self):
        if self.processing or not self.device_connected:
            return

        selected = [c for c in self.file_cards if c.selected.get()]
        if not selected:
            self.status_label.configure(text="No files selected")
            return

        self.processing = True
        self.download_btn.configure(state="disabled")

        def run_pipeline():
            from hidock_extract import HiDockExtractor
            from faster_whisper import WhisperModel
            import requests

            try:
                # Connect to device
                self.ui_queue.put(("status", "Connecting to HiDock..."))
                extractor = HiDockExtractor()
                extractor.connect()

                # Load Whisper
                self.ui_queue.put(("status", "Loading Whisper..."))
                self.ui_queue.put(("step2_status", "Loading model...", "blue"))
                model = WhisperModel("large-v3", device="cpu", compute_type="int8")

                for card in selected:
                    filename = card.filename
                    device_name = card._device_name
                    file_length = getattr(card, '_file_length', None)
                    filepath = RECORDINGS_DIR / filename

                    # Step 1: Download
                    self.ui_queue.put(("step1_status", f"Downloading {filename}", "blue"))
                    self.ui_queue.put(("step1_progress", True))
                    self.ui_queue.put(("status", f"Downloading {filename}..."))
                    self.ui_queue.put(("file_progress", filename, 0.0))

                    def progress_cb(pct, fn=filename):
                        self.ui_queue.put(("file_progress", fn, pct / 100))

                    extractor.download_file(device_name, str(filepath),
                                          file_length=file_length,
                                          progress_callback=progress_cb)

                    self.ui_queue.put(("file_progress", filename, 1.0))

                    # Track download
                    if filename not in self.download_history["downloaded"]:
                        self.download_history["downloaded"].append(filename)
                        self._save_history()

                    self.ui_queue.put(("step1_progress", False))
                    self.ui_queue.put(("step1_status", "✓ Downloaded", "green"))

                    # Step 2: Transcribe
                    self.ui_queue.put(("step2_status", "Transcribing...", "blue"))
                    self.ui_queue.put(("step2_progress", True))
                    self.ui_queue.put(("transcript_clear",))
                    self.ui_queue.put(("status", f"Transcribing {filename}..."))

                    segments, info = model.transcribe(str(filepath), beam_size=5)

                    full_text = ""
                    transcript_data = {
                        "language": info.language,
                        "language_probability": info.language_probability,
                        "duration": info.duration,
                        "segments": []
                    }

                    for segment in segments:
                        text = segment.text
                        full_text += text
                        transcript_data["segments"].append({
                            "start": segment.start,
                            "end": segment.end,
                            "text": text.strip()
                        })
                        # Stream to UI
                        self.ui_queue.put(("transcript_append", text))

                    transcript_data["full_text"] = full_text.strip()

                    # Save transcript
                    transcript_file = filepath.parent / f"{filepath.stem}_transcript.json"
                    transcript_file.write_text(json.dumps(transcript_data, indent=2, ensure_ascii=False))

                    self.ui_queue.put(("step2_progress", False))
                    self.ui_queue.put(("step2_status", "✓ Transcribed", "green"))

                    # Step 3: Analyze
                    self.ui_queue.put(("step3_status", "Analyzing...", "blue"))
                    self.ui_queue.put(("step3_progress", True))
                    self.ui_queue.put(("analysis_clear",))
                    self.ui_queue.put(("status", f"Analyzing {filename}..."))

                    prompt = f"""Analyze this transcript and provide:
1. Concise summary
2. Key topics discussed
3. Action items or important points
4. Notable quotes

Transcript:
{full_text}"""

                    # Stream from Ollama
                    response = requests.post(
                        "http://localhost:11434/api/generate",
                        json={"model": "qwen2.5:72b-instruct-q4_K_M", "prompt": prompt, "stream": True},
                        stream=True
                    )

                    analysis_text = ""
                    for line in response.iter_lines():
                        if line:
                            data = json.loads(line)
                            chunk = data.get("response", "")
                            analysis_text += chunk
                            self.ui_queue.put(("analysis_append", chunk))

                    # Save analysis
                    analysis_file = filepath.parent / f"{filepath.stem}_analysis.txt"
                    analysis_file.write_text(analysis_text)

                    # Track transcription
                    if filename not in self.download_history["transcribed"]:
                        self.download_history["transcribed"].append(filename)
                        self._save_history()

                    self.ui_queue.put(("step3_progress", False))
                    self.ui_queue.put(("step3_status", "✓ Analyzed", "green"))

                extractor.disconnect()
                self.ui_queue.put(("status", "Pipeline complete!"))
                self.ui_queue.put(("refresh_files",))

            except Exception as e:
                self.ui_queue.put(("status", f"Error: {str(e)}"))
            finally:
                self.ui_queue.put(("processing_done",))

        threading.Thread(target=run_pipeline, daemon=True).start()

    def _offload_selected(self):
        selected = [c for c in self.file_cards if c.selected.get()]
        if not selected:
            self.status_label.configure(text="No files selected for offload")
            return

        # Confirm dialog
        dialog = ctk.CTkInputDialog(
            text=f"Type 'DELETE' to remove {len(selected)} files from HiDock:",
            title="Confirm Offload"
        )
        result = dialog.get_input()

        if result != "DELETE":
            self.status_label.configure(text="Offload cancelled")
            return

        def do_offload():
            try:
                from hidock_extract import HiDockExtractor
                extractor = HiDockExtractor()
                extractor.connect()

                for card in selected:
                    self.ui_queue.put(("status", f"Deleting {card.filename}..."))
                    extractor.delete_file(card._device_name)

                extractor.disconnect()
                self.ui_queue.put(("status", f"Deleted {len(selected)} files from device"))
                self.ui_queue.put(("refresh_files",))

            except Exception as e:
                self.ui_queue.put(("status", f"Offload error: {str(e)}"))

        threading.Thread(target=do_offload, daemon=True).start()


def main():
    app = HiDockTranscriberApp()
    app.mainloop()


if __name__ == "__main__":
    main()
