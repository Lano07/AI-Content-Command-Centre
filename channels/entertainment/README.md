# Entertainment channel profile (Milestone 4)

A channel's **profile** (Channels page in the dashboard, "Profile" JSON) is its style
guide. The production pipeline and the Claude Code roles read it, so every Short of the
channel sounds and looks alike without repeating itself. Every field is optional.
Start from [`profile.example.json`](profile.example.json).

| Field | Used by | Meaning |
| :- | :- | :- |
| `tone` | scriptwriter | How the narration sounds |
| `audience_notes` | scriptwriter, quality reviewer | Who watches and what they need |
| `max_seconds` | script checks, scriptwriter | Target length; longer scripts get a notice (default 60) |
| `voice` | produce | Kokoro voice for the narration (default `af_heart`) |
| `speed` | produce, script checks | Narration speed, 0.5 to 2.0 (default 1.0) |
| `image_source` | produce | `sdxl` (Kaggle's free GPU, Milestone 3) or `placeholder` (default `sdxl`) |
| `image_style` | produce | Look added to every scene when the storyboard sets none |
| `negative_prompt` | produce | What images should avoid when the storyboard sets nothing |
| `takes` | produce | SDXL images per scene to choose from, 1 to 4 (default 1); each take costs Kaggle GPU time |
| `sharpen` | produce | Redraw each image's fine detail at the full 1080×1920 (default `true`) |
| `moving_scenes` | storyboard, produce | Turn the pictures into short video clips on Kaggle before the render (default `true`; `false`: pictures with camera moves only) |
| `motion` | render | For scenes that show a picture: `ken_burns` (camera moves; each storyboard scene can choose its own) or `still` |
| `caption_style` | render | `pop` (bold, the spoken word lights up; default) or `classic` (plain white) |
| `caption_highlight` | render | Colour of the spoken word in pop captions, `#RRGGBB` (default `#FFE500`, yellow) |
| `caption_uppercase` | render | Pop captions in capitals (default `false`) |
| `transition` | render | Between scenes: `fade` (default), `dip` (through black), `slide`, `zoom` or `cut`. Straight cuts suit moving scenes (they look like film); fades suit still pictures |
| `grade` | render | Colour look: `cinematic` (default), `warm`, `cool`, `vivid` or `none` |
| `whoosh` | render | A soft sound at each scene change (default `true`) |
| `whoosh_volume_db` | render | Its level below the voice, -40 to -6 dB (default -20) |
| `music_volume_db` | render | Music level below the voice, -40 to -6 dB (default -18) |
| `banned_topics` | scriptwriter | Topics the channel never covers |

The profile only sets defaults: a storyboard's own `style` wins over `image_style`, and
the operator still approves every script, storyboard, job and video. Fields the pipeline
does not know are kept and ignored, so a profile can carry notes for people too.
