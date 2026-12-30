"""Admin-only deployment checks. Never persist or return provider payloads or messages."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from app.adapters.key_rotation import single_key_check
from app.adapters.registry import get_adapter_class
from app.core.config import get_settings
from app.services.providers import ENV_CREDENTIALS, OPTIONAL_VARIABLES, env_credential_slots, env_destination_matches

_locks = defaultdict(Lock)


def _slots(key, config):
    seen = {}
    fields = ENV_CREDENTIALS[key]
    allowed = env_destination_matches(key, config)
    for position, credentials in env_credential_slots(key):
        public = {"position": position, "status": "untested"}
        missing = [name for field, name in fields.items() if not credentials[field] and name not in OPTIONAL_VARIABLES]
        values = tuple(credentials.values())
        if missing:
            public.update(status="incomplete", missing=missing)
        elif not allowed:
            public.update(status="blocked")
        elif values in seen:
            public.update(status="duplicate", duplicate_of=seen[values])
        else:
            seen[values] = position
        yield public, credentials


def _path(key, position):
    # Deployment-wide, separate from account and brand artifacts. Only registry
    # keys and validated numeric positions can reach this path.
    return Path(get_settings().artifacts_dir) / ".provider-checks" / f"{key}-{position}.json"


def _signature(key, config, credentials, result):
    # Bind the report to the exact credential and endpoint, including after a restart.
    data = json.dumps([key, config, credentials, result], sort_keys=True).encode()
    return hmac.new(get_settings().app_secret_key.encode(), data, hashlib.sha256).hexdigest()


def credential_checks(key, config):
    for slot, credentials in _slots(key, config):
        if slot["status"] == "untested":
            try:
                saved = json.loads(_path(key, slot["position"]).read_text())
                result = saved["result"]
                if hmac.compare_digest(saved["signature"], _signature(key, config, credentials, result)):
                    slot.update(result)
            except (OSError, ValueError, KeyError, TypeError):
                pass  # First test, missing volume or invalid cache.
        yield slot


def _diagnosis(message):
    # Exceptions and adapter messages may echo keys, URLs, account data or upstream bodies.
    message = message.lower()
    http = re.search(r"(?:http |responded |error |\()(400|401|402|403|404|408|429|5\d\d)\b", message)
    code = int(http[1]) if http else None
    if code == 429 or any(s in message for s in ("quota", "rate limit", "no searches left")):
        reason = "quota"
    elif code == 401 or any(s in message for s in ("invalid key", "invalid api key", "rejected", "unauthorized")):
        reason = "credentials"
    elif code in (402, 403) or "forbidden" in message:
        reason = "access"
    elif code == 408 or "timed out" in message or "timeout" in message:
        reason = "timeout"
    elif code and code >= 500:
        reason = "upstream"
    elif code == 404 or any(s in message for s in ("connect", "certificate", "name resolution")):
        reason = "endpoint"
    else:
        reason = "failed"
    return {"reason": reason, **({"http_status": code} if code else {})}


def check_credential(key, config, position):
    for slot, credentials in _slots(key, config):
        if slot["position"] != position:
            continue
        if slot["status"] != "untested":
            return slot
        lock = _locks[key, position]
        if not lock.acquire(blocking=False):
            return {"position": position, "status": "busy"}
        try:
            start = time.monotonic()
            try:
                with single_key_check():
                    check = get_adapter_class(key)(credentials=credentials, config=config).health_check()
                result = {"status": "passed"} if check.ok else {"status": "failed", **_diagnosis(check.message)}
            except Exception as exc:
                result = {"status": "failed", **_diagnosis(str(exc))}
            result.update(checked_at=datetime.now(UTC).isoformat(), elapsed_ms=round((time.monotonic() - start) * 1000))
            path = _path(key, position)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as tmp:
                json.dump({"result": result, "signature": _signature(key, config, credentials, result)}, tmp)
            Path(tmp.name).replace(path)
            return {**slot, **result}
        finally:
            lock.release()
    return None
