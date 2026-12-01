from __future__ import annotations

from pathlib import Path

from inspecteur import cps_extract

FIXTURE = Path(__file__).parent / "fixtures" / "cps_fixture.pdf"


def test_mixed_pdf_ocr_preserves_native_page(tmp_path, monkeypatch):
    import pymupdf
    from PIL import Image

    image = tmp_path / "table.png"
    Image.new("RGB", (120, 120), color="white").save(image)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 80), "Clauses du dossier " * 10)
        page = pdf.new_page()
        page.insert_text((60, 40), "Bordereau des prix")
        page.insert_image(pymupdf.Rect(60, 70, 510, 670), filename=str(image))
        data = pdf.tobytes()

    monkeypatch.setenv("SOU9NA_OCR", "1")

    def read_image(_data, selected):
        assert selected == {2}
        return "----- PAGE 2 -----\nBordereau des prix\nArt.\tDésignation\tQuantité\n1\tArticle\t2", 1

    monkeypatch.setattr(cps_extract, "extract_with_ocr", read_image)
    result = cps_extract.extract_text(data)
    assert "Clauses du dossier" in result["text"]
    assert "1\tArticle\t2" in result["text"]
    assert result["pages"] == 2 and result["extraction"] == "pymupdf+ocr"


def test_fixture_et_extraction(monkeypatch):
    assert FIXTURE.exists()
    info = cps_extract.extract_text(FIXTURE.read_bytes())
    assert info["extraction"] in {"pymupdf", "pypdf"}
    assert info["pages"] == 1
    assert info["char_count"] >= 100
    assert len(info["sha256"]) == 64

    def missing_pymupdf(_data):
        raise ImportError("PyMuPDF unavailable")

    monkeypatch.setattr(cps_extract, "extract_with_pymupdf", missing_pymupdf)
    fallback = cps_extract.extract_text(FIXTURE.read_bytes())
    assert fallback["extraction"] == "pypdf"
    assert fallback["pages"] == info["pages"]
    assert fallback["char_count"] >= 100


def test_sections():
    info = cps_extract.extract_text(FIXTURE.read_bytes())
    sections = cps_extract.split_into_sections(info["text"])
    assert len(sections) == 5
    assert [s["section_no"] for s in sections] == list(range(1, 6))
    assert any("Article 1" in (s["titre"] or "") for s in sections)


def test_texte_vide():
    assert cps_extract.split_into_sections("") == []
    assert len(cps_extract.split_into_sections("Texte libre sans titre.")) == 1


def test_ocr_pdf_image_only():
    """Un PDF scanné (sans couche texte) est extrait par tesseract/fra."""
    import pymupdf

    src = pymupdf.open(str(FIXTURE))
    pix = src[0].get_pixmap(dpi=150)
    out = pymupdf.open()
    page = out.new_page(width=pix.width, height=pix.height)
    page.insert_image(page.rect, pixmap=pix)
    data = out.tobytes()
    src.close()
    out.close()

    info = cps_extract.extract_text(data)
    assert info["extraction"] == "ocr_tesseract_fra_best"
    assert info["char_count"] >= 100
    assert "Article 1" in info["text"]
