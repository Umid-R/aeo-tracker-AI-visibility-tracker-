"""Daily run: ask every question to every model and save the raw answers.

Usage:  python run.py
Safe to re-run on the same day: existing (date, model, question) rows are skipped.

Several API keys for one provider (GEMINI_API_KEY, GEMINI_API_KEY_2, ...): the questions are
split between them in turn (q01 -> key 1, q02 -> key 2, ...). When a key's daily quota runs out,
its questions move to the keys that still work; a key that is rejected (403, invalid) is dropped
the same way. The model stops only when every key is out.

Version fallback (config `fallback:`, e.g. gemini-3.8-flash -> 3.7 -> 3.6): each question tries every
version on a key before moving to the next key. Answers are stored under the model's family name
(e.g. gemini-flash) with the version that actually answered in `served_model`. Free quota is per key
per version, so fallback also gives more daily room.

Overloads (503 / 504 / timeouts) are not retried right away: retrying an overloaded provider
mostly fails again and still uses up free quota. Those questions are asked once more at the end,
after `overload_retry_wait` seconds, on a different key.
"""
import datetime
import os
import sys
import time
import uuid

import psycopg
import yaml
from dotenv import load_dotenv

from providers import API_KEY_ENV, PROVIDERS, api_keys

MAX_RETRIES = 3

INSERT_SQL = """
    INSERT INTO raw_answers (run_id, run_date, model, question_id, question,
                             answer_text, input_tokens, output_tokens, cost_usd, error, served_model)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (run_date, model, question_id) DO NOTHING
"""

EXISTS_SQL = """
    SELECT 1 FROM raw_answers
    WHERE run_date = %s AND model = %s AND question_id = %s AND error IS NULL
"""


def is_daily_quota_error(err: Exception) -> bool:
    """True when the daily quota is used up: retrying today is pointless.

    Per-minute limits (also 429) are NOT daily: those are worth retrying after a wait.
    Gemini puts the quota id in the message, e.g. '...RequestsPerDay...'.
    """
    msg = str(err)
    if "RESOURCE_EXHAUSTED" in msg and "PerDay" in msg:  # Gemini free tier
        return True
    # Paid APIs: out of credit / spending limit hit. Retrying won't help until you top up.
    return "insufficient_quota" in msg or "credit balance is too low" in msg


def is_bad_key_error(err: Exception) -> bool:
    """True when this key can't be used at all (blocked project, invalid key, API not enabled).

    Retrying with the same key is pointless; another key may still work.
    """
    msg = str(err)
    return "PERMISSION_DENIED" in msg or "API_KEY_INVALID" in msg or "API key not valid" in msg


def is_overload_error(err: Exception) -> bool:
    """True when the provider is overloaded / too slow right now (503, 504, 500, 529, our timeout).

    Retrying right away almost always fails again and still uses up daily quota,
    so these questions are put aside and retried once at the end of the model's run.
    """
    msg, kind = str(err), type(err).__name__
    return ("UNAVAILABLE" in msg or "DEADLINE_EXCEEDED" in msg or "503" in msg or "504" in msg
            or "500 INTERNAL" in msg or "overloaded" in msg.lower() or "Timeout" in kind)


def call_with_retry(fn, model_name, question, api_key):
    """Call once; retry only short-lived errors (e.g. per-minute 429) with waits 5s, 10s.

    Returns (result, error_text, kind) with kind one of:
      "ok"        - got an answer
      "key_out"   - this key is out of daily quota or rejected: try another key
      "overload"  - provider busy (503/504/timeout): no retry now, try again at the end
      "error"     - anything else, after MAX_RETRIES tries
    """
    for attempt in range(MAX_RETRIES):
        try:
            return fn(model_name, question, api_key), None, "ok"
        except Exception as e:  # noqa: BLE001 - we want to log any API failure
            error = f"{type(e).__name__}: {e}"
            if is_daily_quota_error(e) or is_bad_key_error(e):
                return None, error, "key_out"
            if is_overload_error(e):
                return None, error, "overload"
            if attempt == MAX_RETRIES - 1:
                return None, error, "error"
            time.sleep(5 * 2 ** attempt)


def ask_with_fallback(ask, display, question, keys, versions, state, start):
    """Ask one question. For each key (starting at `start`), try each model version in order
    (e.g. 3.8 -> 3.7 -> 3.6); on overload or quota for that version, try the next version,
    then the next key.

    `state` is shared across questions of one model: {"bad_keys": set(), "dead": set((key, version))}.
    A version out of daily quota on a key is "dead" for the rest of the run (free quota is per
    key per model); a rejected key (403 / invalid) is skipped entirely.

    Returns (result, error, kind, key_number, version_used):
      kind "ok" | "overload" (try again later) | "error" | "all_out" (every key x version out of quota)
    """
    last_error, saw_overload, saw_error = None, False, False
    for k in [(start + i) % len(keys) for i in range(len(keys))]:
        if k in state["bad_keys"]:
            continue
        for v in versions:
            if (k, v) in state["dead"]:
                continue
            result, error, kind = call_with_retry(ask, v, question, keys[k])
            if kind == "ok":
                return result, None, "ok", k + 1, v
            last_error = error
            if kind == "key_out":
                if is_bad_key_error(Exception(error)):
                    state["bad_keys"].add(k)
                    print(f"[KEY]  {display}: key {k + 1} was rejected (blocked or invalid), skipping it")
                    break                                   # next key
                state["dead"].add((k, v))
                print(f"[KEY]  {display}: key {k + 1} is out of today's quota for {v}")
            elif kind == "overload":
                saw_overload = True
                print(f"[BUSY] {display}: {v} on key {k + 1} overloaded -> trying the next option")
            else:
                saw_error = True
    usable = [(k, v) for k in range(len(keys)) if k not in state["bad_keys"]
              for v in versions if (k, v) not in state["dead"]]
    if not usable:
        return None, last_error, "all_out", None, None
    return None, last_error, ("overload" if saw_overload else "error" if saw_error else "all_out"), None, None


