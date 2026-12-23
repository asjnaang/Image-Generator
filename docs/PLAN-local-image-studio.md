# Plan: local image studio (v5)

Branch: `feat/local-image-studio` from `main` · Started: 2026-12-22

## Goal
One command turns a sentence, or a JSON file of prompts, into images on your own machine: it installs itself, picks a
current model at a precision that fits the machine's memory (36 GB and 64 GB first), and downloads those weights.
The intent of v4 stays: free, offline after download, batch prompts, aspect-ratio presets, multi-model comparison.

Non-goals: image editing, LoRA, upscaling, video, a node editor, re-hosting weights, accepting model licences for anyone.

## Done when
- [ ] A fresh clone goes from `./imagegen "a red fox"` to an image with no other step than the weights download
- [x] 36 GB resolves to 8-bit weights and 64 GB to full precision, shown by `./imagegen models --ram N`
- [x] The v4 JSON files and the v4 command line still work
- [ ] The Apple engine runs through the real mflux package and the other engine through the real diffusers package
- [ ] The web page makes an image, shows progress, cancels, and survives a reload
- [x] Tests, lint and leak check pass; what needs a Mac is listed with the command that proves it

## Analysis
- v4 is one script with menus and seven models from 2022-2024; memory advice exists only as a table
  (`MODELS_AND_COMPARISON.md`, "RAM Available"), the code never reads the machine's memory.
- No dependency file, so an install today picks untested versions. `runwayml/stable-diffusion-v1-5` is model 1's source.
- `calculate_resolution` drops the aspect ratio when `base_resolution` is missing, and its final clamp breaks the ratio
  (cinematic at 1024 becomes 1024x512, which is 2:1).
- "Runs in parallel" in the README is not what the code does: it runs one image after another.
- mflux 0.25.0 (MIT, 2026-12-18) runs the current models natively on Apple Silicon and publishes pre-quantized weights
  at 3 to 8 bits and bf16. Its own memory tiers are 8-bit from 36 GB and bf16 from 64 GB.
- diffusers 0.43.0 has pipelines for Z-Image, FLUX.2 klein and ERNIE-Image, for NVIDIA and CPU machines.
- Reuse: mflux Python API (`generate_image`, `callbacks.register`), `huggingface_hub.snapshot_download`, stdlib web server.
- R1: an interrupted download looks complete, so the next run fails while loading.
- R2: a model that does not fit is chosen, and the machine swaps or the process is killed.
- R3: two prompts with names that clean to the same file overwrite each other, or a name escapes the output folder.
- R4: a re-run regenerates finished images, or keeps a stale image after the prompt, seed or size changed.
- R5: one failed image or model stops the rest of a batch, or the batch reports success with failures in it.
- R6: another website open in the browser drives the local page.
- R7: mflux or diffusers changes a name or argument this code calls.
- R8: MLX arrays are tied to the thread that made them, so loading and generating on two threads fails.
- R9: weights with a restricted licence download without the person knowing.

## Decisions
| Question | Answer | By |
| --- | --- | --- |
| Engine on Apple Silicon | mflux: current models, ready-made quantized weights, no PyTorch pipeline | default |
| Engine elsewhere | diffusers, so v4's NVIDIA and CPU support is kept | default |
| Default model | Z-Image Turbo: Apache-2.0, no account, best public rank among the small open-licence models | default |
| Other models | FLUX.2 klein 4B (speed), ERNIE-Image Turbo (detail, text), Ming-Image Design (posters) | default |
| Restricted licence | FLUX 3 Image Klein is listed, never automatic, and asks first | default |
| v4 models | Dropped from the tool; their samples and notes stay under `docs/v4` and `assets` | default |
| Download at setup | Only the default model; the rest on first use or `download all` | default |
| Interface | Command line plus one local page on the standard library | default |
| Install | `uv` with a lock file; the launcher makes a private copy of uv if the machine has none | default |

