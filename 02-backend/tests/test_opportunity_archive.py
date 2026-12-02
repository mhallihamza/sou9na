from io import BytesIO
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi import HTTPException

import opportunity_archive
from opportunity_title import display_title


def test_case_preserves_natural_title_and_lowers_portal_caps():
    mixed = "Achat de matériels au profit de la Faculté à Casablanca, en deux lots : - Lot n° 1 : Achat de matériels"
    assert display_title(mixed) == mixed
    assert display_title("L’ACHAT DE MATERIELS À CASABLANCA EN 2 LOTS : - Lot N°1") == (
        "L’achat de matériels à Casablanca en 2 lots : - Lot n° 1"
    )


def test_archive_on_cache_miss_then_reused_without_portal(monkeypatch):
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("CPS.pdf", "fixture")
    data = package.getvalue()
    saved = {}
    calls = []
    monkeypatch.setattr(opportunity_archive, "_cached", lambda ref: saved.get(ref))
    monkeypatch.setattr(opportunity_archive, "_stored_zip", lambda ref: None)
    monkeypatch.setattr(opportunity_archive, "_official_zip", lambda url: calls.append(url) or data)
    monkeypatch.setattr(opportunity_archive.db_cps, "execute", lambda sql, params: saved.update([params]))
    assert opportunity_archive.load_dce_zip("REF", "portal-source") == data
    assert opportunity_archive.load_dce_zip("REF", None) == data
    assert calls == ["portal-source"]


def test_invalid_portal_payload_is_not_saved(monkeypatch):
    monkeypatch.setattr(opportunity_archive, "_cached", lambda ref: None)
    monkeypatch.setattr(opportunity_archive, "_stored_zip", lambda ref: None)
    monkeypatch.setattr(opportunity_archive, "_official_zip", lambda url: b"<html>Unavailable</html>")
    with pytest.raises(HTTPException) as error:
        opportunity_archive.load_dce_zip("REF", "portal-source")
    assert error.value.status_code == 502


def test_source_pdf_selects_only_the_exact_unique_archive_member():
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("pieces/AVIS FR.pdf", b"%PDF-1.7 avis")
        archive.writestr("original/CPS.pdf", b"%PDF-1.7 v1")
        archive.writestr("rectificatif/CPS.pdf", b"%PDF-1.7 v2")
    assert opportunity_archive.piece_from_dce(package.getvalue(), "AVIS_FR.pdf") == (b"%PDF-1.7 avis", "application/pdf")
    for name in ("CPS.pdf", "avis.pdf", "../AVIS_FR.pdf"):
        with pytest.raises(HTTPException) as error:
            opportunity_archive.piece_from_dce(package.getvalue(), name)
        assert error.value.status_code == 404


def test_cited_word_source_keeps_its_original_format():
    word, package = BytesIO(), BytesIO()
    with ZipFile(word, "w") as doc:
        doc.writestr("word/document.xml", "<document/>")
        doc.writestr("[Content_Types].xml", "<Types/>")
    with ZipFile(package, "w") as archive:
        archive.writestr("consultation/Reglement ENSEM.docx", word.getvalue())
        archive.writestr("invalid.docx", b"not an office document")
    data, mime = opportunity_archive.piece_from_dce(package.getvalue(), "Reglement_ENSEM.docx")
    assert data == word.getvalue() and mime.endswith("wordprocessingml.document")
    with pytest.raises(HTTPException):
        opportunity_archive.piece_from_dce(package.getvalue(), "invalid.docx")


def test_stored_original_bypasses_zip_and_a_hash_mismatch_falls_back(monkeypatch):
    data = b"%PDF-1.7 archived regulation"
    record = {"storage_bucket": "tender-originaux", "storage_path": "original/RC.pdf",
              "sha256": sha256(data).hexdigest()}
    monkeypatch.setattr(opportunity_archive.db_cps, "query", lambda _, params: [record] if params == ("REF", "RC.pdf") else [])
    monkeypatch.setattr(opportunity_archive, "download_bytes", lambda *args, **kwargs: data)
    calls = []
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("RC.pdf", b"%PDF-1.7 zip fallback")
    monkeypatch.setattr(opportunity_archive, "load_dce_zip", lambda *args: calls.append(args) or package.getvalue())
    assert opportunity_archive.load_dce_piece("REF", None, "RC.pdf") == (data, "application/pdf")
    assert calls == []
    record["sha256"] = "unexpected digest"
    assert opportunity_archive.load_dce_piece("REF", None, "RC.pdf")[0] == b"%PDF-1.7 zip fallback"
    assert calls == [("REF", None)]


def test_local_archive_piece_requires_matching_consultation_and_digest(monkeypatch, tmp_path):
    original = b"%PDF-1.7 archived regulation"
    with ZipFile(tmp_path / "1063546_t5y.zip", "w") as archive:
        archive.writestr("RC.pdf", original)
    monkeypatch.setattr(opportunity_archive, "_LOCAL_ZIPS", tmp_path)
    url = "https://www.marchespublics.gov.ma/?refConsultation=1063546&orgAcronyme=t5y"
    assert opportunity_archive._local_piece(url, "RC.pdf", {sha256(original).hexdigest()}) == (original, "application/pdf")
    assert opportunity_archive._local_piece(url, "RC.pdf", {"wrong"}) is None
    assert opportunity_archive._local_piece(url.replace("1063546", "1063547"), "RC.pdf", {sha256(original).hexdigest()}) is None
