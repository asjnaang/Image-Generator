# Models: what was picked, and why

Checked on 2026-12-22. Models and licences change; follow the links before relying on them.

## How the choice is made

1. Runs on Apple Silicon today, through mflux 0.25.0.
2. Downloads without an account, under a licence that allows commercial use. The one exception, `flux3`, is marked and
   never downloads without a typed yes.
3. Adds something the others don't: speed, realism, text or layout.

On Linux and Windows, only weights in the safetensors format are downloaded and loaded.

| Model | Public rank* | Licence | Steps |
| --- | --- | --- | --- |
| [Ming-Image 0.2 Design](https://huggingface.co/inclusionAI/Ming-Image-0.2-Design) | 1094 | MIT | 12 |
| [FLUX 3 Image Klein](https://huggingface.co/black-forest-labs/flux-3-image-klein) | 1037 | FLUX Kommunity 1.0 | 16 |
| [Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) | 934 | Apache-2.0 | 9 |
| [ERNIE-Image Turbo](https://huggingface.co/baidu/ERNIE-Image-Turbo) | 914 | Apache-2.0 | 8 |
| [FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | 835 | Apache-2.0 | 4 |
| FLUX.1 schnell (the best of version 4) | 743 | Apache-2.0 | 4 |

\* Preference score on the [Artificial Analysis open-weights board](https://artificialanalysis.ai/image/leaderboard/text-to-image/open-weights),
where people pick the better of two pictures. The ERNIE figure is from a
[7 December summary](https://gpuwerk.com/blog/local-image-generation-models/) of the same board.

These are averages over many kinds of picture, and small gaps mean little. One [blind test on a Mac](https://leanzero.net/blog/best-local-image-generation-model-mac)
(six prompts, two automatic judges) put ERNIE-Image Turbo first and Z-Image Turbo fifth of six. So run your own prompts
through all of them: `./imagegen batch simple_prompts.json -m all`.

## Memory

The tiers are mflux's own: 4-bit from 16 GB, 6-bit from 24 GB, 8-bit from 36 GB, full precision from 64 GB. Ming-Image
0.2 has no ready-made mflux weights: the original (50 GB) is made smaller once after the download, to 8-bit with a 5-bit
text encoder, and that 19.3 GB copy is kept in its place. Below 48 GB the ready-made 0.1 is used.

**What 64 GB buys you:** full precision and room to spare, not a different default model. For FLUX 3 Image Klein, mflux's
own measurement puts 8-bit close to full precision (44.5 dB), so expect small differences.

Measured by this project on a 64 GB Mac, at about one megapixel:

| Model | Peak memory | Seconds per picture | Seen in the pictures |
| --- | --- | --- | --- |
| FLUX.2 klein 4B, full | 16.7 GB | 32 | Misspelled a menu, dropped a speech bubble |
| Z-Image Turbo, full | 22.2 GB | 87 | Words correct in a menu, a poster and a four-panel comic |
| Ming-Image 0.2, 8-bit | 22.3 GB | 154-184, or 290-400 on a busy machine | Words correct; one square prompt came out as two stacked pictures |

All four, ERNIE-Image included, drew two apples when asked for three. On M1 and M2 chips klein runs in half precision,
which was about 10% faster.

Measurements published by the mflux project, not by this one:

| Model | Setting | Peak memory | Mac |
| --- | --- | --- | --- |
| Z-Image Turbo | 8-bit, text encoder kept loaded | 11.7 GB | 36 GB |
| FLUX 3 Image Klein | 8-bit, 1024x1024 | 22.8 GB | M4 Pro, 64 GB |
| FLUX 3 Image Klein | full, 1024x1024 | 30.7 GB | M4 Pro, 64 GB |
| Ming-Image 0.1 | 8-bit with a 5-bit text encoder, 1024x1024 | 14.5 GB | M4, 24 GB |

Weights come from [mflux-community](https://huggingface.co/mflux-community) (Mac) and from the makers (other machines).

## Looked at and left out

| Model | Reason |
| --- | --- |
| MiniMax H3 Image | Ranked second (1064), but a 204 GB download with its own licence |
| Qwen-Image 2.1, Fibo 2, Ideogram 4 | Non-commercial or research-only licences |
| Krea 2 Turbo | Asks for an account and its own licence |
| Qwen-Image 2512 | Apache-2.0, but far larger and slower; it needed 77.7 GB in the Mac test above |
| Stable Diffusion 1.5 and XL, Playground 2.5, FLUX.1 schnell | Replaced by the models above |

## Adding a model

Add an entry to `src/imagegen/catalog.py`. `tests/test_engine_contract.py` then checks its class, arguments and weight
names against the mflux you have installed.
