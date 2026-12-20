# lumefield

Camera moves for still photographs. Drop in photos, pick a move for each one, get an MP4 back. It runs on your own machine: no model, no API key, no account, and nothing is uploaded.

![The studio, with five photos loaded](docs/studio.png)

## The problem

A photograph does not move. Every tool that gives one movement today either charges per render or sends your pictures to a server to do it. Neither is needed: a camera move over a still is arithmetic on pixels, and ffmpeg already does arithmetic on pixels.

Lumefield is that arithmetic, with a studio in front of it. Nine moves, four shapes, crossfades, a library you can re-render in another shape, a command line and a small HTTP API.

## What it does

- **Nine moves**: dolly in, dolly out, pan left, pan right, tilt up, tilt down, orbit, handheld and hold. One per photo, in any order.
- **Four shapes**: 9:16, 16:9, 4:5, 1:1, at 720p, 1080p, 1440p or any even height you ask the API for. Render up to three shapes in one job.
- **Real progress**: the percentage comes from ffmpeg's own `-progress` stream, not a timer.
- **A library**: every render keeps its source photos and shot list, so "the same thing, but square" is one click and needs no re-upload.
- **No fake buttons**: everything in the interface does what it says, because the interface is only a view over the same engine the CLI and API use.

![A finished render](docs/result.png)

The clip below is a capture of a real run: five sample photos in, a move picked for each, one render, and the file that came out. It is played back faster than real time; the render itself took about twenty seconds on a laptop.

![The studio rendering a shot](docs/demo.gif)

[The same clip as an MP4](docs/demo.mp4).

## Install

You need [ffmpeg](https://ffmpeg.org) and Python 3.8 or newer. Nothing else: no pip packages, no Node, no model weights.

```bash
git clone https://github.com/Plotlumestudio/lumefield
cd lumefield
python3 -m lumefield.cli serve
```

It prints a local address. Open it, drop in photos, press render. Renders are kept in `~/Lumefield` (or wherever `LUMEFIELD_HOME` points).

Prefer a command on your PATH? `pipx install git+https://github.com/Plotlumestudio/lumefield` installs the same thing as `lumefield`.

Tested with ffmpeg 8.1 on Linux, Python 3.10. The filters it uses (`zoompan`, `xfade`, `scale`) have been in ffmpeg since 4.3.

## Use it from the shell

```bash
lumefield render examples/stills --out walkthrough.mp4 --aspect 9:16
```

```
 40%  Rendering shot 3 of 5
examples/stills -> walkthrough.mp4  1080x1920  17.6s  5 shots  5.6 MB
```

A folder is read in filename order, so number the photos `01`, `02`, `03`. Moves are assigned so no two neighbours match; name them yourself if you would rather:

```bash
lumefield render photos/ --moves dolly-in,pan-right,tilt-up --seconds 3.5
lumefield render photos/ --aspect 9:16 --aspect 16:9 --out reel.mp4   # two files in one run
lumefield moves                                                        # what the moves do
lumefield library                                                      # what the studio has rendered
```

## Use it as a service

`lumefield serve --port 8787` is a small HTTP API. It binds to `127.0.0.1` unless you pass `--host`.

| Method and path | What it does |
| --- | --- |
| `GET /api/health` | Version, ffmpeg path, where renders are kept. |
| `GET /api/moves` | The moves, the shapes, the defaults and the limits. |
| `POST /api/render` | `multipart/form-data`: one or more `images` files plus a `settings` JSON field. Returns `202` with a job. |
| `GET /api/job/<id>` | `state` (`queued`, `running`, `done`, `error`), `progress` from 0 to 1, `message`, and the outputs when done. |
| `GET /api/library` | Every render, newest first. |
| `POST /api/library/<id>/render` | Render an existing entry again, from its saved photos, with new settings. |
| `DELETE /api/library/<id>` | Remove a render and its photos. |
| `GET /media/<id>/<file>` | The MP4 or poster frame. Supports range requests. |

Settings are the same names the interface uses:

```json
{
  "aspects": ["9:16", "16:9"],
  "moves": ["dolly-in", "pan-right", "tilt-up"],
  "seconds": 4,
  "xfade": 0.6,
  "height": 1080,
  "fps": 30,
  "crf": 20
}
```

`moves` is optional; leave it out and Lumefield picks. `xfade` is capped at half a shot so a short shot still renders. A job runs one at a time, so two renders never fight over the CPU.

## What this is not

**It is not a generative model.** It does not make a video from a sentence, and it does not invent frames. It moves a camera over the pixels you give it. That is the honest boundary, and it is the boundary that lets it run free, offline and on a CPU.

Text-to-video and image-to-video need a model behind them, and that means one of two things: a paid API key, or a GPU with weights on it. The open-source Higgsfield-style studios all land on one side or the other:

| Project | Licence | What it needs to run |
| --- | --- | --- |
| [synvia-corp/Open-Higgsfield](https://github.com/synvia-corp/Open-Higgsfield) | MIT | Your own VideoRouter / OpenRouter / Vercel key, or one of 19 models on your own GPU. |
| [Anil-matcha/Open-Generative-AI](https://github.com/Anil-matcha/Open-Generative-AI) (formerly Open-Higgsfield-AI) | MIT | A MuAPI key, or local models in its desktop app. |
| [wide-trace/open-higgsfield](https://github.com/wide-trace/open-higgsfield) | No licence file | A Higgsfield API key (`id:secret`). It is a front end for their paid API. |

None of them renders a frame without either a paid key or a GPU. If you have one of those, use them: they are good. If you want the movement without either, Lumefield is the part of that job that needs neither.

**It is not Higgsfield, and it is not a clone of it.** The name is ours, the code is ours, and no Higgsfield code, assets or branding is used or copied. Lumefield does one thing Higgsfield also does, in its own way.

## How the motion works

- Each photo is scaled and centre-cropped to **3× the output size**, so `zoompan`'s integer sampler moves in thirds of an output pixel. Without that, a slow dolly drifts in visible steps.
- A move is a pure function of progress: zoom at `p`, and the top-left corner of the sampled region at `p`. `lumefield/moves.py` is the whole vocabulary, in about a hundred readable lines.
- The function is sampled at 24 points and interpolated in the filter graph with clamped ramps. That keeps the maths in Python and the interpolation in ffmpeg, and it is why `hold` is exactly still and `dolly-in` lands on exactly 1.16.
- Each shot is encoded on its own, then the shots are joined with `xfade` at the offsets their real durations give.
- Output is H.264, `yuv420p`, `+faststart`.

## Limits worth knowing

- Twelve photos per render, 1 to 15 seconds per photo, three shapes per job.
- CPU only. Five photos at 1080p is about twenty seconds on a laptop; 720p is roughly half that.
- No audio track, and no music: silence is honest, and a music library is a licensing problem, not a feature.
- No stabilisation and no straightening. A tilted photo stays tilted.
- The studio binds to `127.0.0.1` by default. There is no login, so do not put it on a network you do not trust.

## Tests

```bash
python3 -m unittest discover -s tests -t . -v
```

68 tests, and they render real files. They cover the move arithmetic, the filter graphs, real single-shot and multi-shot renders checked with `ffprobe`, the settings rules, the library's path handling, and the HTTP API end to end: upload, poll, download, re-render in a second shape, delete, range requests, and the refusals (no photos, bad JSON, a `.gif` renamed to `.jpg`, traversal attempts).

## Licence

MIT, in [LICENSE](LICENSE). The five sample photos in `examples/stills` have their own credits and licences in [examples/stills/CREDITS.md](examples/stills/CREDITS.md).
