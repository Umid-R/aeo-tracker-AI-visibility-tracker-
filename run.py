"""Daily run: ask every question to every model and save the raw answers.

Usage:  python run.py
Safe to re-run on the same day: existing (date, model, question) rows are skipped.

Several API keys for one provider (GEMINI_API_KEY, GEMINI_API_KEY_2, ...): the questions are
split between them in turn (q01 -> key 1, q02 -> key 2, ...). When a key's daily quota runs out,
its questions move to the keys that still work; a key that is rejected (403, invalid) is dropped
the same way. The model stops only when every key is out.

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
                             answer_text, input_tokens, output_tokens, cost_usd, error)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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


def ask_with_keys(ask, model_name, question, keys, alive, start):
    """Ask one question, starting with key number `start` and moving on to the next key that
    still works. Keys that run out or get rejected are removed from `alive` (shared across questions).

    Returns (result, error, kind, key_number); kind "all_out" when no key is left.
    """
    error = None
    for k in [(start + i) % len(keys) for i in range(len(keys))]:
        if k not in alive:
            continue
        result, error, kind = call_with_retry(ask, model_name, question, keys[k])
        if kind != "key_out":
            return result, error, kind, k + 1
        alive.discard(k)
        why = ("was rejected (blocked or invalid)" if is_bad_key_error(Exception(error))
               else "is out of quota for today")
        print(f"[KEY]  {model_name}: key {k + 1} {why}"
              f"{' -> trying the next key' if alive else ''}")
    return None, error, "all_out", None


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

        def save(model, q, result, error):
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
                                      text, tin, tout, cost, error))
            counts["ok" if error is None else "failed"] += 1
            return tout

        for model in cfg["models"]:
            ask = PROVIDERS[model["provider"]]
            keys = api_keys(model["provider"])
            if not keys:
                print(f"[SKIP] {model['name']}: {API_KEY_ENV[model['provider']]} not set")
                continue
            if len(keys) > 1:
                print(f"[KEYS] {model['name']}: {len(keys)} keys, questions split between them")
            alive = set(range(len(keys)))
            tag = lambda n: f" key {n}" if len(keys) > 1 and n else ""  # noqa: E731

            todo = []
            for i, q in enumerate(cfg["questions"]):
                if conn.execute(EXISTS_SQL, (today, model["name"], q["id"])).fetchone():
                    counts["skipped"] += 1
                else:
                    todo.append((i, q))

            # pass 1: every question once; overloaded ones are put aside
            later, stopped = [], False
            for i, q in todo:
                result, error, kind, key_no = ask_with_keys(ask, model["name"], q["text"], keys, alive, i % len(keys))
                if kind == "ok":
                    print(f"[ok]   {model['name']} {q['id']}{tag(key_no)} ({save(model, q, result, None)} tokens)")
                elif kind == "overload":
                    later.append((i, q))
                    print(f"[BUSY] {model['name']} {q['id']}{tag(key_no)}: provider overloaded, will retry at the end")
                elif kind == "all_out":
                    save(model, q, None, error)
                    print(f"[STOP] {model['name']}: every key is out of quota at {q['id']}. "
                          f"Skipping its remaining questions; re-run after the quota resets.")
                    stopped = True
                    break
                else:
                    save(model, q, None, error)
                    print(f"[FAIL] {model['name']} {q['id']}{tag(key_no)}: {error}")
                time.sleep(pause)

            # pass 2: one more try for the overloaded ones, after a pause, on a different key
            if later and not stopped:
                print(f"[WAIT] {model['name']}: {len(later)} questions hit an overload; "
                      f"retrying them once in {retry_wait}s")
                time.sleep(retry_wait)
                for i, q in later:
                    result, error, kind, key_no = ask_with_keys(ask, model["name"], q["text"], keys, alive,
                                                                (i + 1) % len(keys))
                    if kind == "ok":
                        print(f"[ok]   {model['name']} {q['id']}{tag(key_no)} on retry "
                              f"({save(model, q, result, None)} tokens)")
                    else:
                        save(model, q, None, error)
                        print(f"[FAIL] {model['name']} {q['id']}{tag(key_no)} on retry: {error}")
                        if kind == "all_out":
                            print(f"[STOP] {model['name']}: every key is out of quota.")
                            break
                    time.sleep(pause)

    print(f"\nrun {run_id}: {counts['ok']} ok, {counts['failed']} failed, "
          f"{counts['skipped']} already done today")


if __name__ == "__main__":
    main()
