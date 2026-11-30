# Consensus label set

Items: 641. Accepted unanimously: 496. Adjudicated: 142. Dropped: 3, because the adjudicator couldn't settle them or no labeler labeled them. Still waiting on a labeler: 0.

| Provider | Citations | supported | partial | unsupported | contradicted | cant_judge |
|---|---|---|---|---|---|---|
| claude | 253 | 122 | 78 | 37 | 0 | 16 |
| gemini | 256 | 96 | 130 | 22 | 0 | 8 |
| openai | 125 | 60 | 43 | 16 | 0 | 6 |
| perplexity | 4 | 3 | 1 | 0 | 0 | 0 |
| all | 638 | 281 | 252 | 75 | 0 | 30 |

Agreement between labelers on the items both labeled. Binary means supported or not, can't judge left out.

| Labelers | Items | Same label | Cohen's κ (labels) | Same binary | Cohen's κ (binary) |
|---|---|---|---|---|---|
| gpt vs gemini | 624 | 87% | 0.79 | 91% | 0.81 |
| gpt vs claude-fresh | 617 | 84% | 0.75 | 90% | 0.80 |
| gemini vs claude-fresh | 631 | 90% | 0.84 | 94% | 0.87 |

The adjudicator (claude-opus-5-5) gave the same label as each labeler on: gpt 58 of 142, gemini 114 of 142, claude-fresh 87 of 142.

Splits (bad is partial, unsupported or contradicted):

- cal: 155 bad, 119 good
- test: 172 bad, 162 good
- cal holds at least 100 bad and 100 good: yes

Labels rejected for a quote not on the page (each is asked again once): gpt 60, gemini 0, claude-fresh 25
