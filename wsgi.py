"""Entrada WSGI para Gunicorn/uWSGI."""
from app import app

application = app
