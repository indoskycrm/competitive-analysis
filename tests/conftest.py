"""Pytest setup. Environment is fixed before the app reads settings."""

import os

from cryptography.fernet import Fernet

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["EXECUTION_MODE"] = "inline"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["N8N_CALLBACK_SECRET"] = "test-callback-secret"
os.environ["EMAIL_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["ANALYSIS_TIMEOUT_SECONDS"] = "300"
os.environ["LLM_API_KEY"] = ""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import Base, engine
from app.main import app


@pytest.fixture(autouse=True)
def _reset_settings():
    settings = get_settings()
    settings.execution_mode = "inline"
    settings.llm_provider = "mock"
    settings.analysis_timeout_seconds = 300
    yield
    settings.execution_mode = "inline"
    settings.llm_provider = "mock"


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client


def register(client: TestClient, name: str) -> dict:
    response = client.post("/customers", json={"name": name})
    assert response.status_code == 201, response.text
    body = response.json()
    return {"id": body["id"], "api_key": body["api_key"], "headers": {"Authorization": f"Bearer {body['api_key']}"}}


def sample_request(recipient: str) -> dict:
    return {
        "company_name": "Linear",
        "company_website": "https://linear.app",
        "company_description": "Self-reported context.",
        "competitors": [
            {"name": "Jira", "website": "https://www.atlassian.com/software/jira"},
            {"name": "Height", "website": "https://height.app"},
        ],
        "priorities": ["features"],
        "recipient_email": recipient,
        "auto_deliver": False,
    }


def fake_evidence(**kwargs) -> dict:
    competitors = kwargs["competitors"]
    pages = [
        _page("company", kwargs["company_name"], kwargs["company_website"], "Linear builds issue tracking for software teams. Features include projects and cycles."),
        _page("competitor_1", competitors[0]["name"], competitors[0]["website"], "Jira is an issue tracker used by software teams."),
        _page("competitor_2", competitors[1]["name"], competitors[1]["website"], "Height is a project tool with a fast interface."),
    ]
    return {
        "pages": pages,
        "limitations": ["Test fixture. No live fetch."],
        "self_reported_description": kwargs.get("company_description"),
        "gathered_by": "test",
    }


def _page(role: str, name: str, url: str, text: str) -> dict:
    return {
        "role": role,
        "name": name,
        "requested_url": url,
        "final_url": url,
        "http_status": 200,
        "title": name,
        "text": text,
        "error": None,
    }
