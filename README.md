# Image Generator

Turn words into pictures on your own computer. Free, private, and offline once a model is downloaded.

```bash
git clone https://github.com/asjnaang/Image-Generator.git
cd Image-Generator
./imagegen "a red fox in fresh snow at sunrise, soft light, photo"
```

That is the whole setup. The first run installs what it needs inside this folder, looks at how much memory your
machine has, downloads a model that fits (11 GB on a 36 GB Mac, 20.5 GB on a 64 GB Mac) and saves the picture in
`output/`. No account is needed. After that, no network is needed either.

Prefer a page to a terminal? `./imagegen ui` opens the same thing in your browser, on your machine only.

## What you can do

| You want | Run |
| --- | --- |
| One picture | `./imagegen "a red fox"` |
| A quick draft, or the best quality | `./imagegen "a red fox" -m draft`, or `-m best` |
| Four tries, wide | `./imagegen "a red fox" -n 4 --shape landscape` |
| The same picture again | `./imagegen "a red fox" --seed 1234` |
| Every prompt in a file | `./imagegen batch simple_prompts.json` |
| The same prompts through every open model, side by side | `./imagegen batch simple_prompts.json -m all` |
| A page in your browser | `./imagegen ui` |
| See what fits your machine | `./imagegen models` |
| Download models before a flight | `./imagegen download all` |

`-m all` also writes `compare.html`, with a row for each prompt and a column for each model.

A batch is safe to repeat. Finished pictures stay, and only those whose prompt, size, seed, model or precision changed
are made again. One failed picture doesn't stop the others, and the command then ends with an error code.

## Models

Three levels cover most needs. The times are for one picture on a 64 GB Mac with an older chip, first with little else running
and then with other heavy programs open.

| Level | Model | Time | Memory | Choose it for |
| --- | --- | --- | --- | --- |
| `-m draft` | `klein` | 32 s; 40-75 s | 17 GB | Trying out ideas. Good photos, but it misspells words and miscounts |
| `-m balanced` (default) | `z-image` | 87 s; 2-4 min | 22 GB | Nearly everything: photos, comics, menus and posters with correct words |
| `-m best` | `ming` | 2.5-3 min; 5-7 min | 22 GB | Designed posters and rich scenes, when you can wait |

All the models:

| Name | Model | Good for | Licence | 36 GB Mac | 64 GB Mac |
| --- | --- | --- | --- | --- | --- |
| `z-image` (default) | Z-Image Turbo | Realistic photos and scenes | Apache-2.0 | 8-bit, 11.0 GB | full, 20.5 GB |
| `klein` | FLUX.2 klein 4B | Speed: drafts and ideas | Apache-2.0 | 8-bit, 8.6 GB | full, 16.0 GB |
| `ernie` | ERNIE-Image Turbo | Long prompts, counting, words in the picture | Apache-2.0 | 8-bit, 12.4 GB | full, 23.1 GB |
| `ming` | Ming-Image 0.2 Design (0.1 below 48 GB) | Posters, stories and scenes; slow | MIT | 6-bit, 19.4 GB | 8-bit, 50.0 GB, keeps 19.3 |
| `flux3` | FLUX 3 Image Klein | Highest public rank of these | Restricted, asks first | 8-bit, 9.9 GB | full, 18.5 GB |

The numbers are download sizes. Ming-Image 0.2 is downloaded whole, saved once as a 19.3 GB copy, and the original is
then deleted, so its first run needs about 72 GB free. An original that was already on the disk is left alone. Macs with 16 GB and 24 GB get 4-bit and 6-bit versions. `./imagegen models --ram 24`
shows the choice for any size. Why these models, and where the facts come from: [docs/MODELS.md](docs/MODELS.md).
What we tested and how each did: [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

## Prompt files

```json
{
  "mountain": "A sunset over snow-capped mountains, golden light",
  "poster": {
    "prompt": "A minimalist poster that says OPEN HOUSE",
    "aspect_ratio": "portrait",
    "base_resolution": 1536,
    "seed": 7
  }
}
```

- `aspect_ratio`: `square`, `portrait` (2:3), `portrait_wide` (3:4), `phone` (9:16), `landscape` (3:2),
  `landscape_wide` (16:9) or `cinematic` (21:9).
- `base_resolution`: the long side, 256 to 2048 pixels. Leave it out for about one megapixel in every shape.
- `seed`: the same number gives the same picture again on the same setup.

`--shape`, `--size` and `--seed` on the command line do the same. `--shape` and `--size` win over the file.

## Which machines

- **Mac with Apple Silicon:** the main target. Uses [mflux](https://github.com/mflux-community/mflux) on Apple's MLX.
- **Linux or Windows with an NVIDIA card:** uses PyTorch and diffusers at full precision, for `z-image`, `klein` and
  `ernie`. On Windows, run `uv run imagegen` in place of `./imagegen`. The standard PyTorch package for Windows has no
  NVIDIA support, so [install the CUDA build](https://pytorch.org/get-started/locally/) into `.venv` and then use
  `uv run --no-sync imagegen`. After an update of this folder, run `uv sync` and install the CUDA build again: `--no-sync`
  keeps the old Python and libraries.
- **No graphics card:** expect a long wait for each picture.

Real pictures have only been made on a Mac so far. Linux only has automatic tests, without a picture, and nothing has been
tested on Windows.

## If something goes wrong

| You see | Do |
| --- | --- |
| The download stopped, or you pressed Stop | Run the same command, or press Make, again. The files that already arrived are kept. |
| Not enough disk space | Set `HF_HOME` to a folder on a larger disk. Models are shared with other tools that use that folder. |
| The Mac slows down or the run is killed | Close other apps, use a smaller `--size`, or add `--precision q4`. |
| Port 7860 is in use | `./imagegen ui --port 7861` |

To remove everything: delete this folder, and the `models--*` folders in `~/.cache/huggingface/hub`.

## Coming from version 4

`python generate_images.py prompts.json output/ multi` still works, and so do your prompt files. It no longer asks
questions: it uses the default model, or every open model with `multi`. The seven older models are gone, because the
current ones replace them; [their samples and timings](docs/v4/MODELS_AND_COMPARISON.md) are kept.

Two results differ on purpose. A prompt with an aspect ratio and no resolution now gets that shape (it came out square),
and wide shapes keep their ratio at small sizes.

## Development

```bash
uv sync --group dev
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
```

GitHub runs the same checks on Linux and macOS for every pull request.

## License

[MIT](LICENSE) for this code. Each model has its own licence, listed above.
