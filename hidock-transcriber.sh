#!/bin/bash
# HiDock Transcriber Launcher

PROJECT_DIR="/home/raven/Desktop/ClaudeVault/Projects/whisper-transcribe"
cd "$PROJECT_DIR"

# Prevent multiple instances
LOCK_FILE="/tmp/hidock-transcriber.lock"
if [ -f "$LOCK_FILE" ]; then
    PID=$(cat "$LOCK_FILE")
    if ps -p "$PID" > /dev/null 2>&1; then
        # Already running, just exit
        exit 0
    fi
fi
echo $$ > "$LOCK_FILE"

# Cleanup lock on exit
trap "rm -f $LOCK_FILE" EXIT

exec "$PROJECT_DIR/venv/bin/python" "$PROJECT_DIR/hidock_gui.py"
