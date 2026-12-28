"""High-level growth initiatives, grounded in the brand's available records."""
import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from sqlalchemy import select

from app.intelligence import data as D
from app.models import Keyword, PageSnapshot
from app.services.marketing import brief

INITIATIVES = ("content_hub", "qa_library", "discovery")

# A word that introduces the changing part of a search, and what to call that part.
CONNECTORS = {"for": "audience", "near": "place", "in": "topic", "with": "feature", "without": "feature"}
# Comparison and alternative pages belong to the comparison task.
COMPARISON_WORDS = {"vs", "versus", "alternative", "alternatives", "compare", "compared", "comparison", "comparisons"}
STOPWORDS = set("a an the and or of to for in on at by with without near from as is are was be do does did can could should "
                "would will how what why who when where which that this these those it its my your our their i you we they me "
                "vs not no about into over under than then so if but".split())
# A page on the first two result pages already serves the search.
RANKING_POSITION = 20
# One fixed word is weak evidence of a template, so it must be a page type people search for by name.
PAGE_TYPES = set("integration integrations template templates example examples meaning definition checklist calculator "
                 "generator tutorial salary jobs statistics questions certification course courses api plugin extension "
                 "pricing".split())


def strategy_context(db, brand):
    domains = []
    for domain in D.primary_domains(db, brand.id):
        run = D.latest_crawl_run(db, domain.id)
        pages = db.scalars(select(PageSnapshot).where(
            PageSnapshot.crawl_run_id == run.id, PageSnapshot.content_type == "html"
        ).order_by(PageSnapshot.url).limit(40)).all() if run else []
        queries = D.gsc_query_page_rows(db, domain.id, 90, limit=12)
        domains.append({"id": str(domain.id), "hostname": domain.hostname, "base_url": domain.base_url,
                        "crawl_run_id": str(run.id) if run else None,
                        "crawl_finished_at": run.finished_at if run else None,
                        "html_pages": run.html_pages if run else None,
                        "sample_pages": [{"id": str(p.id), "url": p.url, "title": p.title,
                                          "robots_index": p.robots_index} for p in pages],
                        "search_topics": queries})
    return {"brand": {"id": str(brand.id), "brand": brand.brand_name, "description": brand.description,
                      "approved_profile": brief(brand)},
            "domains": domains,
            "target_keywords": [{"id": str(k.id), "text": k.text} for k in D.target_keywords(db, brand.id)[:12]],
            "evidence_tables": {"brand": "brands", "domains": "domains", "crawl_run_id": "crawl_runs",
                                "sample_pages": "page_snapshots", "search_topics.ids": "search_observations", "target_keywords": "keywords"},
            "limitations": "Page samples are not a complete inventory. No sitemap verification is available here. "
                            "A missing sample or missing search data does not prove a page or sitemap is absent. "
                            "Brand details and target keywords establish relevance, not measured demand or likely uplift."}


