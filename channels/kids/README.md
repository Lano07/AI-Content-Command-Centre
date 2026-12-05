# Kids channel profile (Milestone 5)

A kids channel makes **episodes** with recurring **characters**. Set the channel's
**Audience** to *made for kids* (Channels page): uploads then tell YouTube so, and every
video's editorial checklist gains five items only you can tick (safe, no promotion, kind,
easy to follow, honest; ADR-036). Start from [`profile.example.json`](profile.example.json);
every field is optional, and the fields of [`../entertainment/README.md`](../entertainment/README.md)
work here too.

| Field | Used by | Meaning |
| :- | :- | :- |
| `format` | studio | `episode`: requests start episode projects (no three-minute Shorts limit on scripts) |
| `aspect` | produce | `landscape` (1920x1080, default for episodes with characters) or `vertical` (1080x1920) |
| `character_style` | pose sheets | How characters are drawn; keep it the same for the whole cast |
| `voice` | produce | The narrator's Kokoro voice; characters speak in their own voices |
| `caption_style` | render | `none` by default for episodes (young children cannot read captions; YouTube's subtitles still work), or `pop` / `classic` |

## Characters

Each character lives on the **Characters** page, in versions you approve (ADR-034):

1. Claude Code (or you) creates the character with a description of its look.
2. A **pose sheet** job draws it in two to four poses side by side on Kaggle's free GPU;
   the poses are cut out of the white background as transparent PNGs. You approve the job,
   then review the sheet and its cut-outs in the character's design project.
3. A **version** names the approved cut-outs (`standing`, `waving`...) with the look, the
   colours, a personality, a Kokoro voice and relationships. You approve it.

A character looks the same in every episode because its cut-outs are reused, not redrawn.
To change a character, make a new version; storyboards remember the version they used.

## Episodes

In a storyboard, each scene can name a **speaker** (a character; none means the narrator)
and a **cast** of up to three characters on screen: pose, position (left, centre, right),
an entrance (slide or pop), a scale and a mirror flag. The picture then describes the
empty setting. Production gives each line its speaker's voice, draws empty backgrounds and
copies the characters in; the render (`editing.animated-episode`) places them over the
backgrounds with a gentle sway, a bounce on their own words and the entrances (ADR-035).
