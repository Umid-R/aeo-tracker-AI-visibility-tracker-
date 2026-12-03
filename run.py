"""Daily run: ask every question to every model and save the raw answers.

Usage:  python run.py
Safe to re-run on the same day: existing (date, model, question) rows are skipped.

Several API keys for one provider (GEMINI_API_KEY, GEMINI_API_KEY_2, ...): the questions are
split between them in turn (q01 -> key 1, q02 -> key 2, ...). When a key's daily quota runs out,
its questions move to the keys that still work; a key that is rejected (403, invalid) is dropped
the same way. The model stops only when every key is out.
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


def call_with_retry(fn, model_name, question, api_key):
    """Retry temporary errors (503 overload, per-minute 429) with waits: 5s, 10s.

    Returns (result, error_text, quota_exhausted).
    """
    for attempt in range(MAX_RETRIES):
        try:
            return fn(model_name, question, api_key), None, False
        except Exception as e:  # noqa: BLE001 - we want to log any API failure
            error = f"{type(e).__name__}: {e}"
            if is_daily_quota_error(e) or is_bad_key_error(e):
                return None, error, True
            if attempt == MAX_RETRIES - 1:
                return None, error, False
            time.sleep(5 * 2 ** attempt)


def ask_with_keys(ask, model_name, question, keys, alive, start):
    """Ask one question, starting with key number `start` and moving on to the next key that
    still has quota. Keys that run out are removed from `alive` (shared across questions).

    Returns (result, error, all_keys_out, key_number).
    """
    error = None
    for k in [(start + i) % len(keys) for i in range(len(keys))]:
        if k not in alive:
            continue
        result, error, quota_exhausted = call_with_retry(ask, model_name, question, keys[k])
        if not quota_exhausted:
            return result, error, False, k + 1
        alive.discard(k)
        why = "was rejected (blocked or invalid)" if "PERMISSION_DENIED" in (error or "") or "API_KEY_INVALID" in (error or "") \
            or "API key not valid" in (error or "") else "is out of quota for today"
        print(f"[KEY]  {model_name}: key {k + 1} {why}"
              f"{' -> trying the next key' if alive else ''}")
    return None, error, True, None


def main():
    # Print each line right away; otherwise GitHub Actions shows nothing until the run ends
    sys.stdout.reconfigure(line_buffering=True)
    load_dotenv()
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    today = datetime.date.today()
    run_id = f"{today}-{uuid.uuid4().hex[:6]}"
    pause = cfg.get("sleep_between_calls", 0)
    ok = failed = skipped = 0

    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        for model in cfg["models"]:
            ask = PROVIDERS[model["provider"]]
            keys = api_keys(model["provider"])
            if not keys:
                print(f"[SKIP] {model['name']}: {API_KEY_ENV[model['provider']]} not set")
                continue
            if len(keys) > 1:
                print(f"[KEYS] {model['name']}: {len(keys)} keys, questions split between them")
            alive = set(range(len(keys)))

            for i, q in enumerate(cfg["questions"]):
                if conn.execute(EXISTS_SQL, (today, model["name"], q["id"])).fetchone():
                    skipped += 1
                    continue

                result, error, all_out, key_no = ask_with_keys(
                    ask, model["name"], q["text"], keys, alive, start=i % len(keys))
                if result:
                    text, tin, tout = result
                    cost = ((tin or 0) * model["price_in"] + (tout or 0) * model["price_out"]) / 1_000_000
                else:
                    text = tin = tout = cost = None

                # A failed row is replaced if a later run the same day succeeds
                if error is None:
                    conn.execute(
                        "DELETE FROM raw_answers WHERE run_date=%s AND model=%s AND question_id=%s",
                        (today, model["name"], q["id"]),
                    )
                conn.execute(INSERT_SQL, (run_id, today, model["name"], q["id"], q["text"],
                                          text, tin, tout, cost, error))

                tag = f" key {key_no}" if len(keys) > 1 and key_no else ""
                if all_out:
                    failed += 1
                    print(f"[STOP] {model['name']}: daily quota used up on every key at {q['id']}. "
                          f"Skipping its remaining questions; re-run after the quota resets.")
                    break  # move on to the next model
                if error:
                    failed += 1
                    print(f"[FAIL] {model['name']} {q['id']}{tag}: {error}")
                else:
                    ok += 1
                    print(f"[ok]   {model['name']} {q['id']}{tag} ({tout} tokens)")
                time.sleep(pause)

    print(f"\nrun {run_id}: {ok} ok, {failed} failed, {skipped} already done today")

if __name__ == "__main__":
    main()
