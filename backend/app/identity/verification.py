"""Browser-bound email challenges for Cloud password registration and unverified logins."""
import hmac
import secrets

from fastapi import HTTPException

from app.core.config import get_settings
from app.core.ratelimit import RateLimiter
from app.services.notify import send_email

from .accounts import landing
from .pages import page, templates
from .security import browser_token, create_user, digest, new_session, revoke_user_sessions

delivery_limit = RateLimiter(1)


def code_digest(browser, code):
    return hmac.digest(get_settings().app_secret_key.encode(), f"{browser}:{code}".encode(), "sha256").hex()


def prompt(request, email, error=None):
    return page(request, "verify.html", title="Verify your email", email=email, error=error)


def challenge(request, db, email, password_hash, target, *, name=None, user_id=None):
    if not get_settings().email_enabled:
        raise HTTPException(503, "Email verification is unavailable. Please try again later.")
    if not delivery_limit.allow(email):
        raise HTTPException(429, "Wait a minute before requesting another code.")
    browser = digest(browser_token(request))
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.execute("DELETE FROM cloud_email_challenges WHERE expires_at<=now() OR browser_digest=%s", (browser,))
    db.execute(
        """INSERT INTO cloud_email_challenges
           (browser_digest,code_digest,email,name,password_hash,user_id,target,expires_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,now()+interval '10 minutes')""",
        (browser, code_digest(browser, code), email, name, password_hash, user_id, target),
    )
    try:
        send_email(email, "Verify your Seenmesh email",
                   f"Your Seenmesh verification code is {code}. It expires in 10 minutes.\n\n"
                   "Enter it in the browser where you requested it. Never share this code. "
                   "If you did not request this, ignore this email.",
                   html=templates.get_template("verification_email.html").render(code=code))
    except OSError:
        raise HTTPException(503, "Could not send the verification code. Please try again later.") from None
    return prompt(request, email)


def confirm(request, db, code):
    browser = digest(browser_token(request))
    row = db.execute(
        """SELECT * FROM cloud_email_challenges WHERE browser_digest=%s AND expires_at>now()
           AND attempts<5 FOR UPDATE""", (browser,),
    ).fetchone()
    if not row:
        raise HTTPException(400, "Code expired or already used. Start again to get a new code.")
    if not secrets.compare_digest(code_digest(browser, code.strip()), row["code_digest"]):
        db.execute("UPDATE cloud_email_challenges SET attempts=attempts+1 WHERE browser_digest=%s", (browser,))
        # Return normally so the failed attempt is committed.
        error = "Incorrect code. Try again." if row["attempts"] < 4 else "Too many attempts. Start again."
        return prompt(request, row["email"], error)
    db.execute("DELETE FROM cloud_email_challenges WHERE browser_digest=%s", (browser,))
    if row["user_id"] is None:
        if not get_settings().public_signup_enabled:
            raise HTTPException(403, "Public signup is disabled")
        user = create_user(db, row["name"], row["email"], row["password_hash"])
        landing(db, user)
        request.state.signup_method = "email"
    else:
        user = db.execute(
            """SELECT * FROM cloud_logins WHERE id=%s AND lower(email)=%s AND password_hash=%s
               AND is_active FOR UPDATE""", (row["user_id"], row["email"], row["password_hash"]),
        ).fetchone()
        if not user:
            raise HTTPException(403, "Account changed. Sign in again.")
        revoke_user_sessions(db, user["id"])
    db.execute("UPDATE cloud_logins SET verified_email=lower(email) WHERE id=%s", (user["id"],))
    return new_session(request, db, user, row["target"])
