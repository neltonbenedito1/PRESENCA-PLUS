"""PRESENÇA+ running entirely on Cloudflare Python Workers + D1 + R2."""
import asyncio
import os
import secrets

os.environ["PRESENCA_CLOUDFLARE_WORKER"] = "1"
os.environ["APP_ENV"] = "production"
os.environ["COOKIE_SECURE"] = "1"
os.environ["ENABLE_LATE_SCHEDULER"] = "0"
os.environ["ENABLE_BACKUP_SCHEDULER"] = "0"
os.environ.setdefault("APP_TIMEZONE", "Africa/Maputo")
os.environ.setdefault("VAPID_PRIVATE_KEY", "")

from flask import Response as FlaskResponse, request
from pyodide.ffi import run_sync
from workers import Response, WorkerEntrypoint, wsgi

from app import app, check_late_employees, create_backup, initialize_cloudflare_database
from asset_loader import CloudflareTemplateLoader
from d1_runtime import reset_worker_env, set_worker_env

app.config["SESSION_COOKIE_SECURE"] = True
app.config["PRESENCA_CLOUDFLARE_WORKER"] = True
app.jinja_loader = CloudflareTemplateLoader()


def _serve_static_asset(filename):
    env = request.environ.get("workers.env")
    if env is None:
        return FlaskResponse("Assets indisponíveis.", status=404)
    from urllib.parse import quote
    asset_response = run_sync(env.ASSETS.fetch("https://assets.local/static/" + quote(filename, safe="/")))
    body = run_sync(asset_response.bytes())
    content_type = asset_response.headers.get("content-type", "application/octet-stream")
    return FlaskResponse(body, status=asset_response.status, content_type=content_type,
                         headers={"Cache-Control": "public, max-age=3600"})


if "static" in app.view_functions:
    app.view_functions["static"] = _serve_static_asset


async def _ensure_secret(database):
    await database.prepare(
        "CREATE TABLE IF NOT EXISTS _presenca_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    ).run()
    value = await database.prepare(
        "SELECT value FROM _presenca_meta WHERE key = ?"
    ).bind("flask_secret_key").first("value")
    if not value:
        candidate = secrets.token_urlsafe(64)
        await database.prepare(
            "INSERT OR IGNORE INTO _presenca_meta (key, value) VALUES (?, ?)"
        ).bind("flask_secret_key", candidate).run()
        value = await database.prepare(
            "SELECT value FROM _presenca_meta WHERE key = ?"
        ).bind("flask_secret_key").first("value")
    if hasattr(value, "to_py"):
        value = value.to_py()
    if not value:
        raise RuntimeError("Não foi possível inicializar a chave de sessão no D1.")
    app.config["SECRET_KEY"] = str(value)


_database_ready = False
_database_init_lock = asyncio.Lock()


async def _ensure_database():
    global _database_ready
    if _database_ready:
        return
    async with _database_init_lock:
        if _database_ready:
            return
        initialize_cloudflare_database()
        _database_ready = True


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        try:
            await _ensure_secret(self.env.DB)
            token = set_worker_env(self.env)
            try:
                await _ensure_database()
                if request.method == "GET" and "/__edge-health" in str(request.url):
                    check = await self.env.DB.prepare("SELECT 1 AS ok").first("ok")
                    return Response.json({
                        "status": "ok",
                        "service": "presenca-plus",
                        "runtime": "python-workers",
                        "worker": "presenca",
                        "database": "connected" if check else "unknown",
                    })
                return await wsgi.fetch(app, request, self.env)
            finally:
                reset_worker_env(token)
        except Exception:
            app.logger.exception("Falha ao processar pedido PRESENÇA+ no Cloudflare Worker")
            return Response("Erro interno ao processar o pedido. Consulte os logs do Worker.",
                            status=500, headers={"Cache-Control": "no-store"})

    async def scheduled(self, controller, env, ctx):
        await _ensure_secret(env.DB)
        token = set_worker_env(env)
        try:
            await _ensure_database()
            if controller.cron == "* * * * *":
                check_late_employees()
            elif controller.cron == "0 0 * * *":
                create_backup()
        except Exception:
            app.logger.exception("Falha numa tarefa agendada do PRESENÇA+")
        finally:
            reset_worker_env(token)
