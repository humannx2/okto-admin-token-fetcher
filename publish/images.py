"""Check a card's light/dark PNG pair before anything is uploaded."""

from pathlib import Path

from PIL import Image, UnidentifiedImageError

from config import MAX_IMAGE_BYTES

ASPECT_TOLERANCE = 0.01  # cards store display dims; artwork is usually @2x/@3x


def validate_pair(light: Path, dark: Path, expect_w, expect_h) -> list[str]:
    """Return the problems with this pair (empty list = OK).

    ``expect_w``/``expect_h`` are the card's current display width/height from
    the carousel; when both are known the artwork must keep that aspect ratio.
    """
    problems, sizes = [], {}
    for theme, path in (("light", Path(light)), ("dark", Path(dark))):
        size, problem = _read_png(theme, path)
        if problem:
            problems.append(problem)
        else:
            sizes[theme] = size

    if len(sizes) == 2 and sizes["light"] != sizes["dark"]:
        problems.append(
            f"light is {_fmt(sizes['light'])} but dark is {_fmt(sizes['dark'])}; they must match."
        )

    if sizes and _is_dim(expect_w) and _is_dim(expect_h):
        w, h = next(iter(sizes.values()))
        expected, actual = expect_w / expect_h, w / h
        if abs(actual - expected) / expected > ASPECT_TOLERANCE:
            problems.append(
                f"image aspect {_fmt((w, h))} ({actual:.3f}) does not match the card's "
                f"{_fmt((expect_w, expect_h))} ({expected:.3f})."
            )
    return problems


def _read_png(theme: str, path: Path):
    if not path.is_file():
        return None, f"{theme} image not found: {path}"
    size_mb = MAX_IMAGE_BYTES // (1024 * 1024)
    if path.stat().st_size > MAX_IMAGE_BYTES:
        return None, f"{theme} image {path.name} is larger than {size_mb} MB."
    try:
        with Image.open(path) as img:
            if img.format != "PNG":
                return None, f"{theme} image {path.name} is not a PNG (it is {img.format})."
            return img.size, None
    except (UnidentifiedImageError, OSError):
        return None, f"{theme} image {path.name} is not a PNG (unreadable)."


def _is_dim(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _fmt(size) -> str:
    w, h = size
    return f"{w:g}x{h:g}"
