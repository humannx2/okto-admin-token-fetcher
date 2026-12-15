"""Notion drops: zip contract, ticker deeplinks, approval gate, last-link log."""

import io
import json
import zipfile
from datetime import date, datetime, timezone

import pytest

from app import create_app
from publish.last_log import format_last_links, load_log, write_section
from publish.links import deeplink_for_ticker
from publish.models import PublishError
from publish.notion_client import NotionDrops
from publish.notion_flow import (
    APPROVAL_REQUIRED,
    plan_drops,
    preview_payload,
    publish_approved,
    run_publish,
    stash_preview_images,
)
from publish.notion_contract import OWNER_EMAIL
from publish.planner import approval_record
from publish.sections import target_for_section, widget_id_for_label
from publish.zipdrop import ZipCard, extract_zip
from tests.publish.helpers import HP, detail, with_values

DAY = date(2026, 12, 15)
NOW = datetime(2026, 12, 15, 9, 30, tzinfo=timezone.utc)
WHALE = "a0aae8de-048d-4a19-9f5a-ba32cbe1f18a"
TICKERS = ("BTC", "ETH", "SOL", "DOGE")


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, blob in entries.items():
            archive.writestr(name, blob)
    return buf.getvalue()


def _drop(make_png, tmp_path, section="Homepage", tickers=TICKERS, page_id="page-1",
          filename_tickers=None):
    names = filename_tickers or tickers
    cards = []
    for position, (notion, filename) in enumerate(zip(tickers, names), start=1):
        light = make_png(f"{page_id}_{position}_l.png", 600, 300)
        dark = make_png(f"{page_id}_{position}_d.png", 600, 300, color=(8, 8, 8, 255))
        cards.append(ZipCard(position, filename, light, dark))
    from publish.notion_client import SectionDrop
    return SectionDrop(
        page_id=page_id,
        section=section,
        tickers={position: ticker for position, ticker in enumerate(tickers, start=1)},
        cards=cards,
    )


def _arm(fake_bff, widget_id, n=4):
    fake_bff.widgets[widget_id] = detail(widget_id, n=n)


def test_section_map_points_whale_at_the_body_carousel():
    whale = target_for_section("Whale trade")
    assert whale["carousel"] == "whale"
    assert whale["label"] == "Whale Trades Body"
    assert widget_id_for_label(whale["label"]) == WHALE
    assert target_for_section("Homepage")["label"] == "HomePage Cards"
    assert target_for_section("On the Radar")["carousel"] == "radar"
    assert target_for_section("Top Story") is None


def test_deeplink_uses_the_notion_ticker_uppercased():
    assert deeplink_for_ticker(" btc ") == (
        "dcxgo://go.coindcx.com/usperps?market=xyz:BTC&tab=trade&side=long"
    )


def test_zip_requires_four_named_pairs(tmp_path):
    blob = _zip_bytes({
        "1_BTC_light.png": b"L",
        "1_BTC_dark.png": b"D",
        "__MACOSX/._1_BTC_light.png": b"junk",
        "notes.txt": b"hi",
    })
    cards, problems = extract_zip(blob, tmp_path / "out")
    assert [c.position for c in cards] == [1]
    assert any("Card 2" in problem for problem in problems)
    assert not any("notes.txt" in problem for problem in problems)

    bad = _zip_bytes({"1_BTC_light.png": b"L", "1_BTC_dark.png": b"D", "extra.png": b"x",
                      "2_ETH_light.png": b"L", "2_ETH_dark.png": b"D",
                      "3_SOL_light.png": b"L", "3_SOL_dark.png": b"D",
                      "4_DOGE_light.png": b"L", "4_DOGE_dark.png": b"D"})
    _, problems = extract_zip(bad, tmp_path / "bad")
    assert any("extra.png" in problem for problem in problems)


def test_preview_builds_ticker_deeplinks_and_does_not_upload(fake_bff, make_png, tmp_path):
    _arm(fake_bff, HP)
    drop = _drop(make_png, tmp_path, filename_tickers=("btc", "eth", "sol", "doge"))
    plans = plan_drops([drop], fake_bff, DAY, log={}, fetch=lambda url: None)

    assert plans[0].ready
    assert [pc.deeplink for pc in plans[0].cards] == [deeplink_for_ticker(t) for t in TICKERS]
    assert [pc.sdui_url for pc in plans[0].cards] == [
        f"https://images.okto.tech/app_images/@{{theme}}/hp_{t.lower()}_20261215.png" for t in TICKERS
    ]
    assert fake_bff.called("upload_pair") == []
    assert fake_bff.called("lookup_token") == []
    assert fake_bff.called("update_widget") == []


def test_filename_ticker_must_match_notion(fake_bff, make_png, tmp_path):
    _arm(fake_bff, HP)
    drop = _drop(make_png, tmp_path, filename_tickers=("ETH", "ETH", "SOL", "DOGE"))
    plans = plan_drops([drop], fake_bff, DAY, log={}, fetch=lambda url: None)
    assert not plans[0].ready
    assert any("Notion ticker BTC" in problem for problem in plans[0].problems)
    assert plans[0].cards[0].deeplink == deeplink_for_ticker("BTC")
    assert fake_bff.called("upload_pair") == []


