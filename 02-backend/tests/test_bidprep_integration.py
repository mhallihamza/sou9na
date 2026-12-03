"""Run against an explicitly provisioned disposable PostgreSQL database."""
import base64
from hashlib import sha256
from datetime import datetime, timedelta
from io import BytesIO
import os
from pathlib import Path
import time
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row
import pytest

import api
import bidprep_api
import bidprep_files
import dashboard_api
from bidprep_files import xlsx
from bidprep_rules import today

DSN = os.getenv("SOU9NA_BIDPREP_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN,reason="Configure a disposable bidprep_test database")


def test_isolation_approval_quotes_and_export(monkeypatch, tmp_path):
    reference="QA-BIDPREP/2026"
    day=today()
    due=(day+timedelta(days=10)).isoformat()
    reply=(day+timedelta(days=3)).isoformat()
    a,b=uuid4(),uuid4()
    with psycopg.connect(DSN,row_factory=dict_row) as conn:
        assert conn.execute("SELECT current_database()").fetchone()["current_database"]=="bidprep_test"
        conn.execute("""CREATE TABLE public.companies(id uuid PRIMARY KEY,name text NOT NULL,email text UNIQUE, status text,plan text);
           CREATE TABLE public.tenders(reference text PRIMARY KEY,reference_officielle text,date_remise date,statut text,
             montant_mad numeric,lot_details jsonb NOT NULL DEFAULT '[]',objet text DEFAULT 'Matériel QA', organisme text,
             heure_remise time, lots text[],source_url text,offer_type text);
           CREATE TABLE public.favoris(company_id text, reference text);
           CREATE TABLE public.scores(company_id text, reference text);
           CREATE TABLE public.tender_documents(reference text, filename text, id serial, doc_type text, statut text, extracted_text text);
           CREATE TABLE public.company_documents(company_id uuid NOT NULL, sha256 text NOT NULL, filename text NOT NULL,
             pdf bytea NOT NULL, document_type text, issued_on date, expires_on date,
             uploaded_at timestamptz DEFAULT now(), PRIMARY KEY (company_id,sha256));
        """)
        migration=Path(__file__).resolve().parents[1]/"migrations"/"029_bid_preparation.sql"
        conn.execute(migration.read_text(encoding="utf8"))
        conn.execute(migration.with_name("030_bidprep_private_objects.sql").read_text(encoding="utf8"))
        conn.execute(migration.with_name("031_bidprep_profile_document_types.sql").read_text(encoding="utf8"))
        conn.execute(migration.with_name("032_tender_analysis.sql").read_text(encoding="utf8"))
        conn.execute(migration.with_name("036_vault_scan_reason.sql").read_text(encoding="utf8"))
        assert conn.execute("SELECT 1 FROM bidprep.document_types WHERE code='rc'").fetchone()
        for company in (a,b):
            conn.execute("INSERT INTO companies VALUES(%s,'Entreprise QA',%s,'active','pro')",(company,f"{company}@example.invalid"))
            conn.execute("INSERT INTO favoris VALUES(%s,%s)",(str(company),reference))
        conn.execute("INSERT INTO tenders(reference,reference_officielle,date_remise,statut,montant_mad) VALUES(%s,%s,%s,'ouvert',3000)",
                     (reference,reference,due))
        conn.execute("INSERT INTO public.scores VALUES(%s,%s)",(str(a),reference))
        conn.execute("""INSERT INTO tender_documents(reference,filename,doc_type,statut,extracted_text)
            VALUES(%s,'RC.pdf','RC','extracted',%s)""", (reference, """----- PAGE 1 -----
Article 6 : Pièces justificatives à fournir
A. Le dossier administratif
1- Pour chaque concurrent
a) Une attestation de régularité fiscale est obligatoire."""))
        monkeypatch.setenv("SOU9NA_BIDPREP","1")
        monkeypatch.setenv("SOU9NA_BIDPREP_WRITES_PER_MINUTE", "100")
        monkeypatch.setenv("SOU9NA_BIDPREP_ENCRYPTION_KEY","disposable-only-test-encryption-key")
        monkeypatch.setenv("SOU9NA_BIDPREP_OBJECT_ROOT", str(tmp_path))
        monkeypatch.setattr(bidprep_api.db,"connect",lambda:conn)
        monkeypatch.setattr(bidprep_api.db,"putconn",lambda _conn:None)
        monkeypatch.setattr(bidprep_files,"scan",lambda _content:bidprep_files.ScanResult("clean"))
        source={"reference":reference,"filename":"RC.pdf","article":"Article 6","pages":"8"}
        note={"title":"Note sur les moyens humains et techniques","action":"Décrivez vos moyens.",
              "category":"technical_proof","status":"document","lot":None,"source":source}
        quantity={**note,"category":"quantities","action":"1. Station scientifique × 2"}
        monkeypatch.setattr(dashboard_api,"_detail_opportunite",lambda ref,scope:{
            "opportunity":{"id":ref,"official_title":"Matériel QA","multi_lot":False,"lots":[]},
            "analysis":{"actions":[note,quantity]},
        })
        cli=TestClient(api.app)
        path="/api/preparation"
        def headers(company, key=None):
            auth={"Authorization":"Bearer "+api._sign({"role":"entreprise","sub":f"{company}@example.invalid",
                                                      "company_id":str(company),"exp":time.time()+1200})}
            if key:
                auth["Idempotency-Key"]=key
            return auth
        ha,hb=headers(a),headers(b)
        def send(verb, url, credential=ha, **kwargs):
            return cli.request(verb,path+url,headers=credential,**kwargs)
        def check(verb,url,credential=ha,**kwargs):
            result=send(verb,url,credential,**kwargs)
            assert result.is_success, (url,result.status_code,result.text[:300])
            return result
        assert cli.get(path+"/vault").status_code==401
        endpoint="/api/tender-analysis"
        query={"reference":reference,"lot":0}
        assert cli.get(endpoint,params=query).status_code==401
        assert cli.get(endpoint,params=query,headers=hb).status_code==404
        assert cli.post(endpoint+"/run",json={**query,"lot":2},headers=ha).status_code==422
        initial=cli.post(endpoint+"/run",json=query,headers=ha)
        assert initial.is_success,initial.text
        snapshot=initial.json()["analysis"]
        assert snapshot["eligibility"]=="potentially_eligible"
        assert cli.post(endpoint+"/run",json=query,headers=ha).json()==initial.json()
        assert cli.get(endpoint,params=query,headers=ha).headers["cache-control"]=="private, no-store"
        fiscal=next(item for item in snapshot["requirements"] if item.get("document_type")=="fiscal")
        assert (fiscal["source"]["pages"],fiscal["status"])==(1,"missing")
        conn.execute("INSERT INTO public.scores VALUES(%s,%s)",(str(b),reference))
        assert cli.get(endpoint,params=query,headers=hb).json()=={"analysis":None,"stale":False}
        body={"document_type":"technical","title":"Note de test","issuer":"QA","issue_date":day.isoformat(),
              "expiry_date":(day+timedelta(days=14)).isoformat(),"filename":"faux.pdf",
              "content_base64":base64.b64encode(b"%PDF-1.4\nSynthetic fixture").decode()}
        doc=check("POST","/vault",json=body).json()
        payload={**query,"source_revision":snapshot["source_revision"],"requirement_key":fiscal["key"],"verified_source":True}
        assert cli.put(endpoint+"/review",headers=hb,json={**payload,"evidence_version":doc["id"]}).status_code==404
        assert cli.put(endpoint+"/review",headers=ha,json={**payload,"evidence_version":doc["id"]}).status_code==404
        reviewed=cli.put(endpoint+"/review",headers=ha,json={**payload,"correction":"Clarifier avec l’acheteur."})
        assert reviewed.is_success,reviewed.text
        assert any(item.get("review",{}).get("verified_source") for item in reviewed.json()["analysis"]["requirements"])
        conn.execute("UPDATE tender_documents SET extracted_text=extracted_text || %s WHERE reference=%s",("\nUne précision officielle.",reference))
        assert cli.get(endpoint,params=query,headers=ha).json()=={"analysis":None,"stale":True}
        assert cli.put(endpoint+"/review",headers=ha,json=payload).status_code==409
        assert check("GET","/overview").json()["documents"][0]["title"] == body["title"]
        assert check("GET","/overview",hb).json() == {
            "room_count": 0, "document_attention_count": 0, "documents": [], "rooms": [], "upcoming_tasks": [],
        }
        duplicate=check("POST","/vault",json={**body,"filename":"autre-nom.pdf"}).json()
        assert duplicate["id"]==doc["id"] and duplicate["already_present"]
        profile_upload={"document_type":"reference","filename":"profil.pdf","content_base64":body["content_base64"]}
        assert cli.post("/api/profile/documents",headers=ha,json=profile_upload).status_code==409
        metadata_url=f"/vault/{doc['document_id']}"
        metadata={"version_id":doc["id"],"title":"Note de test renommée"}
        assert send("PATCH",metadata_url,hb,json=metadata).status_code==404
        assert send("PATCH",metadata_url,json={**metadata,"expiry_date":(day-timedelta(days=1)).isoformat()}).status_code==422
        renamed=check("PATCH",metadata_url,json=metadata).json()
        assert (renamed["title"],renamed["version_id"])==(metadata["title"],doc["id"])
        assert check("GET",metadata_url+"/versions").json()[0]["id"]==doc["id"]
        assert len(check("GET",metadata_url+"/versions").json())==1
        review_url=f"/vault/versions/{doc['id']}/review"
        assert send("POST",review_url,hb,json={}).status_code==404
        assert check("POST",review_url,json={}).json()["ai_status"]=="not_requested"
        assert check("GET","/vault",hb).json()["documents"]==[]
        document_route=f"/vault/versions/{doc['id']}/download"
        assert send("POST",document_route+"-link",hb).status_code==404
        assert send("GET",document_route).status_code==403
        assert send("GET",f"/vault/{doc['document_id']}/versions",hb).status_code==404
        assert send("DELETE",f"/vault/{doc['document_id']}",hb).status_code==404
        ticket=check("POST",document_route+"-link").json()["url"].split("#")[1]
        assert send("GET",document_route,{**hb,"X-Vault-Ticket":ticket}).status_code==403
        assert check("GET",document_route,{**ha,"X-Vault-Ticket":ticket}).content.startswith(b"%PDF")
        objects=list(tmp_path.rglob("*.pgp"))
        assert len(objects)==1 and b"%PDF" not in objects[0].read_bytes()
        retry_pdf = b"%PDF-1.4\nQuarantined fixture"
        with monkeypatch.context() as scanners:
            scanners.setattr(bidprep_files, "scan", lambda _: bidprep_files.ScanResult("quarantined", "scanner_unavailable"))
            pending = check("POST", "/vault", json={
                **body, "content_base64": base64.b64encode(retry_pdf).decode(),
            }).json()
            scan_url = f"/vault/versions/{pending['id']}"
            assert pending["scan_reason"] == "scanner_unavailable"
            assert send("POST", scan_url + "/download-link").status_code == 404
            assert send("POST", scan_url + "/rescan", hb).status_code == 404
            scanners.setattr(bidprep_api, "scan", lambda _: bidprep_files.ScanResult("quarantined", "scanner_timeout"))
            assert check("POST", scan_url + "/rescan").json()["scan_reason"] == "scanner_timeout"

            def clean_retry(content):
                assert content == retry_pdf
                return bidprep_files.ScanResult("clean")

            scanners.setattr(bidprep_api, "scan", clean_retry)
            assert check("POST", scan_url + "/rescan").json() == {"scan_status": "clean", "scan_reason": None}
            assert check("POST", scan_url + "/download-link").is_success
        legacy_pdf=b"%PDF-1.4\nLegacy profile fixture"
        legacy_hash=sha256(legacy_pdf).hexdigest()
        conn.execute("""INSERT INTO public.company_documents (company_id,sha256,filename,pdf,document_type,issued_on,expires_on)
                        VALUES (%s,%s,'historique.pdf',%s,'reference',%s,%s)""",(a,legacy_hash,legacy_pdf,day,due))
        import_url=f"/vault/import-profile/{legacy_hash}"
        assert send("POST",import_url,hb).status_code==404
        imported_profile=check("POST",import_url).json()
        assert check("POST",import_url).json()=={**imported_profile,"already_present":True}
        visible=next(item for item in check("GET","/vault").json()["documents"] if item["sha256"]==legacy_hash)
        assert (visible["version_id"],visible["issue_date"],visible["expiry_date"])==(imported_profile["id"],day.isoformat(),due)
        check("POST","/vault",json={**body,"document_id":doc["document_id"]})
        assert send("PATCH",metadata_url,json=metadata).status_code==409
        assert send("POST","/vault",hb,json={**body,"document_id":doc["document_id"]}).status_code==404
        lookup = {"reference": reference, "lot": 0}
        assert check("GET", "/rooms", params=lookup).json() is None
        room=check("POST","/rooms",json={"reference":reference}).json()
        room_id=room["room"]["id"]
        assert check("GET", "/rooms", params=lookup).json()["room"]["id"] == room_id
        assert check("GET", "/rooms", hb, params=lookup).json() is None
        assert check("GET", "/rooms", params={**lookup, "lot": 2}).json() is None
        route=f"/rooms/{room_id}"
        assert send("GET",route,hb).status_code==404
        opening={"opening_date":(day+timedelta(days=11)).isoformat(),"filename":"RC.pdf","page":1}
        assert send("PUT",route+"/opening",hb,json=opening).status_code==404
        assert check("PUT",route+"/opening",json=opening).json()["room"]["opening_source"]["filename"]=="RC.pdf"
        assert send("POST",route+"/approve").status_code==409
        assert send("POST",route+"/export",headers(a,"bidprep-test-export-1")).status_code==409
        item=room["items"][0]
        line=room["lines"][0]
        workbook=check("POST","/vault",json={**body,"filename":"bpde.xlsx","content_base64":base64.b64encode(
            xlsx([["Article","Désignation","Quantité","Unité"],["1","Station scientifique","2","U"]])).decode()}).json()
        assert send("POST",route+"/pricing/import-xlsx",hb,json={"version_id":workbook["id"],"articles":["1"]}).status_code==404
        assert check("POST",route+"/pricing/import-xlsx",json={"version_id":workbook["id"],"articles":["1"]}).json()=={"imported":1}
        imported=check("GET",route).json()["lines"][0]
        assert imported["source"]["workbook"]["filename"]=="bpde.xlsx"
        assert send("PATCH",route+"/items/"+item["id"],hb,json={"stage":"submission"}).status_code==404
        check("PATCH",route+"/items/"+item["id"],json={"stage":"submission","document_version_id":doc["id"],"confirmation":"reviewed"})
        draft=check("POST",route+"/drafts",json={"item_id":item["id"],"kind":"technical_memo","team":"Équipe QA","equipment":"Équipement QA"}).json()
        review_url=route+f"/drafts/{draft['id']}/review"
        assert send("POST",review_url,hb,json={}).status_code==404
        assert check("POST",review_url,json={}).json()["readable_sections"]>8
        assert send("POST",route+f"/drafts/{draft['id']}/approve",hb).status_code==404
        check("POST",route+f"/drafts/{draft['id']}/approve")
        assert check("GET",route+f"/drafts/{draft['id']}/download").content.startswith(b"PK")
        assert send("GET",route+f"/drafts/{draft['id']}/download",hb).status_code==404
        assert send("GET",route+f"/drafts/{draft['id']}/diff",hb).status_code==404
        supplier=check("POST","/suppliers",json={"name":"Fournisseur QA","email":"supplier@example.invalid","purpose_note":"test"}).json()
        assert send("POST",f"/suppliers/{supplier['id']}/opt-out",hb).status_code==404
        contact=check("GET","/suppliers").json()[0]["contact_id"]
        rfq=check("POST",route+"/rfqs",json={"contact_ids":[contact],"line_ids":[line["id"]],"response_due":reply}).json()
        rroute="/rfqs/"+rfq["id"]
        assert send("GET",rroute,hb).status_code==404
        assert send("POST",rroute+"/approve",hb).status_code==404
        assert send("POST",rroute+"/export",headers(b,"bidprep-test-rfq-export")).status_code==404
        called=[]
        monkeypatch.setattr(bidprep_api.bidprep_channels,"available",lambda:True)
        monkeypatch.setattr(bidprep_api.bidprep_channels,"send_rfq_email",lambda **request:called.append(request) or "provider-fixture")
        send_route=rroute+f"/recipients/{contact}/send"
        assert send("POST",send_route,headers(a,"bidprep-test-sending-1")).status_code==409
        assert not called
        check("POST",rroute+"/approve")
        assert send("POST",send_route,headers(b,"bidprep-test-sending-1")).status_code==404
        for key in ("bidprep-test-sending-1","bidprep-test-sending-1","bidprep-test-sending-2"):
            assert check("POST",send_route,headers(a,key)).json()["state"]=="sent"
        assert len(called)==1
        quote=check("POST",rroute+"/quotes",json={"currency":"MAD","expires_on":due,"contact_id":contact,
            "lines":[{"line_id":line["id"],"unit_cost":"15.25","conformity":"conforming"}]}).json()
        qroute=rroute+f"/quotes/{quote['id']}/lines/{line['id']}/confirm"
        assert send("POST",qroute,hb).status_code==404
        check("POST",qroute)
        assert check("GET",rroute).json()["quotes"][0]["lowest"]
        supplier_file=check("POST","/vault",json={**body,"filename":"devis.xlsx","content_base64":base64.b64encode(
            xlsx([["Article","Prix unitaire HT"],["1","21.50"],["2","999"]])).decode()}).json()
        supplier_import={"version_id":supplier_file["id"],"contact_id":contact,"currency":"MAD","expires_on":due}
        assert send("POST",rroute+"/quotes/import",hb,json=supplier_import).status_code==404
        result=check("POST",rroute+"/quotes/import",json=supplier_import).json()
        assert (result["imported"],result["unmatched"])==(1,1)
        assert [row["id"] for row in check("GET",rroute).json()["comparison"]]==[quote["id"]]
        check("POST",rroute+f"/quotes/{result['id']}/lines/{line['id']}/confirm",json={"conformity":"conforming"})
        assert [row["id"] for row in check("GET",rroute).json()["comparison"]]==[quote["id"],result["id"]]
        cost_route=qroute.removesuffix("/confirm")+"/use-cost"
        assert send("POST",cost_route,hb).status_code==404
        assert check("POST",cost_route).json()["unit_cost"]=="15.2500"
        check("PUT",route+"/pricing/lines",json={"number":"1","designation":"Station scientifique","quantity":"2",
                                                "unit":"U","unit_price":"30.00","unit_cost":"15.25","vat":"20"})
        check("POST",route+"/review-scope")
        assert check("POST",route+"/approve").json()["room"]["readiness"]=="ready"
        assert send("POST",route+"/export",headers(b,"bidprep-test-export-4")).status_code==404
        for _ in range(2):
            result=check("POST",route+"/export",headers(a,"bidprep-test-export-4"))
            with ZipFile(BytesIO(result.content)) as archive:
                assert {"manifest.json","controle.pdf","financier/bordereau-non-signe.xlsx"}<=set(archive.namelist())
        from bidprep_alerts import alerts_for_company, deliver_company_alerts
        from bidprep_rules import CASABLANCA
        now=datetime.now(CASABLANCA)-timedelta(days=1)
        alerts_for_company(a,now)
        alerts_for_company(a,now)
        alerts=check("GET","/notifications").json()
        assert sum(n["kind"]=="expiry" for n in alerts)==1
        assert check("GET","/notifications",hb).json()==[]
        with bidprep_api.tenant(a) as alert_conn:
            alert_conn.execute("""INSERT INTO bidprep.notification_preferences(company_id,kind,email_enabled)
                               VALUES(%s,'expiry',true)""", (a,))
        provider=[]
        monkeypatch.setattr(bidprep_api.bidprep_channels,"alert_link",
                            lambda channel:"https://example.invalid/preparation" if channel=="email" else None)
        monkeypatch.setattr(bidprep_api.bidprep_channels,"send_alert",
                            lambda *args:provider.append(args) or "qa-alert-receipt")
        delivery_now=datetime.combine(day,datetime.min.time(),CASABLANCA).replace(hour=12)
        target={"id":a,"channel_email":True,"email":"alerts@example.invalid"}
        deliver_company_alerts(target,delivery_now)
        deliver_company_alerts(target,delivery_now)
        assert len(provider)==1
        assert send("PUT",f"/notifications/{alerts[0]['id']}/seen",hb).status_code==404
        assert send("POST",route+"/review-scope",hb).status_code==404
        assert send("POST",route+"/approve",hb).status_code==404
        assert send("PUT",route+"/pricing/assumptions",hb,json={}).status_code==404
        assert send("POST",route+"/pricing/preview-xlsx",hb,json={"version_id":doc["id"]}).status_code==404
        assert send("POST",rroute+"/quotes/preview",hb,json={"version_id":doc["id"]}).status_code==404
        check("PUT","/preferences/expiry",json={"enabled":False})
        assert check("GET","/preferences",hb).json()["expiry"]["enabled"] is True
        check("DELETE",f"/vault/{doc['document_id']}")
        assert not objects[0].exists()
        assert send("GET",document_route,{**ha,"X-Vault-Ticket":ticket}).status_code==404
        assert check("GET",route).json()["room"]["readiness"]=="draft"
        conn.execute(migration.with_name("033_preparation_workspace.sql").read_text(encoding="utf8"))
        refreshed = check("POST",route+"/requirements/sync").json()
        fiscal = next(item for item in refreshed["items"] if item["source"].get("document_type")=="fiscal")
        assert refreshed["workspace_enabled"] and fiscal["source"]["filename"]=="RC.pdf"
        assert refreshed["progress"]=={"completed":0,"total":1}
        tax_body={**body,"document_type":"fiscal","filename":"tax.pdf","title":"Attestation fiscale",
                  "issue_date":(day-timedelta(days=10)).isoformat(),"expiry_date":(day-timedelta(days=1)).isoformat()}
        expired = check("POST","/vault",json=tax_body).json()
        check("PATCH",route+"/items/"+fiscal["id"],json={"stage":"submission","document_version_id":expired["id"],"confirmation":"reviewed"})
        assert check("GET",route).json()["items"][0]["document_status"]=="expired"
        current = check("POST","/vault",json={**tax_body,"document_id":expired["document_id"],
            "expiry_date":(day+timedelta(days=90)).isoformat(),"content_base64":base64.b64encode(
                bidprep_files.pdf("Attestation renouvelée",["Version pour test local"])).decode()}).json()
        check("PATCH",route+"/items/"+fiscal["id"],json={"stage":"submission","document_version_id":current["id"],"confirmation":"reviewed"})
        assert check("GET",route).json()["progress"]=={"completed":1,"total":1}
        section_route=route+"/proposal/methodology"
        assert send("PUT",section_route,hb,json={"content":"Texte privé","revision":0}).status_code==404
        section=check("PUT",section_route,json={"content":"Une méthode documentée.","revision":0}).json()
        assert send("PUT",section_route,json={"content":"Écrasement","revision":0}).status_code==409
        assert send("PUT",section_route,json={"content":"Autre texte","revision":section["revision"],"approve":True}).status_code==409
        check("POST",route+"/review-scope")
        assert send("POST",route+"/approve").status_code==409
        monkeypatch.setattr(bidprep_api.bidprep_review,"rewrite_sections",
                            lambda fields,language,**_: {key: value+" Relu." for key,value in fields.items()})
        assert check("POST",section_route+"/rewrite",json={"content":"Texte","language":"fr"}).json()["content"]=="Texte Relu."
        check("PUT",section_route,json={"content":section["content"],"revision":section["revision"],"approve":True})
        assert check("POST",route+"/approve").json()["room"]["readiness"]=="ready"
        result=check("POST",route+"/export",headers(a,"bidprep-phase3-export"))
        with ZipFile(BytesIO(result.content)) as archive:
            assert archive.testzip() is None
            assert archive.read("00-index/liste-des-documents.pdf").startswith(b"%PDF")
            assert archive.read("03-financier/bordereau-non-signe.xlsx").startswith(b"PK")
            with ZipFile(BytesIO(archive.read("02-technique/proposition-technique-relue.docx"))) as word:
                assert "Une méthode documentée.".encode() in word.read("word/document.xml")
            assert any(name.startswith("01-administratif/piece-") for name in archive.namelist())
        check_path=section_route+"/evidence-check"
        proposal={"content":"Nous avons 15 techniciens et une certification ISO.","revision":0}
        assert send("POST",check_path,hb,json=proposal).status_code==404
        assert check("POST",check_path,json=proposal).json()["claims"]==[proposal["content"]]
        conn.execute(migration.with_name("034_submission_tracking.sql").read_text(encoding="utf8"))
        tracking=route+"/submission"
        assert check("GET",tracking).json()=={"available":True,"history":[]}
        assert send("GET",tracking,hb).status_code==404
        submission={"revision":0,"status":"submitted","submitted_on":day.isoformat(),"external_reference":"PORTAIL-TEST"}
        assert send("POST",tracking,hb,json=submission).status_code==404
        assert send("POST",tracking,json={**submission,"submitted_on":None}).status_code==422
        assert send("POST",tracking,json={**submission,"submitted_on":due}).status_code==422
        assert send("POST",tracking,json={**submission,"evidence_version_id":current["id"]}).status_code==404
        receipt=check("POST","/vault",json={**body,"title":"Reçu de dépôt test","document_type":"submission_receipt",
            "content_base64":base64.b64encode(bidprep_files.pdf("Reçu de test",["PORTAIL-TEST"])).decode()}).json()
        submission["evidence_version_id"]=receipt["id"]
        assert check("POST",tracking,json=submission).json()["history"][0]["status"]=="submitted"
        assert send("POST",tracking,json=submission).status_code==409
        result=check("POST",tracking,json={**submission,"revision":1,"status":"under_evaluation"}).json()
        assert [event["status"] for event in result["history"]]==["under_evaluation","submitted"]
        assert check("GET","/overview").json()["outcomes"][0]["status"]=="under_evaluation"
        supplier_path=f"/suppliers/{supplier['id']}"
        assert send("PATCH",supplier_path,hb,json={"name":"Interdit"}).status_code==404
        check("PATCH",supplier_path,json={"name":"Fournisseur renommé","categories":["Informatique"]})
        assert send("GET",supplier_path+"/interactions",hb).status_code==404
        assert check("GET",supplier_path+"/interactions").json()[0]["received"]==2
        conn.execute("UPDATE tender_documents SET extracted_text=extracted_text || %s WHERE reference=%s",
                     ("\nNouvelle précision officielle.",reference))
        assert check("GET",route).json()["room"]["readiness"]=="draft"
        assert send("POST",route+"/approve").status_code==409
        conn.execute("CREATE ROLE bidprep_test_rls NOLOGIN")
        conn.execute("GRANT USAGE ON SCHEMA bidprep TO bidprep_test_rls")
        conn.execute("GRANT SELECT ON ALL TABLES IN SCHEMA bidprep TO bidprep_test_rls")
        conn.execute("SET LOCAL ROLE bidprep_test_rls")
        conn.execute("SELECT set_config('sou9na.bid_company', %s, true)", (str(b),))
        assert conn.execute("SELECT id FROM bidprep.preparation_rooms").fetchall() == []
        assert conn.execute("SELECT section FROM bidprep.proposal_sections").fetchall() == []
        assert conn.execute("SELECT revision FROM bidprep.submission_events").fetchall() == []
        conn.execute("SELECT set_config('sou9na.bid_company', %s, true)", (str(a),))
        assert len(conn.execute("SELECT id FROM bidprep.preparation_rooms").fetchall()) == 1
        assert len(conn.execute("SELECT section FROM bidprep.proposal_sections").fetchall()) == 1
        assert len(conn.execute("SELECT revision FROM bidprep.submission_events").fetchall()) == 2
        conn.execute("RESET ROLE")
        conn.rollback()