def drafts_from_context(context):
    from app.intelligence.playbook import Draft

    if not context["domains"]:
        return []
    brand = context["brand"]
    evidence = [{"table": "brands", "record_ids": [brand["id"]],
                 "summary": "Brand context; these are proposed initiatives, not verified site defects.",
                 "measurement_type": "declared"}]
    topics = []
    seen = set()
    for domain in context["domains"]:
        for q in domain["search_topics"]:
            if q["query"].casefold() in seen:
                continue
            seen.add(q["query"].casefold())
            topics.append({"topic": q["query"], "source": "Search Console", "reason": f"{q['impressions']} observed impressions; review the existing page before creating another.",
                           "page": q["page"]})
            evidence.append({"table": "search_observations", "record_ids": q["ids"],
                             "summary": f"Observed search demand for {q['query']}", "measurement_type": "first_party"})
    for keyword in context["target_keywords"]:
        if keyword["text"].casefold() not in seen:
            seen.add(keyword["text"].casefold())
            topics.append({"topic": keyword["text"], "source": "Target keyword", "reason": "Declared audience interest; validate demand before publishing."})
            evidence.append({"table": "keywords", "record_ids": [keyword["id"]], "summary": keyword["text"], "measurement_type": "declared"})
    common = {"evidence": evidence[:25], "confidence": .7 if any(d["search_topics"] for d in context["domains"]) else .45,
              "target_keywords": [t["topic"] for t in topics[:12]],
              "source": "strategy", "target_urls": []}
    return [
        Draft("strategy:content_hub", "strategy", "content", "Build or expand a useful blog and topic hub",
              f"Give {brand['brand']} a structured library that answers customer problems and leads readers to the product. "
              "Start with the observed queries or target topics below; this is a proposed growth program, not a claim that the site lacks a blog.",
              ["Week 1: inventory existing articles and group customer questions into 2–3 relevant themes. Reuse or improve existing pages where the intent is already covered.",
               "Weeks 2–3: pilot one topic hub and 3–5 supporting articles with original examples, expert review, clear authorship and a relevant next step.",
               "Link the hub, articles and relevant product pages together. Add a useful navigation entry so readers and crawlers can reach them.",
               "After 4–8 weeks: compare impressions, clicks, engaged visits and conversions for the pilot pages; expand topics that help users. Use the weekly article routine for ongoing publishing."],
              impact=80, effort=4, suggestions={"topics": topics[:12],
              "success_criteria": ["One reviewed topic hub and 3–5 useful supporting articles are live, reachable and connected to a relevant product journey."],
              "measurement": "Add each pilot to Growth Plan with its published URL and mark it done when it goes live. Review its search and analytics measurements on the task after 4–8 weeks."}, **common),
        Draft("strategy:qa_library", "strategy", "ai_visibility", "Build or improve an expert-reviewed Q&A library",
              "Clear, accurate answers can serve visitors and give search and AI systems useful material to reference. "
              "Prioritize questions customers actually ask; adding Q&A pages does not guarantee AI citations.",
              ["Choose 10 real customer questions from search queries, support conversations and tracked AI prompts. Check existing answers before adding pages.",
               "Pilot 5 substantial answers: state the question, give a direct answer, then examples, limitations and sources. Add an expert reviewer and an accurate review date.",
               "Use a dedicated page only when the answer warrants it; group short related answers on a useful guide. Avoid near-duplicate or thin pages at scale.",
               "Keep answers accessible as page text, link them from relevant hubs, and verify indexing and crawler access. Use structured data only when applicable and consistent with visible content.",
               "Measure search clicks, useful visits, conversions and repeated AI prompt citations over 4–8 weeks. Improve answers based on what users still need."],
              impact=75, effort=4, suggestions={"topics": topics[:12],
              "success_criteria": ["Five reviewed answers address distinct customer needs, cite reliable sources and link to related guides and relevant product pages."],
              "measurement": "Compare the same tracked prompts across repeated AI visibility runs; also monitor answer-page traffic and conversions. FAQ markup is not an AI ranking shortcut."}, **common),
        Draft("strategy:discovery", "strategy", "website", "Make content discoverable with sitemaps and internal links",
              "Give crawlers a path to each public page. Search impressions alone do not establish sitemap coverage.",
              ["Audit the current XML sitemap, robots.txt references and Search Console sitemap status before making changes.",
               "Create or update the sitemap automatically from public, canonical, indexable URLs returning HTTP 200. Exclude redirects, duplicates, private pages and development hosts; use accurate lastmod dates.",
               "Reference the sitemap in robots.txt and submit it in Search Console. Check processing errors and inspect representative new pages; sitemap submission does not guarantee indexing.",
               "Link every important article and answer from a relevant hub or navigation path. Verify canonical, noindex and crawler-access settings for a sample of pages.",
               "Recheck after each content release. Compare intended sitemap URLs, crawl-discovered pages and Search Console indexing observations; fix unexplained gaps."],
              impact=70, effort=3, suggestions={
              "success_criteria": ["Robots.txt references a valid sitemap covering indexable pages linked from the homepage."],
              "measurement": "The website audit checks sitemap coverage and internal links. Check Google indexing separately in Search Console."}, **common),
        Draft("strategy:paid_traffic", "strategy", "general", "Paid traffic platforms (optional)",
              "Explore ways to reach your audience with ads. Browsing is free. If you run ads, you set a budget and pay the platform directly.",
              ["Choose a platform that fits your audience and campaign goal.",
               "Note your choice, or select “Not relevant” if you don’t plan to run ads."],
              impact=40, effort=1, confidence=.35, source="strategy", suggestions={
              "success_criteria": ["You’ve decided whether to try paid traffic. No purchase is required."],
              "measurement": "If you run a test, compare the cost per signup or sale with your target."}),
        Draft("strategy:launch", "strategy", "general", "Product launch checklist (optional)",
              "Plan the two weeks before and after a release in one place. Setting a date creates the checklist. "
              "No jobs, posts or messages are scheduled.",
              ["Set a launch date to create the checklist.",
               "Work through each step, or select “Not relevant” if you have no launch planned."],
              impact=40, effort=1, confidence=.35, source="strategy", suggestions={
              "success_criteria": ["You’ve worked through the checklist for a dated launch, or decided to skip it."],
              "measurement": "After the launch, compare visits, signups and AI citations for the weeks before and after the date."}),
    ]


