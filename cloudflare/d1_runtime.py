"""Bridge between Flask-SQLAlchemy and the Cloudflare D1 Worker binding."""
from contextvars import ContextVar

from sqlalchemy.pool import StaticPool
from sqlalchemy_cloudflare_d1.connection import WorkerDBAPI

_current_worker_env = ContextVar("presenca_plus_worker_env", default=None)


def set_worker_env(env):
    return _current_worker_env.set(env)


def reset_worker_env(token):
    _current_worker_env.reset(token)


def get_worker_env():
    return _current_worker_env.get()


class _DynamicD1DBAPI(WorkerDBAPI):
    """Resolve the Worker D1 binding lazily for the active request."""

    def __init__(self):
        pass

    def connect(self, **kwargs):
        env = get_worker_env()
        if env is None or getattr(env, "DB", None) is None:
            raise RuntimeError("O binding D1 'DB' não está disponível neste pedido.")
        return WorkerDBAPI(env.DB).connect(**kwargs)


def d1_engine_options():
    dbapi = _DynamicD1DBAPI()
    return {
        "module": dbapi,
        "creator": dbapi.connect,
        "poolclass": StaticPool,
        "pool_reset_on_return": None,
    }
