"""API behaviour the assignment asks to demonstrate."""

from datetime import timedelta

from app.config import get_settings
from app.database import SessionLocal
from app.models import Analysis, utcnow
from app.security import validate_public_url
from app.services.n8n_client import N8nTriggerError
from app.services.research import html_to_text
from tests.conftest import fake_evidence, register, sample_request


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["llm_configured"] is True
    assert "api_key" not in body


def test_register_and_auth(client):
    created = register(client, "Customer A")
    me = client.get("/me", headers=created["headers"])
    assert me.status_code == 200
    assert me.json()["id"] == created["id"]
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer ca_nope"}).status_code == 401


def test_customer_id_is_rejected(client):
    customer = register(client, "Customer A")
    payload = sample_request("managerA@example.com")
    payload["customer_id"] = "someone-else"
    response = client.post("/analyses", json=payload, headers=customer["headers"])
    assert response.status_code == 422


def test_private_url_is_rejected(client):
    customer = register(client, "Customer A")
    payload = sample_request("managerA@example.com")
    payload["company_website"] = "http://127.0.0.1/admin"
    response = client.post("/analyses", json=payload, headers=customer["headers"])
    assert response.status_code == 422


def test_public_url_guard():
    assert validate_public_url("https://linear.app") == "https://linear.app"
    try:
        validate_public_url("http://169.254.169.254/latest/meta-data")
        raised = False
    except ValueError:
        raised = True
    assert raised is True


def test_html_extract_drops_scripts():
    text = html_to_text("<html><script>secret()</script><title>Ignored</title><p>Public fact</p></html>")
    assert "Public fact" in text
    assert "secret" not in text


def test_inline_report_and_isolation(client, monkeypatch):
    monkeypatch.setattr("app.services.pipeline.collect_evidence", fake_evidence)
    customer_a = register(client, "Customer A")
    customer_b = register(client, "Customer B")
    created = client.post("/analyses", json=sample_request("managerA@example.com"), headers=customer_a["headers"])
    assert created.status_code == 201
    assert created.json()["status"] == "queued"
    analysis_id = created.json()["id"]
    own = client.get(f"/analyses/{analysis_id}", headers=customer_a["headers"])
    assert own.status_code == 200
    body = own.json()
    assert body["status"] == "completed"
    assert body["email_status"] == "not_requested"
    assert "https://linear.app" in body["report_markdown"]
    pricing = next(row for row in body["report"]["comparison_table"] if row["dimension"] == "Pricing and packaging")
    assert pricing["evidence"] == "unavailable"
    assert "$" not in pricing["company"]
    hidden = client.get(f"/analyses/{analysis_id}", headers=customer_b["headers"])
    assert hidden.status_code == 404
    stolen = client.post(f"/analyses/{analysis_id}/deliver", headers=customer_b["headers"])
    assert stolen.status_code == 404
    listing = client.get("/analyses", headers=customer_b["headers"])
    assert listing.json() == []


def test_email_failure_keeps_analysis_completed(client, monkeypatch):
    monkeypatch.setattr("app.services.pipeline.collect_evidence", fake_evidence)
    customer = register(client, "Customer A")
    created = client.post("/analyses", json=sample_request("managerA@example.com"), headers=customer["headers"])
    analysis_id = created.json()["id"]
    delivered = client.post(f"/analyses/{analysis_id}/deliver", headers=customer["headers"])
    assert delivered.status_code == 502
    body = delivered.json()
    assert body["status"] == "completed"
    assert body["email_status"] == "failed"
    assert body["email_sent_at"] is None
    assert "No active email connection" in body["email_error"]


def test_each_customer_sends_from_own_mailbox(client, monkeypatch):
    monkeypatch.setattr("app.services.pipeline.collect_evidence", fake_evidence)
    sent = []

    def capture(connection, recipient, subject, body_markdown, settings=None):
        sent.append((connection.sender_email, recipient, subject))
        assert "super-secret" not in body_markdown

    monkeypatch.setattr("app.services.pipeline.emailer.send_customer_email", capture)
    customer_a = register(client, "Customer A")
    customer_b = register(client, "Customer B")
    _connect(client, customer_a["headers"], "customerA@gmail.com")
    _connect(client, customer_b["headers"], "customerB@gmail.com")
    visible = client.get("/me/email", headers=customer_a["headers"])
    assert "super-secret-mailbox-password" not in visible.text
    assert visible.json()["sender_email"] == "customerA@gmail.com"
    id_a = client.post(
        "/analyses", json=sample_request("managerA@example.com"), headers=customer_a["headers"]
    ).json()["id"]
    payload_b = sample_request("managerB@example.com")
    payload_b["company_name"] = "Figma"
    payload_b["company_website"] = "https://www.figma.com"
    id_b = client.post("/analyses", json=payload_b, headers=customer_b["headers"]).json()["id"]
    first = client.post(f"/analyses/{id_a}/deliver", headers=customer_a["headers"])
    second = client.post(f"/analyses/{id_b}/deliver", headers=customer_b["headers"])
    assert first.status_code == 200
    assert second.status_code == 200
    assert sent == [
        ("customerA@gmail.com", "managerA@example.com", sent[0][2]),
        ("customerB@gmail.com", "managerB@example.com", sent[1][2]),
    ]
    assert first.json()["email_status"] == "sent"
    assert "Figma" not in first.json()["report_markdown"]


