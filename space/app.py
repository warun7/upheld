"""Try upheld in the browser: a Gradio app for a free Hugging Face ZeroGPU Space.

An audit has two halves. Reading the cited pages takes seconds of waiting and no GPU; checking the claims takes a GPU
and no network. Each visitor has a small daily GPU quota, so the pages are read first, outside the GPU function, and
only the models run inside it. When there's no GPU to be had, the same pages are checked by word overlap instead.
"""

import asyncio
import html
import logging
import os
import time
from contextvars import ContextVar
from pathlib import Path

import spaces  # before anything that loads torch: on ZeroGPU it stands in for CUDA while no GPU is attached

import gradio as gr
import upheld.pipeline
from upheld import Auditor, AuditReport, AuditRequest, Source
from upheld.htmlreport import render_html
from upheld.models import LinkStatus
from upheld.parse import extract_reference_list, is_claim, split_claims
from upheld.sources import FetchedSource, fetch_all

logging.basicConfig()
logger = logging.getLogger("upheld.space")
logger.setLevel(logging.INFO)

MAX_CHARS = 6_000
MAX_CLAIMS = 25
MAX_SOURCES = 8
FETCH_AT_ONCE = 4  # the number of archive lookups upheld allows itself at once
FETCH_SECONDS = 45  # per page, its archived copy included: upheld's own timeouts reset with every byte a slow server sends

SITE = "https://upheld.varunsg.com"
REPO = "https://github.com/warun7/upheld"
SPACE = "https://huggingface.co/spaces/warun7/upheld"
EXAMPLES = {
    "Weight-loss drugs": "glp1.md",
    "Boeing Starliner (a real AI answer)": "starliner.md",  # from evals/fresh/answers/openai.jsonl, word for word
    "Salt and sodium (all correct)": "salt.md",
    "The Transformer paper": "transformer.md",
    "Moon landing (links in the text)": "moon.md",
    "Eiffel Tower": "eiffel.md",
}

# The models are named rather than left to "auto", which would look for llama.cpp and could pick the judge. They load
# here, at import, because ZeroGPU moves models placed on the GPU at startup much faster than ones loaded in a call.
MODELS = Auditor("ensemble", retrieval="hybrid")
WORD_OVERLAP = Auditor("lexical", retrieval="bm25")


_pages: ContextVar[dict[str, FetchedSource]] = ContextVar("pages")


async def _already_read(sources: list[Source], allow_private: bool = False) -> dict[str, FetchedSource]:
    pages = _pages.get()
    return {s.id: pages[s.id] for s in sources}


# run_audit reads the pages and runs the models in one call, and takes no pages read earlier. Passing their text in as
# sources would lose what upheld learned by fetching them: that a link is dead, say, or that an archived copy was read.
upheld.pipeline.fetch_all = _already_read


OR_LOCALLY = 'Shorten it, or run upheld on your own machine, without these limits: pip install "upheld[models]"'


class Refused(ValueError):
    """The answer can't be audited here. The message is shown to the visitor."""


def plan(answer: str) -> tuple[int, list[Source]]:
    """How many claims run_audit will find in the answer, and the sources it will want, once both are within the limits."""
    if not answer.strip():
        raise Refused("Paste an answer first, or pick an example.")
    if len(answer) > MAX_CHARS:
        raise Refused(f"This answer has {len(answer):,} characters and the demo takes up to {MAX_CHARS:,}. {OR_LOCALLY}")
    body, listed = extract_reference_list(answer)
    parsed, linked = split_claims(body)
    claims = [c for c in parsed if c.cited or is_claim(c.text)]
    if len(claims) > MAX_CLAIMS:
        raise Refused(f"This answer makes {len(claims)} claims and the demo checks up to {MAX_CLAIMS}. {OR_LOCALLY}")
    cited = {source_id for c in claims for source_id in c.cited}
    sources = {s.id: s for s in reversed([*listed, *linked]) if s.id in cited}  # the first wins when two share an id
    if not sources:
        raise Refused(
            "No cited sources found. Mark claims with [1], [2] and so on, and end with one line per source, "
            "such as: [1] https://example.com/page. Links inside the text, [like this](https://example.com), work too."
        )
    if len(sources) > MAX_SOURCES:
        raise Refused(f"This answer cites {len(sources)} sources and the demo reads up to {MAX_SOURCES}. {OR_LOCALLY}")
    return len(claims), list(sources.values())


