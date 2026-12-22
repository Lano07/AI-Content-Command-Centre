# video workflows

| Workflow | What it makes |
| :- | :- |
| `video.wan-scenes` v1 | One short clip per picture (1 to 8), 1080x1920 at 30 frames a second: the picture is the first frame, and a text says what moves. Wan 2.2 on Kaggle's free GPUs (Milestone 8, ADR-037). |

Clips are ingredients: `editing.vertical-short` v4 puts them in a Short. Registered versions never change: a change is
saved as the next version. See `../README.md` for the format.
