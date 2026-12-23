"""Per-website reporting status from saved grants, without live provider requests."""
from urllib.parse import urlsplit

from sqlalchemy import select

from app.models import ProviderConnection


def website_sources(db, domains):
    """Return only status flags to brand members, never the account's other properties."""
    connections = {key for domain in domains for key in (
        domain.ga4_connection_id, domain.gsc_connection_id, domain.bing_connection_id
    ) if key}
    available = {}
    if connections:
        rows = db.execute(select(ProviderConnection.id, ProviderConnection.provider_key,
                                 ProviderConnection.property_options).where(
            ProviderConnection.id.in_(connections), ProviderConnection.is_enabled.is_(True),
            ProviderConnection.status == "healthy"))
        for connection_id, provider, options in rows:
            available[provider, connection_id] = {o["value"]: o for o in options or []}

    def status(domain, provider, connection_id, value):
        if not domain.is_active or not value:
            return "missing"
        option = available.get((provider, connection_id), {}).get(value)
        if not option:
            return "check"
        host = domain.hostname.lower().removeprefix("www.")
        if provider == "google_search_console" and value.startswith("sc-domain:"):
            root = value.removeprefix("sc-domain:").lower()
            if host != root and not host.endswith("." + root):
                return "check"
        elif provider in ("google_search_console", "bing_webmaster"):
            site = urlsplit(value if "://" in value else "//" + value).hostname
            if not site or site.removeprefix("www.") != host:
                return "check"
        elif option.get("hosts") and host not in {h.lower().removeprefix("www.") for h in option["hosts"]}:
            return "check"
        return "ready"

    return {d.brand_id: {
        "google_analytics_4": status(d, "google_analytics_4", d.ga4_connection_id, d.ga4_property),
        "google_search_console": status(d, "google_search_console", d.gsc_connection_id, d.gsc_property),
        "bing_webmaster": status(d, "bing_webmaster", d.bing_connection_id, d.bing_site_url),
    } for d in domains}