async def read_pages(sources: list[Source]) -> dict[str, FetchedSource]:
    """Fetch the cited pages with upheld's own fetch_all, which refuses private and local addresses, redirects included."""
    slots = asyncio.Semaphore(FETCH_AT_ONCE)

    async def read(source: Source) -> FetchedSource:
        async with slots:
            try:
                async with asyncio.timeout(FETCH_SECONDS):
                    return (await fetch_all([source]))[source.id]
            except TimeoutError:
                return FetchedSource(source, LinkStatus.UNREACHABLE, note=f"took longer than {FETCH_SECONDS} seconds to read")
            except Exception as e:  # upheld 0.8.0 raises on a malformed link, which would end the audit of the whole answer
                logger.warning("couldn't read a cited page", exc_info=e)
                return FetchedSource(source, LinkStatus.UNREACHABLE, note="this link couldn't be opened")

    return {page.source.id: page for page in await asyncio.gather(*map(read, sources))}


def run(auditor: Auditor, answer: str, pages: dict[str, FetchedSource]) -> AuditReport:
    token = _pages.set(pages)
    try:
        return auditor.audit(answer)
    finally:
        _pages.reset(token)


def gpu_seconds(answer: str, pages: dict[str, FetchedSource]) -> int:
    """The most GPU time to ask for. ZeroGPU refuses a call that asks for more than the visitor has left, however little
    it would have used, and stops one that runs over. Most of this is for copying 4 GB of models to a GPU that doesn't
    have them yet; compare it with the times in the Space's log."""
    return 20 + plan(answer)[0]


@spaces.GPU(duration=gpu_seconds)
def check_with_models(answer: str, pages: dict[str, FetchedSource]) -> AuditReport:
    return run(MODELS, answer, pages)


def audit(answer: str, progress: gr.Progress = gr.Progress()) -> tuple[str, str]:
    """Audit an answer: a notice on how far to trust the result, and upheld's report."""
    try:
        claims, sources = plan(answer)
    except Refused as e:
        return notice(html.escape(str(e))), ""

    progress(0.1, desc=f"Reading {_count(len(sources), 'cited page')}")
    pages = asyncio.run(read_pages(sources))

    if not any(page.text for page in pages.values()):
        # Every verdict follows from the links alone, so don't spend the visitor's quota.
        report = run(WORD_OVERLAP, answer, pages)
        return notice("None of the cited pages could be read, so no claim was checked against its source."), show(answer, report)

    progress(0.4, desc=f"Checking {_count(claims, 'claim')} on a GPU")
    started = time.monotonic()
    try:
        report = check_with_models(answer, pages)
    except Exception as e:
        # No quota left, no free GPU in time, or a failure on one: word overlap needs none of it.
        logger.warning("GPU check failed, falling back to word overlap: %s", e, exc_info=not quota_used_up(e))
        return notice(FALLBACK.format(why=QUOTA if quota_used_up(e) else FAILED)), show(answer, run(WORD_OVERLAP, answer, pages))
    logger.info("%s checked in %.1f s, the wait for a GPU included", _count(claims, "claim"), time.monotonic() - started)
    return notice(TRUST), show(answer, report)


def quota_used_up(error: Exception) -> bool:
    """Whether ZeroGPU turned the call down for lack of quota.

    Told by the error's title, because the Space picks the version of `spaces`: since 0.52 it raises its own exception,
    with the title in `detail`, and before that a gr.Error.
    """
    detail = getattr(error, "detail", None)
    title = detail.get("title") if isinstance(detail, dict) else getattr(error, "title", None)
    return title == "ZeroGPU quota exceeded"


