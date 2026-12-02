"""Serve the archived DCE ZIP or retrieve it with the portal's existing download flow."""

from hashlib import sha256
from io import BytesIO
import re
from threading import BoundedSemaphore, Lock
from weakref import WeakValueDictionary
from zipfile import BadZipFile, ZipFile
from urllib.parse import unquote, urlsplit
from pathlib import Path, PurePosixPath

from fastapi import HTTPException
import requests

import db_cps
from inspecteur import config, cps_dce
from inspecteur.collect_documents import DocumentLinks, get_bytes, portal_url
from inspecteur.storage import download_bytes

_DOWNLOADS = BoundedSemaphore(3)
_LOCKS = WeakValueDictionary()
_LOCKS_GUARD = Lock()
_MAX_ZIP = min(config.MAX_ZIP_BYTES, 80 * 1024 * 1024)
_LOCAL_ZIPS = Path(__file__).resolve().parents[1] / "documents_offres_aomaroc" / "zips"


def _cached(reference):
    rows = db_cps.query("SELECT content FROM dce_archives WHERE reference = %s", (reference,))
    return bytes(rows[0]["content"]) if rows else None


def load_dce_zip(reference, source_url):
    cached = _cached(reference)
    if cached is not None:
        return cached
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(reference, Lock())
    with lock:
        cached = _cached(reference)
        if cached is not None:
            return cached
        if not _DOWNLOADS.acquire(blocking=False):
            raise HTTPException(429, "Plusieurs dossiers sont en cours de récupération. Réessayez dans un instant.",
                                headers={"Retry-After": "10"})
        try:
            return _retrieve(reference, source_url)
        finally:
            _DOWNLOADS.release()


def _valid_zip(content):
    if len(content) > _MAX_ZIP:
        raise ValueError("Archive trop volumineuse")
    with ZipFile(BytesIO(content)) as archive:
        if not any(not entry.is_dir() for entry in archive.infolist()):
            raise ValueError("Archive vide")
    return content


