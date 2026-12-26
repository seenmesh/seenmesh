"""Permanent Growth Plan codes and the first action shown for each built-in task.

Keep retired entries. Never allocate from the set of tasks visible to one brand.
The immutable task key and sequence are also saved in activity, even after deletion.
"""
from __future__ import annotations

import re

CUSTOM_START = 90000
DOMAIN_FIX = r"^fix:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:"

# Explicit assignments keep codes stable across releases, installations and title edits.
TASKS = {
    "setup:website": (10001, "Add the primary website you want Seenmesh to monitor."),
    "setup:crawl": (10002, "Run a website audit to find pages and technical issues."),
    "business:closed_loop": (10003, "Make sure customers can discover, buy, use and get support for your product."),
    "setup:search_console": (10004, "Connect your site’s Search Console property to see searches and clicks."),
    "setup:analytics": (10005, "Connect your GA4 property to track visits and conversions."),
    "setup:competitors": (10006, "Choose the alternatives your customers compare you with."),
    "setup:keywords": (10007, "Start with phrases customers use to find your product."),
    "setup:prompts": (10008, "Use real buying questions to track when AI assistants recommend your brand."),
    "setup:ai_provider": (10009, "Configure a provider and choose a model for visibility checks."),
    "business:journey_gaps": (11001, "Publish the missing pages and link them from your footer."),
    "business:email_domain": (11002, "Replace the public email address with one on your own domain."),
    "business:email_missing": (11003, "Add a working email address to your contact page or footer."),
    "business:logo": (11004, "Show your logo in the site header and link it to your homepage."),
    "business:logo_schema": (11005, "Add a public logo URL to your Organization structured data."),
    "business:favicon": (11006, "Use a recognizable brand icon for browser tabs and search results."),
    "business:listings": (11007, "Choose relevant directories and claim or update your profiles."),
    "business:email_capture": (11008, "Offer visitors a useful reason to sign up for emails."),
    "business:google_business_profile": (11009, "If you serve customers in person, verify your business details on Google."),
    "strategy:content_hub": (20001, "Group related customer questions and link the best answers from one hub."),
    "strategy:qa_library": (20002, "Publish direct answers to common questions and have an expert review them."),
    "strategy:discovery": (20003, "Include key pages in your sitemap and link to them from related pages."),
    "strategy:paid_traffic": (20004, "Pick a platform that reaches your customers and set a test budget."),
    "fix:missing_title": (30001, "Give each affected page a unique title that describes its main topic."),
    "fix:missing_meta_description": (30002, "Summarize each page in one or two sentences that give readers a reason to click."),
    "fix:title_too_long": (30003, "Lead with the main topic and remove repeated wording."),
    "fix:meta_description_too_long": (30004, "Keep the main benefit and a clear next step within 155 characters."),
    "fix:missing_h1": (30005, "Add a visible H1 that describes the page."),
    "fix:heading_structure": (30006, "Nest headings in order, starting with H1."),
    "fix:duplicate_title": (30007, "Write a distinct title for each page in the group."),
    "fix:duplicate_description": (30008, "Describe what makes each page different."),
    "fix:broken_link": (30009, "Update broken links to point to working pages."),
    "fix:internal_redirect": (30010, "Link directly to the final destination."),
    "fix:slow_response": (30011, "Check server response times and cache slow pages where possible."),
    "fix:security_header": (30012, "Check which headers are missing and test policy changes before enforcing them."),
    "fix:site_brotli_support": (30013, "Enable Brotli on your server or CDN and check the response headers."),
    "fix:site_webp_support": (30014, "Serve modern image formats with a fallback for older browsers."),
    "fix:site_avif_support": (30015, "Offer AVIF to supported browsers and keep an image fallback."),
    "fix:site_ssl_protocol_unsafe": (30016, "Require TLS 1.2 or later on your server or CDN."),
    "fix:contact_channel": (30017, "Add a working phone, email or chat link where visitors need help."),
    "fix:whatsapp": (30018, "Add a chat link and test it on a phone."),
    "fix:structured_data": (30019, "Describe your business or product in JSON-LD and validate the markup."),
    "fix:open_graph": (30020, "Add the missing preview tags and check how the page looks when shared."),
    "fix:social_links": (30021, "Link to your official social profiles in the footer."),
    "fix:lighthouse": (30022, "Fix the largest performance issue on each affected page, then retest."),
    "fix:low_ctr": (30023, "Match page titles and descriptions to the searches with few clicks."),
    "fix:striking": (30024, "Improve the pages already close to the first page of search results."),
    "fix:ai_absent": (30025, "Answer questions where AI assistants repeatedly leave your brand out."),
    "fix:tracking": (30026, "Install analytics and verify that a test visit appears."),
    "fix:indexing_gap": (30027, "Check whether important pages are indexed and remove unintended blocks."),
    "fix:staging_leak": (30028, "Restrict access to staging sites and remove public links to them."),
    "fix:crawl_limit": (30029, "Check the crawl limit before increasing it for a larger audit."),
    "fix:crawl_gap": (30030, "Check missing pages for broken internal links or crawl restrictions."),
    "fix:hreflang": (30031, "Check that translated pages reference each other with matching language tags."),
    "fix:cannibalization": (30032, "Choose a main page for each competing search and clarify the others’ purpose."),
    "fix:branded_search": (30033, "Review what appears when customers search for your brand."),
    "fix:comparison_pages": (30034, "Explain how your product compares with alternatives customers consider."),
    "fix:robots_unreadable": (30035, "Make robots.txt reachable and check the response."),
    "fix:ai_crawlers_blocked": (30036, "Review which AI crawlers you want to allow before changing robots.txt."),
    "fix:keyword_gap": (30037, "Improve an existing page or create one for each uncovered search topic."),
    "fix:ai_third_party_citations": (30038, "Review the external pages AI cites and correct missing or outdated information."),
    "fix:competitor_ai_gain": (30039, "Compare recent answers to see where competitors gained visibility."),
    "fix:low_conversion": (30040, "Test the next step on pages with traffic but few conversions."),
    "fix:no_conversion_event": (30041, "Track a meaningful action and confirm a test conversion appears."),
    "routine:article": (40001, "Pick one customer question and publish a clear answer with examples."),
    "routine:video": (40002, "Demonstrate one useful outcome and finish with a next step."),
    "routine:community": (40003, "Answer relevant questions and disclose your connection to the brand."),
    "routine:backlinks": (40004, "Contact two relevant publishers with a useful resource they can cite."),
    "routine:competitors": (40005, "Review recent competitor changes and decide what needs a response."),
    "routine:refresh": (40006, "Update outdated content on pages that have lost clicks."),
    "routine:ai_check": (40007, "Compare new answers with the previous run for changes in mentions and citations."),
    "routine:reviews": (40008, "Invite two customers to share an honest review."),
    "routine:respond": (40009, "Review new mentions and reply where you can help."),
}


def task_template(key: str) -> tuple[int, str] | None:
    return TASKS.get(re.sub(DOMAIN_FIX, "fix:", key))


def plan_code(key: str, seq: int | None) -> int | None:
    template = task_template(key)
    if template:
        return template[0]
    # The brand sequence starts at 1 and includes deleted tasks. Gaps are intentional.
    return CUSTOM_START + seq - 1 if seq is not None else None
