"""Flask app entrypoint.

Kept intentionally thin: build the Flask app via `create_app()` and run
it loopback-only when invoked directly. All real logic lives in the
sibling `clients/`, `services/`, and `routes/` packages.
"""

import urllib3
from flask import Flask
from flask_cors import CORS

from routes import register_blueprints

# Suppress the per-request InsecureRequestWarning that the /api/proxy-image
# endpoint would otherwise emit. The endpoint deliberately runs with
# verify=False (see routes/proxy.py for the rationale); the warning would
# spam the dev console on every avatar click.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def create_app() -> Flask:
    # ``public/`` is what Vercel serves from the CDN. The same tree is the
    # local static folder, so ``python app.py`` and a Vercel deploy share URLs.
    app = Flask(
        __name__,
        static_folder="public/static",
        static_url_path="/static",
    )
    CORS(app)
    register_blueprints(app)
    return app


app = create_app()


if __name__ == "__main__":
    # Bind to loopback only so the Werkzeug debugger (and the rest of the
    # API) is never reachable from other devices on the LAN. This is a
    # local-only operator tool; never expose it on 0.0.0.0.
    app.run(host="127.0.0.1", port=5050, debug=True)