def test_carousel_must_have_exactly_four_cards(fake_bff, make_png, tmp_path):
    _arm(fake_bff, HP, n=3)
    plans = plan_drops([_drop(make_png, tmp_path)], fake_bff, DAY, log={}, fetch=lambda url: None)
    assert not plans[0].ready
    assert any("has 3 cards" in problem for problem in plans[0].problems)


def test_unknown_section_is_refused(fake_bff, make_png, tmp_path):
    plans = plan_drops(
        [_drop(make_png, tmp_path, section="Top Story")], fake_bff, DAY, log={}, fetch=lambda url: None,
    )
    assert not plans[0].ready
    assert any("Unknown section" in problem for problem in plans[0].problems)
    assert fake_bff.called("widget_detail") == []


def test_two_pending_rows_for_one_section_are_refused(fake_bff, make_png, tmp_path):
    _arm(fake_bff, HP)
    drops = [
        _drop(make_png, tmp_path, page_id="a"),
        _drop(make_png, tmp_path, page_id="b"),
    ]
    plans = plan_drops(drops, fake_bff, DAY, log={}, fetch=lambda url: None)
    assert all(not plan.ready for plan in plans)
    assert all(any("More than one pending" in problem for problem in plan.problems) for plan in plans)


def test_preview_shows_the_last_published_link(fake_bff, make_png, tmp_path):
    _arm(fake_bff, HP)
    plans = plan_drops([_drop(make_png, tmp_path)], fake_bff, DAY, log={
        "Homepage": {"cards": [{"position": 1, "sdui_url": "https://images.okto.tech/last.png"}]},
    }, fetch=lambda url: None)
    payload = preview_payload(plans, DAY, "abc", {
        "Homepage": {"cards": [{"position": 1, "sdui_url": "https://images.okto.tech/last.png"}]},
    })
    assert payload["sections"][0]["cards"][0]["last_published"] == "https://images.okto.tech/last.png"
    assert payload["sections"][0]["cards"][1]["last_published"] is None
    assert payload["approval"]["sections"][0]["section"] == "Homepage"


def test_publish_requires_confirm_before_any_read(tmp_path, monkeypatch):
    def boom():
        raise AssertionError("Notion was contacted")

    monkeypatch.setattr("publish.notion_flow.notion_credentials", boom)
    with pytest.raises(PublishError, match=APPROVAL_REQUIRED):
        run_publish(None, {"day": DAY.isoformat(), "sections": []}, confirm=False,
                    now=NOW, work_dir=tmp_path)


def test_publish_writes_the_log_and_notion_only_after_verify(fake_bff, make_png, tmp_path):
    _arm(fake_bff, HP)
    drop = _drop(make_png, tmp_path)
    plans = plan_drops([drop], fake_bff, DAY, log={}, fetch=lambda url: None)
    approval = {
        "day": DAY.isoformat(),
        "sections": [{
            "page_id": drop.page_id,
            "section": "Homepage",
            "cards": [approval_record(pc) for pc in plans[0].cards],
        }],
    }
    hosted = {}

    def upload(base, light, dark):
        fake_bff.calls.append(("upload_pair", base))
        urls = {theme: f"https://images.okto.tech/app_images/{theme}_defi_sdk_dcx/{base}.png"
                for theme in ("light", "dark")}
        hosted.update({urls["light"]: light, urls["dark"]: dark})
        return urls

    fake_bff.upload_pair = upload
    fake_bff.widgets[HP] = [detail(HP, n=4), with_values(
        detail(HP, n=4), {tuple(edit["path"]): edit["value"] for pc in plans[0].cards for edit in pc.edits},
    )]
    fake_bff.update_result = {"updated": 8, "skipped": []}
    marked = []
    log_path = tmp_path / "logs" / "last-published.json"

    result = publish_approved(
        plans, approval, fake_bff,
        backup_dir=tmp_path / "backups", log_path=log_path, now=NOW,
        fetch=hosted.get, mark_published=lambda page_id, text: marked.append((page_id, text)),
    )

    assert [row["section"] for row in result["published"]] == ["Homepage"]
    saved = load_log(log_path)["Homepage"]
    assert [card["ticker"] for card in saved["cards"]] == list(TICKERS)
    assert saved["cards"][0]["sdui_url"].endswith("/hp_btc_20261215.png")
    assert marked == [(drop.page_id, format_last_links(saved["cards"]))]
    assert "Published" not in marked[0][1]


