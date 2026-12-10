#!/usr/bin/env bash
# Configure the Flask backend for production behind the trusted PRESENÇA+ Cloudflare Worker.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f app.py || ! -f .env.example ]]; then
  echo "Execute este script a partir da cópia completa do repositório PRESENÇA+." >&2
  exit 1
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python 3 não foi encontrado. Instale Python 3 antes de continuar." >&2
  exit 1
fi

"$PYTHON_BIN" <<'PY'
from pathlib import Path
import os
import re
import secrets

root = Path.cwd()
env_path = root / ".env"
example_path = root / ".env.example"

if not env_path.exists():
    env_path.write_text(example_path.read_text(encoding="utf-8"), encoding="utf-8")

lines = env_path.read_text(encoding="utf-8").splitlines()

def current_value(key):
    pattern = re.compile(r"^\s*(?:export\s+)?" + re.escape(key) + r"\s*=")
    for line in lines:
        if pattern.match(line):
            value = line.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            return value
    return ""

def set_value(key, value):
    global lines
    pattern = re.compile(r"^\s*(?:export\s+)?" + re.escape(key) + r"\s*=")
    indices = [i for i, line in enumerate(lines) if pattern.match(line)]
    replacement = f"{key}={value}"
    if indices:
        lines[indices[0]] = replacement
        for i in reversed(indices[1:]):
            del lines[i]
    else:
        lines.append(replacement)

secret = current_value("SECRET_KEY")
placeholders = {"", "dev-only-change-me", "SUBSTITUIR_POR_CHAVE_FORTE", "change-me"}
if secret in placeholders or len(secret) < 48:
    secret = secrets.token_urlsafe(64)
    set_value("SECRET_KEY", secret)

set_value("APP_ENV", "production")
set_value("COOKIE_SECURE", "1")
set_value("TRUST_PROXY_HEADERS", "1")

env_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
if os.name == "posix":
    os.chmod(env_path, 0o600)

print("Configuração de produção gravada em .env.")
print("APP_ENV=production")
print("COOKIE_SECURE=1")
print("TRUST_PROXY_HEADERS=1")
print("SECRET_KEY: chave forte existente preservada ou nova chave gerada.")
print("A SECRET_KEY não foi exibida. Não copie .env para o GitHub.")
PY

echo
echo "Concluído. Reinicie o serviço Flask/Gunicorn para carregar as variáveis."