_PIECE_TYPES = {".pdf": "application/pdf",
                ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def _piece_media_type(data: bytes, extension: str) -> str | None:
    if extension == ".pdf" and data.lstrip().startswith(b"%PDF-"):
        return _PIECE_TYPES[extension]
    if extension in {".docx", ".xlsx"}:
        main = "word/document.xml" if extension == ".docx" else "xl/workbook.xml"
        with ZipFile(BytesIO(data)) as office:
            if main in office.namelist() and "[Content_Types].xml" in office.namelist():
                return _PIECE_TYPES[extension]
    return None


def _local_piece(source_url, filename, digests):
    keys = cps_dce.parse_portal_keys(source_url or "")
    if not keys or not digests or not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", keys[1]):
        return None
    archive_name = f"{keys[0]}_{keys[1]}.zip"
    for archive in _LOCAL_ZIPS.rglob(archive_name):
        try:
            if not archive.resolve().is_relative_to(_LOCAL_ZIPS.resolve()) or archive.stat().st_size > _MAX_ZIP:
                continue
            data, media_type = piece_from_dce(archive.read_bytes(), filename)
            if sha256(data).hexdigest() in digests:
                return data, media_type
        except (OSError, HTTPException):
            continue
    return None


def load_dce_piece(reference, source_url, filename):
    """Fetch the exact original from storage before requesting the full ZIP."""
    extension = PurePosixPath(filename).suffix.lower()
    if extension not in _PIECE_TYPES:
        raise HTTPException(404, "Format de pièce indisponible en aperçu. Consultez le dossier ZIP.")
    originals = db_cps.query("""
        SELECT DISTINCT storage_bucket, storage_path, sha256 FROM tender_documents
        WHERE reference = %s AND filename = %s AND NULLIF(btrim(storage_path), '') IS NOT NULL
          AND storage_bucket IN ('tender-originaux', 'cps-originaux', 'cps_documents')
        LIMIT 2
    """, (reference, filename))
    if len(originals) == 1 and (local := _local_piece(source_url, filename, {originals[0]["sha256"]} - {None, ""})):
        return local
    if len(originals) == 1:
        original = originals[0]
        try:
            data = download_bytes(original["storage_bucket"], original["storage_path"], limit=_MAX_ZIP)
            digest = original["sha256"]
            if not digest or sha256(data).hexdigest() == digest:
                if media_type := _piece_media_type(data, extension):
                    return data, media_type
        except (requests.RequestException, RuntimeError, BadZipFile, ValueError):
            pass
    return piece_from_dce(load_dce_zip(reference, source_url), filename)


def piece_from_dce(content: bytes, filename: str) -> tuple[bytes, str]:
    """Return a uniquely identified supported original from the authorized archive."""
    extension = PurePosixPath(filename).suffix.lower()
    if extension in _PIECE_TYPES:
        try:
            with ZipFile(BytesIO(content)) as archive:
                members = []
                for entry in archive.infolist():
                    name = PurePosixPath(entry.filename.replace("\\", "/")).name
                    if filename in (name, cps_dce.sanitize_path_part(name)):
                        members.append(entry)
                if len(members) == 1 and members[0].file_size <= _MAX_ZIP:
                    data = archive.read(members[0])
                    if media_type := _piece_media_type(data, extension):
                        return data, media_type
        except (BadZipFile, RuntimeError, ValueError):
            pass
    raise HTTPException(404, "Pièce individuelle indisponible. Consultez le dossier ZIP.")


def _stored_zip(reference):
    originals = db_cps.query("""
        SELECT storage_bucket, storage_path, sha256 FROM tender_documents
        WHERE reference = %s AND mime = 'application/zip' AND storage_path IS NOT NULL
          AND storage_bucket IN ('tender-originaux', 'cps-originaux', 'cps_documents')
          AND COALESCE(filename, '') !~* '(additif|rectificatif|avenant)'
        ORDER BY id DESC LIMIT 3
    """, (reference,))
    for item in originals:
        try:
            content = download_bytes(item["storage_bucket"], item["storage_path"], limit=_MAX_ZIP)
            if sha256(content).hexdigest() == item["sha256"]:
                return _valid_zip(content)
        except (requests.RequestException, RuntimeError, ValueError, BadZipFile):
            continue
    return None


def _official_zip(source_url):
    keys = cps_dce.parse_portal_keys(source_url or "")
    detail = portal_url(config.PORTAL_BASE, source_url) if source_url else None
    with requests.Session() as session:
        session.headers["User-Agent"] = config.USER_AGENT
        if keys and re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", keys[1]):
            portal_id, organisation = keys
            page = (f"{config.PORTAL_BASE}/index.php?page=entreprise.EntrepriseDemandeTelechargementDce"
                    f"&refConsultation={portal_id}&orgAcronyme={organisation}")
            return cps_dce.fetch_dce_zip(session, page)
        if detail and re.fullmatch(r"/bdc/entreprise/consultation/show/\d+/?", urlsplit(detail).path):
            final_url, html = get_bytes(session, detail, 3 * 1024 * 1024)
            parser = DocumentLinks()
            parser.feed(html.decode("utf-8", errors="replace"))
            for href, label in parser.links:
                if href and re.search(r"\.zip\b", unquote(href) + " " + label, re.I):
                    link = portal_url(final_url, href)
                    if link:
                        return get_bytes(session, link, _MAX_ZIP)[1]
    raise HTTPException(404, "Aucun lien vers un dossier ZIP officiel n’est référencé pour cette consultation.")


def _retrieve(reference, source_url):
    try:
        content = _stored_zip(reference)
        if content is None:
            content = _valid_zip(_official_zip(source_url))
    except (cps_dce.DceError, requests.RequestException, BadZipFile, ValueError) as exc:
        raise HTTPException(502, "Le portail n’a pas fourni de dossier ZIP exploitable. Réessayez plus tard.") from exc
    db_cps.execute(
        "INSERT INTO dce_archives (reference, content) VALUES (%s, %s) ON CONFLICT (reference) DO NOTHING",
        (reference, content),
    )
    return content
