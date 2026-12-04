# Creative library

Reusable creative material: voices, music, sound effects, reference images, fonts and
brand assets.

**Git holds metadata only.** The media files themselves live in the data directory
(`ACCC_DATA_DIR`, default `data/`, on a local disk) and are tracked by asset records in
the database, never committed. This keeps the repository small and avoids putting
licensed media in version control.

## Music (Milestone 4)

You add music in the dashboard (**Library** page): the file (MP3 or WAV, up to 50 MB)
and its licence record: the licence name, whether commercial use is allowed, the source
address, the author, the credit line the licence asks for, and the date you checked the
licence. Only you can add or retire tracks; the agent can list them and choose one for a
video. Every addition is in the audit log.

The licence rules are the same as for models, and they are checked when a track is
added to a project and again on every job that uses it:

| Commercial use | Monetised channel | Other channel |
| :- | :- | :- |
| `allowed` | allowed, if the check date is recorded | allowed |
| `non_commercial` or `conditional` | refused | allowed, with a warning |
| `unknown` | refused | refused |

A track's credit line is shown on the video's editorial checklist, ready for the
description when the video is published (Milestone 6).

Where the files come from is up to you; record exactly what the source's terms say.
Prefer sources that state their licence per track and allow use in monetised videos.

(The Milestone 1 plan was one metadata file per item in this folder. A dashboard form
turned out simpler for adding tracks, and the records live in the database with an
audit trail, like every other decision. See ADR-027.)
