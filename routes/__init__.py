"""Flask blueprints — one per concern.

`register_blueprints` is the only public entrypoint; app.py calls it
during create_app so it never needs to know about individual routes.
"""

from flask import Flask

from routes.alpha import alpha_bp
from routes.banner import banner_bp
from routes.homepage import homepage_bp
from routes.images import images_bp
from routes.notion_publish import notion_publish_bp
from routes.pages import pages_bp
from routes.proxy import proxy_bp
from routes.tokens import tokens_bp


def register_blueprints(app: Flask) -> None:
    app.register_blueprint(pages_bp)
    app.register_blueprint(tokens_bp)
    app.register_blueprint(proxy_bp)
    app.register_blueprint(banner_bp)
    app.register_blueprint(images_bp)
    app.register_blueprint(alpha_bp)
    app.register_blueprint(homepage_bp)
    app.register_blueprint(notion_publish_bp)
