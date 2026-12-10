"""sentiment.py: building the request and checking the model's reply (no API calls)."""
from sentiment import build_prompt, parse_reply, score

BATCH = [(11, "Mega Coffee is great, avoid Starbucks.", ["Mega Coffee", "Starbucks"]),
         (12, "메가커피가 싸요", ["Mega Coffee"])]


def test_prompt_lists_every_answer_and_its_brands():
    p = build_prompt(BATCH)
    assert "answer_id=11" in p and "answer_id=12" in p
    assert "brands to label: Mega Coffee, Starbucks" in p and "메가커피가 싸요" in p


def test_reply_keeps_only_requested_pairs_and_valid_labels():
    reply = """```json
    {"results": [
      {"answer_id": 11, "brand": "Mega Coffee", "sentiment": "Positive"},
      {"answer_id": 11, "brand": "Starbucks", "sentiment": "negative"},
      {"answer_id": 11, "brand": "Ediya", "sentiment": "positive"},
      {"answer_id": 12, "brand": "Mega Coffee", "sentiment": "great"},
      {"answer_id": "99", "brand": "Mega Coffee", "sentiment": "neutral"}
    ]}
    ```"""
    assert parse_reply(reply, BATCH) == {(11, "Mega Coffee"): "positive", (11, "Starbucks"): "negative"}


def test_broken_reply_gives_nothing_instead_of_crashing():
    for bad in ["", "sorry, I can't", "{not json}", '{"results": "x"}', None]:
        assert parse_reply(bad, BATCH) == {}


def test_score_against_hand_labels():
    out = score([("positive", "positive"), ("positive", "neutral"), ("negative", "negative"), ("neutral", "neutral")])
    assert "3/4 = 75.0%" in out and "positive -> neutral" in out
    assert "No overlap" in score([])
