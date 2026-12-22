# Provider and model matrix

A readable copy of [`config/providers.toml`](../config/providers.toml), the file the policy actually reads. If the
two ever disagree, the TOML file wins, and the test `test_provider_matrix_matches_the_registry` fails until this
page is updated.

Snapshot: **22 December 2026** (Kaggle and the video models; everything else was last checked on the date in its row).

## How to read it

- **Cost class.** `free`: no charge is possible on the tier we use. `trial`: credits that could turn into charges;
  switching one on needs your approval. `paid` and `unknown`: always refused.
- **Status.** `available`: a worker exists and can run jobs. `planned`: researched, not built yet. `excluded`:
  never used.
- **Verified.** When the tier, quota and terms were last checked at the source. A remote provider whose check is
  older than 180 days is refused until someone checks again and updates `verified_on`.
- **Switched on?** Not stored in the file. You switch providers on and off on the dashboard's Providers page.
  `mock` is on from the start; switch on `local-cpu` once `uv run accc tools install` has run.

## Providers

| ID | Name | Runs | Transport | Cost class | Status | Verified | Source |
| :- | :- | :- | :- | :- | :- | :- | :- |
| `mock` | Mock worker (placeholder media) | local | `http_pull` | free | available | 2026-12-04 | this repository (`accc_worker/handlers/mock.py`) |
| `local-cpu` | Local CPU worker (Kokoro narration, FFmpeg rendering) | local | `http_pull` | free | available | 2026-12-04 | your own computer; no external service |
| `kaggle-free` | Kaggle notebooks (free GPU quota) | remote | `kaggle_api` | free | available | 2026-12-22 | [Kaggle notebooks docs](https://www.kaggle.com/docs/notebooks) |
| `colab-free` | Google Colab (free tier) | remote | `folder` | free | planned (M3) | 2026-12-04 | [Colab FAQ](https://research.google.com/colaboratory/faq.html) |
| `hf-zerogpu` | Hugging Face ZeroGPU Space (free account) | remote | none | free | planned | 2026-12-04 | [ZeroGPU docs](https://huggingface.co/docs/hub/spaces-zerogpu) |
| `comfy-partner-nodes` | ComfyUI Partner Nodes (formerly API nodes) | remote | none | paid | excluded | 2026-12-04 | [Comfy docs: Partner Nodes](https://docs.comfy.org/tutorials/partner-nodes/overview) |
| `claude-api` | Claude API (pay per token) | remote | none | paid | excluded | 2026-12-04 | [Claude Code environment variables](https://code.claude.com/docs/en/env-vars) |

### Quotas and notes

- **`local-cpu`**: runs on your computer, so there is no quota. Kokoro runs in its own isolated environment
  (`tools/kokoro`); FFmpeg is your installed copy. It offers the `audio` and `editing` capabilities.
- **`kaggle-free`**: about 30 GPU hours per week (the number varies; see your account settings), 12-hour
  sessions, two T4 GPUs per session (an hour with both counts as one hour; the older P100 was retired on
  15 September 2026). Phone verification is needed for GPU and internet access. Jobs run as private, headless
  notebook versions pushed by the official Kaggle CLI; results are downloaded, so nothing connects to your PC. It
  offers the `image` (Milestone 3) and `video` (Milestone 8) capabilities. Needs your Kaggle sign-in and
  `ACCC_KAGGLE_USERNAME`.
- **`colab-free`**: at most 12 hours per session; GPUs are not guaranteed and the limits are not published. The
  free tier forbids remote proxies, web UIs and distributed workers. Milestone 3 candidate: you start the notebook
  yourself, and it runs a finite batch of jobs headlessly, exchanging files through a Google Drive folder.
- **`hf-zerogpu`**: free accounts get up to 2 ZeroGPU Spaces and about 5 GPU minutes per day. Going beyond that
  needs PRO plus prepaid credits, which are never used here. Only suitable for occasional tests.
- **`comfy-partner-nodes`**: nodes inside ordinary ComfyUI that call closed models with prepaid credits. ComfyUI
  workers will start with partner/API nodes disabled, and workflows containing them will be rejected
  (Milestone 3).
- **`claude-api`**: the command centre never calls the Claude API. Claude Code uses your subscription sign-in;
  `ANTHROPIC_API_KEY` would switch it to per-token billing, so `accc doctor` fails if it is set.

## Models

Code licence and weights licence are recorded separately, because they often differ. Monetised channels only
accept models whose commercial use is `allowed` and that have a verification date. A model with an `unknown`
licence is refused everywhere. A workflow can use helper models besides its main one (`helper_models` in its
`engine_config`); the policy checks each of them the same way.

| ID | Model | Capability | Code licence | Weights licence | Commercial use | Verified | Source |
| :- | :- | :- | :- | :- | :- | :- | :- |
| `mock-image` | Mock placeholder image generator | image | this repository | none (no weights) | allowed | 2026-12-04 | this repository |
| `mock-voice` | Mock narration (tones and timed captions) | audio | this repository | none (no weights) | allowed | 2026-12-04 | this repository |
| `kokoro-82m` | Kokoro-82M text-to-speech | audio | MIT (kokoro-onnx) | Apache-2.0 | allowed | 2026-12-04 | [model card](https://huggingface.co/hexgrad/Kokoro-82M), [kokoro-onnx](https://pypi.org/project/kokoro-onnx/) |
| `faster-whisper` | faster-whisper speech recognition | transcription | not reviewed | not reviewed | unknown | — | [PyPI](https://pypi.org/project/faster-whisper/) |
| `sdxl-base-1.0` | Stable Diffusion XL base 1.0 | image | Apache-2.0 (diffusers 0.43) | CreativeML Open RAIL++-M | allowed | 2026-12-04 | [model card](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) |
| `flux2-klein-4b` | FLUX.2 [klein] 4B | image | depends on the runner | Apache-2.0 | allowed | 2026-12-04 | [Black Forest Labs](https://bfl.ai/models/flux-2-klein) |
| `flux2-klein-9b` | FLUX.2 [klein] 9B | image | depends on the runner | not recorded | non_commercial | 2026-12-04 | [Black Forest Labs](https://bfl.ai/models/flux-2-klein) |
| `wan2.2-i2v-a14b-lightx2v` | Wan 2.2 I2V-A14B, 4-step version by LightX2V | video | Apache-2.0 (diffusers 0.43) | Apache-2.0 | allowed | 2026-12-22 | [Wan 2.2](https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B), [LightX2V](https://huggingface.co/lightx2v/Wan2.2-Distill-Models), [the copy we download](https://huggingface.co/Abiray/Wan2.2-LightX2V-260412-4STEP-GGUF) |
| `real-esrgan-x4plus` | Real-ESRGAN x4plus (enlarges video frames) | video | BSD-3-Clause | BSD-3-Clause | allowed | 2026-12-22 | [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN), [weights](https://huggingface.co/Comfy-Org/Real-ESRGAN) |
| `rife-4.26` | RIFE 4.26 (smooths video to 30 frames a second) | video | MIT | MIT | allowed | 2026-12-22 | [Practical-RIFE](https://github.com/hzwer/Practical-RIFE), [weights](https://huggingface.co/Comfy-Org/Frame-Interpolation) |
| `wan2.2-ti2v-5b` | Wan 2.2 TI2V-5B | video | depends on the runner | Apache-2.0 (per model card) | allowed | 2026-12-22 | [model card](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B) |
| `ltx-2.5` | LTX-2.5 | video | depends on the runner | LTX-2.x Community License | conditional | 2026-12-22 | [licence](https://ltx.io/model/license) |

### Notes

- **`kokoro-82m`**: runs on the CPU through kokoro-onnx 0.6.1 in the isolated `tools/kokoro` environment. Its
  phonemizer and the bundled espeak-ng library are GPL-3.0; they stay inside that environment.
- **`faster-whisper`**: deferred to Milestone 7 (imported footage). Its code and weight licences have not been
  reviewed, so the policy refuses it until both are checked and recorded.
- **`sdxl-base-1.0`**: the first cloud image model (Milestone 3), run with diffusers on a Kaggle T4 in fp16. Public
  and ungated (a 7.1 GB download per run). Commercial use is allowed with the licence's use-based restrictions
  (no harmful or deceptive uses).
- **`flux2-klein-4b`**: still a candidate: ungated and Apache-2.0, but about 24 GB of files and made for bf16, which
  the T4 lacks. It waits for a benchmark on your Kaggle account (ADR-022). The newer "flux-3-image-klein" is not
  listed: it is gated under a community licence with unclear commercial terms.
- **`flux2-klein-9b`**: listed only so the policy refuses it on monetised channels. Prefer the 4B variant.
- **`wan2.2-i2v-a14b-lightx2v`**: makes the clips of `video.wan-scenes` (ADR-037). Every part is Apache-2.0: Alibaba's
  Wan 2.2, LightX2V's 4-step version of it (April 2026), and the compressed (GGUF, Q4_K_M) copy we download, whose
  contents were compared with a second conversion. About 31 GB is downloaded per run, public and ungated.
- **`real-esrgan-x4plus`**, **`rife-4.26`**: small helpers that enlarge and smooth those clips. The Kaggle script holds
  our own compact versions of the two networks; the notices their licences ask for are in
  `cloud-workers/shared/accc_worker/remote/THIRD_PARTY.md`.
- **`wan2.2-ti2v-5b`**: not used; see the table of video models below.
- **`ltx-2.5`**: free commercial use only for entities under $10M annual revenue, and not an open-source licence.
  The weights are gated.

## Tool downloads

From [`config/tools.toml`](../config/tools.toml): files `uv run accc tools install` downloads into `data/models/`.
Each is refused unless its size and SHA-256 match.

| File | Size | SHA-256 | Licence | Source |
| :- | -: | :- | :- | :- |
| `kokoro/kokoro-v1.0.onnx` | 325.5 MB | `7d5df8ecf7d4…3636a6c5` | Apache-2.0 (Kokoro-82M weights, converted to ONNX) | [kokoro-onnx release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0), [model card](https://huggingface.co/hexgrad/Kokoro-82M) |
| `kokoro/voices-v1.0.bin` | 28.2 MB | `bca610b8308e…1fbf7d` | Apache-2.0 (Kokoro-82M voices) | same |

The Kokoro environment itself (kokoro-onnx 0.6.1, onnxruntime 1.32, numpy 2.5 and their dependencies) is pinned by
`tools/kokoro/uv.lock`. Licences, checked 4 December 2026: kokoro-onnx MIT, onnxruntime MIT, espeakng-loader MIT
(it bundles espeak-ng, GPL-3.0), phonemizer GPL-3.0+.

The Kaggle CLI environment (kaggle 2.2.5, Apache-2.0, with `six`, MIT, which kaggle 2.2.5 imports without declaring)
is pinned by `tools/kaggle/uv.lock`. On Kaggle, the notebook installs diffusers 0.43.0 (Apache-2.0) and its helpers
(transformers, accelerate, safetensors: Apache-2.0; for clips also gguf, MIT, and imageio-ffmpeg, BSD-2-Clause, which
brings its own FFmpeg program), keeping Kaggle's own torch.

## Considered for moving scenes and not used (Milestone 8, checked 22 Dec 2026)

| Model | Why not | Source |
| :- | :- | :- |
| Wan2.2-TI2V-5B-Turbo (4 steps) | The authors' licence is **CC BY-NC-SA 4.0** (no commercial use), although copies on Hugging Face are labelled Apache-2.0 | [authors' repository](https://github.com/quanhaol/Wan2.2-TI2V-5B-Turbo) |
| FastWan2.2-TI2V-5B (3 steps) | Apache-2.0 and small, but made for text-to-video: people report faces changing when it starts from a picture | [model card](https://huggingface.co/FastVideo/FastWan2.2-TI2V-5B-FullAttn-Diffusers) |
| LTX-2.5 | Community licence with a revenue limit, gated weights: `conditional` | [licence](https://ltx.io/model/license) |
| HunyuanVideo 1.5 | Tencent's own licence; does not apply in the EU, the UK and South Korea: `conditional` | [model page](https://huggingface.co/tencent/HunyuanVideo-1.5) |
| Kandinsky 6.0 Lite | Labelled MIT, but it ships HunyuanVideo's VAE file, which carries Tencent's licence: `conditional` | [organisation](https://huggingface.co/kandinskylab) |
| MiniMax H3 | Its licence excludes the US, the EU, the UK and South Korea | [organisation](https://huggingface.co/MiniMaxAI) |
| Motif-Video-2B, LongCat-Video, PAN2 | Free to use, but far too slow or too large for a free GPU (50 steps; 54 GB; 67 GB) | their model cards |

## Considered for characters and not used (Milestone 5, checked 5 Dec 2026)

| Tool | Why not | Source |
| :- | :- | :- |
| IP-Adapter for SDXL (keeps a character's look across pictures) | Weights and code are Apache-2.0, but the image encoder it needs (LAION CLIP ViT-H-14, MIT) says on its model card that "any deployed use case of the model - whether commercial or not - is currently out of scope": at best `conditional` | [h94/IP-Adapter](https://huggingface.co/h94/IP-Adapter), [CLIP-ViT-H-14](https://huggingface.co/laion/CLIP-ViT-H-14-laion2B-s32B-b79K) |
| IP-Adapter FaceID variants | Use InsightFace models, which are for non-commercial research only | [InsightFace](https://github.com/deepinsight/insightface) |
| rembg (background removal) | Its default model, BRIA RMBG-2.0, is CC BY-NC 4.0 (commercial use needs a paid agreement); a flood fill from a pose sheet's plain edge needs no model at all | [rembg](https://github.com/danielgatis/rembg), [RMBG-2.0](https://huggingface.co/briaai/RMBG-2.0) |

Characters instead are drawn by SDXL (already in the registry, commercial use allowed) as one pose sheet and reused
(ADR-034). Kokoro voices: the better-graded English voices of [VOICES.md](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md)
(Apache-2.0 weights); Kokoro has no children's voices.

## Publishing services

Not compute providers (nothing runs there), but they must stay free all the same.

| Service | Cost | Limits | Checked | Source |
| :- | :- | :- | :- | :- |
| YouTube Data API v3 (private uploads, Milestone 6) | Free: no charge stated; the default quota needs no billing account | 100 uploads a day (own bucket, 1 unit each); 10,000 units a day for other calls; reset at midnight Pacific Time | 5 Dec 2026 | [Getting started](https://developers.google.com/youtube/v3/getting-started), [quota costs](https://developers.google.com/youtube/v3/determine_quota_cost), [videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert) |

If Google Cloud ever asks for a payment method to keep using it, stop and re-check before going on (zero-spend rule).

## Adding or changing a provider or model

1. Read the official pricing, quota and terms pages (for a model: its code licence *and* its weights licence).
   Note the date.
2. Edit `config/providers.toml`: `cost_class`, `source`, `verified_on`, quotas and notes (for a model:
   `code_licence`, `weights_licence`, `commercial_use`, `licence_url`, `verified_on`).
3. Update this page. The test above reminds you if you forget.
4. Run `uv run accc registry check`, then restart the command centre. A provider whose facts changed is switched
   off until you switch it on again in the dashboard, and the change is recorded in the audit log.

A test (`test_repository_providers_respect_zero_spend`) refuses any `paid` or `unknown` provider whose status is
not `excluded`, and any remote provider without a verification date.
