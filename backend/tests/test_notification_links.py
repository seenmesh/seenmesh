import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.notify import notify_brand


@pytest.mark.parametrize("link,expected", [
    ("/", "/brand/mockreal/overview"),
    ("/brand/mockreal/plan", "/brand/mockreal/plan"),
    ("/settings", "/brand/mockreal/settings"),
    ("/mockreal/overview", "/brand/mockreal/overview"),
])
def test_brand_notification_links_include_brand(monkeypatch, link, expected):
    db = MagicMock()
    db.get.return_value = SimpleNamespace(slug="mockreal")
    db.scalars.return_value.all.return_value = [uuid.uuid4()]
    notify = MagicMock()
    monkeypatch.setattr("app.services.notify.notify", notify)
    notify_brand(db, uuid.uuid4(), title="Summary", kind="digest", link=link)
    assert notify.call_args.kwargs["link"] == expected


def test_email_links_follow_the_hosted_inbox_or_standalone_brand(monkeypatch):
    from app.services.notify import _notification_url

    settings = SimpleNamespace(public_base_url="https://example.test", shared_cloud=False,
                               notification_item_base_url="https://example.test/notifications")
    monkeypatch.setattr("app.services.notify.get_settings", lambda: settings)
    item = SimpleNamespace(id=uuid.uuid4(), link="/brand/demo/overview")
    assert _notification_url(item) == f"https://example.test/notifications/{item.id}"
    settings.notification_item_base_url = ""
    assert _notification_url(item) == "https://example.test/brand/demo/overview"
