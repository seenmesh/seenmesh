from unittest.mock import Mock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_principal
from app.api.routes.auth import router
from app.core.config import get_settings
from app.core.db import get_db
from app.models import Organization, User
from app.models.account import INITIAL_ACCOUNT


def test_installation_name_uses_system_role_independent_of_selected_account(monkeypatch):
    app = FastAPI()
    app.include_router(router)
    db = Mock(spec=Session)
    db.get.return_value = Organization(id=1, name="SeenMesh")
    user = User(role="member", personal_account_id=INITIAL_ACCOUNT)
    principal = Principal(user=user, account_id=INITIAL_ACCOUNT, account_role="admin")
    app.dependency_overrides[get_principal] = lambda: principal
    app.dependency_overrides[get_db] = lambda: db
    settings = get_settings()
    monkeypatch.setattr(settings, "shared_cloud", False)
    monkeypatch.setattr(settings, "cloud_client_id", "")
    with TestClient(app) as client:
        def rename():
            return client.patch("/organization", json={"display_name": "  Local studio  "})
        assert client.get("/organization").status_code == rename().status_code == 403
        db.commit.assert_not_called()
        user.role = "admin"
        principal.account_role = "member"
        principal.account_id = uuid4()
        assert rename().json() == {"name": "Local studio"}
        assert client.get("/organization").json()["name"] == "Local studio"
        db.commit.assert_called_once()
        monkeypatch.setattr(settings, "shared_cloud", True)
        assert client.get("/organization").status_code == rename().status_code == 403
        monkeypatch.setattr(settings, "shared_cloud", False)
        principal.user, principal.is_system = None, True
        assert rename().status_code == 403
