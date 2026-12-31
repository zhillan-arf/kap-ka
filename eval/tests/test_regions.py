"""Synthetic texture and layout controls. No research articles or case data are used."""

from io import BytesIO

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter
from pypdfium2 import PdfMatrix
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from paper_eval.checks import deterministic
from paper_eval.extraction import run_child
from paper_eval.regions import scan


def texture(seed=4343):
    pixels = np.random.default_rng(seed).integers(0, 256, (242, 242), np.uint8)
    return Image.fromarray(pixels)


def paired(turns=0, *, vertical=False, seed=4343, distinct=False):
    panel = texture(seed)
    other = texture(seed + 1) if distinct else panel.rotate(-90 * turns)
    first, second = (35, 53), (350, 52)
    image = Image.new("L", (640, 360), "white")
    image.paste(panel, first)
    image.paste(other, second)
    if vertical:
        return image.transpose(Image.Transpose.ROTATE_90)
    return image


def embed(*images):
    stream = BytesIO()
    c = Canvas(stream, invariant=1)
    for image in images:
        c.drawImage(ImageReader(image), 80, 150, width=image.width / 2, height=image.height / 2)
        c.drawString(
            30, 750, "Synthetic editorial control. Two patches of texture in a single image."
        )
        c.showPage()
    c.save()
    return stream.getvalue()


def compare(image):
    return scan(image, PdfMatrix(image.width, 0, 0, image.height, 0, 0))


@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("vertical", [False, True])
def test_rotated_and_shifted_texture(turns, vertical):
    result = compare(paired(turns, vertical=vertical, seed=3 + turns))
    assert result.keypoints <= 1500 and result.candidate_pairs <= 750
    # After rotating the whole layout left, the original right panel is on top.
    # The first-to-second transform in scan order is therefore the inverse.
    expected = -turns % 4 if vertical else turns
    assert result.match and result.match.clockwise_turns == expected
    a, b = result.match.boxes
    if vertical:
        assert a[1] > b[3]
    else:
        assert a[2] < b[0]
    assert result.match.patches >= 5 and result.match.min_correlation > 0.999


def test_locate_both_regions_in_physical_pdf_coordinates(settings):
    # The two known source centers land at roughly (158,243), (315,243) PDF points.
    image = paired()
    doc = run_child(embed(image, image), settings)
    checks, flags, _ = deterministic(doc)
    assert next(c.tested for c in checks if c.id == "regions") == 1
    assert [f.check_id for f in flags] == ["images", "regions"]
    region = flags[-1]
    assert region.details["translation"] == [315, -1]
    assert region.details["source_sha256"] == doc.pages[0].features[0].sha256
    for ref, center in zip(region.evidence, [158, 315], strict=True):
        x1, y1, x2, y2 = ref.box
        assert ref.page == 1 and x1 < center < x2 and y1 < 243 < y2
        assert x2 - x1 <= 150 and y2 - y1 <= 150


def test_jpeg_recompression_and_crop():
    image = Image.new("L", (740, 450), "white")
    panel = texture(221)
    image.paste(panel, (40, 65))
    image.paste(panel.crop((20, 20, 210, 201)), (404, 165))
    encoded = BytesIO()
    image.save(encoded, format="JPEG", quality=90)
    with Image.open(BytesIO(encoded.getvalue())) as decoded:
        result = compare(decoded)
    assert result.match and result.match.translation == (344, 80)
    assert result.match.min_correlation >= 0.97


def test_distributed_textured_landmarks_needed():
    # A small high-detail icon alone cannot establish reuse across a panel.
    image = Image.new("L", (680, 260), "white")
    for left in (25, 340):
        image.paste(texture().crop((0, 0, 40, 40)), (left, 25))
        draw = ImageDraw.Draw(image)
        for index in range(5):
            draw.text(
                (left, 75 + 25 * index),
                f"Group {index + 1}. Repeated summary",
                fill="black",
                font_size=17,
            )
    for canvas in [
        image,
        image.filter(ImageFilter.GaussianBlur(0.6)),
        Image.new("L", (512, 512), "gray"),
    ]:
        assert not compare(canvas).match


@pytest.mark.parametrize("seed", range(8))
def test_unrelated_texture(seed):
    assert not compare(paired(seed=seed, distinct=True)).match


def test_downsampling_and_large_source_budget(settings):
    image = paired().resize((1920, 1080), Image.Resampling.NEAREST)
    result = compare(image)
    assert result.reduction == 2
    # A high-resolution raster still yields the original fingerprint under the child limits.
    doc = run_child(embed(image), settings)
    assert len(doc.pages[0].features) == 1
    assert doc.pages[0].features[0].regions.reduction == 2
    assert not doc.warnings
