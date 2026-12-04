# Creative library

Reusable creative material: voices, music, sound effects, reference images, fonts and
brand assets.

**Git holds metadata only.** The media files themselves live in the data directory
(`ACCC_DATA_DIR`, default `data/`, on a local disk) and are tracked by asset records in
the database, never committed. This keeps the repository small and avoids putting
licensed media in version control.

Planned for Milestone 4: one metadata file per item recording its source, licence,
attribution text, whether commercial use is allowed, and the date the licence was
checked. The same licence rule as for models applies: anything not cleared for
commercial use is refused on monetised channels.
