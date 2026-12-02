"""Direct access to encrypted private objects and session-bound download grants."""
from pathlib import Path
from time import time
import hmac
import os
import re
from uuid import UUID, uuid4

from fastapi import HTTPException

TICKET_SECONDS = 90
_MAX_ENCRYPTED = 6 * 1024 * 1024 + 65536


def configured():
    return bool(os.getenv("SOU9NA_BIDPREP_OBJECT_ROOT"))


def object_path(company_id, key):
    root = Path(os.environ["SOU9NA_BIDPREP_OBJECT_ROOT"]).resolve()
    expected = str(UUID(str(company_id)))
    if not re.fullmatch(rf"{expected}/[0-9a-f]{{32}}\.pgp", key):
        raise ValueError("Invalid vault object key")
    path = root.joinpath(*key.split("/")).resolve()
    if not path.is_relative_to(root) or path.parent.name != expected:
        raise ValueError("Invalid vault object location")
    return path


def write(company_id, data):
    key = f"{UUID(str(company_id))}/{uuid4().hex}.pgp"
    path = object_path(company_id, key)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with path.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if os.name != "nt":
            path.chmod(0o600)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return key


def read(company_id, key):
    with object_path(company_id, key).open("rb") as file:
        data = file.read(_MAX_ENCRYPTED + 1)
    if not 0 < len(data) <= _MAX_ENCRYPTED:
        raise ValueError("Invalid vault object size")
    return data


def remove(company_id, key):
    object_path(company_id, key).unlink(missing_ok=True)


def flush_cleanup(conn, company_id):
    if not configured():
        return
    queued = conn.execute("""SELECT object_key FROM bidprep.object_cleanup
        WHERE company_id=%s ORDER BY queued_at LIMIT 50 FOR UPDATE SKIP LOCKED""", (company_id,)).fetchall()
    for entry in queued:
        try:
            remove(company_id, entry["object_key"])
        except (OSError, ValueError):
            continue
        conn.execute("DELETE FROM bidprep.object_cleanup WHERE company_id=%s AND object_key=%s",
                     (company_id, entry["object_key"]))


def _mac(company_id, version_id, expiry, secret):
    return hmac.digest(secret.encode(), f"vault-download:{company_id}:{version_id}:{expiry}".encode(), "sha256").hex()


def issue_ticket(company_id, version_id, secret):
    expiry = str(int(time()) + TICKET_SECONDS)
    return expiry + "." + _mac(company_id, version_id, expiry, secret)


def check_ticket(ticket, company_id, version_id, secret):
    expiry, _, signature = (ticket or "").partition(".")
    if not re.fullmatch(r"[0-9]{1,12}", expiry) or not re.fullmatch(r"[0-9a-f]{64}", signature):
        raise HTTPException(403, "Lien de téléchargement invalide.")
    if int(expiry) <= int(time()) or not hmac.compare_digest(signature, _mac(company_id, version_id, expiry, secret)):
        raise HTTPException(403, "Lien de téléchargement invalide ou expiré.")
