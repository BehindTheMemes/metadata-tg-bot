from pathlib import Path

import pytest
from PIL import Image

from metabot.cleaning import clean_jpeg
from metabot.errors import MetadataReadError


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_removes_exif_keeps_orientation_and_original(tmp_path: Path) -> None:
    source, target = tmp_path / "input.jpg", tmp_path / "clean.jpg"
    tags = Image.Exif()
    tags[274] = 6  # Orientation: поворот на 90° по часовой стрелке
    tags[272] = "Demo Camera"
    picture = Image.new("RGB", (40, 20), "blue")
    picture.paste("red", (0, 0, 20, 20))
    picture.save(source, exif=tags)
    before = source.read_bytes()

    clean_jpeg(source, target)
    assert source.read_bytes() == before
    with Image.open(target) as result:
        assert result.format == "JPEG" and result.size == (20, 40)
        assert not result.getexif() and "exif" not in result.info
        pixels = result.convert("RGB")
        top = pixels.getpixel((10, 5))
        bottom = pixels.getpixel((10, 35))
        assert isinstance(top, tuple) and top[0] > 200
        assert isinstance(bottom, tuple) and bottom[2] > 200
    with pytest.raises(FileExistsError):
        clean_jpeg(source, source)
    assert source.read_bytes() == before


@pytest.mark.parametrize("name", ["broken.jpg", "report.pdf", "sample.xyz"])
def test_invalid_input_has_no_copy(tmp_path: Path, name: str) -> None:
    target = tmp_path / "clean.jpg"
    with pytest.raises(MetadataReadError):
        clean_jpeg(EXAMPLES / name, target)
    assert not target.exists()


def test_jpeg_without_exif_also_works(tmp_path: Path) -> None:
    target = tmp_path / "clean.jpg"
    clean_jpeg(EXAMPLES / "no_cam.jpg", target)
    with Image.open(target) as result:
        assert result.size == (5596, 4061)
        assert not result.getexif()