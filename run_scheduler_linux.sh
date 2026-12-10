#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source .venv/bin/activate
export ENABLE_LATE_SCHEDULER=0
python late_scheduler.py