def test_changed_preview_is_not_uploaded(fake_bff, make_png, tmp_path):
    _arm(fake_bff, HP)
    drop = _drop(make_png, tmp_path)
    plans = plan_drops([drop], fake_bff, DAY, log={}, fetch=lambda url: None)
    approval = {
        "day": DAY.isoformat(),
        "sections": [{
            "page_id": drop.page_id,
            "section": "Homepage",
            "cards": [approval_record(pc) for pc in plans[0].cards],
        }],
    }
    approval["sections"][0]["cards"][0]["old_values"][0][1] = "tampered"
    marked = []

    result = publish_approved(
        plans, approval, fake_bff,
        backup_dir=tmp_path / "backups", log_path=tmp_path / "last.json", now=NOW,
        fetch=lambda url: None, mark_published=lambda *args: marked.append(args),
    )

    assert result["published"] == []
    assert result["refused"]
    assert fake_bff.called("upload_pair") == []
    assert fake_bff.called("update_widget") == []
    assert marked == []


def test_log_keeps_other_sections(tmp_path):
    path = tmp_path / "last-published.json"
    write_section(path, "Homepage", "p1", [{
        "position": 1, "ticker": "BTC", "sdui_url": "https://img/hp.png", "deeplink": "dcxgo://hp",
    }], NOW)
    write_section(path, "Whale trade", "p2", [{
        "position": 1, "ticker": "ETH", "sdui_url": "https://img/whale.png", "deeplink": "dcxgo://whale",
    }], NOW)
    log = load_log(path)
    assert log["Homepage"]["cards"][0]["sdui_url"] == "https://img/hp.png"
    assert log["Whale trade"]["cards"][0]["sdui_url"] == "https://img/whale.png"


def test_route_refuses_publish_without_approval(monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("publish ran")

    monkeypatch.setattr("routes.notion_publish.run_publish", explode)
    client = create_app().test_client()
    missing = client.post("/api/homepage/notion-publish", json={"confirm": False})
    assert missing.status_code == 400
    denied = client.post(
        "/api/homepage/notion-publish",
        json={"session_cookie": "cookie", "confirm": False, "approval": {"day": "2026-12-15", "sections": []}},
    )
    assert denied.status_code == 400
    assert b"Approval is required" in denied.data


def test_query_is_limited_to_aditya(tmp_path):
    seen = {}

    class Session:
        def request(self, method, url, headers=None, json=None, timeout=None):
            seen["json"] = json
            seen["auth"] = headers["Authorization"]
            return _Resp(200, {"results": [], "has_more": False})

    NotionDrops("secret-token", "db-id", tmp_path, session=Session()).pending()
    owner = seen["json"]["filter"]["and"][0]
    assert owner["property"] == "Owner"
    assert owner["email"]["equals"] == OWNER_EMAIL
    assert seen["json"]["filter"]["and"][1]["status"]["equals"] == "Pending"
    assert seen["auth"] == "Bearer secret-token"
    assert "secret-token" not in repr(NotionDrops("secret-token", "db-id", tmp_path))


def test_preview_images_keep_each_section(tmp_path):
    from publish.notion_flow import SectionPlan

    light = tmp_path / "a.png"
    dark = tmp_path / "b.png"
    light.write_bytes(b"home")
    dark.write_bytes(b"dark")
    whale_light = tmp_path / "w.png"
    whale_light.write_bytes(b"whale")
    home = SectionPlan("p1", "Homepage", cards=[_planned(light, dark, "hp")])
    whale = SectionPlan("p2", "Whale trade", cards=[_planned(whale_light, dark, "whale")])
    stash_preview_images([home, whale], "b" * 32, tmp_path)
    folder = tmp_path / ("b" * 32)
    assert (folder / "Homepage-1-light.png").read_bytes() == b"home"
    assert (folder / "Whale_trade-1-light.png").read_bytes() == b"whale"


def _planned(light, dark, carousel: str):
    from publish.models import Card, PlannedCard

    return PlannedCard(Card(carousel, 1, light, dark, symbol="ANT"))


def test_other_owners_are_not_unpacked(tmp_path):
    page = {
        "id": "page-9",
        "properties": {
            "Section": {"select": {"name": "Homepage"}},
            "Owner": {"email": "someone@example.com"},
            "Ticker 1": {"rich_text": [{"plain_text": "BTC"}]},
        },
    }
    drop = NotionDrops("t", "db", tmp_path)._to_drop(page, tmp_path / "d")
    assert drop.cards == []
    assert any(OWNER_EMAIL in problem for problem in drop.problems)


def test_preview_image_stays_inside_the_preview_dir(tmp_path, monkeypatch):
    monkeypatch.setattr("routes.notion_publish.PREVIEW_ROOT", tmp_path)
    preview = "a" * 32
    folder = tmp_path / preview
    folder.mkdir()
    (folder / "Homepage-1-light.png").write_bytes(b"\x89PNG")
    client = create_app().test_client()
    ok = client.get(f"/api/homepage/notion-preview-image/{preview}/Homepage/1/light")
    assert ok.status_code == 200
    assert ok.data == b"\x89PNG"
    missing = client.get("/api/homepage/notion-preview-image/not-a-valid-id/Homepage/1/light")
    assert missing.status_code == 404
    escaped = client.get(f"/api/homepage/notion-preview-image/{preview}/../1/light")
    assert escaped.status_code == 404


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.content = b""

    def json(self):
        return self._payload
