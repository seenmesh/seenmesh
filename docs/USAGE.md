# Using Seenmesh

Start with the [installation guide](../README.md#quick-start). You can crawl a website with the bundled SiteOne Crawler before adding any paid services.

## Set up a brand

On **Brands**, select **Add**. Enter the name customers use, any aliases and the website you want to monitor. Aliases help Seenmesh recognize different names for the same brand in AI answers and mentions. Under **Settings → Brand**, you can upload a PNG, JPG or WebP logo up to 2 MB.

In **Competitors**, add names, aliases and websites for comparison. Add a pricing or feature page under **Watched pages** to see what changes between checks.

## Choose data sources

| Scope | Where to configure it | Examples |
| --- | --- | --- |
| Installation | **System settings → Data providers** | Test credentials, adjust crawl settings and set RSS article limits. |
| Installation | **System settings → AI models** | Choose models for analysis and chat, then select the sources for visibility checks. |
| Account | **Integrations → Website data sources** | Connect Google Search Console, Google Analytics 4 or Bing Webmaster Tools. |
| Brand | **Settings → Data sources → Website data sources** | Select the properties that belong to each website. |
| Brand | **Settings → Data sources → Brand monitoring** | Enter RSS or Atom URLs, one per line, and optionally enable Google News. |

Only installation administrators can change system settings. The [self-hosting guide](SELF_HOSTING.md#configuration) explains how to supply credentials. If a brand has no feed URLs and Google News is off, RSS monitoring skips that brand.

## Measure AI visibility

In **System settings → AI models**, use **Add source** under **AI visibility sources**. Choose whether to enable search for each model that supports it. Models use their default temperature. With `SERPAPI_API_KEY` configured, choose SerpApi and select Google AI Overview, Google AI Mode, Google Gemini or Bing Copilot. Add a row for each service you want to monitor and save.

In **GEO AI Visibility → Prompts**, add questions your customers ask. Set the topic, intent and locale. Start with one sample per prompt and source, the default. Increase this to as many as ten when you want to measure variation within a run.

For example, five active prompts sampled once on three sources produce 15 checks per run. Review the estimate in **Run jobs** before starting or scheduling a paid job. The number of billable provider requests can differ from the check count.

Review individual responses in **Answers** and cited pages in **Influencing sources**. **Visibility** shows four-week trends. Compare similar prompts, locales and sources over time. See the [measurement methodology](METHODOLOGY.md) for details.

- **Influencing sources** gives every cited site a type: your site, competitors, news and media, blogs and guides, reviews and directories, community, reference or other sites. Select a type to filter the table. Types come from site lists and URL patterns, so add a rival under **Competitors** to move it out of the other groups.
- **Searches AI ran before answering**, on the same page, lists the web searches an assistant made for your prompts in the latest run. Pages that rank for those searches are the ones it reads and cites. Use **Track keyword** to add one to your keywords. Only OpenAI web search and Gemini Google Search report their searches. Google AI Overview, AI Mode, the Gemini app and Copilot do not.
- **Brand perception** shows how answers describe you and each competitor: the sentiment, what each company is credited for and the objections raised. Select **Analyse answers** to have the writing model read the latest run. It uses one model call for every four answers and reads each answer once. You can also schedule it from **Run jobs**.
- **Prompts** marks each prompt as branded or non-branded and estimates demand from 1 to 5. Demand uses the monthly searches of the closest keyword among your tracked and ranked keywords. It is search demand, not a count of AI conversations, and a prompt with no close keyword has no score. **Visibility** reports the mention rate for branded and non-branded prompts separately.

## Run and schedule jobs

Open **Run jobs**. Checkboxes select jobs to run now. Clicking a frequency edits the schedule independently. Owners and administrators can set schedules for a brand or individual website.

- Choose weekdays from Monday through Sunday. Daily selects every day and weekly defaults to Monday.
- Choose **Run count** for evenly spaced repeats such as twice a day or five times per calendar month.
- Choose **Pause** to stop future runs and retain the selection. Review upcoming runs under **Jobs → Monitoring settings**.

Set a personal time zone under **Profile** or use the device default. This changes how you see timestamps across accounts. Existing schedules keep their own time zones. Weekday schedules follow local clock time in the schedule's zone. Monthly counts use UTC calendar months. A partial first month may have fewer runs. A single monthly run falls on the last day of a shorter month when needed. The scheduler skips missed runs after downtime or brand restoration.

## Investigate changes and track work

- **SEO Performance** shows crawl issues, search queries, page performance and crawl history. Check broken links, redirects and duplicate metadata, then run a new audit to confirm a fix.
- **Brand Monitoring** collects mentions from configured sources. Review the original discussion before acting on a sentiment or intent label.
- **Growth Plan** groups one-time fixes and recurring tasks. Open a task to see which results Seenmesh can verify automatically. For manual tasks, mark the work done and record a result note. Filter by **Only mine** or category, export to CSV, or review corrections in **Activity**.
- **Growth Plan** also suggests longer projects such as a topic hub or an expert-reviewed Q&A library. Refresh the plan after collecting search data. The AI analyst can refine open initiatives. Review any proposed topics and generated drafts before publishing.
- **Overview** includes landing page analytics and CSV import. Under **Scorecard**, use **Explain changes** to compare two snapshots. Review the inputs behind each score and compare changes with tasks completed on the same pages or keywords. Overlapping changes can make attribution uncertain.

## Use marketing tools inside tasks

Brand **Settings** has four pages: **Brand**, **Marketing profile**, **Data sources** and **Revenue model**. The weekly summary email option is on the **Brand** page.

Open **Settings → Marketing profile** as a brand owner or administrator, or follow task **#108**. **Draft with AI** reads your audited pages and fills the empty fields in one AI call. It leaves what you typed alone and saves nothing. Proof links are chosen only from your audited pages. Marketing goals, terms to avoid and the GA4 conversion event are suggestions, so edit them to match your own decisions and check that the event name exists in your GA4 property. **Suggest from website** fills the tagline, benefits and market without AI. Review the suggestions, add your audience, differentiators, evidence and exclusions, then choose **Approve and save**. Approving closes task #108. This profile belongs to one brand. Approved facts can be sent to the writing and analysis providers, so leave out personal or confidential data. Until a profile is approved, the submission kit uses your homepage heading and description.

Each tool opens inside the Growth Plan tasks it serves.

| Tool | Tasks |
| --- | --- |
| Directory listings and submission kit | #401 |
| Backlink and outreach tracker, outreach emails, campaign links | #400 |
| Structured data and internal links | #324, #325, #327 |
| Competitor profiles | #615, #706, #806 |
| Customer research | #207, #502, #503, #504, #707 |
| Conversion tracking and results | #802, #803, #804 |
| Launch checklist | #808 |
| Repeating search patterns | #623 |

**Growth Plan → Drafts** lists every draft for the brand and lets you write one outside a task.

- **#401** combines the submission kit, destination search and applications. The main list uses [Awesome Submitlist](https://github.com/alvinunreal/awesome-submitlist) and reviewed routes from the [Marketing Skills tracker](https://github.com/coreyhaines31/marketingskills/blob/main/skills/directory-submissions/references/submission-tracker-template.csv). The separate **Research only** filter contains unreviewed leads. Check prices, reciprocal link requirements and community rules at the destination. Both feeds refresh independently at startup when stale and on the monthly sync. A failed or incomplete sync preserves the previous data.
- **Track** saves an application. Add the actual submission date, cost, requirements and public URL. Profile verification and direct backlinks are separate. A citation or referring domain can suggest a site to investigate. It cannot establish that a profile is yours. The checker inspects the public HTML and reports link attributes.
- Many large directories refuse automated checks. When a check reports that the site blocks it, set the placement to **Published** and tick **I have claimed this profile**. The listing then shows **Confirmed by you** and leaves the #401 list. If a site that was verified earlier refuses a later check, the last confirmed result is kept.
- Each manual placement check uses one crawl URL. **Weekly checks** are off by default. Scheduled outcome jobs check up to three due placements per run, subject to the brand’s allowance. If a previously verified placement loses a link or disappears, look for an in-app notification. **Stop tracking** removes the private record and leaves the public site alone.
- **#400** lists link opportunities from sites that AI answers cite. Competitor websites are left out. **Mentions without a link** lists articles that name your brand on sites with no known backlink. Posts and videos are left out because they cannot carry an added link, so this list depends on news or RSS feeds in **Settings → Data sources**. Track a mention to check its page for a link.
- **Draft email** on either list prepares a short outreach email for that site. The writer receives the AI answers that cite the site, any mention of your brand there and your approved profile. Check the listed facts and add the recipient’s name, then send it from your own mailbox. Seenmesh does not send email.
- **Customer research** groups recent mentions about your brand and about competitors, plus search questions. Review the sources before adding claims to your profile. **Prepare resource** starts a downloadable resource draft in the same task. **Competitor profiles** shows watched pages and dated changes. A price seen in a change report may have changed again.
- Drafts use the configured writing model and normal drafting credits. Choose a comparison from **#615**, an AI question from **#705** or a page from **#804** to carry its evidence into the editor. Check sources, accept or reject suggested edits, then save. You can adapt approved drafts for social channels. Publishing and outreach are manual.
- **Structured data and internal links** uses the latest website audit. It lists only markup that is missing: Organization and WebSite on the homepage, breadcrumbs on inner pages, BlogPosting on articles, FAQPage on pages that present an FAQ and Product on a pricing page. The audit does not store prices, publication dates, authors or answers, so those suggestions name what to add before publishing. Check the JSON-LD draft against your visible content. Link suggestions use shared terms and sampled links from recently audited pages. Confirm search indexing separately.
- **#623** appears when at least three of your keywords or Search Console queries share fixed words and differ in one part, such as “crm for [audience]”. It proposes one page template per pattern and marks searches an existing page already covers. Give every page its own data or examples, publish a few first and expand only if they earn visits. Comparison and alternative searches stay with #615.
- **#808** creates a timeline for one launch per brand when you set a date. It runs from two weeks before release to two weeks after. Each step links to the task or page where the work is done. Changing the date moves the checklist. Clearing it removes that comparison and keeps the recorded publications.
- **Conversion tracking and results** checks the exact GA4 event saved in the marketing profile on demand. Complete one test and check the parameters in DebugView. The realtime count covers all users on the property. Historical conversions include all imported key events.

Record publication URLs and dates to compare the same number of days before and after a change. Each published placement and draft shows its own **Results since publication**. Results exclude publication day and allow three days for processing. The first comparison is available after ten days. Each side covers 7 to 28 days. Website pages use landing page data, external placements use the referring domain, and launches use the whole site. AI rates compare matching prompt, provider, model and locale groups across the brand. Check coverage and overlapping changes before drawing conclusions.

## Find a Growth Plan task by code

Use the **Code** column or search by title, code or category prefix. Both **#203** and **203** find the same task. Search for **3xx** to list website tasks. **#203** always means **Check your customer journey end to end**. A built-in task keeps its code across brands, even when it only applies to some of them. A fix affecting several websites can appear once per website with the same code. Each task has its own link, status and activity.

| Range | Category |
| --- | --- |
| 100–199 | Setup |
| 200–299 | Business |
| 300–399 | Website |
| 400–499 | Backlinks & listings |
| 500–599 | Social & community |
| 600–699 | Content |
| 700–799 | AI visibility |
| 800–899 | Analytics & growth |
| 900–999 | Custom |

Choose a category by the action you need to take. Connecting analytics is **103** (Setup), while diagnosing missing conversion events is **803** (Analytics & growth). Adding missing page titles is **316** (Website), while writing a helpful article is **621** (Content). Claiming a directory listing is **401** (Backlinks & listings), while responding to a mention is **503** (Social & community).

Website includes technical SEO. Tasks previously numbered **601–611** now use **316–326**, and **620** is now **327**. You can still search for an exact previous code in the plan, activity history, and brand chat. Category filters use the current codes.

Custom tasks share a code by type. **900** is manual, **901** is a one-off AI recommendation, **902** is an imported action and **999** is other. Deleting a task leaves its code in activity history.

**How to do it** follows the task description with the short steps. The verification status and next check come after the steps while a task is open, and first once it is done. Expand **Background and evidence** for the original instructions, supporting data and history. Setup tasks show only the short steps.

## Re-check a Growth Plan task

In **Check your customer journey end to end**, select **Re-check** under **Website coverage** to audit the primary website. Cloud charges normal crawl credits. If an audit is already queued or running, Seenmesh follows it without starting another. You can close the task while it runs. A successful audit updates the findings and timestamp. If the audit fails, is cancelled or finds no usable pages, the previous findings stay visible.

Missing pages appear first in **203**. Publish any that apply to your business and link them from the footer. **204** is retired. The copy icon copies findings, example URLs and reasons for missing pages. The five manual checks stay checked across audits and plan refreshes. Select **Mark done** when you finish your review.

**205** checks for a direct way to contact you on the homepage or a key page such as Contact, Support, About or Pricing. An email address, phone link or supported chat link is enough. A successful audit can close this task automatically. WhatsApp is optional. The old chat task **206** is retired. Older activity keeps its original code and links to the current task.

For other tasks, **Re-check** in **Results** checks completion criteria and tracked measurements using existing data. It does not start a crawl or call a paid provider. To collect new site data first, run **Website crawl & SEO audit** in **Run jobs**. Manual tasks still need your confirmation.

## Manage team access

Use **Team** to add people and assign Admin, Editor or Viewer access per brand. Account administrators can access all brands in the account. Brand admins can manage membership for their brand. Viewers have read-only access.

In-app notifications work without SMTP. Configure SMTP for email digests and failure alerts. To recover a brand within seven days, open **Brands → Recently deleted**. See [deletion and restoration](SELF_HOSTING.md#deleting-and-restoring-brands) for details about paused work and permanent removal.
