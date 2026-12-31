"""One-shot PDFium subprocess. All coordinates are PDF points, bottom-left origin."""

import ctypes
import hashlib
import io
import math
import resource
import shutil
import subprocess
import sys
from contextlib import closing

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from pypdfium2.version import PDFIUM_INFO, PYPDFIUM_INFO

from .config import MIB
from .extraction import MAX_CHARS, MAX_FEATURES, MAX_RESULT_BYTES, Extraction, Feature, Page

MAX_REGION_SCANS = 24


def image_feature(obj, scanned: set[str], warnings: set[str]) -> Feature | None:
    width, height = obj.get_px_size()
    if min(width, height) < 64:
        return None
    if width * height > 12_000_000:
        raise OverflowError
    # Compare decoded source pixels before placement, scaling, clipping and masks.
    with closing(obj.get_bitmap()) as bitmap:
        pixels = bitmap.to_pil().convert("RGB")
        if max(hi - lo for lo, hi in pixels.getextrema()) < 20:
            return None
        checksum = hashlib.sha256(f"{width}x{height}:".encode() + pixels.tobytes()).hexdigest()
        feature = Feature(kind="image", sha256=checksum, box=obj.get_bounds())
    if min(width, height) >= 192 and checksum not in scanned:
        if len(scanned) >= MAX_REGION_SCANS:
            warnings.add("The within-image comparison budget was reached.")
        else:
            # Delay loading the numerical image tools for text-only documents.
            from . import regions

            scanned.add(checksum)
            try:
                feature.regions = regions.scan(pixels, obj.get_matrix())
            except (regions.cv2.error, MemoryError, ValueError, OverflowError):
                warnings.add("Some image regions could not be compared within limits.")
    return feature


def trace_feature(obj) -> Feature | None:
    """Fingerprint one open, stroked, x-monotone polyline with multiple fluctuations."""
    n = raw.FPDFPath_CountSegments(obj)
    if n < 12:
        return None
    if n > 4096:
        raise OverflowError
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    if not raw.FPDFPath_GetDrawMode(obj, fill, stroke) or not stroke.value or fill.value:
        return None
    matrix = obj.get_matrix()
    xs: list[float] = []
    ys: list[float] = []
    for i in range(n):
        seg = raw.FPDFPath_GetPathSegment(obj, i)
        expected = raw.FPDF_SEGMENT_MOVETO if i == 0 else raw.FPDF_SEGMENT_LINETO
        if (
            not seg
            or raw.FPDFPathSegment_GetType(seg) != expected
            or raw.FPDFPathSegment_GetClose(seg)
        ):
            return None
        x, y = ctypes.c_float(), ctypes.c_float()
        if not raw.FPDFPathSegment_GetPoint(seg, x, y):
            return None
        px, py = matrix.on_point(x.value, y.value)
        if xs and px <= xs[-1]:
            return None
        xs.append(px)
        ys.append(py)
    x0, x1 = xs[0], xs[-1]
    y0, y1 = min(ys), max(ys)
    if x1 - x0 < 36 or y1 - y0 < 6 or len(set(ys)) < 6:
        return None
    if sum((a - b) * (b - c) < 0 for a, b, c in zip(ys, ys[1:], ys[2:], strict=False)) < 3:
        return None
    # Normalize offsets and positive axis scales. Quantization is a candidate filter.
    points = [
        (round(1000 * (x - x0) / (x1 - x0)), round(1000 * (y - y0) / (y1 - y0)))
        for x, y in zip(xs, ys, strict=True)
    ]
    return Feature(
        kind="trace",
        sha256=hashlib.sha256(str(points).encode()).hexdigest(),
        box=(x0, y0, x1, y1),
        points=n,
    )


def read_features(page, remaining, warnings, scanned):
    features: list[Feature] = []
    kinds = [raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_PATH]
    for index, obj in enumerate(page.get_objects(filter=kinds, max_depth=1)):
        if len(features) >= remaining or index >= 5000:
            warnings.add("The figure object budget was reached. Some objects were skipped.")
            break
        try:
            feature = (
                image_feature(obj, scanned, warnings)
                if obj.type == raw.FPDF_PAGEOBJ_IMAGE
                else trace_feature(obj)
            )
        except (pdfium.PdfiumError, OverflowError, ValueError):
            warnings.add("Some figure objects could not be decoded within limits.")
            continue
        if feature is not None:
            features.append(feature)
    return features


def ocr_page(page, languages):
    width, height = page.get_size()
    scale = min(2.5, 2400 / max(width, height))
    if not math.isfinite(scale) or scale <= 0:
        return ""
    with closing(page.render(scale=scale, grayscale=True)) as bitmap:
        data = io.BytesIO()
        bitmap.to_pil().save(data, format="PNG")
    proc = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", languages],
        input=data.getvalue(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=False,
    )
    return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else ""


def normalize(text):
    return "\n".join(
        " ".join(line.split()) for line in text.replace("\x00", "").splitlines() if line.strip()
    )


def parse(data: bytes, max_pages: int, ocr_pages: int, languages: str) -> Extraction:
    pages = []
    warnings = set()
    chars = 0
    objects = 0
    scanned: set[str] = set()
    ocr_used = 0
    ocr_version = None
    with pdfium.PdfDocument(data) as doc:
        if raw.FPDF_GetSecurityHandlerRevision(doc) >= 0:
            sys.exit(3)
        if not len(doc):
            sys.exit(2)
        if len(doc) > max_pages:
            sys.exit(4)
        if doc.count_attachments():
            warnings.add("Embedded attachments were not inspected.")
        for i in range(len(doc)):
            with closing(doc[i]) as page, closing(page.get_textpage()) as tp:
                if tp.count_chars() > MAX_CHARS:
                    sys.exit(5)
                text = normalize(tp.get_text_bounded())
                source = "native"
                features = read_features(page, MAX_FEATURES - objects, warnings, scanned)
                objects += len(features)
                if len(text) < 40 and ocr_used < ocr_pages and shutil.which("tesseract"):
                    ocr_used += 1
                    try:
                        if not ocr_version:
                            version = subprocess.check_output(["tesseract", "--version"], timeout=4)
                            ocr_version = version.decode().splitlines()[0] + " / " + languages
                        result = normalize(ocr_page(page, languages))
                        if len(result) > len(text):
                            source, text = "ocr", result
                    except (subprocess.SubprocessError, OSError, pdfium.PdfiumError):
                        warnings.add("OCR could not finish on some pages.")
                if not text:
                    source = "unreadable"
                chars += len(text)
                if chars > MAX_CHARS:
                    sys.exit(5)
                pages.append(Page(number=i + 1, text=text, source=source, features=features))
    return Extraction(
        pages=pages,
        extractor=f"pypdfium2 {PYPDFIUM_INFO} / PDFium {PDFIUM_INFO}",
        ocr=ocr_version,
        warnings=sorted(warnings),
    )


def main():
    resource.setrlimit(resource.RLIMIT_AS, (768 * MIB, 768 * MIB))
    resource.setrlimit(resource.RLIMIT_CPU, (60, 65))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        result = parse(sys.stdin.buffer.read(), int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
        output = result.model_dump_json().encode()
        if len(output) > MAX_RESULT_BYTES:
            sys.exit(5)
        sys.stdout.buffer.write(output)
    except pdfium.PdfiumError as exc:
        sys.exit(3 if exc.err_code == raw.FPDF_ERR_PASSWORD else 2)
    except (MemoryError, OverflowError):
        sys.exit(5)
    except (ValueError, ZeroDivisionError):
        sys.exit(2)


if __name__ == "__main__":
    main()
