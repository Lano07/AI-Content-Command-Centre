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
| `motion` | render | `ken_burns` (slow zooms and pans) or `still` |
| `music_volume_db` | render | Music level below the voice, -40 to -6 dB (default -18) |
| `banned_topics` | scriptwriter | Topics the channel never covers |

The profile only sets defaults: a storyboard's own `style` wins over `image_style`, and
the operator still approves every script, storyboard, job and video. Fields the pipeline
does not know are kept and ignored, so a profile can carry notes for people too.
