"""The three-model consensus label set for the fresh benchmark.

Three labelers from three vendors label each citation under the same rules
(labeling-guide.md), with the same passages and the same page text: GPT (Codex
CLI), Gemini (Antigravity CLI) and Claude (claude CLI). crosscheck.py label
writes their labels, and a label whose quote isn't on the page is rejected and
asked again. An item where every labeler gives the same label is accepted as it
stands. The rest go to a fourth run, which sees the labels, quotes and notes,
rereads the page and decides. Items it can't settle are dropped and counted.

    uv run python evals/fresh/gold.py consensus        # unanimous + adjudicated -> labels-consensus.jsonl; the rest -> adjudicate-queue.json
    uv run python evals/fresh/gold.py adjudicate       # the fourth run on the queue; resumable -> labels-adjudicated.jsonl
    uv run python evals/fresh/gold.py status           # counts and agreement, printed and written to ../results/consensus.md
    uv run python evals/fresh/gold.py spotcheck-queue  # 50 unanimous items for a blind hand check -> gold-spotcheck.json
    uv run python evals/fresh/gold.py spotcheck        # hand labels against the consensus
    uv run python evals/fresh/gold.py split            # cal and test counts

An item is in the cal split when int(sha1(url), 16) is even, else test. Splitting by
URL keeps every citation of one page on one side. WP 4 fits thresholds on cal and
reports on test.
"""

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path
from typing import Literal

import crosscheck

HERE = Path(__file__).parent
RESULTS = HERE.parent / "results"
CONSENSUS = HERE / "labels-consensus.jsonl"
ADJUDICATED = HERE / "labels-adjudicated.jsonl"
ADJUDICATE_QUEUE = HERE / "adjudicate-queue.json"
SPOTCHECK = HERE / "gold-spotcheck.json"
CONSENSUS_MD = RESULTS / "consensus.md"
HAND = HERE / "labels.jsonl"
MODEL = HERE / "labels-claude.jsonl"
# The fourth run. Opus is a different model from the three labelers, but it is a Claude model, as one labeler is.
ADJUDICATOR = ("claude-opus-5-5", "claude CLI, print mode, no tools")
LABELERS = ("gpt", "gemini", "claude-fresh")
CATEGORIES = ("supported", "partial", "unsupported", "contradicted", "cant_judge")
SPOTCHECK_SIZE = 50
CAL_MIN = 100

ADJ_PROMPT = """You are adjudicating citation labels for a benchmark. Three labelers each gave a label to every item below, reading the same passages and the same page text under the rules that follow. They disagree, or one of them gave no label. Their labels, quotes and notes are shown per item.

Decide each item's label yourself, from the passages and the page text, by the rules. A labeler can be wrong, and agreement between labelers is not a verdict. If neither the passages nor the page text let you judge, label `cant_judge`.

{rules}

## Output

Return {{"labels": [...]}} with one object per item, in input order:

- `id`: the item's id.
- `label`: supported, partial, unsupported, contradicted or cant_judge.
- `quote`: for `supported` or `partial`, the exact words from the page or passages (copied verbatim, at most 300 characters) that back the claim; otherwise an empty string.
- `read_from`: "passages" if the passages settled it, otherwise "page".
- `note`: at most 20 words, saying what is missing or wrong for `partial` and `unsupported`; otherwise an empty string.

Do not use any tools: no web search, no shell commands, no files.

## Items

{items}

## Pages

{pages}
"""


def split_of(url: str) -> Literal["cal", "test"]:
    return "cal" if int(hashlib.sha1(url.encode()).hexdigest(), 16) % 2 == 0 else "test"


def decide(votes: dict[str, dict]) -> tuple[str, dict | None]:
    """('unanimous', the agreed label and quote) when every labeler gave the same label; otherwise ('adjudicate', None)."""
    labels = {v["label"] for v in votes.values()}
    if len(votes) == len(LABELERS) and len(labels) == 1:
        quoted = next(
            (v for v in votes.values() if v["quote"]), next(iter(votes.values()))
        )
        return "unanimous", {
            "label": labels.pop(),
            "quote": quoted["quote"],
            "read_from": quoted["read_from"],
        }
    return "adjudicate", None


