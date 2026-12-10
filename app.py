"""Compatibility entrypoint for running PRESENÇA+ locally with Flask."""
import os

# The actual application module lives inside cloudflare/ so Python Workers
# packages it together with the Worker entrypoint.
from cloudflare.app import *  # noqa: F401,F403

if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "0") == "1")
