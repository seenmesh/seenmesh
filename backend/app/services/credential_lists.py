"""Group provider configurations by their credential destination."""
import hashlib


def credential_group(cls, config=None):
    if not cls.credential_fields or cls.key in ("bing_webmaster", "google_search_console", "google_analytics_4"):
        return None
    if cls.key == "gemini":
        return "Gemini"
    fields = {f.key: f.default for f in cls.config_fields}
    for key in ("base_url", "request_url", "pds"):
        if key in fields:
            default = str(fields[key] or "").rstrip("/")
            value = str((config or {}).get(key, default) or "").rstrip("/")
            if value != default:
                digest = hashlib.sha256(value.encode()).hexdigest()[:24]
                return f"{cls.key}-{digest}"
    return cls.vendor if cls.vendor and "/" not in cls.vendor else cls.key
