import json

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
    code, out = cli["run"]("apply", "--manifest", cli["manifest"](1, 9))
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
    code, out = cli["run"]("apply", "--manifest", cli["manifest"](1))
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
               cli["run"]("apply", "--manifest", cli["manifest"](1))[1]]
    assert all(COOKIE not in o and "secret-cookie" not in o for o in outputs)


def test_cards_lists_positions(cli):
    code, out = cli["run"]("cards", "--carousel", "hp")
    assert code == 0
    for text in ("On the Radar",):
        assert text not in out
    for text in ("HomePage Cards", "https://img/old1.png", "dcxgo://old3", "300x150"):
        assert text in out
