# AEO Tracker: AI visibility tracking

[![tests](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/tests.yml/badge.svg)](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/tests.yml)
[![daily run](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/daily.yml/badge.svg)](https://github.com/Umid-R/aeo-tracker-AI-visibility-tracker-/actions/workflows/daily.yml)

**Live dashboard:** https://aeo-tracker-ai-visibility-tracker-d.vercel.app/ ([한국어](https://aeo-tracker-ai-visibility-tracker-d.vercel.app/?lang=ko))

More people now ask ChatGPT, Gemini or Claude for recommendations instead of searching Google. That raises a question every brand will need answered: **when someone asks an AI about our category, does it name us?** This is what **AEO (Answer Engine Optimization)** is about, and you can't optimize something you don't measure.

This project measures it. Every day it asks several AI models the same set of questions, stores every answer, finds which brands each answer names and in what order, and shows the trends on a public dashboard.

The tracker works for any category. You choose the questions and the list of brands to look for in two config files. The live example tracks **coffee chains in Korea** with 20 questions in English and Korean.

---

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

## Dashboard

A static page (HTML + JavaScript, no framework), deployed on Vercel. It redeploys after every daily run.

- **Track as a brand:** pick one brand and the page becomes its report: visibility, share of voice, rank and tone, how each AI treats it, its closest competitors, and the questions where it is missing. The link is shareable (for example `?track=Mega%20Coffee`)
- **Key findings cards** generated from the data: the leader, the biggest mover, the language gap and where the AI models disagree
- **Trend chart** with Daily, Weekly, Monthly and Start vs latest views, per AI model or per brand
- **Ranking table** with visibility, average order, consistency and change
- **How the AIs talk about each brand:** the tone (praised / just listed / criticized) of each AI's mentions side by side, with the labeler's live agreement with hand labels
- **Data health:** answers collected per AI model per day, so gaps from free-tier limits are visible instead of hidden
- **Answer browser:** read the full AI answers behind every number, with the brand highlighted
- **English / 한국어** switch for the whole interface

## How it works

```mermaid
flowchart LR
    A[GitHub Actions<br/>daily schedule] --> B[run.py<br/>ask every model<br/>every question]
    B --> C[(Supabase<br/>Postgres)]
    C --> D[extract.py<br/>find brand mentions]
    D --> C
    C --> E[export_metrics.py<br/>compute metrics]
    E --> F[metrics.json<br/>answers.json]
    F --> G[Dashboard<br/>on Vercel]
    C --> S[sentiment.py<br/>label the tone]
    S --> C
```

1. **Collect** (`run.py`). Sends every question to every model through its official API and saves the raw answer, token counts, cost and the exact model version that answered.
2. **Extract** (`extract.py`). Matches each answer against `brands.yaml`, which lists every spelling of each brand (English and Korean). It keeps the order in which brands first appear. Because this step is deterministic and free, every run rebuilds it over the full history, so a fix to the brand list applies to all past answers.
3. **Sentiment** (`sentiment.py`). For each brand an answer names, a cheap model labels the tone: positive (recommended or praised), neutral (just listed) or negative (criticized). Several answers go in one request, the reply is validated pair by pair, and each answer is labeled once. `python sentiment.py --score` compares the labels with hand labels: they agree on **89% of 100** hand-labeled mentions.
4. **Export** (`export_metrics.py`). Computes the metrics and writes two JSON files that the dashboard reads. The job commits them, which triggers a redeploy.

### Making it reliable on a free tier

Free API tiers fail often: daily quotas, per-minute limits, "model overloaded" errors and requests that hang. The collector is built so that one bad day doesn't stop the run or leave gaps:

- **Version fallback:** Gemini tries 3.8 Flash, then 3.7, then 3.6. Every answer records which version actually replied.
- **Key rotation:** it supports several API keys and moves to the next key when one runs out of quota. A key that gets rejected is dropped for the rest of the run.
- **Error-aware retries:** per-minute limits are retried after a short wait. Overload errors are not retried on the spot (that only burns quota); those questions are moved to the end of the run and tried again later.
- **Overload brake:** if two questions in a row fail on every version and key, the provider is treated as down. It pauses, tries again once, and otherwise leaves the rest for the next run instead of spending calls on failures.
- **Timeouts** on every API call, so a hanging request can't eat the job's time limit.
- **Time limit per model:** each model stops after 25 minutes and leaves the rest for the next run, so one slow provider can't get the whole job cancelled before it saves.
- **Safe to re-run:** if the job runs twice in a day, questions already answered are skipped, and a failed answer is replaced as soon as a later attempt succeeds.

### Checking the brand matcher's accuracy

String matching is fast, but it has to be checked. `label.py` is a small terminal tool for hand-labeling answers (which brands appear, in what order, and the sentiment), and `accuracy.py` scores the extractor against those labels. On 21 hand-labeled answers, the matcher reached **100% precision and 95.6% recall**.

`extract_llm.py` is a second, experimental extractor: an LLM reads each answer and returns brands plus sentiment, and every brand it returns must actually appear in the text. It is scored the same way.

Matching rules come from real failure cases. English names must match whole words, so "Fritz" doesn't match "Fritzy". Korean names match inside longer words, because particles attach directly (스타벅스는, 스타벅스에서). The longest name wins when names overlap. Names that are ordinary words are avoided (bare "Mammoth", "cafe 24 hours", 카페24시).

## Tracking your own category

Nothing in the pipeline is specific to coffee. To track, say, Korean banks or note-taking apps:

1. **`config.yaml`**: write your `questions` (any language), pick the `models`, and set `display`: the words the dashboard uses for your category, in English and Korean (for example `item: bank`, `topic: Banks in Korea`).
2. **`brands.yaml`**: list each brand with every spelling you expect to see.
3. Run `python extract.py --dry-run` on a few days of answers. It prints names that look like brands but aren't on your list, so you can add the real ones.
4. That's it for the dashboard: every label ("By bank", "Banks in Gemini answers", the page title) comes from `display`. Optionally add logos to `dashboard/logos/brands/`; brands without a logo get colored initials.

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
python export_metrics.py   # write dashboard/data/*.json
python -m http.server -d dashboard   # open http://localhost:8000
```

For the daily schedule, add the same values as **GitHub Actions secrets**. `.github/workflows/daily.yml` runs the three steps and commits the refreshed data.

### Cost

Gemini runs on the free tier. GPT and Claude use their smallest models, at about $0.0003 to $0.0005 per answer. One day is 40 answers per model (20 questions plus 10 questions asked twice more), so both together cost about $1 a month.

## Tests

```bash
pytest -q                               # Python: no API keys or database needed
node --test tests/test_dashboard.mjs    # dashboard math
```

The tests run on every push (`.github/workflows/tests.yml`). They cover:

- brand matching edge cases in English and Korean
- the metric math, checked against hand-computed values
- the dashboard's weekly and monthly calculations, run against the real code in `index.html`
- the collector's failure handling: version fallback, key rotation, rejected keys, quota exhaustion, the overload brake and repeat sampling

The collector tests use fake AI providers and a fake database, so they run in under a second and cost nothing.

## Limitations

- **API, not the app.** Answers come from the plain APIs **without web search**. The ChatGPT and Gemini apps often search the web and cite sources, so what app users see can differ. The natural next step is a search-enabled mode that also records **which websites each AI cited**; for AEO that is the part a brand can act on.
- **A sample, not a census.** 20 fixed questions are a sample of what people ask. Results describe these questions, not every possible prompt.
- **Mentions vs endorsement.** Visibility counts a brand whether it is recommended or criticized; the separate Positive column shows the tone. Tone is judged by an AI model, so it is checked against hand labels rather than taken as ground truth.
- **Free tier gaps.** On days when Gemini's free quota or capacity runs out, it can have fewer answers. The dashboard marks those days as partial instead of hiding them.

## Roadmap

- [ ] Search-enabled mode with cited sources per answer
- [x] Sentiment on the dashboard
- [x] Dashboard labels driven by config, so a new category needs no HTML edits
- [ ] More models (Perplexity, Google AI Mode)

## Tech stack

**Python** (google-genai, openai, anthropic, psycopg) · **PostgreSQL** on Supabase · **GitHub Actions** for scheduling and CI · **HTML / JavaScript / SVG** dashboard, no framework · **Vercel** · **pytest** and Node's test runner

---

Built by [Umid](https://github.com/Umid-R), Inha University.