def gold_labels(source: Literal["human", "claude", "consensus"]) -> dict[str, str]:
    """id -> label. 'human' is hand labels only. 'claude' is the subagent labels with the hand labels over them. 'consensus' is labels-consensus.jsonl."""
    if source == "human":
        labels = {r["id"]: r["label"] for r in crosscheck._read_jsonl(HAND)}
    elif source == "claude":
        labels = {r["id"]: r["label"] for r in crosscheck._read_jsonl(MODEL)} | {
            r["id"]: r["label"] for r in crosscheck._read_jsonl(HAND)
        }
    else:
        labels = {r["id"]: r["label"] for r in crosscheck._read_jsonl(CONSENSUS)}
    print(f"gold labels: {source}, {len(labels)} rows", file=sys.stderr)
    return labels


def _votes(ids: list[str]) -> dict[str, dict[str, dict]]:
    rows = {n: crosscheck._labels(n) for n in LABELERS}
    return {i: {n: rows[n][i] for n in LABELERS if i in rows[n]} for i in ids}


def _waiting(ids: list[str], votes: dict[str, dict[str, dict]]) -> set[str]:
    """Items a labeler still owes a label: it has no row for them and hasn't given up after two rejected quotes."""
    gave_up = {n: crosscheck._rejections(n) for n in LABELERS}
    return {
        i
        for i in ids
        for n in LABELERS
        if n not in votes[i] and gave_up[n][i] < crosscheck.MAX_REJECTIONS
    }


def _adjudicated() -> dict[str, dict]:
    return {r["id"]: r for r in crosscheck._read_jsonl(ADJUDICATED)}


def consensus() -> None:
    ids = json.loads(crosscheck.SAMPLE.read_text())
    votes = _votes(ids)
    waiting = _waiting(ids, votes)
    adjudicated = _adjudicated()
    unanimous, queue = [], []
    for i in ids:
        if i in waiting:
            continue
        kind, agreed = decide(votes[i])
        if kind == "unanimous":
            unanimous.append(
                {
                    "id": i,
                    "label": agreed["label"],
                    "quote": agreed["quote"],
                    "read_from": agreed["read_from"],
                    "source": "unanimous",
                    "labelers": {n: v["label"] for n, v in votes[i].items()},
                }
            )
        elif i not in adjudicated:
            queue.append(i)
    settled = [
        {
            "id": i,
            "label": r["label"],
            "quote": r["quote"],
            "read_from": r["read_from"],
            "source": "adjudicated",
            "labelers": {n: v["label"] for n, v in votes[i].items()},
            "by": r["by"],
        }
        for i, r in adjudicated.items()
        if r["label"] != "cant_judge"
    ]
    rows = unanimous + settled
    CONSENSUS.write_text("".join(json.dumps(r) + "\n" for r in rows))
    ADJUDICATE_QUEUE.write_text(json.dumps(queue, indent=0) + "\n")
    print(f"{len(unanimous)} unanimous, {len(settled)} adjudicated -> {CONSENSUS}")
    print(
        f"{len(queue)} to adjudicate -> {ADJUDICATE_QUEUE}"
        + (
            f"; {len(waiting)} items still waiting on a labeler, not queued"
            if waiting
            else ""
        )
    )


def _adjudication_prompt(batch: list[dict], votes: dict[str, dict[str, dict]]) -> str:
    keys: dict[str, str] = {}
    pages: dict[str, str] = {}
    for item in batch:
        if (
            item["url"]
            and item["url"] not in keys
            and (text := crosscheck._page(item["url"])["text"])
        ):
            keys[item["url"]] = f"p{len(keys) + 1}"
            pages[keys[item["url"]]] = text
    shown = [
        {
            "id": i["id"],
            "question": i["question"],
            "claim": i["claim"],
            "url": i["url"],
            "source_status": i["source_status"],
            "passages": i["passages"],
            "page": keys.get(i["url"]),
            "labelers": {
                n: {"label": v["label"], "quote": v["quote"], "note": v["note"]}
                for n, v in votes[i["id"]].items()
            },
        }
        for i in batch
    ]
    return ADJ_PROMPT.format(
        rules=crosscheck.RULES,
        items=json.dumps(shown, indent=1),
        pages=json.dumps(pages, indent=1),
    )


