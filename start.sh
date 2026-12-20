#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $# -eq 0 ]]; then
  echo 'Usage: bash start.sh PHOTO_FOLDER YUNET_ONNX SFACE_ONNX [--db PATH] [--port 8771] --confirm-consent'
  echo 'Or: bash start.sh --folder PATH --detector PATH --recognizer PATH --confirm-consent'
  echo 'Password reset: bash start.sh --reset-admin-password [--db PATH]'
  exit 2
fi
# Support both the original positional launcher and named-argument launchers.
if [[ "$1" == --* || "$1" == -h ]]; then
  exec "${PYTHON:-python}" organizer.py "$@"
fi
if [[ $# -lt 3 ]]; then echo 'Provide photo folder, detector and recognizer.' >&2; exit 2; fi
folder=$1; detector=$2; recognizer=$3; shift 3
exec "${PYTHON:-python}" organizer.py --folder "$folder" --detector "$detector" --recognizer "$recognizer" "$@"
