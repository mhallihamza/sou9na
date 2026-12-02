"""Account changes require a local disposable PostgreSQL database."""
import os
import re
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

import api


def test_account_settings(monkeypatch):
    dsn = os.getenv("SOU9NA_ACCOUNT_TEST_DSN")
    if not dsn:
        pytest.skip("Requires a disposable account_test database")
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        identity = conn.execute("SELECT current_database() AS name, host(inet_server_addr()) AS host").fetchone()
        assert identity == {"name": "account_test", "host": "127.0.0.1"}
        conn.execute("""CREATE TABLE companies(id uuid PRIMARY KEY, email text UNIQUE, phone text UNIQUE,
                         status text DEFAULT 'active', channel_email boolean DEFAULT false,
                         channel_whatsapp boolean DEFAULT false, password_hash text);
                        CREATE TABLE users(id uuid PRIMARY KEY,email text UNIQUE,role text,password_hash text);""")
        conn.execute((Path(__file__).resolve().parents[1] / "migrations/035_company_account.sql").read_text(encoding="utf8"))
        a, b = uuid4(), uuid4()
        password = "Current-secret-123"
        new_password = "Another-secret-987"
        updated_email = "new@example.invalid"
        conn.execute("INSERT INTO companies(id,email,phone) VALUES(%s,'old@example.invalid','+212600000001'),(%s,'other@example.invalid','212600000002')", (a,b))
        conn.execute("INSERT INTO users VALUES(%s,'old@example.invalid','entreprise',%s)", (uuid4(),api._hash_password(password)))
        monkeypatch.setattr(api.db, "connect", lambda:conn)
        monkeypatch.setattr(api.db, "putconn", lambda _:None)
        messages = []
        monkeypatch.setattr(api.emailer,"send_email", lambda to,_subject,body: (messages.append((to,body)) is None,"sent"))
        client = TestClient(api.app)

        def login(email, secret):
            return client.post("/auth/login",json={"email":email,"password":secret})

        def headers(email, secret):
            session = login(email,secret)
            assert session.status_code == 200, session.text
            return {"Authorization":"Bearer "+session.json()["token"]}

        auth = headers("old@example.invalid",password)
        channels = {"channel_email":True,"channel_whatsapp":True}
        assert client.put("/api/account/digest-channels",json=channels).status_code == 401
        assert client.put("/api/account/digest-channels",headers=auth,json=channels).json() == channels
        credentials = "/api/account/credentials"
        assert client.patch(credentials,headers=auth,json={"phone":"0600000002","current_password":password}).status_code == 409
        assert client.patch(credentials,headers=auth,json={"phone":"0600000003","current_password":"wrong"}).status_code == 403
        assert client.patch(credentials,headers=auth,json={"phone":"0600000003","current_password":password}).status_code == 200
        profile = client.get("/api/profile",headers=auth).json()
        assert profile["phone"] == "+212600000003" and profile["channel_whatsapp"] is False
        assert "account_session_version" not in profile and "password_hash" not in profile
        email_request = {"email":updated_email,"current_password":password}
        assert client.post("/api/account/email/request",headers=auth,json=email_request).status_code == 200
        assert client.post("/api/account/email/request",headers=auth,json=email_request).status_code == 429
        assert len(messages) == 1 and messages[0][0] == updated_email
        code = re.search(r"\b[0-9]{6}\b",messages[0][1]).group()
        wrong_code = "000000" if code != "000000" else "111111"
        assert client.post("/api/account/email/confirm",headers=auth,json={"code":wrong_code}).status_code == 422
        assert login(updated_email,password).status_code == 401
        assert client.post("/api/account/email/confirm",headers=auth,json={"code":code}).status_code == 200
        assert client.get("/api/profile",headers=auth).status_code == 401
        assert login("old@example.invalid",password).status_code == 401
        auth = headers(updated_email,password)
        assert client.get("/api/profile",headers=auth).json()["channel_email"] is False
        assert client.patch(credentials,headers=auth,json={"current_password":password,"new_password":new_password}).status_code == 200
        assert client.get("/api/profile",headers=auth).status_code == 401
        assert login(updated_email,password).status_code == 401
        assert login(updated_email,new_password).status_code == 200
        assert conn.execute("SELECT phone,channel_email,channel_whatsapp FROM companies WHERE id=%s",(b,)).fetchone() == {
            "phone":"212600000002","channel_email":False,"channel_whatsapp":False,
        }
