"""First-party workspace login using the cloud's authorization-code flow."""
import secrets
from uuid import UUID, uuid5
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse

from app.core.config import get_settings
from app.core.security import pkce_challenge

SESSION = "__Host-growos-cloud"
FLOW = "__Host-growos-flow"
MARKER = "seenmesh-cloud-session"
SESSION_MARKERS = (MARKER, "growos-cloud-session")  # Allow already-open dashboards.


def workspace_account(marker: str) -> UUID:
    prefix, _, account = marker.partition(":")
    try:
        selected = UUID(account)
    except ValueError:
        raise HTTPException(401, "Select an account") from None
    if prefix not in SESSION_MARKERS:
        raise HTTPException(401, "Cloud session required")
    return selected


def workspace_user_id(account: UUID, subject: int | str) -> UUID:
    """The local directory owns the subject, independent of the public hostname."""
    return uuid5(account, f"users/{subject}")


def federated_user_id(namespace: UUID, subject: int | str) -> UUID:
    """External providers may issue the same subject to different people."""
    issuer = get_settings().cloud_issuer.rstrip("/")
    return uuid5(namespace, f"{issuer}/users/{subject}")


def endpoints():
    s = get_settings()
    issuer = s.cloud_issuer.rstrip("/")
    if not s.cloud_client_id:
        raise HTTPException(404, "Cloud login is disabled")
    if not s.cloud_client_secret or urlsplit(issuer).scheme != "https" or urlsplit(s.public_base_url).scheme != "https":
        raise HTTPException(503, "Cloud login configuration is incomplete")
    return issuer, s.public_base_url.rstrip("/") + "/api/auth/cloud/callback"


def start(organization: UUID | None = None):
    issuer, callback = endpoints()
    if get_settings().shared_cloud and organization is None:
        return RedirectResponse(get_settings().cloud_console_url)
    state = secrets.token_urlsafe(32)
    if get_settings().shared_cloud:
        state = str(organization) + ":" + state
    verifier = secrets.token_urlsafe(48)
    params = dict(client_id=get_settings().cloud_client_id, response_type="code", redirect_uri=callback,
                  scope="openid workspace", nonce=state, state=state, code_challenge=pkce_challenge(verifier), code_challenge_method="S256")
    response = RedirectResponse(issuer + "/oauth/authorize/?" + urlencode(params))
    response.set_cookie(FLOW, state + "." + verifier, secure=True, httponly=True, samesite="lax", max_age=300)
    return response


def call_cloud(url, **kwargs):
    settings = get_settings()
    if settings.cloud_backchannel_url:
        issuer = settings.cloud_issuer.rstrip("/")
        if not url.startswith(issuer + "/"):
            raise ValueError("Unexpected cloud endpoint")
        url = settings.cloud_backchannel_url.rstrip("/") + url[len(issuer):]
        kwargs["headers"] = {**kwargs.get("headers", {}), "Host": urlsplit(issuer).netloc}
    try:
        return httpx.request(timeout=5, url=url, **kwargs)
    except httpx.RequestError:
        raise HTTPException(503, "SeenMesh Cloud is temporarily unavailable") from None


def identity(token, organization=None, *, remember=False):
    issuer, _ = endpoints()
    result = call_cloud(issuer + "/oauth/workspace/", method="POST" if remember else "GET", params={"organization": str(organization)} if organization else {}, headers={"Authorization": "Bearer " + token})
    if result.status_code != 200:
        raise HTTPException(401 if result.status_code in (401, 403) else 503, "Cloud workspace access unavailable")
    data = result.json()
    if data["client_id"] != get_settings().cloud_client_id:
        raise HTTPException(403, "Token belongs to another workspace")
    if organization and data.get("organization") != str(organization):
        raise HTTPException(403, "Invalid organization")
    return data


def callback(request: Request, state: str = "", code: str = ""):
    issuer, uri = endpoints()
    saved, _, verifier = request.cookies.get(FLOW, "").partition(".")
    if not code or not verifier or not secrets.compare_digest(saved.encode(), state.encode()):
        raise HTTPException(400, "Workspace login expired. Open the workspace again.")
    s = get_settings()
    result = call_cloud(issuer + "/oauth/token/", method="POST", auth=(s.cloud_client_id, s.cloud_client_secret),
                        data=dict(grant_type="authorization_code", code=code, redirect_uri=uri, code_verifier=verifier))
    if result.status_code != 200:
        raise HTTPException(403, "Workspace login was declined")
    tokens = result.json()
    try:
        claims = jwt.decode(tokens["id_token"], s.cloud_client_secret, algorithms=["HS256"],
                            audience=s.cloud_client_id, issuer=issuer,
                            options={"require": ["exp", "iat", "sub", "nonce"]})
    except (KeyError, jwt.InvalidTokenError):
        raise HTTPException(403, "Invalid cloud identity") from None
    organization = UUID(state.split(":")[0]) if s.shared_cloud else None
    if claims["nonce"] != state or claims["sub"] != identity(tokens["access_token"], organization)["sub"]:
        raise HTTPException(403, "Cloud identity mismatch")
    home = f"/dashboard/accounts/{organization}" if organization and s.public_base_url.rstrip("/") == issuer else "/"
    response = RedirectResponse(home + "#gauth=" + MARKER + (":" + str(organization) if organization else ""), headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    response.delete_cookie(FLOW, secure=True, httponly=True)
    response.set_cookie(SESSION, tokens["access_token"], secure=True, httponly=True, samesite="lax",
                        max_age=int(tokens["expires_in"]))
    return response



def revoke(token: str):
    issuer, _ = endpoints()
    s = get_settings()
    result = call_cloud(issuer + "/oauth/revoke/", method="POST", auth=(s.cloud_client_id, s.cloud_client_secret),
                        data={"token": token, "token_type_hint": "access_token"})
    if result.status_code != 200:
        raise HTTPException(503, "Cloud sign-out is temporarily unavailable")