def main():
    # Print each line right away; otherwise GitHub Actions shows nothing until the run ends
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    load_dotenv()
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    today = datetime.date.today()
    run_id = f"{today}-{uuid.uuid4().hex[:6]}"
    pause = cfg.get("sleep_between_calls", 0)
    retry_wait = cfg.get("overload_retry_wait", 120)
    counts = {"ok": 0, "failed": 0, "skipped": 0}

    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:

        def save(model, q, result, error, served=None):
            if result:
                text, tin, tout = result
                cost = ((tin or 0) * model["price_in"] + (tout or 0) * model["price_out"]) / 1_000_000
            else:
                text = tin = tout = cost = None
            # A failed row is replaced if a later run the same day succeeds
            if error is None:
                conn.execute("DELETE FROM raw_answers WHERE run_date=%s AND model=%s AND question_id=%s",
                             (today, model["name"], q["id"]))
            conn.execute(INSERT_SQL, (run_id, today, model["name"], q["id"], q["text"],
                                      text, tin, tout, cost, error, served))
            counts["ok" if error is None else "failed"] += 1
            return tout

        for model in cfg["models"]:
            ask = PROVIDERS[model["provider"]]
            keys = api_keys(model["provider"])
            if not keys:
                print(f"[SKIP] {model['name']}: {API_KEY_ENV[model['provider']]} not set")
                continue
            # versions to try in order; a model without `fallback` just uses its own name
            versions = model.get("fallback") or [model["name"]]
            if len(keys) > 1 or len(versions) > 1:
                print(f"[KEYS] {model['name']}: {len(keys)} key(s) x {len(versions)} version(s) "
                      f"({' -> '.join(versions)})")
            state = {"bad_keys": set(), "dead": set()}

            def tag(n, v):
                parts = ([f"key {n}"] if len(keys) > 1 and n else []) + ([v] if len(versions) > 1 and v else [])
                return f" ({', '.join(parts)})" if parts else ""

            todo = []
            for i, q in enumerate(cfg["questions"]):
                if conn.execute(EXISTS_SQL, (today, model["name"], q["id"])).fetchone():
                    counts["skipped"] += 1
                else:
                    todo.append((i, q))

            # pass 1: every question once; overloaded ones are put aside.
            # Brake: 2 questions in a row overloaded on every option = provider is down right now,
            # so stop hammering it and leave the rest for the end pass / the next run.
            later, stopped, busy_streak = [], False, 0
            for n, (i, q) in enumerate(todo):
                if busy_streak >= 2:
                    rest = todo[n:]
                    later.extend(rest)
                    print(f"[PAUSE] {model['name']}: provider looks down; leaving {len(rest)} more questions for later")
                    break
                result, error, kind, key_no, used = ask_with_fallback(
                    ask, model["name"], q["text"], keys, versions, state, i % len(keys))
                busy_streak = busy_streak + 1 if kind == "overload" else 0
                if kind == "ok":
                    print(f"[ok]   {model['name']} {q['id']}{tag(key_no, used)} "
                          f"({save(model, q, result, None, used)} tokens)")
                elif kind == "overload":
                    later.append((i, q))
                    print(f"[LATER] {model['name']} {q['id']}: every option overloaded, will retry at the end")
                elif kind == "all_out":
                    save(model, q, None, error)
                    print(f"[STOP] {model['name']}: every key and version is out of quota at {q['id']}. "
                          f"Skipping its remaining questions; the next run picks them up.")
                    stopped = True
                    break
                else:
                    save(model, q, None, error)
                    print(f"[FAIL] {model['name']} {q['id']}: {error}")
                time.sleep(pause)

            # pass 2: one more try for the overloaded ones, after a pause, on a different key
            if later and not stopped:
                print(f"[WAIT] {model['name']}: {len(later)} questions hit an overload; "
                      f"retrying them once in {retry_wait}s")
                time.sleep(retry_wait)
                busy_streak = 0
                for n, (i, q) in enumerate(later):
                    if busy_streak >= 2:              # still down: record the rest, the next run retries them
                        for _, q2 in later[n:]:
                            save(model, q2, None, f"Overloaded: {model['name']} unavailable on every key/version")
                        print(f"[PAUSE] {model['name']}: still overloaded; {len(later) - n} questions left for the next run")
                        break
                    result, error, kind, key_no, used = ask_with_fallback(
                        ask, model["name"], q["text"], keys, versions, state, (i + 1) % len(keys))
                    busy_streak = busy_streak + 1 if kind == "overload" else 0
                    if kind == "ok":
                        print(f"[ok]   {model['name']} {q['id']}{tag(key_no, used)} on retry "
                              f"({save(model, q, result, None, used)} tokens)")
                    else:
                        save(model, q, None, error)
                        print(f"[FAIL] {model['name']} {q['id']} on retry (the next run tries again): {error}")
                        if kind == "all_out":
                            print(f"[STOP] {model['name']}: every key is out of quota.")
                            break
                    time.sleep(pause)

    print(f"\nrun {run_id}: {counts['ok']} ok, {counts['failed']} failed, "
          f"{counts['skipped']} already done today")


if __name__ == "__main__":
    main()
