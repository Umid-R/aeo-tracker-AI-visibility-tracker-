# Changelog

## v1.0 (2 Jan 2027)

First complete version. The tracker has run every day since 27 Nov 2026 and has collected over 2,400 answers.

**Collection**
- Three AI models (Gemini Flash, GPT 6 Luna, Claude Haiku 5.5) asked the same questions every day, in parallel
- Two markets: coffee chains in Korea and food delivery apps in Korea, with questions in English and Korean
- Repeat sampling (the same question 3 times a day) to measure how consistent each recommendation is
- Works reliably on free tiers: Gemini version fallback, API key rotation, error-aware retries, an overload brake, timeouts, a 25-minute limit per model and alternating questions between markets
- Daily run on GitHub Actions, safe to re-run

**Analysis**
- Brand matching for English and Korean names (100% precision, 95.6% recall on hand-labeled answers)
- Tone of each mention (positive, neutral, negative) labeled by a small model; it agrees with hand labels on 89 of 100 mentions
- Metrics: visibility, average order of mention, consistency, share of voice, positive tone

**Dashboard**
- Switch between markets, models, languages (English / 한국어) and dark mode
- Daily, weekly and monthly trends, ranking with logos, AI comparison, questions heatmap and language gap
- "Track as" brand report: rank, share of voice, closest competitors and the questions where the brand is missing
- Answer browser with the brand highlighted, data health per day, and the running cost (about $0.93 a month)

**Quality**
- 57 Python tests and dashboard tests, plus ruff lint, on every push
- A new market needs only config files: questions, brand list and dashboard words
