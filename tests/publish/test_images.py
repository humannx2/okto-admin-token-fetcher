from PIL import Image

from publish.images import validate_pair


def test_valid_pair(make_png):
    light, dark = make_png("l.png", 600, 300), make_png("d.png", 600, 300)
    assert validate_pair(light, dark, 200, 100) == []


def test_size_mismatch_mentions_both_sizes(make_png):
    problems = validate_pair(make_png("l.png", 600, 300), make_png("d.png", 600, 301), None, None)
    assert len(problems) == 1
    assert "600x300" in problems[0] and "600x301" in problems[0]


def test_jpeg_renamed_png_rejected(make_png, tmp_path):
    fake = tmp_path / "l.png"
    Image.new("RGB", (600, 300)).save(fake, format="JPEG")
    problems = validate_pair(fake, make_png("d.png", 600, 300), None, None)
    assert any("not a PNG" in p for p in problems)


def test_oversize_rejected(make_png, tmp_path):
    big = tmp_path / "big.png"
    big.write_bytes(b"\x89PNG" + b"0" * (5 * 1024 * 1024))
    problems = validate_pair(big, make_png("d.png", 600, 300), None, None)
    assert any("5 MB" in p for p in problems)


def test_missing_file_reported(make_png, tmp_path):
    problems = validate_pair(tmp_path / "nope.png", make_png("d.png", 600, 300), None, None)
    assert any("nope.png" in p for p in problems)


def test_aspect_mismatch(make_png):
    problems = validate_pair(make_png("l.png", 600, 300), make_png("d.png", 600, 300), 100, 100)
    assert any("aspect" in p for p in problems)


def test_no_dims_skips_aspect(make_png):
    assert validate_pair(make_png("l.png", 600, 300), make_png("d.png", 600, 300), None, 100) == []
