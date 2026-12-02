"""Fill known fields in official Word models without rewriting tender clauses."""
from hashlib import sha256
from io import BytesIO
import re
from unicodedata import normalize
from xml.etree import ElementTree as ET
from xml.dom import minidom
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException

from bidprep_files import DOCX, MAX_FILE, zip_entries

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WORD = W[1:-1]
MODEL_NAME = r"(?:acte[ _-]+d[’'_ -]*engagement|d[ée]claration[ _-]+sur[ _-]+l[’'_ -]*honneur|(?:^|[_ .-])dh(?:[_ .-]|$))"
_BLANK = r"[.·…_\u2022\s]{4,}"
_FIELDS = (
    ("Entreprise", "name", r"(?:au nom et pour le compte de\s*)(" + _BLANK + r")(?=\(raison sociale)"),
    ("Téléphone", "phone", r"(?:num[ée]ro (?:de )?t[ée]l[ée]phone\s*:\s*)(" + _BLANK + r")"),
    ("Adresse électronique", "email", r"(?:adresse [ée]lectronique\s*:\s*)(" + _BLANK + r")"),
    ("ICE", "ice", r"(?:identifiant commun de l[’']entreprise\s*:\s*)(" + _BLANK + r")"),
    ("CNSS", "cnss_number", r"(?:cnss\s*(?:\(\d+\))?\s+sous le num[ée]ro\s*:\s*)(" + _BLANK + r")"),
)


def model_candidates(rows, lot):
    result = []
    for row in rows:
        name = row["filename"]
        scope = re.search(r"\blot[ _.-]*(?:n[°o][ _.-]*)?(\d+)", name.replace("_"," "), re.I)
        if re.search(MODEL_NAME,name,re.I) and (not scope or int(scope[1])==lot):
            result.append({"filename":name,"supported":name.lower().endswith(".docx")})
    return result


def _normalized(value):
    return "".join(c for c in normalize("NFKD",value.casefold()) if not "\u0300" <= c <= "\u036f")


def _replace(nodes, start, stop, content):
    cursor = 0
    for node in nodes:
        text = "".join(child.data for child in node.childNodes if child.nodeType == child.TEXT_NODE)
        end = cursor + len(text)
        if end > start and cursor < stop:
            before = text[:max(0,start-cursor)]
            after = text[max(0,stop-cursor):]
            while node.firstChild:
                node.removeChild(node.firstChild)
            node.appendChild(node.ownerDocument.createTextNode(before + (content if cursor <= start < end else "") + after))
            node.setAttribute("xml:space","preserve")
        cursor = end


def _safe_xml(data):
    if len(data)>3_000_000 or re.search(br"<!\s*(?:DOCTYPE|ENTITY)",data,re.I):
        raise ValueError("Unsupported XML")
    return ET.fromstring(data)


def fill_word(original, company, filename):
    if len(original)>MAX_FILE:
        raise HTTPException(422,"Modèle DCE trop volumineux.")
    output = []
    try:
        with ZipFile(BytesIO(original)) as archive:
            entries = archive.infolist()
            if (len(entries)>500 or sum(entry.file_size for entry in entries)>16*1024*1024
                or len(archive.namelist())!=len(set(archive.namelist()))
                or "[Content_Types].xml" not in archive.namelist()
                or any(entry.flag_bits & 1 or entry.filename.startswith("/") or ".." in entry.filename.replace("\\","/").split("/")
                       or re.search(r"vbaProject|embeddings/|activex/|_xmlsignatures",entry.filename,re.I) for entry in entries)):
                raise ValueError("Unsafe Word model")
            for entry in entries:
                if entry.is_dir():
                    continue
                raw = archive.read(entry)
                if entry.filename.endswith(".rels"):
                    rel = _safe_xml(raw)
                    if any(node.get("TargetMode","").lower()=="external" or
                           (node.get("Type") or "").endswith(("/oleObject","/attachedTemplate","/package")) for node in rel):
                        raise ValueError("Active Word content")
                if entry.filename.endswith(".xml"):
                    xml = _safe_xml(raw)
                    if any(el.tag.rsplit("}",1)[-1] in {"object","altChunk","attachedTemplate","mailMerge","dataBinding"}
                           or (el.tag==W+"instrText" and not re.fullmatch(r"\s*(?:PAGE|NUMPAGES)\s*",el.text or "",re.I))
                           or (el.tag==W+"fldSimple" and not re.fullmatch(r"\s*(?:PAGE|NUMPAGES)\s*",el.get(W+"instr",""),re.I))
                           for el in xml.iter()):
                        raise ValueError("Active Word content")
                if entry.filename != "word/document.xml":
                    output.append((entry.filename,raw))
            xml = minidom.parseString(archive.read("word/document.xml"))
    except (BadZipFile, RuntimeError, ValueError, KeyError, ET.ParseError) as error:
        raise HTTPException(422,"Modèle Word non pris en charge en remplissage automatique. Consultez l’original.") from error
    bodies = xml.getElementsByTagNameNS(WORD,"body")
    if not bodies:
        raise HTTPException(422,"Modèle Word illisible.")
    body = bodies[0]
    fields, provenance, missing = {}, {}, []
    section = False
    digest = sha256(original).hexdigest()
    for index, para in enumerate(body.getElementsByTagNameNS(WORD,"p"),1):
        nodes = list(para.getElementsByTagNameNS(WORD,"t"))
        text = "".join(child.data for node in nodes for child in node.childNodes if child.nodeType == child.TEXT_NODE)
        folded = _normalized(text.strip())
        if "pour les personnes morales" in folded or "cas des societes" in folded:
            section = True
        elif re.match(r"^[c-d]\s*[-–]|^cas des (?:etablissements|cooperatives)|^declare sur l",folded):
            section = False
        if not section:
            continue
        replacements = []
        if re.match(r"^je soussigne", folded):
            missing.append("Nom, prénom et qualité du signataire")
        for label, profile, regex in _FIELDS:
            match = re.search(regex,text,re.I)
            if not match:
                continue
            value = company.get(profile)
            fields[label] = value
            provenance[label] = {"profile":profile,"filename":filename,"paragraph":index,"sha256":digest}
            if value:
                addition = " [forme juridique à compléter] " if profile=="name" else " "
                replacements.append((*match.span(1)," "+str(value)+addition))
            else:
                missing.append(label)
        for start,stop,value in sorted(replacements,reverse=True):
            _replace(nodes,start,stop,value)
    if not fields:
        raise HTTPException(422,"Aucun champ reconnu pour une société seule dans ce modèle. Consultez l’original.")
    missing.append("Relire et compléter les champs officiels restants, dont la forme juridique et les mentions du candidat")
    prefix = f"{body.prefix}:" if body.prefix else ""
    note, run, label = (xml.createElementNS(WORD,prefix+tag) for tag in ("p","r","t"))
    label.appendChild(xml.createTextNode("BROUILLON SOU9NA — À vérifier, compléter et signer par l’entreprise"))
    run.appendChild(label)
    note.appendChild(run)
    body.insertBefore(note,body.firstChild)
    output.append(("word/document.xml",xml.toxml(encoding="utf-8")))
    return zip_entries(output), DOCX, fields, provenance, list(dict.fromkeys(missing))
