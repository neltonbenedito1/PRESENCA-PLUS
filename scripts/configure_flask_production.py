#!/usr/bin/env python3
"""Configura o backend PRESENÇA+ para produção sem revelar a SECRET_KEY."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT_DIR / ".env"
EXAMPLE_FILE = ROOT_DIR / ".env.example"
PLACEHOLDERS = {
    "",
    "dev-only-change-me",
    "SUBSTITUIR_POR_CHAVE_FORTE",
    "change-me",
}


def find_value(lines: list[str], key: str) -> str:
    pattern = re.compile(r"^\s*(?:export\s+)?" + re.escape(key) + r"\s*=")
    for line in lines:
        if pattern.match(line):
            value = line.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            return value
    return ""


def set_value(lines: list[str], key: str, value: str) -> list[str]:
    pattern = re.compile(r"^\s*(?:export\s+)?" + re.escape(key) + r"\s*=")
    indices = [index for index, line in enumerate(lines) if pattern.match(line)]
    replacement = f"{key}={value}"
    if indices:
        lines[indices[0]] = replacement
        for index in reversed(indices[1:]):
            del lines[index]
    else:
        lines.append(replacement)
    return lines


def main() -> int:
    if not (ROOT_DIR / "app.py").is_file() or not EXAMPLE_FILE.is_file():
        raise SystemExit("Não encontrei app.py e .env.example na raiz do projecto.")

    if not ENV_FILE.exists():
        ENV_FILE.write_text(EXAMPLE_FILE.read_text(encoding="utf-8"), encoding="utf-8")

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    current_secret = find_value(lines, "SECRET_KEY")
    generated_secret = current_secret in PLACEHOLDERS or len(current_secret) < 48

    if generated_secret:
        lines = set_value(lines, "SECRET_KEY", secrets.token_urlsafe(64))

    lines = set_value(lines, "APP_ENV", "production")
    lines = set_value(lines, "COOKIE_SECURE", "1")
    lines = set_value(lines, "TRUST_PROXY_HEADERS", "1")

    # Escreve de forma atómica para não deixar um .env incompleto se o processo for interrompido.
    temporary_file = ROOT_DIR / ".env.tmp"
    temporary_file.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    if os.name == "posix":
        os.chmod(temporary_file, 0o600)
    os.replace(temporary_file, ENV_FILE)
    if os.name == "posix":
        os.chmod(ENV_FILE, 0o600)

    print("Configuração de produção gravada em .env.")
    print("APP_ENV=production")
    print("COOKIE_SECURE=1")
    print("TRUST_PROXY_HEADERS=1")
    print("SECRET_KEY: " + ("nova chave aleatória gerada" if generated_secret else "chave forte existente preservada"))
    print("A SECRET_KEY não foi exibida. Não copie .env para o GitHub.")
    if os.name == "nt":
        print("Windows: confirme que apenas a conta do serviço e administradores têm acesso ao ficheiro .env.")
    else:
        print("Permissões do .env definidas para 0600.")
    print("Reinicie o serviço Flask/Gunicorn para carregar as variáveis.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
