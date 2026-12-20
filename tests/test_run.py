"""Daily collection (run.py) with fake AI providers and a fake database: no API calls, no cost."""
import contextlib
import copy
import io
import types

import pytest
import yaml

import run
from categories import all_questions

OVERLOAD = "ServerError: 503 UNAVAILABLE. This model is currently experiencing high demand"
FORBIDDEN = "ClientError: 403 PERMISSION_DENIED"


def daily_quota(version):
    return f"ClientError: 429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier {version}"


class FakeDB:
    """Records every INSERT; nothing is ever 'already done today'."""
    def __init__(self):
        self.rows = []   # dicts: model, question_id, sample, served, error

    def execute(self, sql, params):
        if sql.strip().startswith("INSERT"):
            self.rows.append({"model": params[2], "question_id": params[3], "error": params[9],
                              "served": params[10], "sample": params[11]})
        return types.SimpleNamespace(fetchone=lambda: None)

    def ok(self, model, sample=None):
        return [r for r in self.rows if r["model"] == model and r["error"] is None
                and (sample is None or r["sample"] == sample)]


@pytest.fixture
def harness(monkeypatch):
    """Returns run_with(providers, keys, cfg_change) -> (db, calls, log)."""
    base_cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))

    def run_with(providers, keys=None, cfg_change=None):
        keys = keys or {}
        for var in ["GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"]:
            monkeypatch.setenv(var, keys.get(var, ""))
        monkeypatch.setenv("DATABASE_URL", "fake")
        cfg = copy.deepcopy(base_cfg)
        if cfg_change:
            cfg_change(cfg)
        db, calls = FakeDB(), []

        def wrap(name, fn):
            def call(version, question, key):
                calls.append((name, version, key, question))
                return fn(version, question, key, calls)
            return call

        unused = lambda *a: pytest.fail("provider without a key was called")  # noqa: E731
        fakes = {k: providers.get(k, unused) for k in ["gemini", "openai", "claude"]}
        monkeypatch.setattr(run, "PROVIDERS", {k: wrap(k, f) for k, f in fakes.items()})
        monkeypatch.setattr(run, "psycopg", types.SimpleNamespace(connect=lambda *a, **k: contextlib.nullcontext(db)))
        monkeypatch.setattr(run, "yaml", types.SimpleNamespace(safe_load=lambda f: cfg))
        monkeypatch.setattr(run, "load_dotenv", lambda: None)
        monkeypatch.setattr(run.time, "sleep", lambda s: None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            run.main()
        return db, calls, out.getvalue()
    return run_with


CFG = yaml.safe_load(open("config.yaml", encoding="utf-8"))
FIRST_Q = CFG["questions"][0]["text"]
DAILY = len(all_questions(CFG))                                   # every category, sample 1
REPEATS = len(CFG["repeat"]["questions"]) * (CFG["repeat"]["times"] - 1)
TOTAL = DAILY + REPEATS


def answer(*_):
    return ("Mega Coffee and Starbucks", 10, 20)


def raise_(msg):
    def fn(*_):
        raise Exception(msg)
    return fn


ALL_KEYS = {"GEMINI_API_KEY": "g1", "OPENAI_API_KEY": "o1", "ANTHROPIC_API_KEY": "a1"}


def test_normal_day_collects_every_category_plus_repeats(harness):
    db, _, _ = harness({"gemini": answer, "openai": answer, "claude": answer}, ALL_KEYS)
    for model in ["gemini-flash", "gpt-6-luna", "claude-haiku-5-5"]:
        assert len(db.ok(model, sample=1)) == DAILY
        qids = {r["question_id"] for r in db.ok(model, sample=1)}
        assert {"q01", "q20", "d01", "d12"} <= qids          # coffee and delivery questions
        assert len(db.ok(model, sample=2)) == 10 and len(db.ok(model, sample=3)) == 10


def test_round_one_is_saved_before_any_repeat(harness):
    db, _, _ = harness({"openai": answer}, {"OPENAI_API_KEY": "o1"})
    samples = [r["sample"] for r in db.rows if r["model"] == "gpt-6-luna"]
    assert samples[:DAILY] == [1] * DAILY and set(samples[DAILY:]) == {2, 3}


def test_repeats_can_be_switched_off(harness):
    db, _, _ = harness({"openai": answer}, {"OPENAI_API_KEY": "o1"},
                       cfg_change=lambda c: c["repeat"].update(times=1))
    assert len(db.rows) == DAILY


def test_model_without_key_is_skipped(harness):
    db, calls, log = harness({"openai": answer}, {"OPENAI_API_KEY": "o1"})
    assert not db.ok("gemini-flash") and "[SKIP] gemini-flash" in log
    assert {c[0] for c in calls} == {"openai"}


def test_gemini_falls_back_to_next_version_without_retrying(harness):
    busy_38 = lambda v, *a: raise_(OVERLOAD)() if v == "gemini-3.8-flash" else answer()  # noqa: E731
    db, calls, _ = harness({"gemini": busy_38}, {"GEMINI_API_KEY": "g1"})
    assert {r["served"] for r in db.ok("gemini-flash")} == {"gemini-3.7-flash"}
    # overload is not retried on the spot: exactly one 3.8 try per question
    tries_38 = [c for c in calls if c[1] == "gemini-3.8-flash"]
    assert len(tries_38) == len(db.ok("gemini-flash"))


def test_quota_out_on_one_version_moves_to_next_version(harness):
    def fn(v, q, key, calls):
        if v == "gemini-3.8-flash" and sum(1 for c in calls if c[1] == v) > 5:
            raise Exception(daily_quota(v))
        return answer()
    db, _, log = harness({"gemini": fn}, {"GEMINI_API_KEY": "g1"})
    served = [r["served"] for r in db.ok("gemini-flash", sample=1)]
    assert served.count("gemini-3.8-flash") == 5 and len(served) == DAILY
    assert "out of today's quota for gemini-3.8-flash" in log


def test_rejected_key_is_dropped_and_other_key_takes_over(harness):
    def fn(v, q, key, calls):
        if key == "bad":
            raise Exception(FORBIDDEN)
        return answer()
    db, calls, log = harness({"gemini": fn}, {"GEMINI_API_KEY": "good", "GEMINI_API_KEY_2": "bad"})
    assert len(db.ok("gemini-flash", sample=1)) == DAILY
    assert sum(1 for c in calls if c[2] == "bad") == 1          # tried once, then skipped
    assert "key 2 was rejected" in log


def test_every_key_out_of_quota_stops_cleanly(harness):
    def fn(v, q, key, calls):
        if len(calls) > 10:
            raise Exception(daily_quota(v))
        return answer()
    db, _, log = harness({"gemini": fn}, {"GEMINI_API_KEY": "g1"})
    assert len(db.ok("gemini-flash")) == 10
    assert "[STOP] gemini-flash" in log


def test_brake_when_provider_is_down(harness):
    # Everything overloaded: stop after 2 questions in a row fail on every option,
    # wait, try 2 more, then leave the rest for the next run. Calls stay small.
    db, calls, log = harness({"gemini": raise_(OVERLOAD)}, {"GEMINI_API_KEY": "g1"})
    assert len(calls) <= 12                         # 2 questions x 3 versions, twice
    assert not db.ok("gemini-flash")
    assert len([r for r in db.rows if r["sample"] == 1]) == DAILY   # every daily question recorded as failed
    assert "[PAUSE]" in log


def test_per_minute_limit_is_retried_on_same_key(harness):
    def fn(v, q, key, calls):
        if len(calls) == 1:
            raise Exception("429 RESOURCE_EXHAUSTED: requests per minute")
        return answer()
    db, calls, _ = harness({"openai": fn}, {"OPENAI_API_KEY": "o1"})
    assert len(db.ok("gpt-6-luna")) == TOTAL and len(calls) == TOTAL + 1


def test_models_run_at_the_same_time(harness):
    # Gemini's first answer waits until GPT has answered once. Run one after another,
    # Gemini (first in config) would wait forever; run in parallel, both finish.
    import threading
    gpt_started = threading.Event()

    def gemini(*a):
        assert gpt_started.wait(timeout=5), "GPT never started while Gemini was running"
        return answer()

    def gpt(*a):
        gpt_started.set()
        return answer()
    db, _, _ = harness({"gemini": gemini, "openai": gpt}, {"GEMINI_API_KEY": "g1", "OPENAI_API_KEY": "o1"})
    assert len(db.ok("gemini-flash")) == TOTAL and len(db.ok("gpt-6-luna")) == TOTAL


def test_one_model_crashing_does_not_stop_the_others(harness, monkeypatch):
    real = run.ask_with_fallback

    def crash_gemini(ask, display, *a):
        if display == "gemini-flash":
            raise RuntimeError("unexpected bug")
        return real(ask, display, *a)
    monkeypatch.setattr(run, "ask_with_fallback", crash_gemini)
    db, _, log = harness({"gemini": answer, "openai": answer}, {"GEMINI_API_KEY": "g1", "OPENAI_API_KEY": "o1"})
    assert "[CRASH] gemini-flash" in log
    assert len(db.ok("gpt-6-luna")) == TOTAL


def test_slow_model_stops_at_its_time_limit(harness, monkeypatch):
    # Fake clock: every Gemini call takes 2 "minutes". With a 25-minute limit Gemini stops
    # after about 13 questions, saves what it has, and GPT is unaffected.
    now = {"t": 0.0}
    monkeypatch.setattr(run, "clock", lambda: now["t"])

    def slow_gemini(*a):
        now["t"] += 120
        return answer()
    db, calls, log = harness({"gemini": slow_gemini, "openai": answer},
                             {"GEMINI_API_KEY": "g1", "OPENAI_API_KEY": "o1"},
                             cfg_change=lambda c: c.update(max_minutes_per_model=25))
    gem = db.ok("gemini-flash")
    assert 12 <= len(gem) <= 13
    assert "[TIME] gemini-flash" in log
    assert len(db.ok("gpt-6-luna")) == TOTAL


def test_no_retry_pass_when_the_wait_would_pass_the_limit(harness, monkeypatch):
    # 1 "minute" per call. q01 is overloaded on all 3 versions (3 calls), the others answer:
    # pass 1 ends at minute DAILY + 2. A limit 1 minute later leaves no room for the 2-minute retry wait,
    # so q01 is recorded as failed right away instead of waiting.
    now = {"t": 0.0}
    monkeypatch.setattr(run, "clock", lambda: now["t"])
    waits = []
    monkeypatch.setattr(run.time, "sleep", lambda s: waits.append(s))

    def gemini(v, q, key, calls):
        now["t"] += 60
        if q == FIRST_Q:
            raise Exception(OVERLOAD)
        return answer()
    db, calls, log = harness({"gemini": gemini}, {"GEMINI_API_KEY": "g1"},
                             cfg_change=lambda c: c.update(max_minutes_per_model=DAILY + 3, repeat={"times": 1, "questions": []}))
    assert len(db.ok("gemini-flash")) == DAILY - 1
    failed = [r for r in db.rows if r["error"]]
    assert len(failed) == 1 and "time limit" in failed[0]["error"]
    assert 120 not in waits                         # never sat through the retry wait
    assert "no time left to retry" in log


def test_short_quota_is_shared_between_categories(harness):
    # Gemini can answer only 10 questions today: they must not all go to coffee.
    def fn(v, q, key, calls):
        if len(calls) > 10:
            raise Exception(daily_quota(v))
        return answer()
    db, _, _ = harness({"gemini": fn}, {"GEMINI_API_KEY": "g1"})
    got = [r["question_id"] for r in db.ok("gemini-flash")]
    assert len(got) == 10
    assert sum(q.startswith("d") for q in got) == 5 and sum(q.startswith("q") for q in got) == 5
