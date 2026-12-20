"""Categories (markets) the tracker follows, read from config.yaml.

The default category is the top level of config.yaml (questions, display, brands.yaml): the coffee
example. Extra categories are listed under `categories:`, each with its own questions, brand list
and dashboard words. Question ids are unique across categories, so an answer's category is known
from its question_id alone (no extra database column).
"""
import yaml

DEFAULT_ID = "coffee"


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_categories(cfg):
    """[{id, questions, brands, display, default}] with the default category first."""
    cats = [{"id": cfg.get("category_id", DEFAULT_ID), "questions": cfg["questions"], "brands": "brands.yaml",
             "display": cfg.get("display") or {}, "default": True}]
    for c in cfg.get("categories") or []:
        cats.append({"id": c["id"], "questions": c["questions"], "brands": c.get("brands", "brands.yaml"),
                     "display": c.get("display") or {}, "default": False})
    ids = [q["id"] for c in cats for q in c["questions"]]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"question ids must be unique across categories: {dupes}")
    return cats


def all_questions(cfg):
    return [q for c in load_categories(cfg) for q in c["questions"]]


def category_of(cfg):
    """question_id -> category id"""
    return {q["id"]: c["id"] for c in load_categories(cfg) for q in c["questions"]}


def interleaved_questions(cfg):
    """All questions, alternating between categories (q01, d01, q02, d02, ...).
    When a provider runs short (Gemini's free quota), every category still gets a fair share
    instead of the first category taking all of it."""
    from itertools import zip_longest
    lists = [c["questions"] for c in load_categories(cfg)]
    return [q for group in zip_longest(*lists) for q in group if q is not None]
