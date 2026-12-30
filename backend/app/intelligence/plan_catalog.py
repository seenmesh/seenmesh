"""Permanent Growth Plan codes and the first action shown for each built-in task.

Keep retired entries. Never allocate from the set of tasks visible to one brand.
Activity preserves the task key even after deletion. UUIDs identify individual tasks.
"""
from __future__ import annotations

import re
from typing import NamedTuple

from sqlalchemy import case, func

CUSTOM_CODES = {"manual": 900, "ai": 901, "legacy-action": 902}
OTHER_CODE = 999
DOMAIN_FIX = r"^fix:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:"


class TaskTemplate(NamedTuple):
    code: int
    title: str
    summary: str
    steps: tuple[str, ...] = ()
    previous_code: int | None = None


# Explicit assignments keep codes stable across releases, installations and title edits.
TASKS = {
    # 1xx · Setup
    "setup:website": TaskTemplate(100, "Add your website",
        "Choose the primary site to monitor.",
        ("Open Settings → Websites.", "Add your domain as the primary website.")),
    "setup:crawl": TaskTemplate(101, "Run your first website audit",
        "Check for broken links, missing titles and other issues.",
        ("Open SEO Performance → Website audit.", "Run the audit and review the findings.")),
    "setup:search_console": TaskTemplate(102, "Connect Google Search Console",
        "See which searches bring people to your site.",
        ("Open Integrations → Website data sources.", "Connect Google Search Console and choose your property.", "Sync your search data.")),
    "setup:analytics": TaskTemplate(103, "Connect Google Analytics 4",
        "Track visits and conversions by page.",
        ("Open Integrations → Website data sources.", "Connect Google Analytics and choose your GA4 property.", "Sync your analytics data.")),
    "setup:competitors": TaskTemplate(104, "Add at least 3 competitors",
        "Choose brands your customers compare with yours.",
        ("Open Competitors and add each brand.", "Include its website and any other names it uses.")),
    "setup:keywords": TaskTemplate(105, "Add at least 10 target keywords",
        "Use phrases customers search for when looking for your product.",
        ("Open Settings → Target keywords.", "Add relevant phrases from your search data.")),
    "setup:prompts": TaskTemplate(106, "Add at least 10 AI prompts",
        "Track the buying questions customers ask AI assistants.",
        ("Open GEO AI Visibility → Prompts.", "Add questions about products, alternatives and comparisons.")),
    "setup:ai_provider": TaskTemplate(107, "Connect an AI provider",
        "Ask an administrator to set up models for analysis and visibility.",
        ("Connect a provider in Data providers.", "Choose the models in AI models.")),
    "setup:marketing_profile": TaskTemplate(108, "Complete your marketing profile",
        "Approve the facts used in drafts, chat, analysis and directory listings.",
        ("Open Settings → Marketing profile.", "Review the suggested fields, add your audience and proof, then approve.")),
    # 2xx · Business
    "business:logo": TaskTemplate(200, "Add your logo",
        "Link the logo in your site header to the homepage.",
        ("Use your brand name as the image’s alt text.", "Check that the logo works on mobile.")),
    "business:email_domain": TaskTemplate(201, "Use a business email address",
        "Replace your public email with an address on your domain.",
        ("Create a mailbox or alias on your domain.", "Update your contact page and footer.", "Send a test email.")),
    "business:email_missing": TaskTemplate(202, "Publish a contact email",
        "Give customers an email address they can reach.",
        ("Add a working email link to your contact page or footer.", "Test the link and check the inbox.")),
    "business:closed_loop": TaskTemplate(203, "Check your customer journey end to end",
        "Make sure customers can discover, buy, use and get support for your product."),
    # Retired codes 204 and 206 stay reserved for historical activity and links.
    "business:journey_gaps": TaskTemplate(204, "Add missing pages",
        "Publish the missing pages and link them from your footer."),
    "fix:contact_channel": TaskTemplate(205, "Offer a direct way to contact you",
        "Give customers an email address, phone link or chat link.",
        ("Add one contact method to your homepage or contact page.", "Test it and run a website audit.")),
    "fix:whatsapp": TaskTemplate(206, "Add a chat link",
        "Add a chat link and test it on a phone."),
    "business:email_capture": TaskTemplate(207, "Add an email signup form",
        "Offer a guide, checklist or newsletter in return for an email address.",
        ("Add an email field and signup button to your homepage.", "Sign up to test the welcome email.")),
    # 3xx · Website
    "fix:crawl_limit": TaskTemplate(302, "Review the crawl limit",
        "Check whether the audit stopped before reaching important pages.",
        ("Compare the URL limit with your site size.", "Adjust the limit if needed and rerun the audit.")),
    "fix:crawl_gap": TaskTemplate(303, "Check pages the crawler missed",
        "Find out why pages in search results were missing from the audit.",
        ("Check internal links and crawl restrictions.", "Link to any public pages the crawler missed.")),
    "fix:robots_unreadable": TaskTemplate(304, "Fix access to robots.txt",
        "Make sure crawlers can read your site’s rules.",
        ("Open /robots.txt and check for a successful response.", "Serve the file as plain text and rerun the audit.")),
    "fix:staging_leak": TaskTemplate(305, "Protect staging sites",
        "Keep test sites out of public search results.",
        ("Restrict access to nonpublic sites.", "Remove public links to test pages.")),
    "fix:internal_redirect": TaskTemplate(306, "Update redirected links",
        "Link directly to the final destination.",
        ("Follow each redirect to its final URL.", "Update the internal link and test it.")),
    "fix:slow_response": TaskTemplate(307, "Reduce server response times",
        "Prioritize pages taking over 1.5 seconds to respond.",
        ("Check slow queries and cache repeated requests.", "Measure response times again.")),
    "fix:lighthouse": TaskTemplate(308, "Improve Lighthouse performance",
        "Fix the largest slowdown on each affected page.",
        ("Review the top failing Lighthouse checks.", "Make one change and retest on the same device type.")),
    "fix:broken_link": TaskTemplate(309, "Fix broken links",
        "Point visitors to working pages.",
        ("Repair or replace the broken destination.", "Update the source link and test it.")),
    "fix:security_header": TaskTemplate(310, "Add missing security headers",
        "Check which headers are absent before changing your site’s policy.",
        ("Review response headers on the affected pages.", "Test policy changes before enforcing them.", "Rerun the audit.")),
    "fix:site_ssl_protocol_unsafe": TaskTemplate(311, "Disable outdated TLS versions",
        "Require TLS 1.2 or later on your server or CDN.",
        ("Check which protocols the site accepts.", "Disable TLS 1.0 and 1.1 and retest.")),
    "fix:site_brotli_support": TaskTemplate(312, "Check Brotli compression",
        "Compress text assets for browsers that support Brotli.",
        ("Check the encoding on HTML, CSS and JavaScript responses.", "Enable Brotli on your server or CDN if needed.")),
    "fix:site_webp_support": TaskTemplate(313, "Serve WebP images",
        "Reduce image downloads while keeping a fallback.",
        ("Convert large images to WebP.", "Check image quality and the fallback format.")),
    "fix:site_avif_support": TaskTemplate(314, "Serve AVIF images",
        "Offer smaller images to browsers that support AVIF.",
        ("Convert large images and keep a fallback format.", "Compare file size and quality on the page.")),
    "business:favicon": TaskTemplate(315, "Add a favicon",
        "Use a recognizable brand icon for tabs and search results.",
        ("Link the icon in your page template.", "Check it in a new browser tab.")),
    "fix:missing_title": TaskTemplate(316, "Add missing page titles",
        "Give each page a unique title that describes its topic.",
        ("Lead with the main search phrase.", "Check the published title in the page source."), previous_code=601),
    "fix:missing_meta_description": TaskTemplate(317, "Add missing meta descriptions",
        "Give readers a reason to click each search result.",
        ("Summarize each page in one or two sentences.", "Check that each description is unique."), previous_code=602),
    "fix:title_too_long": TaskTemplate(318, "Shorten page titles",
        "Keep the main topic within 60 characters.",
        ("Move the key phrase to the start.", "Remove repeated words or unnecessary branding."), previous_code=603),
    "fix:meta_description_too_long": TaskTemplate(319, "Shorten meta descriptions",
        "Keep the benefit and next step within 155 characters.",
        ("Cut filler and repeated phrases.", "Check the final length on each page."), previous_code=604),
    "fix:missing_h1": TaskTemplate(320, "Add missing H1 headings",
        "Show the main topic at the top of each page.",
        ("Write a clear heading for each affected page.", "Mark it as the page’s H1."), previous_code=605),
    "fix:heading_structure": TaskTemplate(321, "Fix heading order",
        "Use headings that reflect the page structure.",
        ("Start with H1, then use H2 for sections.", "Use H3 for subsections without skipping levels."), previous_code=606),
    "fix:duplicate_title": TaskTemplate(322, "Fix duplicate page titles",
        "Highlight what makes each page different.",
        ("Compare pages that share a title.", "Write a unique title for each one."), previous_code=607),
    "fix:duplicate_description": TaskTemplate(323, "Fix duplicate meta descriptions",
        "Describe the specific value of each page.",
        ("Compare pages with identical descriptions.", "Rewrite each description for its own audience."), previous_code=608),
    "fix:structured_data": TaskTemplate(324, "Add structured data",
        "Describe your business or product in JSON-LD.",
        ("Add the relevant markup to the page template.", "Validate the published page for errors."), previous_code=609),
    "business:logo_schema": TaskTemplate(325, "Add your logo to structured data",
        "Include a public image URL in your Organization markup.",
        ("Use a stable URL for your logo.", "Add the logo field and validate the markup."), previous_code=610),
    "fix:hreflang": TaskTemplate(326, "Link translated pages with hreflang",
        "Help search engines show the right language version.",
        ("Add alternate links for each language, including the current one.", "Check that translated pages link back."), previous_code=611),
    "strategy:discovery": TaskTemplate(327, "Help crawlers find your content",
        "Include important pages in your sitemap and internal links.",
        ("Check the sitemap for missing or outdated URLs.", "Link to each page from related content."), previous_code=620),
    # 4xx · Backlinks & listings
    "routine:backlinks": TaskTemplate(400, "Earn two relevant backlinks",
        "Offer publishers a useful resource they can cite.",
        ("Choose two sites your audience reads.", "Send each editor a relevant resource and its URL.")),
    "business:listings": TaskTemplate(401, "Claim your directory listings",
        "Update your profiles where customers compare brands.",
        ("Choose relevant directories.", "Claim each profile and verify your name, logo and website.")),
    "business:google_business_profile": TaskTemplate(402, "Claim your Google Business Profile",
        "Verify your details if you serve customers in person.",
        ("Find or create your profile at business.google.com.", "Check your hours, service area and contact details.")),
    # 5xx · Social & community
    "fix:social_links": TaskTemplate(500, "Link your social profiles",
        "Help customers find your official accounts.",
        ("Add profile links to your footer.", "Check that each link opens the correct account.")),
    "fix:open_graph": TaskTemplate(501, "Fix link previews",
        "Set the title, description and image people see when sharing a page.",
        ("Add the missing Open Graph tags to your template.", "Preview a shared link and check the image.")),
    "routine:community": TaskTemplate(502, "Join three relevant conversations",
        "Answer customer questions and disclose your connection to the brand.",
        ("Find three discussions where you can help.", "Give a direct answer and link only when useful.")),
    "routine:respond": TaskTemplate(503, "Reply to brand mentions",
        "Respond where you can answer a question or resolve a problem.",
        ("Open Brand Monitoring and review new mentions.", "Reply to the most useful conversations first.")),
    "routine:reviews": TaskTemplate(504, "Request two customer reviews",
        "Invite two customers to share honest feedback.",
        ("Send a personal request with a direct review link.", "Thank each customer for their feedback.")),
    "routine:video": TaskTemplate(505, "Record a short video",
        "Show one useful result in 60–90 seconds.",
        ("Demonstrate how to solve one customer problem.", "End with a next step and publish the video.")),
    # 6xx · Content
    "fix:indexing_gap": TaskTemplate(612, "Check pages with no search clicks",
        "Find out if important pages are indexed.",
        ("Inspect the URLs in Google Search Console.", "Remove unintended blocks and link to missing pages.")),
    "fix:cannibalization": TaskTemplate(613, "Resolve competing search pages",
        "Choose a main page for each shared search term.",
        ("Compare the pages ranking for the same query.", "Merge overlapping content or give each page a distinct purpose.")),
    "fix:branded_search": TaskTemplate(614, "Improve branded search results",
        "Check what customers see when searching for your brand.",
        ("Review your homepage title and brand details.", "Check which page ranks for your name.")),
    "fix:comparison_pages": TaskTemplate(615, "Create comparison pages",
        "Explain how your product differs from the alternatives.",
        ("Compare features, pricing and who each product suits.", "Link each comparison from a related page.")),
    "fix:keyword_gap": TaskTemplate(616, "Cover missing keyword topics",
        "Give each important search topic a relevant page.",
        ("Match uncovered phrases to existing pages.", "Expand those pages or create a new one.")),
    "fix:low_ctr": TaskTemplate(617, "Improve search click-through rates",
        "Match titles and descriptions to searches that get few clicks.",
        ("Review high-impression searches with low click rates.", "Rewrite the title and description to answer the query.")),
    "fix:striking": TaskTemplate(618, "Improve rankings near page one",
        "Focus on searches where your page is close to the top results.",
        ("Answer the search question more directly.", "Add relevant internal links to the page.")),
    "strategy:content_hub": TaskTemplate(619, "Build a topic hub",
        "Connect answers to related customer questions in one place.",
        ("Group your articles by topic and identify gaps.", "Publish missing answers and link them from the hub.")),
    "routine:article": TaskTemplate(621, "Publish a helpful article",
        "Answer one customer question with a concrete example.",
        ("Choose a topic and lead with the answer.", "Add an example and link to the next step.")),
    "routine:refresh": TaskTemplate(622, "Refresh pages losing clicks",
        "Update content that has lost search traffic.",
        ("Check the search terms and update outdated facts.", "Review the title and republish the page.")),
    "strategy:page_sets": TaskTemplate(623, "Create pages for repeated search patterns",
        "Answer searches that differ by one word with one page template.",
        ("Pick one pattern and plan a shared page template.", "Give every page its own data or examples before publishing.")),
    # 7xx · AI visibility
    "routine:ai_check": TaskTemplate(702, "Review AI visibility changes",
        "Compare recent brand mentions and citations with the prior run.",
        ("Run active prompts in GEO AI Visibility.", "Review changes in answers and sources.")),
    "fix:ai_absent": TaskTemplate(703, "Address missed AI mentions",
        "Answer questions where AI assistants repeatedly omit your brand.",
        ("Review the prompts and the sources AI cites.", "Publish a clear answer backed by evidence.")),
    "fix:ai_crawlers_blocked": TaskTemplate(704, "Review AI crawler access",
        "Check which AI search and answer crawlers your site blocks.",
        ("Review robots.txt and keep intentional restrictions.", "Allow only the crawlers you want and rerun the audit.")),
    "fix:ai_third_party_citations": TaskTemplate(705, "Review third-party AI citations",
        "Check sources AI cites about your brand for gaps or errors.",
        ("Read the cited pages and flag inaccurate claims.", "Publish supporting facts on your site and request corrections.")),
    "fix:competitor_ai_gain": TaskTemplate(706, "Investigate competitor gains in AI",
        "Find where competitors gained mentions and which sources helped.",
        ("Compare answers for the affected prompts.", "Update your content to cover missing facts.")),
    "strategy:qa_library": TaskTemplate(707, "Build an expert-reviewed Q&A library",
        "Publish clear answers to common customer questions.",
        ("Choose real questions from support and search data.", "Have an expert review the answers before publishing.")),
    # 8xx · Analytics & growth
    "fix:tracking": TaskTemplate(802, "Set up website analytics",
        "Make sure visits and key actions are recorded.",
        ("Install analytics on each page template.", "Confirm a test visit appears in your reports.")),
    "fix:no_conversion_event": TaskTemplate(803, "Track a conversion event",
        "Measure a meaningful action such as a purchase or signup.",
        ("Mark the action as a conversion in your analytics tool.", "Complete a test conversion, wait a minute and press Re-check.")),
    "fix:low_conversion": TaskTemplate(804, "Improve low-converting pages",
        "Make the next step clear on pages that get visits but few conversions.",
        ("Check that the offer matches what visitors expect.", "Test the main button and the steps that follow.")),
    "routine:competitors": TaskTemplate(806, "Review competitor changes",
        "Decide which competitor updates need a response.",
        ("Check recent page changes and AI mention rates.", "Record any change that affects your positioning.")),
    "strategy:paid_traffic": TaskTemplate(807, "Explore paid traffic options",
        "Choose a platform that reaches your audience and set a test budget.",
        ("Compare platforms by audience and goal.", "Record your choice or skip this optional task.")),
    "strategy:launch": TaskTemplate(808, "Plan a product launch",
        "Prepare the two weeks before and after a release.",
        ("Set a launch date to create the checklist.", "Work through each step, or skip this optional task.")),
}


# Retired codes remain exact search aliases. Category prefixes only use current codes.
CODE_ALIASES = {task.previous_code: task.code for task in TASKS.values() if task.previous_code is not None}


def task_template(key: str) -> TaskTemplate | None:
    return TASKS.get(re.sub(DOMAIN_FIX, "fix:", key))


def plan_code(key: str) -> int:
    template = task_template(key)
    if template:
        return template.code
    return CUSTOM_CODES.get(key.partition(":")[0], OTHER_CODE)


def plan_code_expression(key):
    """SQL equivalent of plan_code for both live tasks and archived activity."""
    return case({name: value.code for name, value in TASKS.items()},
                value=func.regexp_replace(key, DOMAIN_FIX, "fix:"),
                else_=case(CUSTOM_CODES, value=func.split_part(key, ":", 1), else_=OTHER_CODE))
