"""In-app credit alerts for the current account, independent of plan names."""
from datetime import UTC

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models import AccountMembership, AccountPolicy, Notification, User


def _crossed_threshold(previous: int, used: int, limit: int) -> int | None:
    # A single large job should produce only the most urgent applicable alert.
    for threshold in (100, 95, 85):
        if previous * 100 < limit * threshold <= used * 100:
            return threshold
    return None


def notify_credit_threshold(db: Session, policy: AccountPolicy, previous_tenths: int, used_tenths: int) -> None:
    """Called under the account credit lock when a charge settles, never for a hold."""
    limit = policy.limits["credits"]
    threshold = _crossed_threshold(previous_tenths, used_tenths, limit * 10)
    if threshold is None:
        return

    account = policy.account_id
    start = policy.starts_at.astimezone(UTC).isoformat()
    key = f"credits:{account}:{start}:{threshold}"
    members = select(AccountMembership.user_id).where(
        AccountMembership.account_id == account, AccountMembership.is_active)
    # Acknowledging an alert must not re-arm it during the same period.
    notified = exists().where(Notification.user_id == User.id, Notification.dedupe_key == key)
    recipients = db.scalars(select(User.id).where(
        User.is_active, (User.personal_account_id == account) | User.id.in_(members), ~notified))

    depleted = threshold == 100
    remaining = max(0, limit * 10 - used_tenths)
    balance = f"{remaining // 10:,}" + (f".{remaining % 10}" if remaining % 10 else "")
    title = "100% of credits used" if depleted else f"{threshold}% credit usage alert"
    message = ("Tasks that use credits are paused. Existing reports are still available." if depleted
               else f"You have {balance} of {limit:,} credits left. Review your usage and scheduled tasks.")
    message += f" This period ends {policy.ends_at.astimezone(UTC):%b %d, %Y at %H:%M UTC}."
    db.add_all(Notification(
        user_id=user_id, kind="budget", severity="critical" if depleted else "warning",
        title=title, body=message, link="/usage", dedupe_key=key, email_pending=False,
        data={"threshold": threshold, "period_start": start},
    ) for user_id in recipients)
    db.flush()
