"""Export dashboard data: mention rate per AI model and brand, start period vs latest period.

mention rate = answers that mention the brand / all answers   (in that period, for that model)
avg order    = where the brand appears among the chains named in an answer (1 = first),
               averaged over the answers that mention it
health       = answers collected per model per day (last 14 days) vs what a full day should have
sentiment    = of the mentions labeled by sentiment.py (last 7 days): share positive / neutral / negative
stability    = from repeat samples: when the AI names a brand for a question, how often it names it
               in every repeat of that question (last 7 days)
recent       = last 7 days: mention rate per question (heatmap) and English vs Korean questions
daily        = mention rate per brand for each single day (for the trend chart); days with
               fewer answers (quota cut-offs) are noisier, the dashboard marks them as partial

To compare periods fairly, only questions answered in BOTH periods are counted.
(e.g. if day 1 only got q01-q07 because of quota, both periods use q01-q07.)

Periods: with N days of data, compare the first W days with the last W days,
where W = min(7, N // 2), at least 1. Two days of data -> day 1 vs day 2.

Brands come from extraction v1 (approved brands.yaml list, 100% precision on labels).

Usage:  python export_metrics.py                  # reads DB, writes dashboard/data/metrics.json
        python export_metrics.py --rows rows.json # build from an exported rows file instead

Also writes dashboard/data/answers.json: the full answers of the latest day (for the answer browser).
"""
import argparse
import datetime
import json
import os
from collections import defaultdict

from categories import load_categories, load_config

EXTRACTOR = "v1_string"
OUT = os.path.join("dashboard", "data", "metrics.json")
ANSWERS_OUT = os.path.join("dashboard", "data", "answers.json")   # latest day's full answers

ANSWERS_SQL = """
SELECT r.run_date::text, r.model, r.question_id, r.question, r.answer_text, r.served_model,
       COALESCE(json_agg(m.brand ORDER BY m.position) FILTER (WHERE m.brand IS NOT NULL), '[]'),
       (SELECT json_object_agg(s.brand, s.sentiment) FROM sentiments s WHERE s.answer_id = r.id)
FROM raw_answers r
LEFT JOIN mentions m ON m.answer_id = r.id AND m.extractor = %s
WHERE r.error IS NULL AND r.answer_text IS NOT NULL AND r.sample = 1
  AND r.run_date = (SELECT max(run_date) FROM raw_answers WHERE error IS NULL AND answer_text IS NOT NULL)
GROUP BY r.id ORDER BY r.model, r.question_id
"""

ROWS_SQL = """
SELECT r.id, r.run_date::text, r.model, r.question_id,
       COALESCE(json_agg(m.brand ORDER BY m.position) FILTER (WHERE m.brand IS NOT NULL), '[]')
FROM raw_answers r
LEFT JOIN mentions m ON m.answer_id = r.id AND m.extractor = %s
WHERE r.error IS NULL AND r.answer_text IS NOT NULL
  AND r.sample = 1                      -- the daily data; repeat samples are only for stability
GROUP BY r.id ORDER BY r.id
"""

# Repeat samples (same question, same day, asked several times) for the stability metric
REPEATS_SQL = """
SELECT r.run_date::text, r.model, r.question_id, r.sample,
       COALESCE(json_agg(m.brand) FILTER (WHERE m.brand IS NOT NULL), '[]')
FROM raw_answers r
LEFT JOIN mentions m ON m.answer_id = r.id AND m.extractor = %s
WHERE r.error IS NULL AND r.answer_text IS NOT NULL
  AND r.run_date > CURRENT_DATE - 7
  AND (r.run_date, r.model, r.question_id) IN (
        SELECT run_date, model, question_id FROM raw_answers
        WHERE error IS NULL AND sample > 1 GROUP BY 1, 2, 3)
GROUP BY r.id
"""


# Sentiment of each brand mention in the last 7 days (NULL = not labeled yet)
SENTIMENT_SQL = """
SELECT r.model, m.brand, s.sentiment, r.question_id
FROM raw_answers r
JOIN mentions m ON m.answer_id = r.id AND m.extractor = %s
LEFT JOIN sentiments s ON s.answer_id = r.id AND s.brand = m.brand
WHERE r.error IS NULL AND r.sample = 1 AND r.run_date > CURRENT_DATE - 7
"""


