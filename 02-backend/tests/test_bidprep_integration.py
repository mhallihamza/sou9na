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
             montant_mad numeric,lot_details jsonb NOT NULL DEFAULT '[]');
           CREATE TABLE public.favoris(company_id text, reference text);
           CREATE TABLE public.tender_documents(reference text, filename text);
           CREATE TABLE public.company_documents(company_id uuid NOT NULL, sha256 text NOT NULL, filename text NOT NULL,
             pdf bytea NOT NULL, document_type text, issued_on date, expires_on date,
             uploaded_at timestamptz DEFAULT now(), PRIMARY KEY (company_id,sha256));
        """)
        migration=Path(__file__).resolve().parents[1]/"migrations"/"029_bid_preparation.sql"
        conn.execute(migration.read_text(encoding="utf8"))
        conn.execute(migration.with_name("030_bidprep_private_objects.sql").read_text(encoding="utf8"))
        for company in (a,b):
            conn.execute("INSERT INTO companies VALUES(%s,'Entreprise QA',%s,'active','pro')",(company,f"{company}@example.invalid"))
            conn.execute("INSERT INTO favoris VALUES(%s,%s)",(str(company),reference))
        conn.execute("INSERT INTO tenders(reference,reference_officielle,date_remise,statut,montant_mad) VALUES(%s,%s,%s,'ouvert',3000)",
                     (reference,reference,due))
        conn.execute("INSERT INTO tender_documents VALUES(%s,'RC.pdf')",(reference,))
        monkeypatch.setenv("SOU9NA_BIDPREP","1")
        monkeypatch.setenv("SOU9NA_BIDPREP_ENCRYPTION_KEY","disposable-only-test-encryption-key")
        monkeypatch.setenv("SOU9NA_BIDPREP_OBJECT_ROOT", str(tmp_path))
        monkeypatch.setattr(bidprep_api.db,"connect",lambda:conn)
        monkeypatch.setattr(bidprep_api.db,"putconn",lambda _conn:None)
        monkeypatch.setattr(bidprep_files,"scan",lambda _content:"clean")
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
        body={"document_type":"technical","title":"Note de test","issuer":"QA","issue_date":day.isoformat(),
              "expiry_date":(day+timedelta(days=14)).isoformat(),"filename":"faux.pdf",
              "content_base64":base64.b64encode(b"%PDF-1.4\nSynthetic fixture").decode()}
        doc=check("POST","/vault",json=body).json()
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
        conn.execute("CREATE ROLE bidprep_test_rls NOLOGIN")
        conn.execute("GRANT USAGE ON SCHEMA bidprep TO bidprep_test_rls")
        conn.execute("GRANT SELECT ON ALL TABLES IN SCHEMA bidprep TO bidprep_test_rls")
        conn.execute("SET LOCAL ROLE bidprep_test_rls")
        conn.execute("SELECT set_config('sou9na.bid_company', %s, true)", (str(b),))
        assert conn.execute("SELECT id FROM bidprep.preparation_rooms").fetchall() == []
        conn.execute("SELECT set_config('sou9na.bid_company', %s, true)", (str(a),))
        assert len(conn.execute("SELECT id FROM bidprep.preparation_rooms").fetchall()) == 1
        conn.execute("RESET ROLE")
        conn.rollback()
