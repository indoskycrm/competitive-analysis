"""In-process dry run. No server, no API keys, no outbound email.

Usage (from the competitive-analysis folder):
    python scripts/demo_local.py
"""

import os
import sys


def main() -> None:
    from cryptography.fernet import Fernet

    os.environ["DATABASE_URL"] = "sqlite://"
    os.environ["EXECUTION_MODE"] = "inline"
    os.environ["LLM_PROVIDER"] = "mock"
    os.environ["SECRET_KEY"] = "demo-local-secret"
    os.environ["N8N_CALLBACK_SECRET"] = "demo-callback-secret"
    os.environ["EMAIL_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    os.environ["LLM_API_KEY"] = ""

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, root)

    from fastapi.testclient import TestClient

    from app.database import Base, engine, init_db
    from app.main import app
    from tests.conftest import fake_evidence, sample_request

    init_db()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    import app.services.pipeline as pipeline

    pipeline.collect_evidence = fake_evidence
    sent = []
    pipeline.emailer.send_customer_email = lambda connection, recipient, subject, body, settings=None: sent.append(
        (connection.sender_email, recipient)
    )

    with TestClient(app) as client:
        customer_a = _register(client, "Customer A")
        customer_b = _register(client, "Customer B")
        _smtp(client, customer_a, "customerA@gmail.com")
        _smtp(client, customer_b, "customerB@gmail.com")
        id_a = client.post("/analyses", json=sample_request("managerA@example.com"), headers=customer_a).json()["id"]
        payload_b = sample_request("managerB@example.com")
        payload_b["company_name"] = "Figma"
        payload_b["company_website"] = "https://www.figma.com"
        payload_b["competitors"] = [
            {"name": "Sketch", "website": "https://www.sketch.com"},
            {"name": "Penpot", "website": "https://penpot.app"},
        ]
        id_b = client.post("/analyses", json=payload_b, headers=customer_b).json()["id"]
        report_a = client.get(f"/analyses/{id_a}", headers=customer_a).json()
        hidden = client.get(f"/analyses/{id_b}", headers=customer_a)
        send_a = client.post(f"/analyses/{id_a}/deliver", headers=customer_a)
        missing = client.post(f"/analyses/{id_b}/deliver", headers=customer_a)
        print("Customer A status:", report_a["status"])
        print("Customer A email after deliver:", send_a.json()["email_status"])
        print("Sent pairs:", sent)
        print("Customer A reading Customer B:", hidden.status_code)
        print("Customer A delivering Customer B:", missing.status_code)
        print("--- report excerpt ---")
        print("\n".join(report_a["report_markdown"].splitlines()[:25]))


def _register(client, name: str) -> dict:
    body = client.post("/customers", json={"name": name}).json()
    return {"Authorization": f"Bearer {body['api_key']}"}


def _smtp(client, headers: dict, sender: str) -> None:
    response = client.post(
        "/me/email/smtp",
        headers=headers,
        json={
            "sender_email": sender,
            "smtp_host": "smtp.example.com",
            "smtp_port": 587,
            "username": sender,
            "password": "not-a-real-password",
            "use_tls": True,
            "verify_connection": False,
        },
    )
    if response.status_code != 200:
        raise SystemExit(response.text)


if __name__ == "__main__":
    main()
