import json
from datetime import date

import pytest

import publish_cards
from publish.bff_client import BffError
from tests.publish.helpers import HP, RADAR, detail, with_values

COOKIE = "s%3Asecret-cookie-value"


@pytest.fixture
def cli(fake_bff, make_png, tmp_path, monkeypatch, capsys):
    fake_bff.tokens["addr"] = [{"token_id": "tok1", "network_name": "SOLANA"}]
    fake_bff.widgets[HP] = detail(HP)
    fake_bff.widgets[RADAR] = detail(RADAR)
    monkeypatch.setenv("OKTO_ADMIN_COOKIE", COOKIE)
    monkeypatch.setattr(publish_cards, "BffClient", lambda base, cookie: fake_bff)
    monkeypatch.setattr(publish_cards, "fetch_hosted", lambda url: None)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(publish_cards, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(publish_cards, "DEFAULT_COOKIE_FILE", tmp_path / "no-cookie-file")
    make_png("l.png", 600, 300)
    make_png("d.png", 600, 300)

    def manifest(*positions):
        path = tmp_path / "manifest.json"
        cards = [{"carousel": "hp", "position": p, "light": "l.png", "dark": "d.png",
                  "symbol": f"s{p}", "address": "addr"} for p in positions]
        path.write_text(json.dumps({"cards": cards}))
        return str(path)

    def run(*argv):
        code = publish_cards.main(list(argv))
        out = capsys.readouterr()
        return code, out.out + out.err

    return dict(bff=fake_bff, manifest=manifest, run=run)


def test_missing_cookie_exit_2(cli, monkeypatch):
    monkeypatch.delenv("OKTO_ADMIN_COOKIE")
    code, out = cli["run"]("plan", "--manifest", cli["manifest"](1))
    assert code == 2 and "OKTO_ADMIN_COOKIE" in out


def test_plan_exit_codes(cli):
    code, out = cli["run"]("plan", "--manifest", cli["manifest"](1))
    assert code == 0 and "ready" in out
    code, out = cli["run"]("plan", "--manifest", cli["manifest"](1, 9))
    assert code == 1 and "position 9" in out


def test_apply_refuses_with_problems(cli):
    m = cli["manifest"](1, 9)
    cli["run"]("plan", "--manifest", m)
    code, out = cli["run"]("apply", "--manifest", m)
    assert code == 1
    assert cli["bff"].called("update_widget") == [] and cli["bff"].called("upload_pair") == []


def test_apply_publishes(cli, monkeypatch):
    bff = cli["bff"]
    cdn = {}

    def upload(base, light, dark):
        bff.calls.append(("upload_pair", base))
        urls = {t: f"https://images.okto.tech/app_images/{t}_defi_sdk_dcx/{base}.png" for t in ("light", "dark")}
        cdn.update({urls["light"]: light, urls["dark"]: dark})
        return urls

    bff.upload_pair = upload
    sdui = "https://images.okto.tech/app_images/@{theme}/hp_s1_" 
    def after_save(widget_id):
        bff.calls.append(("widget_detail", widget_id))
        if not bff.called("update_widget"):
            return detail(HP)
        edits = bff.called("update_widget")[0][2]
        return with_values(detail(HP), {tuple(e["path"]): e["value"] for e in edits})
    bff.widget_detail = after_save
    monkeypatch.setattr(publish_cards, "fetch_hosted", cdn.get)
    m = cli["manifest"](1)
    assert cli["run"]("plan", "--manifest", m)[0] == 0
    code, out = cli["run"]("apply", "--manifest", m)
    assert code == 0, out
    assert "published" in out and sdui in out


def test_expired_exit_3(cli):
    cli["bff"].errors["widget_detail"] = BffError(401, "Session expired. Please update your cookie.")
    code, out = cli["run"]("plan", "--manifest", cli["manifest"](1))
    assert code == 3 and "fresh okto-admin cookie" in out


def test_local_tool_down_exit_4(cli):
    from publish.models import PublishError
    cli["bff"].errors["widget_detail"] = PublishError("Local Okto tool not reachable at x — is app.py running?")
    code, out = cli["run"]("cards", "--carousel", "hp")
    assert code == 4 and "app.py" in out


def test_cookie_never_in_output(cli):
    outputs = [cli["run"]("plan", "--manifest", cli["manifest"](1, 9))[1],
               cli["run"]("cards", "--carousel", "radar")[1],
               cli["run"]("plan", "--manifest", cli["manifest"](1))[1],
               cli["run"]("apply", "--manifest", cli["manifest"](1))[1]]
    assert all(COOKIE not in o and "secret-cookie" not in o for o in outputs)


def test_cards_lists_positions(cli):
    code, out = cli["run"]("cards", "--carousel", "hp")
    assert code == 0
    for text in ("On the Radar",):
        assert text not in out
    for text in ("HomePage Cards", "https://img/old1.png", "dcxgo://old3", "300x150"):
        assert text in out


def test_apply_requires_plan_first(cli):
    code, out = cli["run"]("apply", "--manifest", cli["manifest"](1))
    assert code == 1 and "plan" in out
    assert cli["bff"].called("upload_pair") == [] and cli["bff"].called("update_widget") == []


def test_apply_refuses_when_carousel_reordered_after_plan(cli):
    bff, m = cli["bff"], cli["manifest"](2)
    assert cli["run"]("plan", "--manifest", m)[0] == 0
    # A colleague discards card 1: old card 3 now sits at position 2.
    bff.widgets[HP] = detail(HP, n=2, overrides={1: ("https://img/old2.png", "dcxgo://old2"),
                                                 2: ("https://img/old3.png", "dcxgo://old3")})
    code, out = cli["run"]("apply", "--manifest", m)
    assert code == 1 and "changed since the preview you approved" in out
    assert bff.called("upload_pair") == [] and bff.called("update_widget") == []


def test_apply_refuses_when_images_changed_after_plan(cli, make_png):
    m = cli["manifest"](1)
    assert cli["run"]("plan", "--manifest", m)[0] == 0
    make_png("l.png", 600, 300, color=(255, 0, 0, 255))
    code, out = cli["run"]("apply", "--manifest", m)
    assert code == 1 and "changed since the preview you approved" in out


def test_apply_uses_day_from_plan(cli, monkeypatch):
    m = cli["manifest"](1)
    monkeypatch.setattr(publish_cards, "_today", lambda: date(2026, 12, 15))
    cli["run"]("plan", "--manifest", m)
    monkeypatch.setattr(publish_cards, "_today", lambda: date(2026, 12, 16))
    cli["bff"].errors["update_widget"] = BffError(422, "Save rejected: x")
    code, out = cli["run"]("apply", "--manifest", m)
    assert "hp_s1_20261215" in out and "20261216" not in out


def test_apply_exit_3_when_cookie_dies_before_save(cli):
    bff, m = cli["bff"], cli["manifest"](1)
    assert cli["run"]("plan", "--manifest", m)[0] == 0
    reads = {"n": 0}

    def detail_fn(widget_id):
        reads["n"] += 1
        if reads["n"] > 2:  # apply's re-plan + guard read succeed, then the cookie is gone
            raise BffError(401, "Session expired. Please update your cookie.")
        return detail(HP)

    bff.widget_detail = detail_fn
    bff.upload_pair = lambda *a: (_ for _ in ()).throw(
        BffError(502, "Could not obtain CSRF token; please re-login to the Okto admin and retry."))
    code, out = cli["run"]("apply", "--manifest", m)
    assert code == 3 and "fresh okto-admin cookie" in out


def test_cookie_file_wins_over_env(cli, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(publish_cards, "BffClient", lambda base, cookie: seen.append(cookie) or cli["bff"])
    cookie_file = tmp_path / "cookie.txt"
    cookie_file.write_text("fresh-cookie\n")
    monkeypatch.setenv("OKTO_ADMIN_COOKIE_FILE", str(cookie_file))
    cli["run"]("cards", "--carousel", "hp")
    assert seen == ["fresh-cookie"]
