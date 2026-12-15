"""Tasks uploads are rewritten into SDUI rows. Outlook and Scalp are dropped."""

import io
import zipfile
from pathlib import Path

from publish.tasks_ingest import classify_blocks, _one_per_section, _properties
from publish.tasks_normalize import normalize_zip, section_for


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, blob in entries.items():
            archive.writestr(name, blob)
    return buf.getvalue()


def _pairs(names: list[str]) -> dict[str, bytes]:
    return {name: b"png" for name in names}


def test_heading_selects_section_and_skips_outlook_and_scalp():
    assert section_for("Homepage", "anything.zip") == "Homepage"
    assert section_for("On the Radar", "anything.zip") == "On the Radar"
    assert section_for("Whale trade", "Whale_trade_15_Dec.zip") == "Whale trade"
    assert section_for("Market outlook", "Market_Outlook_15_Dec.zip") is None
    assert section_for("Scalp setups", "Scalp_Setups_15_Dec.zip") is None


def test_filename_is_the_fallback_when_there_is_no_heading():
    assert section_for(None, "Homepage_15_Dec.zip") == "Homepage"
    assert section_for(None, "On_the_Radar_15_Dec.zip") == "On the Radar"
    assert section_for(None, "Homepage_On_the_Radar_15_Dec.zip") == "Homepage"
    assert section_for(None, "notes.txt") is None


def test_schema_zip_keeps_its_tickers(tmp_path: Path):
    names = []
    for position, ticker in enumerate(("ANT", "ORCL", "MU", "SP500"), start=1):
        names.append(f"{position}_{ticker}_light.png")
        names.append(f"{position}_{ticker}_dark.png")
    result = normalize_zip(_zip(_pairs(names)), tmp_path)
    assert result.problems == []
    assert result.tickers == {1: "ANT", 2: "ORCL", 3: "MU", 4: "SP500"}
    with zipfile.ZipFile(io.BytesIO(result.data)) as archive:
        assert "1_ANT_light.png" in archive.namelist()


def test_loose_names_are_rewritten(tmp_path: Path):
    entries = {
        "Homepage On the Radar 15 Dec/home-1-ANT_light.png": b"a",
        "Homepage On the Radar 15 Dec/home-1-ANT_dark.png": b"b",
        "home-2-ORCL_light.png": b"c",
        "home-2-ORCL_dark.png": b"d",
        "3-MU_light.png": b"e",
        "3-MU_dark.png": b"f",
        "home-4-S&P500_light.png": b"g",
        "home-4-S&P500_dark.png": b"h",
        "__MACOSX/._junk": b"x",
    }
    result = normalize_zip(_zip(entries), tmp_path)
    assert result.problems == []
    assert result.tickers == {1: "ANT", 2: "ORCL", 3: "MU", 4: "SP500"}
    with zipfile.ZipFile(io.BytesIO(result.data)) as archive:
        assert sorted(archive.namelist()) == [
            "1_ANT_dark.png",
            "1_ANT_light.png",
            "2_ORCL_dark.png",
            "2_ORCL_light.png",
            "3_MU_dark.png",
            "3_MU_light.png",
            "4_SP500_dark.png",
            "4_SP500_light.png",
        ]


def test_whale_label_keeps_the_last_segment(tmp_path: Path):
    entries = {
        "Whale Cards 15 Dec/1_WhaleFavourite_ANT_light.png": b"a",
        "Whale Cards 15 Dec/1_WhaleFavourite_ANT_dark.png": b"b",
        "2_MostVolume_SP500_light.png": b"c",
        "2_MostVolume_SP500_dark.png": b"d",
        "3_WhaleLongs_MU_light.png": b"e",
        "3_WhaleLongs_MU_dark.png": b"f",
        "4_WhaleShorts_NVDA_light.png": b"g",
        "4_WhaleShorts_NVDA_dark.png": b"h",
    }
    result = normalize_zip(_zip(entries), tmp_path)
    assert result.problems == []
    assert result.tickers == {1: "ANT", 2: "SP500", 3: "MU", 4: "NVDA"}


def test_blocks_follow_the_heading_and_record_what_was_ignored():
    blocks = [
        _heading("Homepage"),
        _file("Homepage_15_Dec.zip", "https://files.example/home"),
        _heading("Market outlook"),
        _file("Market_Outlook_15_Dec.zip", "https://files.example/outlook"),
        _heading("Scalp setups"),
        _file("Scalp_Setups_15_Dec.zip", "https://files.example/scalp"),
        _heading("Whale trade"),
        _file("Whale_trade_15_Dec.zip", "https://files.example/whale"),
    ]
    files, ignored = classify_blocks(blocks)
    assert files == [
        ("Homepage", "Homepage_15_Dec.zip", "https://files.example/home"),
        ("Whale trade", "Whale_trade_15_Dec.zip", "https://files.example/whale"),
    ]
    assert ignored == ["Market outlook", "Scalp setups"]


def test_a_later_zip_for_the_same_section_wins():
    chosen = _one_per_section([
        ("Homepage", "old.zip", "https://files.example/old"),
        ("Homepage", "new.zip", "https://files.example/new"),
        ("On the Radar", "radar.zip", "https://files.example/radar"),
    ])
    assert chosen[0][1] == "new.zip"
    assert [item[0] for item in chosen] == ["Homepage", "On the Radar"]


def test_row_properties_match_the_sdui_schema():
    props = _properties("Homepage", {1: "ANT", 2: "ORCL", 3: "MU", 4: "SP500"}, "upload-1", "Homepage.zip")
    assert props["Section"]["select"]["name"] == "Homepage"
    assert props["Owner"]["email"] == "adi.vaish03@gmail.com"
    assert props["Status"]["status"]["name"] == "Pending"
    assert props["Zip"]["files"][0]["file_upload"]["id"] == "upload-1"
    assert props["Ticker 1"]["rich_text"][0]["text"]["content"] == "ANT"
    assert props["Ticker 4"]["rich_text"][0]["text"]["content"] == "SP500"
    assert props["Last links"]["rich_text"] == []


def _heading(text: str) -> dict:
    return {"type": "heading_2", "heading_2": {"rich_text": [{"plain_text": text}]}}


def _file(name: str, url: str) -> dict:
    return {
        "type": "file",
        "file": {"type": "file", "name": name, "file": {"url": url}},
    }
