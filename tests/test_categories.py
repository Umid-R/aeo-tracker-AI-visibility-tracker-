"""Categories: the delivery-app market next to the coffee example."""
import pytest
import yaml

from categories import all_questions, category_of, load_categories, load_config
from export_metrics import build_category, expected_per_day
from extract import compile_patterns, extract_v1


@pytest.fixture(scope="module")
def delivery():
    return compile_patterns(yaml.safe_load(open("brands_delivery.yaml", encoding="utf-8")))


def found(text, patterns):
    return [(m["brand"], m["position"]) for m in extract_v1(text, patterns)]


def test_both_categories_load_with_unique_question_ids():
    cats = load_categories(load_config())
    assert [c["id"] for c in cats] == ["coffee", "delivery"]
    assert len(all_questions(load_config())) == 32
    cat_of = category_of(load_config())
    assert cat_of["q01"] == "coffee" and cat_of["d01"] == "delivery"


def test_duplicate_question_ids_are_rejected():
    cfg = load_config()
    cfg["categories"][0]["questions"].append({"id": "q01", "text": "duplicate"})
    with pytest.raises(ValueError, match="q01"):
        load_categories(cfg)


def test_delivery_brands_in_english_and_korean(delivery):
    assert found("Most people use Baemin, then Coupang Eats and Yogiyo.", delivery) == \
        [("Baemin", 1), ("Coupang Eats", 2), ("Yogiyo", 3)]
    assert found("배민이랑 쿠팡이츠가 제일 많이 쓰여요", delivery) == [("Baemin", 1), ("Coupang Eats", 2)]
    assert found("배달의민족(배민)이 1위예요", delivery) == [("Baemin", 1)]   # two names, one brand


def test_delivery_names_that_are_normal_words_do_not_match(delivery):
    assert found("Take the shuttle bus to the airport.", delivery) == []
    assert found("Shuttle Delivery is popular with foreigners.", delivery) == [("Shuttle Delivery", 1)]


def test_metrics_are_split_by_category():
    cats = load_categories(load_config())
    rows = [{"run_date": "2026-12-18", "model": "gpt", "question_id": "d01", "brands": ["Baemin"]},
            {"run_date": "2026-12-18", "model": "gpt", "question_id": "q01", "brands": ["Starbucks"]}]
    coffee, _ = build_category(cats[0], rows)
    deliv, _ = build_category(cats[1], rows)
    assert [b["brand"] for b in coffee["models"]["gpt"]["brands"] if b["end"]] == ["Starbucks"]
    assert [b["brand"] for b in deliv["models"]["gpt"]["brands"] if b["end"]] == ["Baemin"]
    assert deliv["category_id"] == "delivery" and deliv["display"]["en"]["unit"] == "app"
    assert expected_per_day(cats[1]) == (12, 0)        # no repeat sampling outside the default category


def test_questions_alternate_between_categories():
    from categories import interleaved_questions
    ids = [q["id"] for q in interleaved_questions(load_config())]
    assert ids[:4] == ["q01", "d01", "q02", "d02"]
    assert len(ids) == 32 and ids[-1] == "q20"        # coffee has more questions: its last ones come at the end
