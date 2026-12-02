"""OCR scanned tender documents from the locally saved ZIPs.

Priority pass (default): only filenames containing avis / rc / cps.
Full pass: --all, for every remaining document with statut='echec'.
DB-only: no storage upload, no portal access.

Speed rules:
- only scan ZIPs linked to a remaining target reference;
- cache PDF digest -> ZIP entry names so restarts do not re-hash every PDF;
- keep both OCR workers fed across ZIP boundaries;
- reuse embedded PDF text and skip blank pages.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOWNLOAD_DIR = ROOT / "documents_offres_aomaroc" / "a_telecharger"
STATE_FILE = ROOT / "portal-documents" / "ocr-state.json"
PDF_INDEX_FILE = ROOT / "portal-documents" / "ocr-pdf-entry-index.json"
DOWNLOAD_STATE_FILE = ROOT / "portal-documents" / "download-extraction-state.json"
TESSDATA = ROOT / "ocr-tessdata"
for p in (ROOT, ROOT / "04-langgraph", ROOT / "04-langgraph" / "inspecteur"):
    sys.path.insert(0, str(p))

from a2a_env import charger_env  # noqa: E402

charger_env()
os.environ["TESSDATA_PREFIX"] = str(TESSDATA)
os.environ["OMP_THREAD_LIMIT"] = "1"

import cps_extract  # noqa: E402
import cps_ingest  # noqa: E402
import db_cps  # noqa: E402
from portal_documents_worker import apply_fields  # noqa: E402

DPI = int(os.environ.get("SOU9NA_OCR_DPI", "100"))
# Plafonne a 3 : au-dela, Tesseract + les images page epuisent la RAM (4 Go).
WORKERS = max(1, min(3, int(os.environ.get("SOU9NA_OCR_WORKERS", "1"))))
MAX_PENDING = max(WORKERS, WORKERS * 2)
TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
_STATE_LOCK = threading.Lock()
_PRIORITY = "--all" not in sys.argv


def _page_is_blank(pix) -> bool:
    try:
        import numpy as np
        arr = np.frombuffer(pix.samples, dtype=np.uint8)
        if not arr.size:
            return True
        ink = float((arr < 245).sum()) / float(arr.size)
        return ink < 0.0005
    except Exception:
        return False


def ocr_task(pdf_bytes: bytes) -> tuple[str, int]:
    import tempfile

    import pymupdf
    import pytesseract

    os.environ["TESSDATA_PREFIX"] = str(TESSDATA)
    os.environ["OMP_THREAD_LIMIT"] = "1"
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
    pages: list[str] = []
    with tempfile.TemporaryDirectory(prefix="sou9na-ocr-") as folder:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            for index, page in enumerate(doc, 1):
                native = page.get_text("text").strip()
                if len(native) >= 40:
                    pages.append(f"----- PAGE {index} -----\n{native}")
                    continue
                pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY)
                if _page_is_blank(pix):
                    pages.append(f"----- PAGE {index} -----\n")
                    continue
                image_path = os.path.join(folder, f"page-{index}.png")
                pix.save(image_path)
                text = pytesseract.image_to_string(
                    image_path, lang="fra+ara", config="--oem 1 --psm 6", timeout=90
                )
                pages.append(f"----- PAGE {index} -----\n{text or ''}")
    return "\n\n".join(pages), len(pages)


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf8"))
            state.setdefault("done", {})
            state.setdefault("stats", {"documents": 0, "sections": 0, "characters": 0,
                                       "failed": 0, "not_found": 0})
            return state
        except Exception:
            pass
    return {"done": {}, "stats": {"documents": 0, "sections": 0,
                                  "characters": 0, "failed": 0, "not_found": 0}}


def save_state(state: dict) -> None:
    with _STATE_LOCK:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state, ensure_ascii=False, indent=1)
        for attempt in range(6):
            try:
                STATE_FILE.write_text(payload, encoding="utf8")
                return
            except OSError:
                if attempt == 5:
                    try:
                        STATE_FILE.write_text(payload, encoding="utf8")
                    except OSError:
                        pass
                    return
                time.sleep(0.25 * (attempt + 1))


def load_pdf_index() -> dict:
    if not PDF_INDEX_FILE.exists():
        return {}
    try:
        return json.loads(PDF_INDEX_FILE.read_text(encoding="utf8")).get("zips", {})
    except Exception:
        return {}


def save_pdf_index(index: dict) -> None:
    try:
        PDF_INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PDF_INDEX_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"zips": index}, ensure_ascii=False), encoding="utf8")
        tmp.replace(PDF_INDEX_FILE)
    except OSError:
        pass


def is_priority(filename: str) -> bool:
    name = (filename or "").lower()
    return any(token in name for token in ("avis", "rc", "cps", "reglement", "règlement"))


def candidate_zips(targets: dict[str, dict]) -> tuple[list[Path], int]:
    """Return only ZIPs whose reference has a remaining OCR target."""
    try:
        state = json.loads(DOWNLOAD_STATE_FILE.read_text(encoding="utf8"))
        ref_to_zips: dict[str, list[str]] = {}
        for zip_name, item in state.get("done", {}).items():
            ref = item.get("reference")
            if ref:
                ref_to_zips.setdefault(ref, []).append(zip_name)
    except Exception:
        ref_to_zips = {}

    names: set[str] = set()
    unmapped = 0
    for row in targets.values():
        ref = row.get("reference")
        zips = ref_to_zips.get(ref) or []
        if not zips:
            unmapped += 1
            continue
        names.update(zips)

    current = {p.name for p in DOWNLOAD_DIR.glob("*.zip")}
    selected = [DOWNLOAD_DIR / name for name in names if name in current]
    if not selected:
        selected = sorted(DOWNLOAD_DIR.glob("*.zip"))
    return sorted(selected), unmapped


def scan_zip(path: Path, targets: dict[str, dict], index: dict):
    """Yield target PDFs; use cached digest -> entry names when available."""
    known = index.get(path.name)
    try:
        with zipfile.ZipFile(path) as archive:
            if known is not None:
                for digest, entry_name in known.items():
                    row = targets.get(digest)
                    if not row:
                        continue
                    try:
                        yield digest, row, entry_name, archive.read(entry_name)
                    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError):
                        continue
                return

            entries: dict[str, str] = {}
            for entry in archive.infolist():
                if entry.is_dir() or not entry.filename.lower().endswith(".pdf"):
                    continue
                try:
                    digest = hashlib.sha256()
                    with archive.open(entry) as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            digest.update(chunk)
                    value = digest.hexdigest()
                    entries[value] = entry.filename
                    row = targets.get(value)
                    if row:
                        yield value, row, entry.filename, archive.read(entry)
                except (OSError, zipfile.BadZipFile, RuntimeError):
                    continue
            if entries:
                index[path.name] = entries
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return


def main() -> None:
    state = load_state()
    done = state["done"]
    stats = state["stats"]
    rows = db_cps.query(
        "SELECT reference, sha256, filename, doc_type FROM tender_documents "
        "WHERE statut = 'echec' AND sha256 IS NOT NULL"
    )
    targets: dict[str, dict] = {}
    for row in rows:
        digest = row.get("sha256")
        if not digest or digest in done:
            continue
        if _PRIORITY and not is_priority(row.get("filename") or ""):
            continue
        targets[digest] = row

    zips, unmapped = candidate_zips(targets)
    print(json.dumps({
        "event": "start",
        "mode": "priority" if _PRIORITY else "all",
        "targets": len(targets),
        "scan_zips": len(zips),
        "unmapped_targets": unmapped,
        "dpi": DPI,
        "workers": WORKERS,
    }), flush=True)
    if not targets:
        return

    touched: set[str] = set()
    target_done = 0
    processed = 0
    started = time.time()
    index = load_pdf_index()
    zips_since_index_save = 0
    pending = set()
    metadata = {}
    pool = ThreadPoolExecutor(max_workers=WORKERS)

    def handle(future) -> None:
        nonlocal target_done, processed
        digest, row, name, _pdf = metadata.pop(future)
        try:
            text, pages = future.result()
            info = {
                "sha256": digest,
                "extraction": "ocr_tesseract_fra_fast",
                "text": text,
                "char_count": cps_extract.text_length(text),
                "pages": pages,
            }
            result = cps_ingest.ingest_cps(
                row["reference"], _pdf, source_url=None,
                doc_type=row.get("doc_type") or "CPS", filename=name,
                storage_uploader=None,
                extraction_result=info,
                sections_result=cps_extract.split_into_sections(text),
            )
            if result.get("status") in ("extracted", "ready", "skipped"):
                done[digest] = {"reference": row["reference"], "filename": name,
                                "status": result.get("status")}
                touched.add(row["reference"])
                stats["documents"] += 1
                stats["sections"] += int(result.get("sections") or 0)
                stats["characters"] += int(result.get("char_count") or 0)
                target_done += 1
            else:
                stats["failed"] += 1
        except Exception as exc:  # noqa: BLE001
            stats["failed"] += 1
            print(json.dumps({"event": "error", "digest": digest[:12],
                              "error": f"{type(exc).__name__}: {exc}"[:160]}), flush=True)
        processed += 1
        save_state(state)
        if processed % 10 == 0:
            elapsed = max(1.0, time.time() - started)
            rate = processed / elapsed * 60.0
            remaining = max(0, len(targets) - target_done)
            eta = remaining / rate if rate else 0
            print(json.dumps({
                "event": "progress",
                "target_done": target_done,
                "processed": processed,
                "remaining": remaining,
                "failed": stats["failed"],
                "rate_per_min": round(rate, 2),
                "eta_min": round(eta, 1),
            }), flush=True)

    try:
        for zip_path in zips:
            for item in scan_zip(zip_path, targets, index):
                future = pool.submit(ocr_task, item[3])
                metadata[future] = item
                pending.add(future)
                while len(pending) >= MAX_PENDING:
                    finished, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for future in finished:
                        handle(future)
            zips_since_index_save += 1
            if zips_since_index_save >= 20:
                save_pdf_index(index)
                zips_since_index_save = 0
        while pending:
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                handle(future)
    finally:
        pool.shutdown(wait=True)
        save_pdf_index(index)

    for reference in touched:
        try:
            apply_fields(reference)
        except Exception:
            pass
    save_state(state)
    print(json.dumps({"event": "done", **stats, "done": len(done),
                      "target_done": target_done}), flush=True)
    if db_cps._POOL is not None:
        db_cps._POOL.close()


if __name__ == "__main__":
    main()
