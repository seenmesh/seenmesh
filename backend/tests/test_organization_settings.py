from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Principal
from app.api.routes.auth import rename_installation
from app.models import Organization, User
from app.models.account import INITIAL_ACCOUNT
from app.schemas.auth import AccountSettings


def test_self_hosted_organization_name():
    db = Mock(spec=Session)
    db.get.return_value = Organization(id=1, name="SeenMesh")
    account = uuid4()
    member = Principal(user=User(personal_account_id=account), account_id=account, account_role="admin")
    owner = Principal(user=User(personal_account_id=INITIAL_ACCOUNT), account_id=INITIAL_ACCOUNT)
    name = AccountSettings(display_name="  Local studio  ")
    with pytest.raises(HTTPException) as denied:
        rename_installation(name, member, db)
    assert denied.value.status_code == 403
    assert rename_installation(name, owner, db) == {"name": "Local studio"}
    assert db.get(Organization, 1).name == "Local studio"