def adjudicate(limit: int | None) -> None:
    items = crosscheck._items()
    queue = json.loads(ADJUDICATE_QUEUE.read_text())
    done = set(_adjudicated())
    todo = [items[i] for i in queue if i not in done]
    votes = _votes(queue)
    model, via = ADJUDICATOR
    batches = crosscheck._batches(todo)[:limit]
    print(
        f"{len(done)} adjudicated, {len(todo)} to go in {len(batches)} batches",
        flush=True,
    )
    for batch in batches:
        prompt = _adjudication_prompt(batch, votes)
        key = hashlib.sha1(
            "".join(sorted(i["id"] for i in batch)).encode()
        ).hexdigest()[:10]
        try:
            response, raw = crosscheck.ask_claude(prompt, model)
            (crosscheck.RAW / f"adjudicate-{key}.json").write_text(
                json.dumps(raw | {"response": response, "model": model})
            )
            rows = crosscheck._parse(response, batch)
        except (RuntimeError, ValueError, KeyError) as e:
            print(
                f"batch {key} ({len(batch)} items): failed ({str(e)[:200]})", flush=True
            )
            continue
        at = datetime.now(UTC).isoformat(timespec="seconds")
        out = []
        for r in rows:
            label, quote, note = r["label"], r["quote"][:300], r["note"]
            if label in ("supported", "partial") and not crosscheck._quote_found(
                items[r["id"]], quote
            ):
                # Recorded as can't judge, so the item is dropped and not asked again.
                label, quote, note = (
                    "cant_judge",
                    "",
                    "adjudicator quote not on the page",
                )
            out.append(
                {
                    "id": r["id"],
                    "label": label,
                    "quote": quote,
                    "read_from": r["read_from"],
                    "note": note,
                    "by": f"{model} ({via})",
                    "at": at,
                }
            )
        with ADJUDICATED.open("a") as f:
            f.write("".join(json.dumps(row) + "\n" for row in out))
        print(f"batch {key}: {dict(Counter(row['label'] for row in out))}", flush=True)


def _bad_good(rows: list[dict], items: dict[str, dict]) -> dict[str, Counter]:
    """Bad is partial, unsupported or contradicted; good is supported. cant_judge is left out, as in the rules."""
    counts: dict[str, Counter] = {"cal": Counter(), "test": Counter()}
    for r in rows:
        if r["label"] != "cant_judge":
            counts[split_of(items[r["id"]]["url"])][
                "good" if r["label"] == "supported" else "bad"
            ] += 1
    return counts


def status() -> None:
    items = crosscheck._items()
    ids = json.loads(crosscheck.SAMPLE.read_text())
    votes = _votes(ids)
    rows = crosscheck._read_jsonl(CONSENSUS) if CONSENSUS.exists() else []
    settled = {r["id"] for r in rows}
    waiting = _waiting(ids, votes)
    adjudicated = _adjudicated()
    dropped = [i for i in ids if i not in settled and i not in waiting]
    unanimous = [r for r in rows if r["source"] == "unanimous"]
    adj_rows = [r for r in rows if r["source"] == "adjudicated"]
    rejected = Counter(
        r["labeler"] for r in crosscheck._read_jsonl(crosscheck.REJECTED)
    )

    lines = [
        "# Consensus label set",
        "",
        (
            f"Items: {len(ids)}. Accepted unanimously: {len(unanimous)}. Adjudicated: {len(adj_rows)}. "
            f"Dropped: {len(dropped)}, because the adjudicator couldn't settle them or no labeler labeled them. "
            f"Still waiting on a labeler: {len(waiting)}."
        ),
        "",
        "| Provider | Citations | " + " | ".join(CATEGORIES) + " |",
        "|---" * (len(CATEGORIES) + 2) + "|",
    ]
    by_provider: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_provider[items[r["id"]]["provider"]].append(r)
    for provider, group in sorted(by_provider.items()):
        c = Counter(r["label"] for r in group)
        lines.append(
            f"| {provider} | {len(group)} | "
            + " | ".join(str(c[k]) for k in CATEGORIES)
            + " |"
        )
    total = Counter(r["label"] for r in rows)
    lines.append(
        f"| all | {len(rows)} | " + " | ".join(str(total[k]) for k in CATEGORIES) + " |"
    )

    lines += [
        "",
        "Agreement between labelers on the items both labeled. Binary means supported or not, can't judge left out.",
        "",
        "| Labelers | Items | Same label | Cohen's κ (labels) | Same binary | Cohen's κ (binary) |",
        "|---|---|---|---|---|---|",
    ]
    for a, b in combinations(LABELERS, 2):
        pairs = [
            (votes[i][a]["label"], votes[i][b]["label"])
            for i in ids
            if a in votes[i] and b in votes[i]
        ]
        if not pairs:
            continue
        bins = [(crosscheck._binary(x), crosscheck._binary(y)) for x, y in pairs]
        bins = [(x, y) for x, y in bins if x and y]
        if not bins:
            continue
        lines.append(
            f"| {a} vs {b} | {len(pairs)} | {sum(x == y for x, y in pairs) / len(pairs):.0%} | {crosscheck._kappa(pairs):.2f} | "
            f"{sum(x == y for x, y in bins) / len(bins):.0%} | {crosscheck._kappa(bins):.2f} |"
        )
    settled_adj = [
        (i, r["label"])
        for i, r in adjudicated.items()
        if r["label"] != "cant_judge" and i in settled
    ]
    if settled_adj:
        side: Counter = Counter()
        for i, label in settled_adj:
            for n in LABELERS:
                if n in votes[i] and votes[i][n]["label"] == label:
                    side[n] += 1
        lines += [
            "",
            f"The adjudicator ({ADJUDICATOR[0]}) gave the same label as each labeler on: "
            + ", ".join(f"{n} {side[n]} of {len(settled_adj)}" for n in LABELERS)
            + ".",
        ]

    split = _bad_good(rows, items)
    lines += ["", "Splits (bad is partial, unsupported or contradicted):", ""]
    lines += [
        f"- {name}: {split[name]['bad']} bad, {split[name]['good']} good"
        for name in ("cal", "test")
    ]
    cal_ok = split["cal"]["bad"] >= CAL_MIN and split["cal"]["good"] >= CAL_MIN
    lines.append(
        f"- cal holds at least {CAL_MIN} bad and {CAL_MIN} good: {'yes' if cal_ok else 'no'}"
    )
    lines += [
        "",
        "Labels rejected for a quote not on the page (each is asked again once): "
        + (", ".join(f"{n} {rejected[n]}" for n in LABELERS) if rejected else "none"),
    ]
    text = "\n".join(lines) + "\n"
    CONSENSUS_MD.write_text(text)
    print(text)


