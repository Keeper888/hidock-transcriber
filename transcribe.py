#!/usr/bin/env python3
"""
HiDock Audio Transcription + LLM Analysis Pipeline
Downloads from HiDock, transcribes with Whisper Large V3, analyzes with Qwen 2.5 72B
"""

import sys
import json
import subprocess
from pathlib import Path
from faster_whisper import WhisperModel

# Configuration
WHISPER_MODEL = "large-v3"
OLLAMA_MODEL = "qwen2.5:72b-instruct-q4_K_M"
DEVICE = "cpu"  # ARM64 ctranslate2 doesn't have CUDA, using 20 ARM cores
COMPUTE_TYPE = "int8"
RECORDINGS_DIR = Path(__file__).parent / "recordings"


def download_from_hidock(limit=None):
    """Download recordings from connected HiDock device"""
    from hidock_extract import HiDockExtractor

    print("="*60)
    print("Downloading from HiDock...")
    print("="*60)

    extractor = HiDockExtractor()
    try:
        extractor.connect()
        downloaded = extractor.download_all(RECORDINGS_DIR, limit=limit)
        return downloaded
    finally:
        extractor.disconnect()


def transcribe_audio(audio_path: str) -> dict:
    """Transcribe audio using Whisper Large V3"""
    print(f"Loading Whisper {WHISPER_MODEL}...")
    model = WhisperModel(WHISPER_MODEL, device=DEVICE, compute_type=COMPUTE_TYPE)

    print(f"Transcribing: {audio_path}")
    segments, info = model.transcribe(audio_path, beam_size=5)

    full_text = []
    segment_data = []

    for segment in segments:
        full_text.append(segment.text)
        segment_data.append({
            "start": segment.start,
            "end": segment.end,
            "text": segment.text.strip()
        })
        print(f"[{segment.start:.2f}s -> {segment.end:.2f}s] {segment.text.strip()}")

    return {
        "language": info.language,
        "language_probability": info.language_probability,
        "duration": info.duration,
        "full_text": " ".join(full_text),
        "segments": segment_data
    }

def analyze_with_llm(transcript: str, prompt: str = None) -> str:
    """Send transcript to Qwen 2.5 72B for analysis"""
    if prompt is None:
        prompt = """Analyze this transcript and provide:
1. A concise summary (2-3 sentences)
2. Key topics discussed
3. Action items or important points mentioned
4. Any notable quotes

Transcript:
"""

    full_prompt = f"{prompt}\n\n{transcript}"

    print("\nAnalyzing with Qwen 2.5 72B...")
    result = subprocess.run(
        ["ollama", "run", OLLAMA_MODEL, full_prompt],
        capture_output=True,
        text=True
    )
    return result.stdout

def main():
    if len(sys.argv) < 2:
        print("Usage: python transcribe.py [hidock|<audio_file>] [options]")
        print("\nModes:")
        print("  hidock              - Download from HiDock and transcribe")
        print("  hidock --limit N    - Download only N newest recordings")
        print("  <audio_file>        - Transcribe specific file")
        print("\nExamples:")
        print("  python transcribe.py hidock")
        print("  python transcribe.py hidock --limit 5")
        print("  python transcribe.py recording.mp3")
        sys.exit(1)

    # HiDock mode
    if sys.argv[1] == "hidock":
        limit = None
        if "--limit" in sys.argv:
            idx = sys.argv.index("--limit")
            if idx + 1 < len(sys.argv):
                limit = int(sys.argv[idx + 1])

        audio_files = download_from_hidock(limit=limit)
        if not audio_files:
            print("No recordings downloaded")
            sys.exit(1)

        print(f"\nDownloaded {len(audio_files)} file(s). Processing...")
        for audio_path in audio_files:
            process_audio(audio_path)
    else:
        # Direct file mode
        audio_path = sys.argv[1]
        custom_prompt = sys.argv[2] if len(sys.argv) > 2 else None

        if not Path(audio_path).exists():
            print(f"Error: File not found: {audio_path}")
            sys.exit(1)

        process_audio(audio_path, custom_prompt)


def process_audio(audio_path, custom_prompt=None):
    """Process a single audio file"""
    print(f"\n{'='*60}")
    print(f"Processing: {audio_path}")
    print("="*60)

    # Transcribe
    result = transcribe_audio(audio_path)

    # Save transcript
    output_base = Path(audio_path).stem
    transcript_file = Path(audio_path).parent / f"{output_base}_transcript.json"
    with open(transcript_file, "w") as f:
        json.dump(result, f, indent=2)
    print(f"\nTranscript saved: {transcript_file}")

    # Analyze with LLM
    analysis = analyze_with_llm(result["full_text"], custom_prompt)

    # Save analysis
    analysis_file = Path(audio_path).parent / f"{output_base}_analysis.txt"
    with open(analysis_file, "w") as f:
        f.write(analysis)
    print(f"Analysis saved: {analysis_file}")

    print("\n" + "="*60)
    print("ANALYSIS:")
    print("="*60)
    print(analysis)

if __name__ == "__main__":
    main()
