#!/usr/bin/env bash
# Configurador Linux/macOS; a lógica comum está no script Python multiplataforma.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
exec "$PYTHON_BIN" "$SCRIPT_DIR/configure_flask_production.py"