# The rates are measured on citations from real 2026 AI answers: the tables in upheld's README.
TRUST = (
    "<b>A flag is a prompt to open the source, not proof of an error.</b> On real 2026 AI answers these models caught "
    "92% of the bad citations, but also flagged 40% of the good ones."
)
QUOTA = (
    "Your free GPU quota for today can't cover this check. For a larger one, sign in to a free Hugging Face account and "
    f'<a href="{SPACE}" target="_blank">open this demo there</a>.'
)
FAILED = "The GPU check didn't go through this time."
FALLBACK = (
    "<b>{why}</b> So this report compares words and numbers only, without the models. On real 2026 AI answers that caught "
    "82% of the bad citations and flagged 36% of the good ones. It's weakest when a fact is pinned on the wrong name."
)


def notice(message: str) -> str:
    return f'<div class="notice">{message}</div>'


# The report looks up the theme once, while it loads, and a frame isn't told of its color-scheme (see CSS) until after that.
FOLLOW_THEME = """<script>
requestAnimationFrame(() => { if (matchMedia("(prefers-color-scheme: dark)").matches) document.documentElement.dataset.theme = "dark" })
</script>"""


def show(answer: str, report: AuditReport) -> str:
    """upheld's own HTML report, in a frame that can't touch this page: it quotes text from whatever pages were cited."""
    page = html.escape(render_html(AuditRequest(answer=answer), report) + FOLLOW_THEME)
    return (
        '<iframe class="report" title="Audit report" sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" '
        f'srcdoc="{page}"></iframe>'
    )


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


CSS = """
.notice { border-left: 3px solid var(--color-accent); padding: 0.5rem 0.9rem; line-height: 1.5; }
/* Gradio pads links like buttons, which leaves gaps in the middle of a sentence. */
.notice a { padding: 0; }
.report { width: 100%; height: 1150px; border: 1px solid var(--border-color-primary); display: block; color-scheme: light; }
/* A frame's prefers-color-scheme is the color-scheme of the element that embeds it, so the report follows Gradio's theme. */
.dark .report { color-scheme: dark; }
/* Below this width the report stacks and gets too long to show whole, so it scrolls in a shorter frame. Not a height in vh:
   Hugging Face's page and other embeds grow this page's frame to fit it, so the two would push each other taller. */
@media (max-width: 1100px) { .report { height: 720px; } }
"""

INTRO = f"""
# upheld
Check whether the sources an AI answer cites really back its claims. Paste an answer, or pick an example: upheld reads
every page it cites and checks each claim against the page it points to.

[Website]({SITE}) · [Code]({REPO})
"""

with gr.Blocks(title="upheld: check an AI answer's citations") as demo:
    gr.Markdown(INTRO)
    answer_box = gr.Textbox(
        label="Answer, with its reference list",
        placeholder="The tower was completed in 1889 [1].\n\nSources:\n[1] https://en.wikipedia.org/wiki/Eiffel_Tower",
        info=f"Up to {MAX_CHARS:,} characters, {MAX_CLAIMS} claims and {MAX_SOURCES} cited pages, which have to be public.",
        lines=9,
        max_lines=20,
    )
    gr.Examples(
        [[(Path(__file__).parent / "examples" / file).read_text("utf-8")] for file in EXAMPLES.values()],
        answer_box,
        example_labels=list(EXAMPLES),
        cache_examples=False,  # Spaces turn this on, and a cached click would run the audit instead of filling the box
    )
    button = gr.Button("Check the citations", variant="primary")
    notice_box = gr.HTML()
    report_box = gr.HTML()
    # On ZeroGPU each check runs in a process of its own. Anywhere else visitors share one copy of the models, so they take turns.
    at_once = 4 if os.environ.get("SPACES_ZERO_GPU") else 1
    button.click(
        audit, answer_box, [notice_box, report_box], show_progress_on=report_box, concurrency_limit=at_once, api_visibility="private"
    )

if __name__ == "__main__":
    demo.queue(max_size=20).launch(
        css=CSS, theme=gr.themes.Default(primary_hue="indigo"), footer_links=["gradio", "settings"], ssr_mode=False
    )
