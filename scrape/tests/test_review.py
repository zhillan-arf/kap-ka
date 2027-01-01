import hashlib
import io

import numpy as np
import pymupdf as fitz
import pytest
from PIL import Image
from scipy.stats import f as fisher

import transfer
from export import digest, verify
from replay import binary_table, correlation, embedded, f2_tail, frame, interaction_floor
from screen import TUPLE
from screen import test_stat as recompute
from triage import flips, split_df
from visible import compare_clip


def test_copy_can_resume_and_reject_conflicts(tmp_path, monkeypatch):
    staging, archive = tmp_path / "local", tmp_path / "other"
    staging.mkdir()
    archive.mkdir(mode=0o700)
    (staging / "raw").mkdir()
    source = staging / "raw" / "a"
    source.write_bytes(b"corpus")
    inventory = staging / "SHA256SUMS"
    inventory.write_text(digest(source) + "  raw/a\n")
    root = digest(inventory)
    monkeypatch.setattr(transfer, "STAGE", staging)
    with pytest.raises(ValueError, match="wrong manifest"):
        transfer.transfer(archive, "f" * 64)
    transfer.transfer(archive, root)
    transfer.transfer(archive, root)
    verify(archive, root)
    (archive / "raw" / "a").chmod(0o600)
    (archive / "raw" / "a").write_bytes(b"changed")
    with pytest.raises(ValueError, match="conflicting"):
        transfer.transfer(archive, root)


def test_rendered_panels():
    image = np.tile(np.arange(220, dtype=np.uint8), (220, 1))
    assert compare_clip(image, image) == pytest.approx(1)
    assert compare_clip(image, 255 - image) == pytest.approx(-1)
    assert compare_clip(image, np.zeros_like(image)) is None
    assert correlation(Image.fromarray(image), Image.fromarray(image)) == pytest.approx(1)
    axes = np.full((100, 120), 255, np.uint8)
    axes[20:92, [10, 109]] = 0
    axes[[20, 91], 10:110] = 0
    assert frame(Image.fromarray(axes)) == [10, 20, 110, 92]
    with pytest.raises(ValueError):
        frame(Image.fromarray(np.full((100, 120), 255, np.uint8)))


def test_panel_replay_matches_placed_samples():
    buf = io.BytesIO()
    samples = np.arange(128 * 128, dtype=np.uint8).reshape(128, 128)
    Image.fromarray(samples).save(buf, format="PNG")
    with fitz.open() as doc:
        page = doc.new_page(width=350, height=400)
        first, second = [12, 30, 140, 158], [192, 30, 320, 158]
        ref = page.insert_image(fitz.Rect(first), stream=buf.getvalue())
        page.insert_image(fitz.Rect(second), xref=ref)
        a, b = [embedded(doc, 1, box) for box in (first, second)]
        assert a["sha256"] == b["sha256"] == hashlib.sha256(samples.tobytes()).hexdigest()
        with pytest.raises(ValueError):
            embedded(doc, 1, [12, 30, 148, 158])


@pytest.mark.parametrize("df", [1, 7, 96, 1001])
def test_f_tail(df):
    for x in [0.0, 0.1, 1, 2.1, 9.12, 25]:
        assert f2_tail(x, df) == pytest.approx(fisher.sf(x, 2, df), abs=1e-11)


def test_df_shift_and_rounding():
    m = TUPLE.fullmatch("F(31,592) = 2.429, p = 0.064")
    assert flips(m, recompute(m))
    assert split_df(m) == "F(3, 1592) = 2.429, p = 0.064"
    assert not flips(TUPLE.fullmatch("t(10) = 0.5, p = .05"), [(0.55, 0.62)])


def test_interaction_bound_on_paired_data():
    # Direct residualization with group and subject means, unrelated to the shortcut bound.
    rng = np.random.default_rng(9341)
    for n1, n2, nt in [(5, 7, 3), (10, 16, 2), (52, 9, 5)]:
        for _ in range(25):
            groups = [
                rng.normal(size=(n, nt)) + rng.normal(size=(n, 1)) + rng.normal(size=(1, nt))
                for n in (n1, n2)
            ]
            means = np.stack([x.mean(axis=0) for x in groups])
            sd = np.stack([x.std(axis=0, ddof=1) for x in groups])
            common = np.vstack(groups).mean(axis=0)
            interaction = sum(
                len(x) * sum((m - m.mean() - common + common.mean()) ** 2)
                for x, m in zip(groups, means, strict=True)
            )
            err = sum(
                ((x - x.mean(axis=0) - x.mean(axis=1, keepdims=True) + x.mean()) ** 2).sum()
                for x in groups
            )
            actual = interaction * (n1 + n2 - 2) / err
            bound = interaction_floor([n1, n2], means.round(2), sd.round(2))
            assert 0 <= bound["f_min"] <= actual + 1e-12
            assert bound["sse_max"] >= err - 1e-12
            assert bound["ss_min"] <= interaction + 1e-12


def test_binary_table():
    r = binary_table({"cells": [[4, 2], [1, 3]], "n": 10, "conclusion": 6})
    assert r["column_totals"] == [5, 5]
    assert r["crude_or_first_vs_second"] == 6
    assert r["difference"] == 1
    with pytest.raises(ValueError):
        binary_table({"cells": [[4, 2], [1, 3]], "n": 9, "conclusion": 6})


def test_manifest_rejects_unexpected_or_symlinked_files(tmp_path):
    original = tmp_path / "article"
    original.write_bytes(b"file")
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text(digest(original) + "  article\n")
    root = digest(manifest)
    extra = tmp_path / "extra"
    extra.write_bytes(b"extra")
    with pytest.raises(ValueError, match="inventory"):
        verify(tmp_path, root)
    extra.unlink()
    extra.symlink_to(original)
    with pytest.raises(ValueError, match="unexpected entry"):
        verify(tmp_path, root)


def test_rights_and_crop():
    from packets import crop
    from rights import normalize

    assert normalize("https://creativecommons.org/licenses/by-sa/4.0/") == "by-sa/4.0"
    assert normalize("http://creativecommons.org/publicdomain/zero/1.0/") == "cc0/1.0"
    assert normalize("https://creativecommons.org/org/licenses/by/4.0") == ""
    assert normalize("https://creativecommons.org.example.com/licenses/by/4.0/") == ""
    im = Image.new("L", (120, 210))
    assert crop(im, (5, 6, 120, 180)).size == (115, 174)
    with pytest.raises(ValueError):
        crop(im, (-1, 0, 121, 190))