## Review
Self-review before building (the owner asked for the finished branch, so no outside reviewer was started):
- Adjusted: no copy of mflux's tier logic at run time; the catalog states its own tiers and a test compares them.
- Adjusted: no `fake` engine in the product; tests replace the engine factory.
- Rejected: Gradio for the page; it adds a large dependency for one form and a gallery.
- Rejected: Ming-Image 0.2, ranked higher than 0.1: mflux 0.25.0 names only 0.1. Left for later.
- Accepted: 64 GB gains precision and headroom, not a different default model. The docs say so.

## Items (one commit each)
1. Plan
2. Catalog, memory tiers, prompts and sizes, engines, weights, runner and command line, with tests
3. Local web page, with tests
4. Docs, launcher and v4 compatibility

## Variant paths
| Item | Path (fresh, resumed, rebuilt, legacy data, empty input, killed mid-run, gate bypass, span start/end) | Test or observation |
| --- | --- | --- |
| 2 | R1: download killed half-way, then run again | `tests/test_weights.py`; and the real Hugging Face library against a local server that cut the connection: refused, then completed, then no network used. This found and fixed a crash on a dropped connection |
| 2 | R2: 8, 16, 24, 32, 36, 48, 64, 128 GB; precision forced above the tier | `tests/test_catalog.py`; `imagegen models --ram N` |
| 2 | R3: `../x`, `a/b`, `a b` and `a_b`, empty name, empty file | `tests/test_prompts.py` names and bad files |
| 2 | R4: re-run unchanged; changed prompt, seed, size; image from another tool in place; killed while saving | `tests/test_cli.py` re-run, picture from elsewhere, killed while saving |
| 2 | R5: one image fails, one model fails to load | `tests/test_cli.py::test_one_failure_does_not_stop_the_rest` |
| 2 | R7: real mflux and real diffusers installed, arguments bound against them | `tests/test_engine_contract.py`: run with mflux 0.25.0 and with diffusers 0.43.0 |
| 2 | R9: restricted model without agreement, in a batch, with no terminal | `tests/test_cli.py::test_restricted_licence_needs_a_yes` |
| 2, 4 | v4 JSON (simple and advanced), v4 command line with and without `multi` | `tests/test_prompts.py`, `tests/test_v4_command.py`; the old command run by hand from another folder |
| 3 | R6: foreign Host, foreign Origin, form post, path outside the output folder | `tests/test_web.py` other websites, files outside the folder |
| 3 | R8: load and generate from the page with the real mflux package | Two orders of two pictures through the page's server with mflux 0.25.0 on small random weights: load, 4 steps, second order without reloading |
| 3 | cancel while generating, second request while busy, reload mid-run | `tests/test_web.py::test_busy_and_stop`; the page's script run in a simulated browser (20 checks) |

## Status
- [x] 1 Plan
- [x] 2 feat: pick, download and run current local models by memory size
- [x] 3 in the same commit as 2: the page and the command line share the runner
- [x] 4 feat: one-command setup, new docs, and the v4 command kept working

## Results
| Goal / Done-when line | Evidence | State |
| --- | --- | --- |
| Fresh clone to picture | Setup from a copy, with and without uv on the machine: works on Linux. A picture from real weights: needs a Mac | not verified on a Mac |
| 36 GB is 8-bit, 64 GB is full precision | `test_36_and_64_gb_run_every_model`; Ming-Image stays 8-bit on 64 GB | done |
| v4 files and command | `tests/test_v4_command.py`, sample files load at the v4 sizes | done |
| Real mflux and diffusers | Pictures made through both packages with small random weights. For mflux the final picture decoder was replaced, because it takes minutes on a CPU | done, picture content not verified |
| Web page | Server tests, and its script in a simulated browser. Not looked at in a real browser | behaviour done, looks not verified |
| Tests, lint, leak check | All pass | done |

### To check on a Mac

```bash
./imagegen models
./imagegen "a red fox in fresh snow at sunrise, soft light, photo" --open
./imagegen ui
./imagegen batch simple_prompts.json -m z-image,klein
```

## Left for later
- Faster half-precision mode for M1-family Macs: mflux offers it for some models; measure on such a Mac first.
- Ming-Image 0.2: when mflux names it.
- Editing a photo by instruction (FLUX.2 klein supports it in mflux): a separate feature.
