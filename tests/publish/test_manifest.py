import json

import pytest

from publish.manifest import load_manifest
from publish.models import Card, PublishError


def write_manifest(tmp_path, cards):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"cards": cards}))
    return path


BASE = {"carousel": "hp", "position": 1, "light": "a_light.png", "dark": "a_dark.png",
        "symbol": "BIPOLAR", "address": "ijz345"}


def test_load_manifest_resolves_relative_paths(tmp_path):
    cards = load_manifest(write_manifest(tmp_path, [BASE]))
    assert cards == [Card(carousel="hp", position=1, light=tmp_path / "a_light.png",
                          dark=tmp_path / "a_dark.png", symbol="BIPOLAR", address="ijz345")]


def test_requires_address_or_deeplink(tmp_path):
    card = {k: v for k, v in BASE.items() if k != "address"}
    with pytest.raises(PublishError, match="card 1"):
        load_manifest(write_manifest(tmp_path, [card]))


def test_rejects_unknown_carousel(tmp_path):
    with pytest.raises(PublishError, match="top_story"):
        load_manifest(write_manifest(tmp_path, [{**BASE, "carousel": "top_story"}]))


def test_rejects_position_below_1(tmp_path):
    with pytest.raises(PublishError, match="position"):
        load_manifest(write_manifest(tmp_path, [{**BASE, "position": 0}]))


def test_rejects_duplicate_slot(tmp_path):
    with pytest.raises(PublishError) as exc:
        load_manifest(write_manifest(tmp_path, [{**BASE, "position": 2}, {**BASE, "position": 2}]))
    assert "hp" in str(exc.value) and "2" in str(exc.value)