# How many answers each model got per day (last 14 days), for the data health card
HEALTH_SQL = """
SELECT run_date::text, model,
       count(*) FILTER (WHERE error IS NULL AND sample = 1),
       count(*) FILTER (WHERE error IS NULL AND sample > 1),
       count(*) FILTER (WHERE error IS NOT NULL)
FROM raw_answers WHERE run_date > CURRENT_DATE - 14 AND question_id = ANY(%s)
GROUP BY 1, 2
"""


def default_category():
    return load_categories(load_config())[0]


def expected_per_day(cat=None):
    """(daily questions, repeat answers) a full day of this category should have, from config.yaml."""
    cfg = load_config()
    cat = cat or default_category()
    rep = (cfg.get("repeat") or {}) if cat["default"] else {}     # repeats only run on the default category
    ids = {q["id"] for q in cat["questions"]}
    repeats = len(ids & set(rep.get("questions", []))) * max(0, int(rep.get("times", 1)) - 1)
    return len(cat["questions"]), repeats


def compute_health(rows, expected, expected_repeats):
    """rows: (date, model, ok daily, ok repeats, failed) -> per model, one entry per day (None = no run)."""
    dates = sorted({r[0] for r in rows})
    cells = {(d, m): {"ok": ok, "rep": rep, "failed": failed} for d, m, ok, rep, failed in rows}
    models = sorted({r[1] for r in rows})
    return {"dates": dates, "expected": expected, "expected_repeats": expected_repeats,
            "models": {m: [cells.get((d, m)) for d in dates] for m in models}}


# How often the AI sentiment labels agree with the hand labels (label.py), shown on the dashboard
# What collecting the answers costs: per model per day, last 30 days (all categories together)
COST_SQL = """
SELECT run_date::text, model, COALESCE(sum(cost_usd), 0)::float, COALESCE(sum(input_tokens), 0)::bigint,
       COALESCE(sum(output_tokens), 0)::bigint, count(*) FILTER (WHERE error IS NULL)
FROM raw_answers WHERE run_date > CURRENT_DATE - 30
GROUP BY 1, 2
"""


def compute_cost(rows):
    """rows: (date, model, usd, input tokens, output tokens, answers) -> totals per model and per day.
    Days are the dates that have any row; per-answer cost is over successful answers."""
    dates = sorted({r[0] for r in rows})
    out = {}
    for d, m, usd, tin, tout, n in rows:
        c = out.setdefault(m, {"usd": 0.0, "tokens_in": 0, "tokens_out": 0, "answers": 0, "days": {}})
        c["usd"] += usd
        c["tokens_in"] += tin
        c["tokens_out"] += tout
        c["answers"] += n
        c["days"][d] = round(c["days"].get(d, 0) + usd, 6)
    for c in out.values():
        c["usd"] = round(c["usd"], 4)
        c["per_answer"] = round(c["usd"] / c["answers"], 6) if c["answers"] else 0
        c["per_day"] = round(c["usd"] / len(dates), 4) if dates else 0
    total = round(sum(c["usd"] for c in out.values()), 4)
    return {"from": dates[0] if dates else None, "to": dates[-1] if dates else None, "days": len(dates),
            "usd": total, "per_day": round(total / len(dates), 4) if dates else 0,
            "per_month": round(30 * total / len(dates), 2) if dates else 0, "models": out}


SENTIMENT_CHECK_SQL = """
SELECT count(*) FILTER (WHERE l.sentiment = s.sentiment), count(*)
FROM labels l JOIN sentiments s ON s.answer_id = l.answer_id AND s.brand = l.brand
WHERE l.sentiment IS NOT NULL
"""


