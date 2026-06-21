#!/usr/bin/env bash
# Launch scrcpy-connect using the project virtualenv.
set -euo pipefail
cd "$(dirname "$0")"
exec .venv/bin/python -m scrcpy_gui "$@"
