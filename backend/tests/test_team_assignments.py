"""Brand assignments are independent and never promote an account to administrator."""
import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api.deps import Principal, get_editable_brand
from app.api.routes.auth import invite, set_member_role
from app.models import AccountMembership, Brand, BrandMember, Invitation, User
from app.schemas.auth import InvitationIn, RoleIn


def fake_db():
    db = MagicMock()
    db.scalar.side_effect = [None, uuid.uuid4()]
    db.get.return_value = Brand(id=uuid.uuid4(), name="Brand", slug="brand", brand_name="Brand")

    def fill_ids():
        for call in db.add.call_args_list:
            obj = call.args[0]
            if not obj.id:
                obj.id = uuid.uuid4()
            if isinstance(obj, User):
                obj.is_active = True
                obj.google_link_required = False
                obj.created_at = datetime.now(UTC)

    db.flush.side_effect = fill_ids
    return db


def invite_person(db, **body):
    return invite(InvitationIn(email="alex@example.com", **body), db, Principal(is_system=True))


def test_invitation_keeps_distinct_brand_roles_and_creates_no_user(monkeypatch):
    db = fake_db()
    db.scalar.side_effect = [None, None]

    def stored(row):
        row.id, row.created_at = uuid.uuid4(), datetime.now(UTC)

    db.refresh.side_effect = stored
    monkeypatch.setattr("app.services.invitations.send", lambda *args: False)
    first, second = uuid.uuid4(), uuid.uuid4()
    result = invite_person(db, brand_assignments=[{"brand_id": first, "role": "owner"}, {"brand_id": second, "role": "viewer"}])
    assert result.role == "member" and result.email_sent is False
    assert result.brand_roles == {str(first): "owner", str(second): "viewer"}
    assert result.link.rsplit("/", 2)[0].endswith("/invite")
    added = [call.args[0] for call in db.add.call_args_list]
    assert [type(row) for row in added] == [Invitation]
    assert added[0].token_hash not in result.link
    db.commit.assert_called_once()


def test_brand_assignment_cannot_grant_workspace_admin():
    db = fake_db()
    with pytest.raises(HTTPException) as error:
        invite_person(db, brand_assignments=[{"brand_id": uuid.uuid4(), "role": "admin"}])
    assert error.value.status_code == 400
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_duplicate_assignment_is_rejected_before_inviting():
    db = fake_db()
    pid = uuid.uuid4()
    with pytest.raises(HTTPException) as error:
        invite_person(db, brand_assignments=[{"brand_id": pid, "role": "owner"}, {"brand_id": pid, "role": "viewer"}])
    assert error.value.status_code == 400
    db.add.assert_not_called()


def test_missing_brand_does_not_create_an_invitation():
    db = fake_db()
    db.get.return_value = None
    with pytest.raises(HTTPException) as error:
        invite_person(db, brand_assignments=[{"brand_id": uuid.uuid4(), "role": "viewer"}])
    assert error.value.status_code == 404
    db.add.assert_not_called()


def test_workspace_administrator_invitation_ignores_brand_roles(monkeypatch):
    db = fake_db()
    db.scalar.side_effect = [None, None]
    db.refresh.side_effect = lambda row: (setattr(row, "id", uuid.uuid4()), setattr(row, "created_at", datetime.now(UTC)))
    monkeypatch.setattr("app.services.invitations.send", lambda *args: True)
    result = invite_person(db, role="admin", brand_assignments=[{"brand_id": uuid.uuid4(), "role": "viewer"}])
    assert result.role == "admin" and result.brand_roles == {} and result.email_sent is True


@pytest.mark.parametrize("acting_role,allowed", [("owner", True), ("editor", False), ("viewer", False)])
def test_only_brand_admin_can_assign_roles(monkeypatch, acting_role, allowed):
    db = fake_db()
    acting = User(id=uuid.uuid4(), role="member")
    target = User(id=uuid.uuid4(), email="alex@example.com", name="Alex", role="member", is_active=True)
    brand = Brand(id=uuid.uuid4(), account_id=uuid.uuid4())
    existing = BrandMember(brand_id=brand.id, user_id=target.id, role="viewer", created_at=datetime.now(UTC))
    db.get.side_effect = lambda model, key, **kwargs: AccountMembership(role="member", is_active=True) if model is AccountMembership else target
    db.scalar.side_effect = None
    db.scalar.return_value = existing
    monkeypatch.setattr("app.api.deps.member_role", lambda *_: acting_role)
    if allowed:
        result = set_member_role(target.id, RoleIn(role="owner"), brand, db, Principal(user=acting))
        assert result.role == "owner" and result.user_role == "member"
        assert target.role == "member"
    else:
        with pytest.raises(HTTPException) as error:
            set_member_role(target.id, RoleIn(role="owner"), brand, db, Principal(user=acting))
        assert error.value.status_code == 403
        db.commit.assert_not_called()


def test_viewer_on_one_brand_cannot_edit_it_despite_admin_on_another(monkeypatch):
    first, second = uuid.uuid4(), uuid.uuid4()
    db = fake_db()
    db.get.side_effect = lambda model, pid: Brand(id=pid)
    principal = Principal(user=User(id=uuid.uuid4(), role="member"))
    monkeypatch.setattr("app.api.deps.member_role", lambda db, pid, uid: "owner" if pid == first else "viewer")
    assert get_editable_brand(first, db, principal).id == first
    with pytest.raises(HTTPException) as error:
        get_editable_brand(second, db, principal)
    assert error.value.status_code == 403