def _tokens(text):
    return re.findall(r"[^\W_]+(?:[.'’+#-][^\W_]+)*[+#]*", (text or "").casefold())


def _singular(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def find_page_sets(phrases, pages=(), skip=(), limit=5, shown=12):
    """Group searches that share fixed words and differ in one part. No request or model call is made.

    `phrases` holds (text, impressions or None) with an optional third value: the path of a page that already
    ranks for the search. `pages` holds (path, normalized title and H1). `skip` lists brand and competitor names.
    A set needs three searches that no page already covers.
    """
    skip = [re.sub(r"[\W_]+", "", name.casefold()) for name in skip if name]
    best = {}
    for text, impressions, *ranking in phrases:
        words = _tokens(text)
        if not 2 <= len(words) <= 8 or COMPARISON_WORDS & set(words) or any(n and n in "".join(words) for n in skip):
            continue
        key = tuple(_singular(w) for w in words)
        if key not in best or (impressions or 0) > (best[key][1] or 0):
            best[key] = (" ".join(words), impressions, words, ranking[0] if ranking else None)

    def varies(part):
        return (part[0] not in STOPWORDS and part[-1] not in STOPWORDS and not CONNECTORS.keys() & set(part)
                and not all(w.isdigit() for w in part))

    groups = defaultdict(dict)
    for key, (text, impressions, words, ranking) in best.items():
        size = len(words)
        for i in range(2, size):        # fixed words, a connector, then the part that changes
            part = words[i:]
            if (words[i - 1] in CONNECTORS and len(part) <= 3 and varies(part)
                    and any(w not in STOPWORDS for w in words[:i - 1])):
                groups[("after", key[:i])][key[i:]] = (text, impressions, words, part, ranking)
        for j in range(1, min(3, size - 1) + 1):        # the part that changes, then fixed words
            part, fixed = words[:j], words[j:]
            if fixed[0] in STOPWORDS or not varies(part) or (len(fixed) == 1 and (j > 2 or fixed[0] not in PAGE_TYPES)):
                continue
            groups[("before", key[j:])][key[:j]] = (text, impressions, words, part, ranking)

    # A wording that only adds or drops words describes the same page type: "ai search for" and "ai search visibility for".
    # Join those, largest group first, so a pattern is not missed because each wording has too few searches. A swapped
    # word is a different product ("email hosting software for", "email marketing software for") and never joins.
    joined = []
    for (side, fixed), members in sorted(groups.items(), key=lambda g: (-len(g[1]), g[0])):
        if side != "after":
            continue
        head = set(fixed[:-1]) - STOPWORDS
        home = next((j for j in joined if j[0][-1] == fixed[-1] and len(head & j[1]) >= 2
                     and (head <= j[1] or j[1] <= head)), None)
        if home:
            for part, member in members.items():
                home[2].setdefault(part, member)
        else:
            joined.append((fixed, head, dict(members)))
    groups = {key: members for key, members in groups.items() if key[0] == "before"}
    groups.update({("after", fixed): members for fixed, _, members in joined})

    ranked = []
    for (side, fixed), members in groups.items():
        need = 5 if len(fixed) == 1 else 3
        if len(members) < need:
            continue
        # When most members share the word next to the fixed part, the longer pattern is the real one.
        edge = Counter(m[3][0] if side == "after" else m[3][-1] for m in members.values() if len(m[3]) > 1)
        if edge and edge.most_common(1)[0][1] * 2 > len(members):
            continue
        ranked.append((-len(members), -sum(m[1] or 0 for m in members.values()), -len(fixed), side, fixed, members, need))
    ranked.sort(key=lambda row: row[:5])

    used, found = set(), []
    for *_, side, fixed, members, need in ranked:
        free = [m for m in members.values() if m[0] not in used]
        if len(free) < need:
            continue
        rows = [{"keyword": text, "impressions": impressions,
                 "covered_by": ranking or next((path for path, heading in pages if f" {text} " in f" {heading} "), None)}
                for text, impressions, _, _, ranking in free]
        if sum(not row["covered_by"] for row in rows) < 3:
            continue
        used.update(m[0] for m in free)
        # Show the fixed words the way most members spell them.
        spellings = Counter(tuple(m[2][:len(m[2]) - len(m[3])] if side == "after" else m[2][len(m[2]) - len(fixed):]) for m in free)
        words = list(max(spellings, key=lambda spelling: (spellings[spelling], spelling)))
        if side == "after":
            name = CONNECTORS[words[-1]]
            pattern = f"{' '.join(words)} [{name}]"
            path = f"/{_slug(' '.join(words[:-1]))}/{words[-1]}-[{name}]"
        else:
            pattern = f"[topic] {' '.join(words)}"
            path = f"/{_slug(' '.join(words))}/[topic]"
        rows.sort(key=lambda row: (bool(row["covered_by"]), -(row["impressions"] or 0), row["keyword"]))
        found.append({"pattern": pattern, "url_pattern": path, "count": len(rows), "keywords": rows[:shown]})
    found.sort(key=lambda s: (-s["count"], -sum(k["impressions"] or 0 for k in s["keywords"]), s["pattern"]))
    return found[:limit]


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-") or "pages"


def page_set_items(db, brand):
    """Propose one page template per repeating pattern in the brand's keywords and Search Console queries."""
    from app.intelligence.playbook import Draft

    domains = D.primary_domains(db, brand.id)
    if not domains:
        return []
    demand, pages, ranking = {}, [], {}
    for domain in domains:
        # Rows arrive with the most impressions first, so the first page seen for a search is its main page.
        for row in D.gsc_query_page_rows(db, domain.id, 90, 1, 5000):
            query = row["query"]
            if query not in demand and 0 < row["position"] <= RANKING_POSITION:
                ranking[query] = urlsplit(row["page"]).path or "/"
            demand[query] = (demand.get(query) or 0) + row["impressions"]
        run = D.latest_crawl_run(db, domain.id)
        for page in (D.html_pages(db, run.id) if run else []):
            pages.append((page.path, " ".join(_tokens(f"{page.title or ''} {page.h1 or ''}"))))
    measured = bool(demand)
    for text in db.scalars(select(Keyword.text).where(Keyword.brand_id == brand.id)):
        demand.setdefault(text, None)
    names = [brand.brand_name, *(brand.brand_aliases or []), *(c.name for c in D.competitors(db, brand.id))]
    sets = find_page_sets(((text, seen, ranking.get(text)) for text, seen in demand.items()), pages, names)
    if not sets:
        return []
    total = sum(s["count"] for s in sets)
    open_keywords = [k["keyword"] for s in sets for k in s["keywords"] if not k["covered_by"]]
    one = len(sets) == 1
    return [Draft(
        "strategy:page_sets", "strategy", "content",
        f"{len(sets)} repeating search pattern{'' if one else 's'} could share a page template",
        f"{total} of your keywords and searches follow {'a pattern' if one else 'patterns'} where only one part changes. "
        "One template can give each search its own page. Pages that differ only by the swapped word are thin, "
        "so this is a proposal to review, not a list to publish as is.",
        ["Pick one pattern below. Skip any search an existing page already answers.",
         "Plan one template, then give every page something only it has: its own data, examples, screenshots or quotes. "
         "A swapped word is not enough.",
         "Publish 3–5 pages first. Link them from a hub page and from related pages.",
         "After 4–8 weeks, check impressions and clicks for each page. Expand the set only if the first pages earn "
         "visits. Merge or remove near-duplicates."],
        impact=min(80, 45 + 2 * total), effort=4, confidence=.6 if measured else .4, source="strategy",
        suggestions={"page_sets": sets,
                     "success_criteria": ["Three to five pages from one pattern are live, each with unique content, and linked from a hub page."],
                     "measurement": "Compare impressions and clicks for the new pages in Search Console after 4–8 weeks. "
                                    "Do not publish more pages from a pattern that earns none."},
        evidence=[{"table": "search_observations" if measured else "keywords", "record_ids": [],
                   "summary": f"{total} keyword(s) and search(es) in {len(sets)} repeating pattern(s)",
                   "measurement_type": "first_party" if measured else "declared"}],
        target_keywords=open_keywords[:50])]


def strategy_items(db, brand):
    return drafts_from_context(strategy_context(db, brand)) + page_set_items(db, brand)
