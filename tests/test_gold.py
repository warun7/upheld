"""The consensus label rules in evals/fresh: unanimity, adjudication, the cal split and quote checks, on synthetic items."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "evals" / "fresh"))

import crosscheck
import gold


def _vote(label: str, quote: str = "") -> dict:
    return {"label": label, "quote": quote, "read_from": "passages", "note": ""}


def test_an_item_every_labeler_agrees_on_is_unanimous_and_keeps_a_quote():
    votes = {
        "gpt": _vote("supported", ""),
        "gemini": _vote("supported", "the page's words"),
        "claude-fresh": _vote("supported", ""),
    }
    kind, agreed = gold.decide(votes)
    assert kind == "unanimous"
    assert agreed["label"] == "supported"
    assert agreed["quote"] == "the page's words"


def test_a_disagreement_goes_to_adjudication():
    votes = {
        "gpt": _vote("supported", "x"),
        "gemini": _vote("partial", "x"),
        "claude-fresh": _vote("supported", "x"),
    }
    assert gold.decide(votes) == ("adjudicate", None)


def test_an_item_a_labeler_gave_up_on_goes_to_adjudication_not_unanimity():
    votes = {"gpt": _vote("unsupported"), "gemini": _vote("unsupported")}
    assert gold.decide(votes) == ("adjudicate", None)


def test_contradicted_is_bad_and_cant_judge_is_left_out(tmp_path, monkeypatch):
    items = {
        "a": {"url": "https://example.test/one"},
        "b": {"url": "https://example.test/two"},
        "c": {"url": "https://example.test/three"},
    }
    rows = [
        {"id": "a", "label": "contradicted"},
        {"id": "b", "label": "cant_judge"},
        {"id": "c", "label": "supported"},
    ]
    counts = gold._bad_good(rows, items)
    assert sum(c["bad"] for c in counts.values()) == 1
    assert sum(c["good"] for c in counts.values()) == 1


def test_the_split_is_by_url_so_one_page_stays_on_one_side():
    urls = [f"https://example.test/page-{n}" for n in range(40)]
    sides = {u: gold.split_of(u) for u in urls}
    assert set(sides.values()) == {"cal", "test"}
    assert all(gold.split_of(u) == sides[u] for u in urls)


@pytest.fixture
def pages(tmp_path, monkeypatch):
    monkeypatch.setattr(crosscheck, "PAGES", tmp_path)
    url = "https://example.test/article"
    crosscheck._page_path(url).write_text(
        json.dumps(
            {
                "url": url,
                "text": "The trial enrolled 1,795 people in the early stages.",
                "fetched_at": None,
            }
        )
    )
    return url


def test_a_quote_on_the_page_passes_and_one_that_is_not_fails(pages):
    item = {"url": pages, "passages": []}
    assert crosscheck._quote_found(item, "The trial enrolled 1,795 people")
    assert not crosscheck._quote_found(item, "The trial enrolled 2,000 people")


def test_fragments_joined_by_an_ellipsis_must_each_be_on_the_page(pages):
    item = {"url": pages, "passages": []}
    assert crosscheck._quote_found(item, "The trial enrolled ... in the early stages.")
    assert not crosscheck._quote_found(
        item, "The trial enrolled ... in the late stages."
    )
