from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from fastapi import HTTPException
import pytest

import bidprep_storage
from bidprep_files import docx, zip_entries
from bidprep_forms import fill_word, model_candidates


def test_word_draft_keeps_candidate_scope_and_provenance():
    raw=docx(["Acte d’engagement","Pour les personnes physiques","Numéro de téléphone : ........",
              "Pour les personnes morales","Je soussigné ........ agissant au nom et pour le compte de ........(raison sociale et forme juridique)",
              "Numéro de téléphone : ........","Adresse électronique : ........",
              "D - Partie commune","Montant: ........","Signature et cachet du concurrent"])
    content, _, fields, provenance, missing=fill_word(raw,{"name":"Société QA & Fils","phone":"+212500000000"},"Acte d’engagement.docx")
    assert fields=={"Entreprise":"Société QA & Fils","Téléphone":"+212500000000","Adresse électronique":None}
    assert provenance["Entreprise"]["profile"]=="name" and provenance["Entreprise"]["paragraph"]==5
    assert "Adresse électronique" in missing
    with ZipFile(BytesIO(content)) as result:
        text=result.read("word/document.xml").decode()
    assert text.count("+212500000000")==1
    assert "Société QA &amp; Fils" in text
    assert "Montant: ........" in text and "Signature et cachet du concurrent" in text
    assert "BROUILLON SOU9NA" in text


def test_external_object_relations_and_lot_mismatch_are_rejected():
    safe=docx(["Cas des sociétés","Numéro de téléphone : ........"])
    with ZipFile(BytesIO(safe)) as archive:
        items=[(name,archive.read(name)) for name in archive.namelist()]
    bad=b'<Relationships><Relationship TargetMode="External" Target="https://example.invalid" Type="/attachedTemplate"/></Relationships>'
    with pytest.raises(HTTPException):
        fill_word(zip_entries([*items,("word/_rels/document.xml.rels",bad)]),{},"DH.docx")
    assert model_candidates([{"filename":"Acte d’engagement lot 2.docx"}],1)==[]


def test_download_grant_is_scoped_and_expires(monkeypatch):
    company, other, version = uuid4(),uuid4(),uuid4()
    clock=[1000]
    monkeypatch.setattr(bidprep_storage,"time",lambda:clock[0])
    token=bidprep_storage.issue_ticket(company,version,"test-secret")
    bidprep_storage.check_ticket(token,company,version,"test-secret")
    for args in ((other,version),(company,uuid4())):
        with pytest.raises(HTTPException):
            bidprep_storage.check_ticket(token,*args,"test-secret")
    clock[0]+=90
    with pytest.raises(HTTPException):
        bidprep_storage.check_ticket(token,company,version,"test-secret")