def spotcheck_queue() -> None:
    rows = crosscheck._read_jsonl(CONSENSUS) if CONSENSUS.exists() else []
    unanimous = sorted(
        r["id"]
        for r in rows
        if r["source"] == "unanimous" and r["label"] != "cant_judge"
    )
    chosen = random.Random(0).sample(unanimous, min(SPOTCHECK_SIZE, len(unanimous)))
    SPOTCHECK.write_text(json.dumps(chosen, indent=0) + "\n")
    print(
        f"{len(chosen)} unanimous items -> {SPOTCHECK}. Label them with: uv run python evals/fresh/label.py label --queue {SPOTCHECK}"
    )


def spotcheck() -> None:
    hand = gold_labels("human")
    consensus_rows = (
        {r["id"]: r for r in crosscheck._read_jsonl(CONSENSUS)}
        if CONSENSUS.exists()
        else {}
    )
    both = [i for i in hand if i in consensus_rows]
    if not both:
        print("no hand label is on a consensus item yet")
        return
    same = sum(hand[i] == consensus_rows[i]["label"] for i in both)
    bins = [
        (crosscheck._binary(hand[i]), crosscheck._binary(consensus_rows[i]["label"]))
        for i in both
    ]
    bins = [(x, y) for x, y in bins if x and y]
    print(
        f"{len(both)} hand labels on consensus items: same label {same}, same binary {sum(x == y for x, y in bins)} of {len(bins)}"
    )
    for i in both:
        if hand[i] != consensus_rows[i]["label"]:
            print(
                f"  {i}: hand {hand[i]}, consensus {consensus_rows[i]['label']} ({consensus_rows[i]['source']})"
            )


def split_counts() -> None:
    items = crosscheck._items()
    rows = crosscheck._read_jsonl(CONSENSUS) if CONSENSUS.exists() else []
    for name, c in _bad_good(rows, items).items():
        print(f"{name}: {c['bad']} bad, {c['good']} good")


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("consensus")
    p = sub.add_parser("adjudicate")
    p.add_argument("--limit", type=int, default=None, help="batches to run")
    sub.add_parser("status")
    sub.add_parser("spotcheck-queue")
    sub.add_parser("spotcheck")
    sub.add_parser("split")
    args = parser.parse_args()
    if args.command == "consensus":
        consensus()
    elif args.command == "adjudicate":
        adjudicate(args.limit)
    elif args.command == "status":
        status()
    elif args.command == "spotcheck-queue":
        spotcheck_queue()
    elif args.command == "spotcheck":
        spotcheck()
    else:
        split_counts()


if __name__ == "__main__":
    main()
