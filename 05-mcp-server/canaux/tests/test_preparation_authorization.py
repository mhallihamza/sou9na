import hashlib
import hmac
import json
from time import time

import pytest

from securite import SecuriteError
from serveur import _verify_preparation


def test_preparation_proof_binds_recipient_payload_and_freshness(monkeypatch):
    key = "disposable-mcp-fixture-key-for-this-test"
    monkeypatch.setenv("SOU9NA_BIDPREP_CHANNEL_KEY", key)
    args = ["envoyer_email", "preparation_demande_prix_fr", "one@example.invalid",
            {"sujet": "Demande", "corps_html": "<p>QA</p>"}, "bidprep:fixture"]

    def sign(timestamp):
        data = json.dumps([*args, timestamp], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        return f"{timestamp}." + hmac.new(key.encode(), data, hashlib.sha256).hexdigest()

    proof = sign(int(time()))
    _verify_preparation(*args, proof)
    with pytest.raises(SecuriteError):
        _verify_preparation(*args, None)
    with pytest.raises(SecuriteError):
        _verify_preparation(*args[:2], "other@example.invalid", *args[3:], proof)
    with pytest.raises(SecuriteError):
        _verify_preparation(*args, sign(int(time()) - 120))
