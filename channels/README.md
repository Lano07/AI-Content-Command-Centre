# Channels

A channel is one YouTube channel (or other outlet) with its own audience and rules.
Channels live in the database: the operator creates and edits them in the dashboard
(Channels page). Agents can read them but never change them.

What each channel records today (Milestone 1):

| Field | Why it matters |
| :- | :- |
| `kind` | `entertainment`, `kids`, `clips` or `other`: chooses the production pipeline later |
| `audience` | `general` or `made_for_kids`; made-for-kids videos get five more checklist items and are uploaded as made for kids |
| `monetised` | Monetised channels refuse models whose licence is `non_commercial`, `conditional` or unreviewed |
| `language` | Default language for scripts, narration and captions |
| `profile` | Free-form JSON for the channel's style guide (see below) |

## Profiles

The `profile` field will hold each channel's style guide: tone, format rules, voice,
music, banned topics and upload defaults (always private first). Templates arrive with
the pipeline that reads them:

- [`entertainment/`](entertainment/README.md) - Milestone 4 (AI entertainment Shorts): the fields the
  production pipeline reads, with an example profile
- [`kids/`](kids/README.md) - Milestone 5 (kids animation): episodes, characters, `made_for_kids` rules
- `clips/` - Milestone 7 (VODPulseClips connector; read-only, the other project is never modified)

See `docs/implementation-plan.md` for the milestones.
