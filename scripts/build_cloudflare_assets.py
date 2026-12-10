"""Prepare non-code files for the Cloudflare Static Assets binding."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "cloudflare" / "site_assets"

if DEST.exists():
    shutil.rmtree(DEST)
DEST.mkdir(parents=True, exist_ok=True)

for source_name in ("templates", "static"):
    source = ROOT / source_name
    target = DEST / source_name
    if not source.is_dir():
        raise SystemExit(f"Pasta obrigatória não encontrada: {source}")
    shutil.copytree(source, target)

print(f"Assets Cloudflare preparados em: {DEST}")
