from datetime import date

import pytest

from publish.bff_client import BffError
from publish.models import Card
from publish.planner import build_plan, render_table
from tests.publish.helpers import HP, IMG0, IMG1, RADAR, ROUTE0, detail, with_values

DAY = date(2026, 12, 15)
SDUI = "https://images.okto.tech/app_images/@{theme}/hp_bip_20261215.png"
LIGHT_URL = "https://images.okto.tech/app_images/light_defi_sdk_dcx/hp_bip_20261215.png"


@pytest.fixture
def setup(fake_bff, make_png):
    fake_bff.widgets[HP] = detail(HP)
    fake_bff.widgets[RADAR] = detail(RADAR)
    fake_bff.tokens["addr"] = [{"token_id": "tok1", "network_name": "SOLANA"}]

    def card(position=1, carousel="hp", symbol="BIP", **kw):
        light = make_png(f"{carousel}{position}{symbol}_l.png", 600, 300)
        dark = make_png(f"{carousel}{position}{symbol}_d.png", 600, 300, color=(200, 200, 200, 255))
        return Card(carousel=carousel, position=position, light=light, dark=dark,
                    symbol=symbol, address="addr", **kw)

    return fake_bff, card


def nothing_hosted(url):
    return None


def test_plan_happy_path(setup):
    bff, card = setup
    [pc] = build_plan([card()], bff, DAY, fetch=nothing_hosted)
    assert pc.ok, pc.problems
    assert pc.widget_id == HP and pc.base_name == "hp_bip_20261215" and pc.sdui_url == SDUI
    assert pc.deeplink == "dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=tok1"
    assert pc.edits == [{"path": list(IMG0), "value": SDUI}, {"path": list(ROUTE0), "value": pc.deeplink}]
    assert pc.old_values == {IMG0: "https://img/old1.png", ROUTE0: "dcxgo://old1"}
    assert pc.upload_needed is True


def test_plan_collision_same_bytes_skips_upload(setup):
    bff, card = setup
    c = card()
    local = {LIGHT_URL: c.light.read_bytes()}
    [pc] = build_plan([c], bff, DAY, fetch=lambda u: local.get(u, c.dark.read_bytes()))
    assert pc.ok and pc.upload_needed is False


def test_plan_collision_different_bytes_refused(setup):
    bff, card = setup
    [pc] = build_plan([card()], bff, DAY, fetch=lambda u: b"someone else's image")
    assert not pc.ok
    assert any("--overwrite" in p for p in pc.problems)


def test_plan_collision_overwrite_allows(setup):
    bff, card = setup
    [pc] = build_plan([card()], bff, DAY, overwrite=True, fetch=lambda u: b"other")
    assert pc.ok and pc.upload_needed is True


def test_plan_one_widget_fetch_per_carousel(setup):
    bff, card = setup
    build_plan([card(1, symbol="A"), card(2, symbol="B"), card(1, carousel="radar")], bff, DAY,
               fetch=nothing_hosted)
    assert [c[1] for c in bff.called("widget_detail")] == [HP, RADAR]


def test_plan_isolates_failures(setup):
    bff, card = setup
    good, bad = build_plan([card(1), card(9, symbol="X")], bff, DAY, fetch=nothing_hosted)
    assert good.ok
    assert not bad.ok and "position 9" in bad.problems[0]


def test_plan_same_file_name_twice_refused(setup):
    bff, card = setup
    first, second = build_plan([card(1), card(2)], bff, DAY, fetch=nothing_hosted)
    assert first.ok
    assert not second.ok and "hp_bip_20261215" in second.problems[0]


def test_plan_expired_raises(setup):
    bff, card = setup
    bff.errors["widget_detail"] = BffError(401, "Session expired. Please update your cookie.")
    with pytest.raises(BffError):
        build_plan([card()], bff, DAY, fetch=nothing_hosted)


def test_render_table_has_old_and_new(setup):
    bff, card = setup
    table = render_table(build_plan([card()], bff, DAY, fetch=nothing_hosted))
    for text in ("HomePage Cards", "https://img/old1.png", SDUI, "dcxgo://old1", "tokenId=tok1", "ready",
                 LIGHT_URL):
        assert text in table
    assert str(IMG1) not in table


def test_overwrite_refused_when_image_shown_on_another_card(setup):
    bff, card = setup
    bff.widgets[HP] = detail(HP, overrides={3: (SDUI, "dcxgo://x")})
    [pc] = build_plan([card(1)], bff, DAY, overwrite=True, fetch=lambda u: b"other")
    assert not pc.ok and "card 3" in pc.problems[0]
