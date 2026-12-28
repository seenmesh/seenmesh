# AI search visibility — measurement methodology

**What we measure.** Each active prompt runs once per selected source by default. A prompt can request 1–10 samples
per source per run (`samples_per_run`). We store each result separately, including the provider, model requested, model version
returned by the API, language/country instruction, requested tools, whether the provider used search grounding,
citations returned by the API, latency, token usage and the raw payload.

Visibility requests leave temperature unset so each model uses its own default. One check is one prompt sample on one source. For a brand run, multiply the source count by the sum of the sample counts for its active prompts. Provider requests and charges can differ from the check count.

**Mention rate.** Share of samples (per prompt × provider, and aggregated) whose answer text contains the brand name or an alias
(case-insensitive, whole-word). Same for each competitor.

**Four-week trends.** Each point averages the individual run rates for the 28 UTC calendar days ending on that date.
Each run has equal weight, including runs made with different sample counts. Failed requests are excluded. A successful
search without an AI answer counts as a check without a mention. Comparisons with the preceding four weeks require
valid samples on at least two dates in each period. A missing-mention recommendation requires actual answers on at
least two dates without a mention for that prompt and provider. The detailed tables retain individual run results.

**Position.** Order of first appearance among tracked entities in the answer (1 = mentioned first). When the entity sits inside
a numbered or bulleted list we also record its list rank. These are *answer-structure* signals, not search rankings.

**Grounded vs non-grounded.** OpenAI `web_search`, Gemini Google Search grounding and Perplexity return citations; those
answers are flagged `grounded`. Non-grounded answers reflect model knowledge only. We compare like with like and show the
grounded count per prompt. "Own domain cited" is computed on grounded answers.

**Sentiment / intent.** Lexicon and keyword heuristics around the mention; labelled `lexicon` so users treat it as triage. After the optional AI answer perception job reads an answer, its mentions carry the model's sentiment, labelled `ai`, with the qualities credited and the objections raised. These describe how an AI answer presents a company, not customer opinion.

**Caveats, shown in the UI.**
* API responses do not reproduce the consumer ChatGPT, Gemini or Perplexity apps (different system prompts, tools, personalization).
* A single answer is not a ranking. Compare rates across repeated samples and across runs over time.
* Temperature and model updates change answers; model version is stored for every observation.
* Mention detection relies on names/aliases; add product names and common misspellings as aliases.
