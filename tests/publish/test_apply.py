import json
from datetime import date, datetime, timezone

import pytest

from publish.apply import apply_plan, restore_backup
from publish.bff_client import BffError
from publish.models import Card, PublishError
from publish.planner import build_plan
from tests.publish.helpers import HP, IMG0, IMG1, ROUTE0, ROUTE1, detail, with_values

DAY = date(2026, 12, 15)
NOW = datetime(2026, 12, 15, 9, 30, tzinfo=timezone.utc)
EXPIRED = BffError(401, "Session expired. Please update your cookie.")


@pytest.fixture
def env(fake_bff, make_png, tmp_path):
    fake_bff.tokens["addr"] = [{"token_id": "tok1", "network_name": "SOLANA"}]
    fake_bff.widgets[HP] = detail(HP)
    hosted = {}

    def card(position, symbol):
        light = make_png(f"{symbol}_l.png", 600, 300)
        dark = make_png(f"{symbol}_d.png", 600, 300, color=(1, 2, 3, 255))
        return Card(carousel="hp", position=position, light=light, dark=dark, symbol=symbol, address="addr")

    def plan(*cards):
        return build_plan(list(cards), fake_bff, DAY, fetch=lambda u: None)

    def upload(base, light, dark):
        fake_bff.calls.append(("upload_pair", base))
        urls = {t: f"https://images.okto.tech/app_images/{t}_defi_sdk_dcx/{base}.png" for t in ("light", "dark")}
        hosted.update({urls["light"]: light, urls["dark"]: dark})
        return urls

    fake_bff.upload_pair = upload

    def saved_state(pl):
        """Widget detail as it looks after the plan's edits were saved."""
        values = {tuple(e["path"]): e["value"] for pc in pl for e in pc.edits}
        return with_values(detail(HP), values)

    return dict(bff=fake_bff, card=card, plan=plan, hosted=hosted, saved_state=saved_state,
                backups=tmp_path / "backups")


def run(env, pl):
    return apply_plan(pl, env["bff"], env["backups"], NOW, fetch=env["hosted"].get)


def test_apply_happy_path(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"), env["card"](2, "bbb"))
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    bff.update_result = {"widget_id": HP, "updated": 4, "skipped": []}

    results = run(env, pl)

    assert [r.status for r in results] == ["published", "published"]
    [update] = bff.called("update_widget")
    assert update[2] == pl[0].edits + pl[1].edits
    backup = results[0].backup
    assert backup == env["backups"] / HP / "20261215T093000Z.json"
    saved = json.loads(backup.read_text())
    assert {"path": list(IMG0), "value": "https://img/old1.png"} in saved["old"]
    assert {"path": list(ROUTE1), "value": "dcxgo://old2"} in saved["old"]
    assert "cookie" not in backup.read_text().lower()


def test_backup_before_upload(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    seen = []
    original = bff.upload_pair

    def upload(base, light, dark):
        seen.append(any(env["backups"].rglob("*.json")))
        return original(base, light, dark)

    bff.upload_pair = upload
    run(env, pl)
    assert seen == [True]


def test_apply_skips_upload_when_not_needed(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    pl[0].upload_needed = False
    c = pl[0].card
    env["hosted"].update({u: b"x" for u in (
        "https://images.okto.tech/app_images/light_defi_sdk_dcx/hp_aaa_20261215.png",
        "https://images.okto.tech/app_images/dark_defi_sdk_dcx/hp_aaa_20261215.png")})
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    [r] = run(env, pl)
    assert r.status == "published" and bff.called("upload_pair") == []


def test_apply_refuses_when_carousel_moved(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    bff.widgets[HP] = with_values(detail(HP), {IMG0: "https://img/someone-else.png"})
    [r] = run(env, pl)
    assert r.status == "failed" and "changed since the preview" in r.error
    assert bff.called("upload_pair") == [] and bff.called("update_widget") == []


def test_apply_stops_on_401_after_upload(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    bff.errors["update_widget"] = EXPIRED
    results = run(env, pl)
    assert results[0].status == "uploaded_not_wired"
    assert results[0].sdui_url.endswith("hp_aaa_20261215.png")


def test_apply_401_skips_remaining_carousels(env):
    bff = env["bff"]
    from tests.publish.helpers import RADAR
    bff.widgets[RADAR] = detail(RADAR)
    hp_card = env["card"](1, "aaa")
    radar_card = Card(carousel="radar", position=1, light=hp_card.light, dark=hp_card.dark,
                      symbol="ccc", address="addr")
    pl = env["plan"](hp_card, radar_card)
    bff.errors["update_widget"] = EXPIRED
    results = run(env, pl)
    assert [r.status for r in results] == ["uploaded_not_wired", "skipped"]
    assert "cookie" in results[1].error.lower()


def test_apply_treats_skipped_as_failure(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"), env["card"](2, "bbb"))
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    bff.update_result = {"widget_id": HP, "updated": 3, "skipped": [list(ROUTE0)]}
    results = run(env, pl)
    assert [r.status for r in results] == ["failed", "published"]
    assert "not applied" in results[0].error


def test_verify_detects_missing_dark_image(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    original = bff.upload_pair

    def upload(base, light, dark):
        urls = original(base, light, dark)
        env["hosted"].pop(urls["dark"])
        return urls

    bff.upload_pair = upload
    [r] = run(env, pl)
    assert r.status == "failed" and "dark" in r.error


def test_apply_skips_refused_cards(env):
    pl = env["plan"](env["card"](9, "zzz"))
    [r] = run(env, pl)
    assert r.status == "skipped" and "position 9" in r.error


def test_restore_reposts_old_values(env, tmp_path):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    [r] = run(env, pl)
    bff.widgets[HP] = env["saved_state"](pl)
    bff.calls.clear()
    restore_backup(r.backup, bff)
    [update] = bff.called("update_widget")
    assert update[1] == HP
    assert update[2] == [{"path": list(IMG0), "value": "https://img/old1.png"},
                         {"path": list(ROUTE0), "value": "dcxgo://old1"}]


def test_restore_refuses_when_widget_changed_since(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    [r] = run(env, pl)
    bff.widgets[HP] = with_values(env["saved_state"](pl), {IMG0: "https://img/newer-edit.png"})
    with pytest.raises(PublishError, match="changed"):
        restore_backup(r.backup, bff)


def test_backup_never_overwrites_an_earlier_one(env):
    bff = env["bff"]
    pl = env["plan"](env["card"](1, "aaa"))
    bff.widgets[HP] = [detail(HP), env["saved_state"](pl)]
    first = run(env, pl)[0].backup
    original = first.read_text()
    bff.widgets[HP] = env["saved_state"](pl)
    pl[0].old_values = {k: v for k, v in zip(pl[0].old_values, [e["value"] for e in pl[0].edits])}
    second = run(env, pl)[0].backup
    assert second != first and first.read_text() == original
