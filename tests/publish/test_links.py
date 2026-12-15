from datetime import date
from pathlib import Path

import pytest

from publish.links import make_base_name, resolve_deeplink, sdui_image_url, theme_urls
from publish.models import Card, PublishError

DAY = date(2026, 12, 15)


def card(**kw):
    base = dict(carousel="hp", position=1, light=Path("l.png"), dark=Path("d.png"))
    return Card(**{**base, **kw})


def test_base_name_format():
    assert make_base_name("hp", "BIPOLAR", DAY) == "hp_bipolar_20261215"


def test_base_name_strips_bad_chars():
    assert make_base_name("hp", "$W!F", DAY) == "hp_wf_20261215"


def test_base_name_without_symbol():
    assert make_base_name("radar", None, DAY) == "radar_20261215"


def test_sdui_url_matches_upload_folders():
    url = sdui_image_url("x")
    assert url == "https://images.okto.tech/app_images/@{theme}/x.png"
    assert theme_urls(url) == {
        "light": "https://images.okto.tech/app_images/light_defi_sdk_dcx/x.png",
        "dark": "https://images.okto.tech/app_images/dark_defi_sdk_dcx/x.png",
    }


def test_resolve_deeplink_from_token(fake_bff):
    fake_bff.tokens["addr"] = [{"token_id": "32a2440b-abfc", "network_name": "SOLANA"}]
    assert resolve_deeplink(card(address="addr"), fake_bff) == (
        "dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=32a2440b-abfc"
    )


def test_resolve_deeplink_explicit_wins(fake_bff):
    assert resolve_deeplink(card(address="addr", deeplink="dcxgo://x"), fake_bff) == "dcxgo://x"
    assert fake_bff.calls == []


def test_resolve_deeplink_no_token(fake_bff):
    with pytest.raises(PublishError, match="addr"):
        resolve_deeplink(card(address="addr"), fake_bff)


def test_resolve_deeplink_ambiguous_requires_network(fake_bff):
    fake_bff.tokens["addr"] = [
        {"token_id": "t-sol", "network_name": "SOLANA"},
        {"token_id": "t-base", "network_name": "BASE"},
    ]
    with pytest.raises(PublishError) as exc:
        resolve_deeplink(card(address="addr"), fake_bff)
    assert "SOLANA" in str(exc.value) and "BASE" in str(exc.value)
    assert resolve_deeplink(card(address="addr", network="solana"), fake_bff).endswith("tokenId=t-sol")
