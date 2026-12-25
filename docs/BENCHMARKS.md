# Model tests in short

Tested on 2026-12-24 with a 64 GB Apple Silicon Mac. Reasons, licences and sources: [MODELS.md](MODELS.md).

## Result

| Level | Model | Time per picture | Peak memory | Verdict |
| --- | --- | --- | --- | --- |
| `balanced` (default) | Z-Image Turbo, full | 87 s quiet, 2-4 min busy | 22 GB | Use for nearly everything. Correct words, best at following the comic story |
| `best` | Ming-Image 0.2, smaller copy | 2.5-3 min quiet, 5-7 min busy | 22 GB | Best-looking posters and scenes |
| `draft` | FLUX.2 klein 4B, full | 32 s quiet, 40-75 s busy | 17 GB | Lovely photos, but misspells and leaves things out |
| none, extra | ERNIE-Image Turbo, full | over 6 min busy | not measured | Good with words, but too slow to earn a level |

Pictures of about one megapixel. "Busy" means other heavy programs were using the graphics chip and memory, so those
times are rough. The goal was to stay under about 35 GB, so that the machine stays usable.

## What was tested

- The five prompts in `sample_poster_prompts.json`, against the version 4 pictures in `assets/`: the garden follows its
  prompt more closely; plain landscapes look only a little better than FLUX.1 schnell.
- Eight more prompts: portrait, landscape, illustration, poster, menu, counting, a four-panel comic and a photo with
  thought bubbles. Ming-Image ran five of these and ERNIE-Image four.
- One picture per prompt, judged by eye. That is enough to choose a default, not to rank close models.

## Weak spots

- Asked for three apples, all four models drew two.
- In the comic, no model drew the robot's mother as a robot.
- Ming-Image drew one square sunset as two stacked pictures. Two other seeds were fine.

## What we learned

- MLX keeps freed memory without a limit. Keeping 1 GB cut klein from 24.0 to 16.6 GB, no slower.
- Half precision on M1 and M2 made klein about 10% faster and did nothing for Z-Image at full precision.
- Saving Ming-Image's smaller weights once, instead of shrinking the original on every load, gave exactly the same
  pictures (two compared, every pixel equal), 19.3 GB on disk instead of 50, and 22 GB at peak in a batch instead of 30.
- Z-Image at 8-bit peaks at 11.6 GB. Its speed was never measured cleanly.

## Not tested

- FLUX 3 Image Klein and Qwen-Image 2.1: restricted licences. MiniMax H3: 204 GB and its own licence.
- Boogu Image Turbo: Apache-2.0, but not found on the public ranking.
- Style add-ons (LoRA): the tool can't load them.
