# AEO Tracker: AI visibility monitor

**Does ChatGPT recommend your brand?** This tracker asks AI models the same questions every day and measures which brands they name, in what order and in what tone.

[![tests](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/tests.yml/badge.svg)](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/tests.yml)
[![daily run](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/daily.yml/badge.svg)](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/daily.yml)

**[Live dashboard](https://aeo-tracker-ai-visibility-tracker-d.vercel.app/)** · **[Example brand report](https://aeo-tracker-ai-visibility-tracker-d.vercel.app/?track=Mega%20Coffee)** · [한국어](https://aeo-tracker-ai-visibility-tracker-d.vercel.app/?lang=ko) · [Blog post](https://umid-blog.vercel.app/blog/building-an-ai-visibility-tracker/)

![Demo: switching markets, opening a brand report and reading the AI answers behind it](docs/demo.gif)

More and more people ask an AI what to buy instead of searching Google, and the answer is a short list of names. A brand that isn't on that list is invisible to that person. Working on this is called **AEO (Answer Engine Optimization)**, and like SEO it starts with measuring. AI answers also change from day to day and from one AI to another, so a single manual check proves nothing: it has to be measured every day.

The tracker works for **any market**: the questions and the brands to look for live in config files. It currently tracks two markets, switchable on the dashboard: **coffee chains in Korea** (the main example) and **food delivery apps in Korea** (added 18 Dec 2026).

| | |
|---|---|
| **AI models** | Gemini Flash, GPT 6 Luna, Claude Haiku 5.5, asked in parallel |
| **Markets** | Coffee chains in Korea, food delivery apps in Korea |
| **Questions** | 32 a day: 20 about coffee (15 English, 5 Korean; 10 asked 3 times to measure consistency) and 12 about delivery apps (8 English, 4 Korean) |
| **Data so far** | 2,400+ answers since 27 Nov 2026 (1,896 coffee, 504 delivery); 38 coffee chains and 9 delivery apps named |
| **Accuracy** | Brand matching: 100% precision, 95.6% recall. Sentiment: agrees with hand labels 89% of the time |
| **Cost** | About $0.93 a month (measured over 31 days; live on the dashboard's cost card) |
| **Tests** | 57 Python tests + dashboard tests, with ruff lint, run on every push |

## What the data shows

From the coffee example (snapshot of 2 Jan 2027, last 7 days):

- **The AIs disagree a lot.** Ediya is named in 79% of Claude's answers but only 19% of GPT's: same questions, same days. "How visible are we in AI?" has no single answer; it depends on which AI you ask.
- **Language changes the answer.** Claude names Hollys in 51% of English answers but under 6% of Korean ones.
- **Gemini is the most critical.** GPT and Claude mostly recommend the brands they name; Gemini criticizes Starbucks in 39% of its mentions and Ediya in 46%.
- **Each brand has blind spots.** Mega Coffee is the most visible chain overall (68%), yet it is never named for "best cafe for desserts", where the dessert cafe Sulbing gets 90%.

![How each AI talks about each brand](docs/sentiment.png)

### Food delivery apps

Tracked since 18 Dec 2026 (snapshot of 2 Jan 2027, last 7 days):

- **Two leaders.** Baemin and Coupang Eats are named in 96–100% of answers from all three AIs. Claude and GPT usually name Baemin first; Gemini puts Coupang Eats first.
- **Language decides who comes third.** GPT names Yogiyo in 93% of Korean answers but 50% of English ones. Claude names Ddangyo (the low-fee app) in 68% of Korean answers but 20% of English ones.
- **English answers point foreigners elsewhere.** Shuttle Delivery, an English-language app, shows up only in English answers (30% in GPT, 74% in Gemini) and never in Korean ones.
- **Outdated advice shows up.** Gemini names Uber Eats, which left Korea in 2019, in 5% of its answers. The tracker lists it on purpose to catch this.

![Delivery apps ranking](docs/delivery-ranking.png)

## What it measures

| Metric | Meaning |
|---|---|
| **Visibility** | Share of answers that name the brand at least once |
| **Average order** | Where the brand appears among the brands named in an answer (1 = named first) |
| **Change** | Visibility in the latest window vs the first window (up to 7 days each), so one noisy day doesn't swing it |
| **Consistency** | The same question is asked 3 times a day. Of the times a brand appeared, how often did it appear in **all 3** answers? This separates a stable recommendation from a lucky one |
| **Positive** | Of the answers that name the brand, the share that recommend or praise it (vs only mentioning or criticizing it) |
| **English vs Korean** | Visibility split by question language. The same AI can favor different brands in each language |
| **Per question** | A heatmap of which questions bring up which brand (for example "cheapest" vs "best for studying") |

Weekly and monthly numbers add up the answers before dividing. They are not averages of daily percentages, so a short day (for example one cut off by a quota limit) doesn't count as much as a full one.

## Brand report

Pick a brand in **Track as** and the whole page becomes that brand's report: its visibility, share of voice, rank and tone; how each AI treats it; its closest competitors; and the questions where it is missing, with who gets named instead. The link is shareable: [`?track=Mega%20Coffee`](https://aeo-tracker-ai-visibility-tracker-d.vercel.app/?track=Mega%20Coffee).

![Brand report for Mega Coffee](docs/brand-report.png)

## Dashboard

![The live dashboard](docs/dashboard.png)

A static page (HTML, JavaScript and SVG, no framework) on Vercel, redeployed after every daily run.

- **Overview:** what is tracked, the scale of the data, and key findings generated from it (the leader, the biggest mover, where the AIs disagree, the language gap)
- **Trend chart** with Daily, Weekly, Monthly and Start vs latest views, per AI model or per brand
- **Ranking table:** visibility, average order, consistency, positive tone and change
- **Sentiment:** the tone of each AI's mentions side by side, with the labeler's live agreement with hand labels
- **Per-question heatmap** and **English vs Korean** comparison
- **Answer browser:** the full AI answers behind every number, with the brand highlighted
- **Data health:** answers collected per AI per day, so gaps are visible instead of hidden
- **Running cost:** what collection costs per model, per day and per answer, from the costs saved with every answer
- **English / 한국어**, light and dark mode, works on phones

## How it works

```mermaid
flowchart LR
    A[GitHub Actions<br/>every day] --> B[run.py<br/>ask 3 AI models<br/>in parallel]
    B --> C[(Supabase<br/>PostgreSQL)]
    C --> D[extract.py<br/>find brand mentions]
    C --> S[sentiment.py<br/>label the tone]
    D --> C
    S --> C
    C --> E[export_metrics.py<br/>compute metrics]
    E --> F[metrics.json<br/>answers.json]
    F --> G[Dashboard<br/>on Vercel]
```

1. **Collect** (`run.py`). Sends every question to every model through its official API, the three models in parallel. Saves the raw answer, token counts, cost and the exact model version that answered.
2. **Extract** (`extract.py`). Matches each answer against `brands.yaml`, which lists every spelling of each brand in English and Korean, and keeps the order in which brands first appear. It is deterministic and free, so every run rebuilds it over the full history: a fix to the brand list applies to all past answers.
3. **Sentiment** (`sentiment.py`). For each brand an answer names, a cheap model labels the tone: positive (recommended or praised), neutral (just listed) or negative (criticized). Several answers go in one request, the reply is checked pair by pair, and each answer is labeled once.
4. **Export** (`export_metrics.py`). Computes the metrics and writes the two JSON files the dashboard reads. The job commits them, which triggers a redeploy.

### Reliable on a free tier

Free API tiers fail often: daily quotas, per-minute limits, "model overloaded" errors and requests that hang. The collector is built so that one bad day doesn't stop the run or leave gaps:

- **Version fallback:** Gemini tries 3.8 Flash, then 3.7, then 3.6. Every answer records which version actually replied.
- **Key rotation:** it supports several API keys and moves to the next key when one runs out of quota. A key that gets rejected is dropped for the rest of the run.
- **Error-aware retries:** per-minute limits are retried after a short wait. Overload errors are not retried on the spot (that only burns quota); those questions are moved to the end of the run and tried again later.
- **Overload brake:** if two questions in a row fail on every version and key, the provider is treated as down. It pauses, tries again once, and otherwise leaves the rest for the next run instead of spending calls on failures.
- **Timeouts** on every API call, so a hanging request can't eat the job's time limit.
- **Fair share across markets:** questions alternate between markets (coffee 1, delivery 1, coffee 2, …), so when a provider's daily quota runs short, every market still gets answers instead of the first one taking all of them.
- **Time limit per model:** each model stops after 25 minutes and leaves the rest for the next run, so one slow provider can't get the whole job cancelled before it saves.
- **Safe to re-run:** if the job runs twice in a day, questions already answered are skipped, and a failed answer is replaced as soon as a later attempt succeeds.

### Checking accuracy

String matching is fast, but it has to be checked. `label.py` is a small terminal tool for hand-labeling answers (which brands appear, in what order, and the sentiment), and `accuracy.py` scores the extractor against those labels. On 21 hand-labeled answers, the matcher reached **100% precision and 95.6% recall**.

`extract_llm.py` is a second, experimental extractor: an LLM reads each answer and returns brands plus sentiment, and every brand it returns must actually appear in the text. It is scored the same way.

Matching rules come from real failure cases. English names must match whole words, so "Fritz" doesn't match "Fritzy". Korean names match inside longer words, because particles attach directly (스타벅스는, 스타벅스에서). The longest name wins when names overlap. Names that are ordinary words are avoided (bare "Mammoth", "cafe 24 hours", 카페24시).

`python sentiment.py --score` compares the sentiment labels with the hand labels the same way: they agree on **89 of 100** mentions.

## Tracking your own category

Nothing in the pipeline is specific to coffee. Food delivery apps were added as a second market without touching the pipeline code. To add another one, say Korean banks:

1. **`config.yaml`**: add an entry under `categories:` with an `id`, its `questions` (any language, ids unique across categories), its brand list file and `display`: the words the dashboard uses for it, in English and Korean (for example `item: bank`, `topic: Banks in Korea`).
2. **The brand list** (for example `brands_banks.yaml`): each brand with every spelling you expect to see.
3. Run `python extract.py --dry-run` on a few days of answers. It prints names that look like brands but aren't on your list, so you can add the real ones.
4. That's it. The next daily run asks the new questions, and the category appears in the dashboard's switcher (`?cat=banks`). Every label ("By bank", "Banks in Gemini answers", the page title) comes from `display`. Optionally add logos to `dashboard/logos/brands/`; brands without a logo get colored initials.

All categories share one database table: an answer's category is known from its question id. Each category's metrics are computed separately and stored in the same two JSON files, so the daily workflow needs no changes.

Adding a model is a single entry in `config.yaml`. Adding a new provider is one function in `providers.py` that takes a question and returns the text and token counts.

## Running it

```bash
pip install -r requirements.txt
psql "$DATABASE_URL" -f schema.sql      # create the tables (any Postgres; Supabase here)

# .env
GEMINI_API_KEY=...        # optional extra keys: GEMINI_API_KEY_2 ... _9
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
DATABASE_URL=postgresql://...

python run.py              # collect today's answers (a model with no key is skipped)
python extract.py          # find brand mentions
python sentiment.py        # label the tone of new mentions
python export_metrics.py   # write dashboard/data/*.json
python -m http.server -d dashboard   # open http://localhost:8000
```

For the daily schedule, add the same values as **GitHub Actions secrets**. `.github/workflows/daily.yml` runs the four steps and commits the refreshed data.

### Cost

Gemini runs on the free tier. GPT and Claude use their smallest models, at about $0.00025 (GPT) and $0.0005 (Claude) per answer. A day is 52 answers per model (32 questions plus 10 coffee questions asked twice more). Including sentiment labeling, the measured cost over the last 31 days is about **$0.93 a month**. The dashboard's **Running cost** card shows the live figures per model, per day and per answer.

## Tests

```bash
ruff check .                            # lint
pytest -q                               # Python: no API keys or database needed
node --test tests/test_dashboard.mjs    # dashboard math
```

Lint and tests run on every push (`.github/workflows/tests.yml`). They cover:

- brand matching edge cases in English and Korean
- the metric math, checked against hand-computed values
- the dashboard's weekly and monthly calculations, run against the real code in `index.html`
- the collector's failure handling: version fallback, key rotation, rejected keys, quota exhaustion, the overload brake, the per-model time limit, parallel models and repeat sampling
- parsing and validating the sentiment model's replies

The collector tests use fake AI providers and a fake database, so they run in under a second and cost nothing.

## Project structure

| File | What it does |
|---|---|
| `config.yaml` | Markets and their questions, models, repeat sampling, time limits, and the dashboard's words for each market |
| `brands.yaml`, `brands_delivery.yaml` | Every brand of each market with all its spellings (English and Korean) |
| `categories.py` | Reads the markets from `config.yaml` and maps each question to its market |
| `providers.py` | One small function per AI provider (Gemini, OpenAI, Anthropic) |
| `run.py` | Daily collection: parallel models, fallback chain, retries, time limit |
| `extract.py` | Brand matching and order of mention |
| `sentiment.py` | Tone labeling, and `--score` against hand labels |
| `export_metrics.py` | All metrics, written as JSON for the dashboard |
| `label.py`, `accuracy.py` | Hand-labeling tool and accuracy scoring |
| `dashboard/` | The static dashboard (`index.html`) and its data |
| `tests/` | pytest suite and the dashboard tests |
| `schema.sql` | Database tables |

## What I learned

- **Free tiers fail in many small ways, so plan for failure first.** The first version assumed every call would work. Real days brought daily quotas, per-minute limits, overloaded models and requests that hung until the job was killed. Each fix above (version fallback, key rotation, the overload brake, timeouts, the per-model time limit) came from a specific bad day in the logs. One bug only showed up after adding the second market: coffee questions ran first and used up Gemini's whole free quota, so Gemini never answered a delivery question. Alternating the markets fixed it, and the next day Gemini answered both.
- **Matching brand names in Korean is different from English.** English needs whole-word matching ("Fritz" must not match "Fritzy"). Korean can't use it, because particles attach straight to the name (스타벅스는, 스타벅스에서), so Korean names must match inside words. That rule broke on 카페24시: it was on the list as a spelling of a real chain, but it is also just a phrase meaning "24-hour cafe", so it counted every answer about late-night cafes as a mention. Fixing it meant removing the name and re-running extraction over all past answers, which only works because extraction is free and repeatable.
- **An AI labeler needs a human check.** Tone is labeled by a small model, which is cheap but not ground truth. I hand-labeled 100 mentions and scored the model against them: it agrees 89% of the time. That number is now part of the README, and `sentiment.py --score` re-runs the check whenever the prompt changes.
- **Measure the cost, don't guess it.** Storing token counts for every answer made the real monthly cost ($0.93) a simple query, and it showed that adding a market or a repeat question is a cost decision. It is also why the tracker uses the plain APIs: search-enabled answers would be closer to what app users see, but cost many times more.

## Limitations

- **API, not the app.** Answers come from the plain APIs **without web search**. The ChatGPT and Gemini apps often search the web and cite sources, so what app users see can differ. The natural next step is a search-enabled mode that also records **which websites each AI cited**; for AEO that is the part a brand can act on.
- **A sample, not a census.** 32 fixed questions are a sample of what people ask. Results describe these questions, not every possible prompt.
- **Mentions vs endorsement.** Visibility counts a brand whether it is recommended or criticized; the separate Positive column shows the tone. Tone is judged by an AI model, so it is checked against hand labels rather than taken as ground truth.
- **Free tier gaps.** On days when Gemini's free quota or capacity runs out, it can have fewer answers. The dashboard marks those days as partial instead of hiding them.

## Roadmap

- [x] Sentiment on the dashboard
- [x] Dashboard words driven by config, so a new category needs no HTML edits
- [x] Brand report ("Track as") with share of voice and competitors
- [x] A second market (food delivery apps), switchable on the dashboard
- [ ] Search-enabled mode with cited sources per answer
- [ ] Weekly report and drop alerts on Telegram
- [ ] More models (Perplexity, Google AI Mode)

## Tech stack

**Python** (google-genai, openai, anthropic, psycopg) · **PostgreSQL** on Supabase · **GitHub Actions** for scheduling and CI · **HTML / JavaScript / SVG** dashboard, no framework · **Vercel** · **pytest** and Node's test runner

---

Built by [Umid Rakhmatullaev](https://github.com/Umid-R), Inha University. More about the project on [my blog](https://umid-blog.vercel.app/blog/building-an-ai-visibility-tracker/).
