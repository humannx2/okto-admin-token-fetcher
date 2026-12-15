import pytest

from publish.carousel import card_at, carousel_widget_id, list_cards
from publish.models import PublishError


def preview(i, url, w=328, h=160):
    mp = ["children", i, "data", "bindings", 0, "mappings"]
    return {"kind": "preview_url", "label": "preview_url", "path": mp + ["preview_url"], "value": url,
            "dimensions": [{"label": "width", "path": mp + ["width"], "value": w},
                           {"label": "height", "path": mp + ["height"], "value": h}]}


def route(i, value, key="on_tap", n=0):
    return {"kind": "deeplink", "label": f"{key} route",
            "path": ["children", i, "data", "commands", key, n, "data", "route"], "value": value}


EDITABLES = [
    preview(0, "https://img/a.png"), route(0, "dcxgo://a"),
    preview(1, "https://img/b.png"), route(1, "dcxgo://b"),
    preview(2, "https://img/c.png"), route(2, "dcxgo://c"),
]


def test_list_cards_order_and_positions():
    cards = list_cards(EDITABLES)
    assert [c.position for c in cards] == [1, 2, 3]
    assert cards[1].component_path == ("children", 1)
    assert cards[1].preview["value"] == "https://img/b.png"
    assert [r["value"] for r in cards[1].routes] == ["dcxgo://b"]


def test_second_preview_same_component_is_own_card():
    extra = preview(0, "https://img/a2.png")
    extra["path"] = ["children", 0, "data", "bindings", 1, "mappings", "preview_url"]
    cards = list_cards([preview(0, "https://img/a.png"), extra, route(0, "dcxgo://a"), preview(1, "https://img/b.png")])
    assert [c.preview["value"] for c in cards] == ["https://img/a.png", "https://img/a2.png", "https://img/b.png"]
    # Routes after the extra preview still belong to the component's first card, as in the UI.
    assert [r["value"] for r in cards[0].routes] == ["dcxgo://a"]
    assert cards[1].routes == ()


def test_card_at_returns_card():
    assert card_at(EDITABLES, 3).preview["value"] == "https://img/c.png"


def test_card_at_out_of_range():
    with pytest.raises(PublishError, match="position 9.*3 cards"):
        card_at(EDITABLES, 9)


def test_card_without_on_tap():
    with pytest.raises(PublishError, match="on_tap"):
        card_at([preview(0, "https://img/a.png"), route(0, "dcxgo://a", key="on_long_press")], 1)


def test_card_without_preview():
    with pytest.raises(PublishError, match="image"):
        card_at([route(0, "dcxgo://a")], 1)


def test_card_with_two_on_tap_routes_refused():
    with pytest.raises(PublishError, match="on_tap"):
        card_at([preview(0, "https://img/a.png"), route(0, "dcxgo://a"), route(0, "dcxgo://a2", n=1)], 1)


def test_carousel_widget_id_reads_config():
    assert carousel_widget_id("hp") == "48762b08-edf6-4ed1-8d63-973c7c859a94"
    assert carousel_widget_id("radar") == "817c7384-1872-4497-8eec-4aeeb3b4594a"
