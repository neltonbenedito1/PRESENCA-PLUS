"""Jinja template loader that reads templates from Cloudflare Static Assets."""
from urllib.parse import quote

from flask import has_request_context, request
from jinja2 import BaseLoader, TemplateNotFound
from pyodide.ffi import run_sync


class CloudflareTemplateLoader(BaseLoader):
    def get_source(self, environment, template):
        if not template or template.startswith("/") or ".." in template.split("/"):
            raise TemplateNotFound(template)
        if not has_request_context():
            raise TemplateNotFound(template)
        worker_env = request.environ.get("workers.env")
        if worker_env is None:
            raise TemplateNotFound(template)
        url = "https://assets.local/templates/" + quote(template, safe="/")
        response = run_sync(worker_env.ASSETS.fetch(url))
        if response.status != 200:
            raise TemplateNotFound(template)
        source = run_sync(response.text())
        return str(source), url, lambda: True