def compute_sentiment(rows):
    """rows: (model, brand, sentiment or None) -> per model, per brand: share of the labeled
    mentions that are positive / neutral / negative. Models with no labels yet are left out."""
    acc = {}
    for m, b, s, *_ in rows:
        c = acc.setdefault(m, {}).setdefault(b, {"positive": 0, "neutral": 0, "negative": 0, "mentions": 0})
        c["mentions"] += 1
        if s in ("positive", "neutral", "negative"):
            c[s] += 1
    out = {}
    for m, brands in acc.items():
        res = {}
        for b, c in brands.items():
            n = c["positive"] + c["neutral"] + c["negative"]
            if n:
                res[b] = {"pos": round(100 * c["positive"] / n, 1), "neu": round(100 * c["neutral"] / n, 1),
                          "neg": round(100 * c["negative"] / n, 1), "n": n, "mentions": c["mentions"]}
        if res:
            out[m] = {"rated": sum(v["n"] for v in res.values()),
                      "mentions": sum(c["mentions"] for c in brands.values()), "brands": res}
    return out


def model_label(model: str) -> str:
    """'gemini-3.6-flash' -> 'Gemini 3.6 Flash', 'gpt-6-luna' -> 'GPT 6 Luna',
    'claude-haiku-5-5' -> 'Claude Haiku 5.5' (consecutive numbers are a version)."""
    words = []
    for w in model.replace("_", "-").split("-"):
        if words and w.isdigit() and words[-1].replace(".", "").isdigit():
            words[-1] += "." + w
        else:
            words.append(w.upper() if w.lower() in ("gpt", "ai") else w.capitalize())
    return " ".join(words)


def brand_korean_names(brands_file="brands.yaml"):
    """{brand: Korean name} from the brand list (the first alias written in Hangul), for the Korean UI."""
    import re
    import yaml
    with open(brands_file, encoding="utf-8") as f:
        brands = yaml.safe_load(f)
    out = {}
    for b, aliases in brands.items():
        ko = next((a for a in aliases if re.search(r"[\uac00-\ud7a3]", a)), None)
        if ko:
            out[b] = ko
    return out


def load_display(cat=None):
    """Category words for the dashboard, from config.yaml `display:` (en/ko)."""
    cat = cat or default_category()
    return cat["display"] or {"en": {"topic": cat["id"]}}


def load_questions(cat=None):
    """A category's questions with their language ('ko' if the text has Hangul, else 'en')."""
    import re
    qs = (cat or default_category())["questions"]
    return [{"id": q["id"], "text": q["text"],
             "lang": "ko" if re.search(r"[\uac00-\ud7a3]", q["text"]) else "en"} for q in qs]


