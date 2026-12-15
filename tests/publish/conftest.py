"""Shared fixtures for the publish-cards tests.

Run from the repo root (``python -m pytest tests/publish``) so ``config`` and
``publish`` import as top-level modules, exactly as ``publish_cards.py`` does.
"""

from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
def make_png(tmp_path):
    """Return ``make(name, w, h, color=(10, 20, 30, 255)) -> Path`` writing a real PNG."""

    def make(name: str, w: int, h: int, color=(10, 20, 30, 255)) -> Path:
        path = tmp_path / name
        Image.new("RGBA", (w, h), color).save(path, format="PNG")
        return path

    return make


class FakeBff:
    """Stand-in for ``publish.bff_client.BffClient`` that records every call.

    Configure behaviour with plain attributes:
    - ``tokens``: ``{address: [token dicts]}`` for ``lookup_token``
    - ``widgets``: ``{widget_id: widget-detail JSON}`` for ``widget_detail``
      (a list value is consumed one item per call, to simulate change)
    - ``upload_result``: dict returned by ``upload_pair`` (or an exception to raise)
    - ``update_result``: dict returned by ``update_widget`` (or an exception to raise)
    """

    def __init__(self):
        self.tokens = {}
        self.widgets = {}
        self.upload_result = None
        self.update_result = {"updated": 0, "skipped": []}
        self.errors = {}
        self.calls = []

    def _maybe_raise(self, name):
        err = self.errors.get(name)
        if err is not None:
            raise err

    def lookup_token(self, address):
        self.calls.append(("lookup_token", address))
        self._maybe_raise("lookup_token")
        return list(self.tokens.get(address, []))

    def widget_detail(self, widget_id):
        self.calls.append(("widget_detail", widget_id))
        self._maybe_raise("widget_detail")
        value = self.widgets[widget_id]
        if isinstance(value, list):
            return value.pop(0) if len(value) > 1 else value[0]
        return value

    def upload_pair(self, base_name, light, dark):
        self.calls.append(("upload_pair", base_name))
        self._maybe_raise("upload_pair")
        return self.upload_result

    def update_widget(self, widget_id, edits):
        self.calls.append(("update_widget", widget_id, edits))
        self._maybe_raise("update_widget")
        return self.update_result

    def called(self, name):
        return [c for c in self.calls if c[0] == name]


@pytest.fixture
def fake_bff():
    return FakeBff()