def test_recipient_matching_sender_is_not_sent(client, monkeypatch):
    monkeypatch.setattr("app.services.pipeline.collect_evidence", fake_evidence)
    customer = register(client, "Customer A")
    _connect(client, customer["headers"], "managerA@example.com")
    created = client.post("/analyses", json=sample_request("managerA@example.com"), headers=customer["headers"])
    delivered = client.post(f"/analyses/{created.json()['id']}/deliver", headers=customer["headers"])
    assert delivered.status_code == 502
    assert delivered.json()["email_status"] == "failed"
    assert delivered.json()["status"] == "completed"


def test_callback_secret_and_failure(client, monkeypatch):
    monkeypatch.setattr("app.routers.analyses.trigger_n8n", lambda _analysis: None)
    get_settings().execution_mode = "n8n"
    customer = register(client, "Customer A")
    created = client.post("/analyses", json=sample_request("managerA@example.com"), headers=customer["headers"])
    assert created.json()["status"] == "running"
    analysis_id = created.json()["id"]
    rejected = client.post(
        "/webhooks/n8n/evidence",
        json={"analysis_id": analysis_id, "status": "failed", "error": "nope"},
        headers={"X-Callback-Secret": "wrong"},
    )
    assert rejected.status_code == 401
    failed = client.post(
        "/webhooks/n8n/evidence",
        json={"analysis_id": analysis_id, "status": "failed", "error": "Research API unavailable."},
        headers={"X-Callback-Secret": "test-callback-secret"},
    )
    assert failed.status_code == 200
    body = failed.json()
    assert body["status"] == "failed"
    assert body["email_status"] == "not_requested"
    assert "Research API unavailable" in body["error_message"]
    again = client.post(
        "/webhooks/n8n/evidence",
        json={"analysis_id": analysis_id, "status": "completed", "pages": []},
        headers={"X-Callback-Secret": "test-callback-secret"},
    )
    assert again.status_code == 409


def test_callback_completes_once(client, monkeypatch):
    monkeypatch.setattr("app.routers.analyses.trigger_n8n", lambda _analysis: None)
    get_settings().execution_mode = "n8n"
    customer = register(client, "Customer A")
    analysis_id = client.post(
        "/analyses", json=sample_request("managerA@example.com"), headers=customer["headers"]
    ).json()["id"]
    evidence = fake_evidence(
        company_name="Linear",
        company_website="https://linear.app",
        company_description=None,
        competitors=[
            {"name": "Jira", "website": "https://www.atlassian.com/software/jira"},
            {"name": "Height", "website": "https://height.app"},
        ],
    )
    done = client.post(
        "/webhooks/n8n/evidence",
        json={"analysis_id": analysis_id, "status": "completed", "pages": evidence["pages"]},
        headers={"X-Callback-Secret": "test-callback-secret"},
    )
    assert done.status_code == 200
    assert done.json()["status"] == "completed"
    assert done.json()["evidence"][0]["url"] == "https://linear.app"
    duplicate = client.post(
        "/webhooks/n8n/evidence",
        json={"analysis_id": analysis_id, "status": "failed", "error": "late"},
        headers={"X-Callback-Secret": "test-callback-secret"},
    )
    assert duplicate.status_code == 409


def test_n8n_trigger_failure(client, monkeypatch):
    def boom(_analysis):
        raise N8nTriggerError("Failed to trigger n8n workflow: ConnectError.")

    monkeypatch.setattr("app.routers.analyses.trigger_n8n", boom)
    get_settings().execution_mode = "n8n"
    customer = register(client, "Customer A")
    response = client.post("/analyses", json=sample_request("managerA@example.com"), headers=customer["headers"])
    assert response.status_code == 201
    assert response.json()["status"] == "failed"
    assert "n8n" in response.json()["error_message"]
    assert response.json()["email_status"] == "not_requested"


def test_running_analysis_times_out(client, monkeypatch):
    monkeypatch.setattr("app.routers.analyses.trigger_n8n", lambda _analysis: None)
    settings = get_settings()
    settings.execution_mode = "n8n"
    settings.analysis_timeout_seconds = 10
    customer = register(client, "Customer A")
    analysis_id = client.post(
        "/analyses", json=sample_request("managerA@example.com"), headers=customer["headers"]
    ).json()["id"]
    db = SessionLocal()
    try:
        row = db.get(Analysis, analysis_id)
        row.updated_at = utcnow() - timedelta(seconds=30)
        db.commit()
    finally:
        db.close()
    fetched = client.get(f"/analyses/{analysis_id}", headers=customer["headers"])
    assert fetched.json()["status"] == "failed"
    assert "Timed out" in fetched.json()["error_message"]


def _connect(client, headers, sender: str) -> None:
    response = client.post(
        "/me/email/smtp",
        headers=headers,
        json={
            "sender_email": sender,
            "smtp_host": "smtp.example.com",
            "smtp_port": 587,
            "username": sender,
            "password": "super-secret-mailbox-password",
            "use_tls": True,
            "verify_connection": False,
        },
    )
    assert response.status_code == 200, response.text
