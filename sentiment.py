"""Sentiment: HOW each answer talks about the brands it names.

Which brands an answer names still comes from extract.py (string matching, 100% precision on hand
labels). This step only adds a judgement for each of those brands:
  positive = recommended or praised (also a brand offered as an alternative in a recommendation)
  neutral  = only listed, or mentioned in passing / compared without judgement
  negative = criticized or advised against

Several answers go into one request to a cheap model (config.yaml -> sentiment). The reply is
checked: only the (answer, brand) pairs that were asked about and a valid label are kept.
An answer is marked done only when every one of its brands got a label, so a bad reply is
simply retried on the next run. Each answer is judged once.

Usage:  python sentiment.py             # label new answers
        python sentiment.py --dry-run   # call the model, print, don't save
        python sentiment.py --score     # compare saved labels with your hand labels (no API call)
"""
import argparse
import json
import os
import re
import time
from collections import Counter

import yaml
from dotenv import load_dotenv

from providers import ask_claude, ask_gemini, ask_openai

DONE_TAG = "sentiment"              # row in extracted_answers once an answer is fully labeled
LABELS = ("positive", "neutral", "negative")
ASK = {"openai": ask_openai, "claude": ask_claude, "gemini": ask_gemini}

PROMPT = """You judge how AI-written answers talk about specific brands.

For every answer below, label EACH listed brand:
  positive = recommended or praised, including a brand offered as an alternative inside a
             recommendation (e.g. "Best budget pick: X (or Y)" -> Y is positive)
  neutral  = only listed, mentioned in passing, or compared without judgement
  negative = criticized or advised against
Judge only what the answer itself says. Answers may be in English or Korean.

Reply with JSON only, no other text:
{{"results": [{{"answer_id": 1, "brand": "Name", "sentiment": "positive"}}, ...]}}
Use the brand names exactly as listed.

{answers}"""

TODO_SQL = """
SELECT r.id, r.answer_text, json_agg(m.brand ORDER BY m.position)
FROM raw_answers r
JOIN mentions m ON m.answer_id = r.id AND m.extractor = 'v1_string'
LEFT JOIN extracted_answers e ON e.answer_id = r.id AND e.extractor = %s
WHERE r.error IS NULL AND r.sample = 1 AND e.answer_id IS NULL
GROUP BY r.id ORDER BY r.run_date DESC, r.id LIMIT %s
"""

SCORE_SQL = """
SELECT l.sentiment, s.sentiment FROM labels l
JOIN sentiments s ON s.answer_id = l.answer_id AND s.brand = l.brand
WHERE l.sentiment IS NOT NULL
"""


def build_prompt(batch):
    """batch: [(answer_id, text, [brands])] -> prompt text."""
    blocks = [f"### answer_id={aid}\nbrands to label: {', '.join(brands)}\n---\n{text}"
              for aid, text, brands in batch]
    return PROMPT.format(answers="\n\n".join(blocks))


def parse_reply(reply, batch):
    """Model reply -> {(answer_id, brand): label}, keeping only pairs that were asked about."""
    wanted = {(aid, b) for aid, _, brands in batch for b in brands}
    m = re.search(r"\{.*\}", reply or "", re.S)          # tolerate ```json fences or extra words
    if not m:
        return {}
    try:
        items = json.loads(m.group(0)).get("results", [])
    except (json.JSONDecodeError, AttributeError):
        return {}
    out = {}
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        try:
            key = (int(it.get("answer_id")), str(it.get("brand", "")).strip())
        except (TypeError, ValueError):
            continue
        label = str(it.get("sentiment", "")).strip().lower()
        if key in wanted and label in LABELS:
            out[key] = label
    return out


def score(pairs):
    """pairs: [(hand label, model label)] -> printable summary."""
    if not pairs:
        return "No overlap yet between hand labels and saved sentiment."
    agree = sum(h == m for h, m in pairs)
    lines = [f"Agreement with hand labels: {agree}/{len(pairs)} = {100 * agree / len(pairs):.1f}%",
             "hand label -> model label:"]
    for (h, m), n in sorted(Counter(pairs).items()):
        lines.append(f"  {h:8s} -> {m:8s} {n}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    import psycopg
    load_dotenv()
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f).get("sentiment") or {}

    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if args.score:
            print(score(conn.execute(SCORE_SQL).fetchall()))
            return
        provider, model = cfg.get("provider", "openai"), cfg.get("model", "gpt-6-luna")
        batch_size, pause = cfg.get("batch_size", 8), cfg.get("sleep_between_calls", 1)
        limit = args.limit or cfg.get("max_answers_per_run", 400)
        todo = conn.execute(TODO_SQL, (DONE_TAG, limit)).fetchall()
        print(f"{len(todo)} answers to label with {model} (batches of {batch_size})")
        saved = failed = 0
        for i in range(0, len(todo), batch_size):
            batch = todo[i:i + batch_size]
            try:
                reply = ASK[provider](model, build_prompt(batch))[0]
            except Exception as e:  # noqa: BLE001
                print(f"[FAIL] batch {[a for a, _, _ in batch]}: {type(e).__name__}: {str(e)[:200]}")
                failed += 1
                if failed >= 3:
                    print("[STOP] 3 failed batches; the next run continues from here")
                    break
                continue
            got = parse_reply(reply, batch)
            for aid, _, brands in batch:
                labels = {b: got[(aid, b)] for b in brands if (aid, b) in got}
                print(f"[{'ok' if len(labels) == len(brands) else 'part'}] #{aid}: "
                      + ", ".join(f"{b}={labels.get(b, '?')[:3]}" for b in brands))
                if args.dry_run or not labels:
                    continue
                with conn.transaction():
                    for b, s in labels.items():
                        conn.execute("INSERT INTO sentiments (answer_id, brand, sentiment, model) VALUES (%s,%s,%s,%s) "
                                     "ON CONFLICT (answer_id, brand) DO UPDATE SET sentiment=EXCLUDED.sentiment, "
                                     "model=EXCLUDED.model, created_at=now()", (aid, b, s, model))
                    if len(labels) == len(brands):      # partly labeled answers are retried next run
                        conn.execute("INSERT INTO extracted_answers (answer_id, extractor, model) VALUES (%s,%s,%s) "
                                     "ON CONFLICT (answer_id, extractor) DO NOTHING", (aid, DONE_TAG, model))
                        saved += 1
            time.sleep(pause)
        print(f"\n{saved} answers fully labeled" + (" (dry run, nothing saved)" if args.dry_run else ""))
        if not args.dry_run:
            print(score(conn.execute(SCORE_SQL).fetchall()))


if __name__ == "__main__":
    main()
