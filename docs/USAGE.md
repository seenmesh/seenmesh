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
| Brand | **Settings → Website data sources** | Select the properties that belong to each website. |
| Brand | **Settings → Brand monitoring** | Enter RSS or Atom URLs, one per line, and optionally enable Google News. |

Only installation administrators can change system settings. The [self-hosting guide](SELF_HOSTING.md#configuration) explains how to supply credentials. If a brand has no feed URLs and Google News is off, RSS monitoring skips that brand.

## Measure AI visibility

In **System settings → AI models**, use **Add source** under **AI visibility sources**. Choose whether to enable search for each model that supports it. Models use their default temperature. With `SERPAPI_API_KEY` configured, choose SerpApi and select Google AI Overview, Google AI Mode, Google Gemini or Bing Copilot. Add a row for each service you want to monitor and save.

In **GEO AI Visibility → Prompts**, add questions your customers ask. Set the topic, intent and locale. Start with one sample per prompt and source, the default. Increase this to as many as ten when you want to measure variation within a run.

For example, five active prompts sampled once on three sources produce 15 checks per run. Review the estimate in **Run jobs** before starting or scheduling a paid job. The number of billable provider requests can differ from the check count.

Review individual responses in **Answers** and cited pages in **Influencing sources**. **Visibility** shows four-week trends. Compare similar prompts, locales and sources over time. See the [measurement methodology](METHODOLOGY.md) for details.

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

Open **How to do it** for the short steps. Expand **Background and evidence** for the original instructions, supporting data and history.

## Re-check a Growth Plan task

In **Check your customer journey end to end**, select **Re-check** under **Website coverage** to audit the primary website. Cloud charges normal crawl credits. If an audit is already queued or running, Seenmesh follows it without starting another. You can close the task while it runs. A successful audit updates the findings and timestamp. If the audit fails, is cancelled or finds no usable pages, the previous findings stay visible.

Missing pages appear first in **203**. Publish any that apply to your business and link them from the footer. **204** is retired. The copy icon copies findings, example URLs and reasons for missing pages. The five manual checks stay checked across audits and plan refreshes. Select **Mark done** when you finish your review.

**205** checks for a direct way to contact you on the homepage or a key page such as Contact, Support, About or Pricing. An email address, phone link or supported chat link is enough. A successful audit can close this task automatically. WhatsApp is optional. The old chat task **206** is retired. Older activity keeps its original code and links to the current task.

For other tasks, **Re-check** in **Results** checks completion criteria and tracked measurements using existing data. It does not start a crawl or call a paid provider. To collect new site data first, run **Website crawl & SEO audit** in **Run jobs**. Manual tasks still need your confirmation.

## Manage team access

Use **Team** to add people and assign Admin, Editor or Viewer access per brand. Account administrators can access all brands in the account. Brand admins can manage membership for their brand. Viewers have read-only access.

In-app notifications work without SMTP. Configure SMTP for email digests and failure alerts. To recover a brand within seven days, open **Brands → Recently deleted**. See [deletion and restoration](SELF_HOSTING.md#deleting-and-restoring-brands) for details about paused work and permanent removal.