def compute(rows, cat=None):
    """rows: [{'run_date', 'model', 'question_id', 'brands': [...]}] of one category -> dashboard dict."""
    cat = cat or default_category()
    questions = load_questions(cat)
    lang_of = {q["id"]: q["lang"] for q in questions}
    by_model = defaultdict(list)
    for r in rows:
        by_model[r["model"]].append(r)

    models = {}
    for model, answers in by_model.items():
        dates = sorted({a["run_date"] for a in answers})
        w = max(1, min(7, len(dates) // 2))
        if len(dates) < 2:
            start_dates = end_dates = dates          # only one day: no change yet
        else:
            start_dates, end_dates = dates[:w], dates[-w:]

        start = [a for a in answers if a["run_date"] in start_dates]
        end = [a for a in answers if a["run_date"] in end_dates]
        common = {a["question_id"] for a in start} & {a["question_id"] for a in end}
        start = [a for a in start if a["question_id"] in common]
        end = [a for a in end if a["question_id"] in common]

        def rates(group):
            """-> ({brand: mention rate %}, {brand: avg order}) for a group of answers.

            order = position of the brand among the chains named in one answer (1 = named first),
            averaged over the answers that mention it.
            """
            counts, order_sum = defaultdict(int), defaultdict(int)
            for a in group:
                named = list(dict.fromkeys(a["brands"]))      # brands already sorted by position
                for i, b in enumerate(named, start=1):
                    counts[b] += 1
                    order_sum[b] += i
            if not group:
                return {}, {}
            return ({b: 100 * c / len(group) for b, c in counts.items()},
                    {b: order_sum[b] / c for b, c in counts.items()})

        (rs, os_), (re_, oe) = rates(start), rates(end)
        brands = []
        for b in set(rs) | set(re_):
            s, e = rs.get(b, 0.0), re_.get(b, 0.0)
            brands.append({"brand": b, "start": round(s, 1), "end": round(e, 1),
                           "change": round(e - s, 1),
                           "order_start": round(os_[b], 1) if b in os_ else None,
                           "order_end": round(oe[b], 1) if b in oe else None})
        brands.sort(key=lambda x: (-x["end"], -x["start"], x["brand"]))

        # daily series for the trend chart: mention rate per brand on each day
        per_day = defaultdict(list)
        for a in answers:
            per_day[a["run_date"]].append(a)
        day_counts = [len(per_day[d]) for d in dates]
        daily_rates = {}
        for i, d in enumerate(dates):
            for b, r in rates(per_day[d])[0].items():
                daily_rates.setdefault(b, [0.0] * len(dates))[i] = round(r, 1)

        # last 7 days, for the question heatmap and the English vs Korean split
        recent_dates = dates[-7:]
        recent = [a for a in answers if a["run_date"] in recent_dates]
        by_q = defaultdict(list)
        for a in recent:
            by_q[a["question_id"]].append(a)
        en = [a for a in recent if lang_of.get(a["question_id"]) == "en"]
        ko = [a for a in recent if lang_of.get(a["question_id"]) == "ko"]
        r_en, r_ko = rates(en)[0], rates(ko)[0]

        models[model] = {
            "label": model_label(model),
            "recent": {
                "from": recent_dates[0], "to": recent_dates[-1], "days": len(recent_dates),
                "answers": len(recent), "en_answers": len(en), "ko_answers": len(ko),
                "lang": {b: {"en": round(r_en.get(b, 0.0), 1), "ko": round(r_ko.get(b, 0.0), 1)}
                         for b in set(r_en) | set(r_ko)},
                "by_question": {q: {"answers": len(g), "rates": {b: round(r, 1) for b, r in rates(g)[0].items()}}
                                for q, g in by_q.items()},
            },
            "daily": {"dates": dates, "answers": day_counts, "rates": dict(daily_rates)},
            "start": {"from": start_dates[0], "to": start_dates[-1], "answers": len(start)},
            "end": {"from": end_dates[0], "to": end_dates[-1], "answers": len(end)},
            "questions_compared": len(common),
            "total_answers": len(answers),
            "days": len(dates),
            "brands": brands,
        }

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "metric": "mention_rate",
        "extractor": EXTRACTOR,
        "category": load_display(cat).get("en", {}).get("topic", ""),
        "category_id": cat["id"],
        "display": load_display(cat),
        "questions": questions,
        "brand_ko": brand_korean_names(cat["brands"]),
        "models": models,
    }


def fetch_rows():
    import psycopg
    from dotenv import load_dotenv
    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        out = conn.execute(ROWS_SQL, (EXTRACTOR,)).fetchall()
    return [{"run_date": d, "model": m, "question_id": q, "brands": b} for _, d, m, q, b in out]


def fetch_answers(cat=None, out=None):
    """Latest day's answers of one category with their brands, plus the aliases of those brands."""
    import yaml
    cat = cat or default_category()
    if out is None:
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            out = conn.execute(ANSWERS_SQL, (EXTRACTOR,)).fetchall()
    ids = {q["id"] for q in cat["questions"]}
    out = [r for r in out if r[2] in ids]
    with open(cat["brands"], encoding="utf-8") as f:
        aliases = yaml.safe_load(f)
    answers = [{"model": m, "label": model_label(m), "question_id": q, "question": question,
                "served": served if served and served != m else None,   # version that answered (fallback)
                "text": text, "brands": list(dict.fromkeys(brands)), "sentiment": sentiment or {}}
               for _, m, q, question, text, served, brands, sentiment in out]
    named = {b for a in answers for b in a["brands"]}
    return {"date": out[0][0] if out else None,
            "aliases": {b: aliases.get(b, [b]) for b in sorted(named)},
            "answers": answers}


def compute_stability(rows):
    """Answer stability from repeat samples, per model and brand (last 7 days).

    rows: (run_date, model, question_id, sample, [brands]). A group = one question on one day,
    asked 2+ times. For each brand: of the groups where it appeared at least once, the share where
    it appeared in EVERY sample. 100% = whenever the AI names it, it names it every time;
    50% = asking again often changes the answer.
    """
    groups = defaultdict(list)                       # (model, date, question) -> [set of brands per sample]
    for d, m, q, _s, brands in rows:
        groups[(m, d, q)].append(set(brands))
    out = {}
    for (m, _d, _q), samples in groups.items():
        if len(samples) < 2:
            continue
        mo = out.setdefault(m, {"groups": 0, "seen": defaultdict(int), "every": defaultdict(int)})
        mo["groups"] += 1
        for b in set().union(*samples):
            mo["seen"][b] += 1
            mo["every"][b] += all(b in s for s in samples)
    result = {}
    for m, mo in out.items():
        seen, every = mo["seen"], mo["every"]
        result[m] = {
            "groups": mo["groups"],
            "overall": round(100 * sum(every.values()) / sum(seen.values()), 1) if seen else None,
            "brands": {b: {"stability": round(100 * every[b] / n, 1), "groups": n} for b, n in seen.items()},
        }
    return result


def build_category(cat, rows, conn=None, answers_rows=None):
    """metrics + answers for one category; conn=None means rows-only (no DB extras)."""
    ids = {q["id"] for q in cat["questions"]}
    data = compute([r for r in rows if r["question_id"] in ids], cat)
    ans = None
    if conn is not None:
        stab = compute_stability([r for r in conn.execute(REPEATS_SQL, (EXTRACTOR,)).fetchall() if r[2] in ids])
        sent = compute_sentiment([r for r in conn.execute(SENTIMENT_SQL, (EXTRACTOR,)).fetchall() if r[3] in ids])
        agree, total = conn.execute(SENTIMENT_CHECK_SQL).fetchone()
        data["sentiment_check"] = {"agree": agree, "total": total}
        data["health"] = compute_health(conn.execute(HEALTH_SQL, (sorted(ids),)).fetchall(), *expected_per_day(cat))
        for m, st in stab.items():
            if m in data["models"]:
                data["models"][m]["stability"] = st
        for m, st in sent.items():
            if m in data["models"]:
                data["models"][m]["sentiment"] = st
        ans = fetch_answers(cat, answers_rows)
    return data, ans


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", help="JSON file with rows instead of reading the DB")
    args = ap.parse_args()
    rows = json.load(open(args.rows, encoding="utf-8")) if args.rows else fetch_rows()
    cats = load_categories(load_config())

    # Every category goes into the same two files: the default category at the top level (as
    # before), the others under "others". The dashboard switches between them with ?cat=.
    results = {}
    if args.rows:
        for c in cats:
            results[c["id"]] = build_category(c, rows)
    else:
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            answers_rows = conn.execute(ANSWERS_SQL, (EXTRACTOR,)).fetchall()
            cost = compute_cost(conn.execute(COST_SQL).fetchall())
            for c in cats:
                results[c["id"]] = build_category(c, rows, conn, answers_rows)

    listing = [{"id": c["id"], "display": c["display"], "questions": len(c["questions"])} for c in cats]
    main_id = cats[0]["id"]
    data = dict(results[main_id][0], categories=listing, cost=None if args.rows else cost,
                others={c["id"]: results[c["id"]][0] for c in cats[1:]})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    for c in cats:
        for d in results[c["id"]][0]["models"].values():
            top = ", ".join(f"{b['brand']} {b['end']}%" for b in d["brands"][:5])
            print(f"[{c['id']}] {d['label']}: {d['start']['from']} vs {d['end']['to']}, "
                  f"{d['questions_compared']} questions compared | top: {top}")
    print(f"wrote {OUT}")

    if not args.rows:   # full answer texts only come from the DB
        ans = dict(results[main_id][1], others={c["id"]: results[c["id"]][1] for c in cats[1:]})
        with open(ANSWERS_OUT, "w", encoding="utf-8") as f:
            json.dump(ans, f, ensure_ascii=False)
        print(f"wrote {ANSWERS_OUT}: " + ", ".join(f"{c['id']} {len(results[c['id']][1]['answers'])}" for c in cats)
              + f" answers from {ans['date']}")


if __name__ == "__main__":
    main()
