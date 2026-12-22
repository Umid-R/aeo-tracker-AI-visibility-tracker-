"""Dashboard numbers (export_metrics.py)."""
import pytest

from export_metrics import (brand_korean_names, compute, compute_stability, load_questions,
                            model_label)


def row(day, q, brands, model="m"):
    return {"run_date": day, "model": model, "question_id": q, "brands": brands}


@pytest.fixture
def two_days():
    # q01 is an English question, q16 a Korean one (see config.yaml)
    return [
        row("2026-12-01", "q01", ["A", "B"]), row("2026-12-01", "q16", ["B"]),
        row("2026-12-02", "q01", ["A"]),      row("2026-12-02", "q16", ["A", "B"]),
    ]


def brand(data, name, model="m"):
    return next(b for b in data["models"][model]["brands"] if b["brand"] == name)


def test_mention_rate_and_change(two_days):
    d = compute(two_days)
    a, b = brand(d, "A"), brand(d, "B")
    assert (a["start"], a["end"], a["change"]) == (50.0, 100.0, 50.0)
    assert (b["start"], b["end"], b["change"]) == (100.0, 50.0, -50.0)


def test_average_order_is_position_among_named_chains(two_days):
    d = compute(two_days)
    assert brand(d, "A")["order_end"] == 1.0      # named first in both day-2 answers
    assert brand(d, "B")["order_end"] == 2.0      # named second in its one day-2 answer


def test_daily_series(two_days):
    daily = compute(two_days)["models"]["m"]["daily"]
    assert daily["dates"] == ["2026-12-01", "2026-12-02"]
    assert daily["answers"] == [2, 2]
    assert daily["rates"]["A"] == [50.0, 100.0]
    assert daily["rates"]["B"] == [100.0, 50.0]


def test_english_vs_korean_split(two_days):
    recent = compute(two_days)["models"]["m"]["recent"]
    assert (recent["en_answers"], recent["ko_answers"]) == (2, 2)
    assert recent["lang"]["A"] == {"en": 100.0, "ko": 50.0}
    assert recent["lang"]["B"] == {"en": 50.0, "ko": 100.0}


def test_question_heatmap_rates(two_days):
    by_q = compute(two_days)["models"]["m"]["recent"]["by_question"]
    assert by_q["q01"]["rates"] == {"A": 100.0, "B": 50.0}
    assert by_q["q16"]["rates"] == {"A": 50.0, "B": 100.0}


def test_stability_from_repeat_samples():
    rows = [  # (run_date, model, question_id, sample, brands)
        ("2026-12-08", "claude", "q01", 1, ["Mega", "Starbucks"]),
        ("2026-12-08", "claude", "q01", 2, ["Mega"]),
        ("2026-12-08", "claude", "q01", 3, ["Mega", "Starbucks"]),
        ("2026-12-08", "gemini", "q01", 1, ["Mega"]),          # one sample only: no stability
    ]
    s = compute_stability(rows)
    assert s["claude"]["brands"]["Mega"]["stability"] == 100.0       # named in all 3
    assert s["claude"]["brands"]["Starbucks"]["stability"] == 0.0    # named in 2 of 3
    assert s["claude"]["overall"] == 50.0
    assert "gemini" not in s


@pytest.mark.parametrize("raw, label", [
    ("gemini-3.6-flash", "Gemini 3.6 Flash"),
    ("gpt-6-luna", "GPT 6 Luna"),
    ("claude-haiku-5-5", "Claude Haiku 5.5"),
    ("gemini-flash", "Gemini Flash"),
])
def test_model_label(raw, label):
    assert model_label(raw) == label


def test_questions_and_languages():
    qs = {q["id"]: q["lang"] for q in load_questions()}
    assert len(qs) == 20
    assert qs["q01"] == "en" and qs["q16"] == "ko"


def test_korean_brand_names():
    ko = brand_korean_names()
    assert ko["Mega Coffee"] == "메가커피"
    assert ko["Starbucks"] == "스타벅스"


def test_sentiment_shares_count_only_labeled_mentions():
    from export_metrics import compute_sentiment
    rows = [("gpt", "Mega", "positive"), ("gpt", "Mega", "positive"), ("gpt", "Mega", "negative"),
            ("gpt", "Mega", None),                      # not labeled yet: counts as a mention only
            ("gpt", "Starbucks", "neutral"),
            ("claude", "Mega", None)]                   # nothing labeled: model left out
    out = compute_sentiment(rows)
    assert set(out) == {"gpt"}
    mega = out["gpt"]["brands"]["Mega"]
    assert (mega["pos"], mega["neu"], mega["neg"], mega["n"], mega["mentions"]) == (66.7, 0.0, 33.3, 3, 4)
    assert out["gpt"]["brands"]["Starbucks"]["neu"] == 100.0
    assert out["gpt"]["rated"] == 4 and out["gpt"]["mentions"] == 5


def test_dashboard_words_come_from_config(two_days):
    out = compute(two_days)
    assert out["display"]["en"]["item"] == "coffee chain"
    assert out["display"]["ko"]["unit"] == "체인"
    assert out["category"] == "Coffee chains in Korea"


def test_health_has_one_cell_per_model_per_day():
    from export_metrics import compute_health, expected_per_day
    rows = [("2026-12-09", "claude", 15, 0, 0), ("2026-12-09", "gpt", 20, 20, 0),
            ("2026-12-10", "gpt", 20, 0, 1)]
    h = compute_health(rows, 20, 20)
    assert h["dates"] == ["2026-12-09", "2026-12-10"]
    assert h["models"]["claude"] == [{"ok": 15, "rep": 0, "failed": 0}, None]   # no Claude run on Dec 10
    assert h["models"]["gpt"][1] == {"ok": 20, "rep": 0, "failed": 1}
    assert expected_per_day() == (20, 20)        # 20 questions; 10 repeat questions x 2 extra samples


def test_cost_totals_per_model_and_per_day():
    from export_metrics import compute_cost
    rows = [("2026-12-20", "gpt", 0.010, 1000, 2000, 40), ("2026-12-21", "gpt", 0.012, 1100, 2100, 40),
            ("2026-12-20", "gemini", 0.0, 900, 1800, 20), ("2026-12-21", "gemini", 0.0, 900, 1700, 18)]
    c = compute_cost(rows)
    assert c["days"] == 2 and c["usd"] == 0.022 and c["per_day"] == 0.011 and c["per_month"] == 0.33
    gpt = c["models"]["gpt"]
    assert gpt["answers"] == 80 and gpt["per_answer"] == round(0.022 / 80, 6) and gpt["days"]["2026-12-21"] == 0.012
    assert c["models"]["gemini"]["usd"] == 0 and c["models"]["gemini"]["tokens_out"] == 3500
    assert compute_cost([])["usd"] == 0
