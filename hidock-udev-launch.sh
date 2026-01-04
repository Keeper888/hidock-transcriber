#!/bin/bash
# HiDock auto-launch helper for udev
# This script runs as root from udev, launches GUI in user's session

TARGET_USER="raven"
TARGET_UID=$(id -u $TARGET_USER)
LAUNCHER="/home/raven/Desktop/ClaudeVault/Projects/whisper-transcribe/hidock-transcriber.sh"
LOG="/tmp/hidock-autolaunch.log"

echo "[$(date)] HiDock plugged in, attempting auto-launch..." >> "$LOG"

# Delay to let device settle (USB enumeration takes time)
sleep 3

# Get runtime dir
RUNTIME_DIR="/run/user/$TARGET_UID"

# Find DISPLAY from user's environment (check running processes)
DISPLAY_VAR=$(cat /proc/$(pgrep -u $TARGET_USER -x gnome-session || pgrep -u $TARGET_USER -x gnome-shell | head -1)/environ 2>/dev/null | tr '\0' '\n' | grep ^DISPLAY= | cut -d= -f2)

# Fallback: check common X displays
if [ -z "$DISPLAY_VAR" ]; then
    for d in :1 :0 :2; do
        if [ -e "/tmp/.X11-unix/X${d#:}" ]; then
            DISPLAY_VAR="$d"
            break
        fi
    done
fi

echo "[$(date)] Detected DISPLAY=$DISPLAY_VAR, RUNTIME_DIR=$RUNTIME_DIR" >> "$LOG"

if [ -z "$DISPLAY_VAR" ]; then
    echo "[$(date)] ERROR: Could not detect DISPLAY" >> "$LOG"
    exit 1
fi

# Launch as user with proper environment
# Use setsid to fully detach from udev process tree (prevents udev from killing it)
setsid runuser -u "$TARGET_USER" -- env \
    DISPLAY="$DISPLAY_VAR" \
    DBUS_SESSION_BUS_ADDRESS="unix:path=$RUNTIME_DIR/bus" \
    XDG_RUNTIME_DIR="$RUNTIME_DIR" \
    "$LAUNCHER" >> "$LOG" 2>&1 &

echo "[$(date)] Launched hidock-transcriber with DISPLAY=$DISPLAY_VAR (setsid)" >> "$LOG"
