"""Static page route: serves the SPA shell."""

import os

from flask import Blueprint, current_app, send_from_directory

pages_bp = Blueprint("pages", __name__)


@pages_bp.route("/")
def index():
    public = os.path.join(current_app.root_path, "public")
    return send_from_directory(public, "index.html")
