"""Permanent Growth Plan codes and the first action shown for each built-in task.

Keep retired entries. Never allocate from the set of tasks visible to one brand.
Activity preserves the task key even after deletion. UUIDs identify individual tasks.
"""
from __future__ import annotations

import re

from sqlalchemy import case, func

CUSTOM_CODES = {"manual": 900, "ai": 901, "legacy-action": 902}
OTHER_CODE = 999
DOMAIN_FIX = r"^fix:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:"

# Explicit assignments keep codes stable across releases, installations and title edits.
TASKS = {
    # 1xx · Setup
    "setup:website": (100, "Add the primary website you want Seenmesh to monitor."),
    "setup:crawl": (101, "Run a website audit to find pages and technical issues."),
    "setup:search_console": (102, "Connect your site’s Search Console property to see searches and clicks."),
    "setup:analytics": (103, "Connect your GA4 property to track visits and conversions."),
    "setup:competitors": (104, "Choose the alternatives your customers compare you with."),
    "setup:keywords": (105, "Start with phrases customers use to find your product."),
    "setup:prompts": (106, "Use real buying questions to track when AI assistants recommend your brand."),
    "setup:ai_provider": (107, "Configure a provider and choose a model for visibility checks."),
    # 2xx · Business
    "business:logo": (200, "Show your logo in the site header and link it to your homepage."),
    "business:email_domain": (201, "Replace the public email address with one on your own domain."),
    "business:email_missing": (202, "Add a working email address to your contact page or footer."),
    "business:closed_loop": (203, "Make sure customers can discover, buy, use and get support for your product."),
    # Retired codes 204 and 206 stay reserved for historical activity and links.
    "business:journey_gaps": (204, "Publish the missing pages and link them from your footer."),
    "fix:contact_channel": (205, "Publish an email address, phone link or chat link where customers can reach you."),
    "fix:whatsapp": (206, "Add a chat link and test it on a phone."),
    "business:email_capture": (207, "Offer visitors a useful reason to sign up for emails."),
    # 3xx · Website
    "fix:crawl_limit": (302, "Check the crawl limit before increasing it for a larger audit."),
    "fix:crawl_gap": (303, "Check missing pages for broken internal links or crawl restrictions."),
    "fix:robots_unreadable": (304, "Make robots.txt reachable and check the response."),
    "fix:staging_leak": (305, "Restrict access to staging sites and remove public links to them."),
    "fix:internal_redirect": (306, "Link directly to the final destination."),
    "fix:slow_response": (307, "Check server response times and cache slow pages where possible."),
    "fix:lighthouse": (308, "Fix the largest performance issue on each affected page, then retest."),
    "fix:broken_link": (309, "Update broken links to point to working pages."),
    "fix:security_header": (310, "Check which headers are missing and test policy changes before enforcing them."),
    "fix:site_ssl_protocol_unsafe": (311, "Require TLS 1.2 or later on your server or CDN."),
    "fix:site_brotli_support": (312, "Enable Brotli on your server or CDN and check the response headers."),
    "fix:site_webp_support": (313, "Serve modern image formats with a fallback for older browsers."),
    "fix:site_avif_support": (314, "Offer AVIF to supported browsers and keep an image fallback."),
    "business:favicon": (315, "Use a recognizable brand icon for browser tabs and search results."),
    # 4xx · Backlinks & listings
    "routine:backlinks": (400, "Contact two relevant publishers with a useful resource they can cite."),
    "business:listings": (401, "Choose relevant directories and claim or update your profiles."),
    "business:google_business_profile": (402, "If you serve customers in person, verify your business details on Google."),
    # 5xx · Social & community
    "fix:social_links": (500, "Link to your official social profiles in the footer."),
    "fix:open_graph": (501, "Add the missing preview tags and check how the page looks when shared."),
    "routine:community": (502, "Answer relevant questions and disclose your connection to the brand."),
    "routine:respond": (503, "Review new mentions and reply where you can help."),
    "routine:reviews": (504, "Invite two customers to share an honest review."),
    "routine:video": (505, "Demonstrate one useful outcome and finish with a next step."),
    # 6xx · Content & SEO
    "fix:missing_title": (601, "Give each affected page a unique title that describes its main topic."),
    "fix:missing_meta_description": (602, "Summarize each page in one or two sentences that give readers a reason to click."),
    "fix:title_too_long": (603, "Lead with the main topic and remove repeated wording."),
    "fix:meta_description_too_long": (604, "Keep the main benefit and a clear next step within 155 characters."),
    "fix:missing_h1": (605, "Add a visible H1 that describes the page."),
    "fix:heading_structure": (606, "Nest headings in order, starting with H1."),
    "fix:duplicate_title": (607, "Write a distinct title for each page in the group."),
    "fix:duplicate_description": (608, "Describe what makes each page different."),
    "fix:structured_data": (609, "Describe your business or product in JSON-LD and validate the markup."),
    "business:logo_schema": (610, "Add a public logo URL to your Organization structured data."),
    "fix:hreflang": (611, "Check that translated pages reference each other with matching language tags."),
    "fix:indexing_gap": (612, "Check whether important pages are indexed and remove unintended blocks."),
    "fix:cannibalization": (613, "Choose a main page for each competing search and clarify the others’ purpose."),
    "fix:branded_search": (614, "Review what appears when customers search for your brand."),
    "fix:comparison_pages": (615, "Explain how your product compares with alternatives customers consider."),
    "fix:keyword_gap": (616, "Improve an existing page or create one for each uncovered search topic."),
    "fix:low_ctr": (617, "Match page titles and descriptions to the searches with few clicks."),
    "fix:striking": (618, "Improve the pages already close to the first page of search results."),
    "strategy:content_hub": (619, "Group related customer questions and link the best answers from one hub."),
    "strategy:discovery": (620, "Include key pages in your sitemap and link to them from related pages."),
    "routine:article": (621, "Pick one customer question and publish a clear answer with examples."),
    "routine:refresh": (622, "Update outdated content on pages that have lost clicks."),
    # 7xx · AI visibility
    "routine:ai_check": (702, "Compare new answers with the previous run for changes in mentions and citations."),
    "fix:ai_absent": (703, "Answer questions where AI assistants repeatedly leave your brand out."),
    "fix:ai_crawlers_blocked": (704, "Review which AI crawlers you want to allow before changing robots.txt."),
    "fix:ai_third_party_citations": (705, "Review the external pages AI cites and correct missing or outdated information."),
    "fix:competitor_ai_gain": (706, "Compare recent answers to see where competitors gained visibility."),
    "strategy:qa_library": (707, "Publish direct answers to common questions and have an expert review them."),
    # 8xx · Analytics & growth
    "fix:tracking": (802, "Install analytics and verify that a test visit appears."),
    "fix:no_conversion_event": (803, "Track a meaningful action and confirm a test conversion appears."),
    "fix:low_conversion": (804, "Test the next step on pages with traffic but few conversions."),
    "routine:competitors": (806, "Review recent competitor changes and decide what needs a response."),
    "strategy:paid_traffic": (807, "Pick a platform that reaches your customers and set a test budget."),
}


def task_template(key: str) -> tuple[int, str] | None:
    return TASKS.get(re.sub(DOMAIN_FIX, "fix:", key))


def plan_code(key: str) -> int:
    template = task_template(key)
    if template:
        return template[0]
    return CUSTOM_CODES.get(key.partition(":")[0], OTHER_CODE)


def plan_code_expression(key):
    """SQL equivalent of plan_code for both live tasks and archived activity."""
    return case({name: value[0] for name, value in TASKS.items()},
                value=func.regexp_replace(key, DOMAIN_FIX, "fix:"),
                else_=case(CUSTOM_CODES, value=func.split_part(key, ":", 1), else_=OTHER_CODE))
