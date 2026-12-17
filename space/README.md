---
title: upheld
emoji: 🔎
colorFrom: indigo
colorTo: blue
sdk: gradio
sdk_version: 6.33.1
python_version: "3.12.12"
app_file: app.py
license: mit
short_description: Do an AI answer's sources back its claims?
models:
  - lytang/MiniCheck-Flan-T5-Large
  - KRLabsOrg/lettucedect-base-modernbert-en-v1
  - BAAI/bge-small-en-v1.5
preload_from_hub:
  - lytang/MiniCheck-Flan-T5-Large config.json,generation_config.json,model.safetensors,added_tokens.json,special_tokens_map.json,spiece.model,tokenizer.json,tokenizer_config.json c3f6482d13e7cc81748e853723befc286f29d949
  - KRLabsOrg/lettucedect-base-modernbert-en-v1
  - BAAI/bge-small-en-v1.5 1_Pooling/config.json,config.json,config_sentence_transformers.json,model.safetensors,modules.json,sentence_bert_config.json,special_tokens_map.json,tokenizer.json,tokenizer_config.json,vocab.txt
---

# upheld demo

A Gradio app that checks whether the sources an AI answer cites really back its claims. It runs the published
[upheld](https://github.com/warun7/upheld) package on a free Hugging Face ZeroGPU Space. The project's website is
[upheld.varunsg.com](https://upheld.varunsg.com).

You paste an answer with `[1]`-style markers and a list of source links. The app reads the cited pages, checks each claim
against the pages it points to, and shows upheld's own report: the verdict, the closest passage, and any names the source
never mentions.

**A flag is a prompt to open the source, not proof of an error.** On real 2026 AI answers:

| Verifier | Runs | Catches bad citations | Wrongly flags good ones |
| --- | --- | --- | --- |
| `ensemble` (MiniCheck, LettuceDetect and word overlap) | by default | 92% | 40% |
| `lexical` (word and number overlap) | when the GPU can't | 82% | 36% |

## How it uses the GPU

- Pages are fetched before the GPU is requested, so waiting on the network costs the visitor no quota. The fetching is
  upheld's own, which refuses private and local addresses, also after a redirect.
- All the model work of one check happens in one `@spaces.GPU` call. It asks for 20 seconds plus one per claim.
- If that call fails (no quota left, no free GPU, a timeout), the same pages are checked with `lexical`, and a notice
  above the report says so.
- An answer can have up to 6,000 characters, 25 claims and 8 cited pages. The limits are at the top of `app.py`.

## Run it locally

The models are about 4 GB, downloaded once. Without ZeroGPU, `@spaces.GPU` does nothing, and the app uses your GPU or CPU.
From this folder:

```bash
uv run --no-project --python 3.12 --with-requirements requirements.txt --with gradio==6.33.1 --with spaces app.py
```

## Deploy it

You need a Hugging Face account with a verified email that is more than 30 days old. A free account can host two ZeroGPU
Spaces. Replace `YOU` with your Hugging Face username, and run these from this folder.

1. Sign in with a token that can write:

   ```bash
   uvx hf auth login
   ```

2. Create the Space. `zero-a10g` is Hugging Face's old name for ZeroGPU; leave it out and you get a CPU Space, which needs
   a paid plan. Drop `--private` to make it public from the start.

   ```bash
   uvx hf repos create YOU/upheld --type space --sdk gradio --flavor zero-a10g --private
   ```

3. Upload this folder. Run the same command again to update the Space later.

   ```bash
   uvx hf upload YOU/upheld . . --type space --exclude "__pycache__/*"
   ```

4. Watch the build, which installs PyTorch and downloads the models:

   ```bash
   uvx hf spaces logs YOU/upheld --build --follow
   ```

The app needs no secrets. Don't add any: it fetches addresses that visitors choose.

## The examples

| Example | Shows |
| --- | --- |
| Weight-loss drugs | a figure credited to the wrong drug, and a claim its page doesn't back |
| Boeing Starliner | a real AI answer from November 2026, unedited (from `evals/fresh/answers`); the flagged sentence is only partly backed by each page |
| Salt and sodium | an answer whose claims all hold up |
| The Transformer paper | a result the paper doesn't report, and a wrong name |
| Moon landing | links inside the text instead of `[1]` markers, and a wrong quantity |
| Eiffel Tower | a wrong name, a dead link, and a flag on a true claim: the page has the dates (built for 1889, due to come down in 1909) but never says "20 years" |

Apart from Starliner, the errors are planted, and the examples were picked because the result is instructive. Three planted
errors got through while these were being written: Michael Collins walking on the Moon with Armstrong (0.507 against a
threshold of 0.5), the Great Wall being visible from the Moon (0.603), and the WHO's limit of 5 g of salt given as 5 g of
sodium (0.849).

The cited pages are live, so an edit to one can change a result.

## Measured on a real Space

On 17 December 2026. The times include the wait for a GPU and copying the models to it.

| Check | Took | Asked for |
| --- | --- | --- |
| 4 or 5 claims, the first check after a restart | 3.7 to 4.5 s | 24 or 25 s |
| 5 claims, after 30 minutes without a GPU check | 3.2 s | 25 s |
| 4 to 6 claims, seconds after another check | 0.6 to 3.2 s | 24 to 26 s |
| 25 claims on 8 long Wikipedia pages, the most the app accepts | 14.0 s | 45 s |

- The quota a check uses up is the time it took, not the time it asked for. But ZeroGPU turns a check down when less is
  left than it asks for.
- All six examples gave the same verdicts and the same scores as on a Mac.
- Of 16 pages on 16 sites, 14 read the same as from a home connection. nature.com sent Hugging Face's server a page with
  no article in it, and Britannica refused it, so an archived copy was read instead.
- A build takes about three minutes, and the models come with it: nothing but a small README is downloaded at startup.

**Signed-out visitors get about three checks.** Besides the documented 2 minutes a day, Hugging Face limits how many times a
guest can use a GPU. After three checks from one address, about 10 seconds of GPU time, it answered "You have exceeded your
ZeroGPU runs limit", and the app showed the `lexical` report with its notice. It's the same on Hugging Face's page and in an
embed, but only Hugging Face's page lets a visitor sign in for more. When the limit resets isn't documented.

## Why not the judge

upheld's `judge` flags far fewer good citations (19%, while catching 83% of the bad ones), but it doesn't fit here yet. It
runs through llama.cpp, and ZeroGPU can only place PyTorch models on a GPU ahead of time. Its 8.7 GB file would have to
load inside the visitor's GPU time whenever a fresh GPU picks up a check. The same model run with PyTorch would avoid that,
but upheld has no such verifier, and the judge's threshold was picked for the 8-bit file.
