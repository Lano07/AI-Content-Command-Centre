# Google Colab worker (Milestone 3, planned)

Not built yet. The provider `colab-free` is registered as `planned`, so the policy
refuses jobs for it until the integration exists and the operator switches it on.

## Planned design

- **You start the notebook yourself** in the browser; it runs a finite batch of jobs
  headlessly and then stops.
- Jobs and results travel through a Google Drive folder ("folder transport") using the
  same job manifest (`accc.job/1`) and handlers as the local worker in
  `cloud-workers/shared/`.
- No inbound connection to your PC, no tunnels, no web UI inside Colab.

## Free-tier facts (checked 4 December 2026)

From the [Colab FAQ](https://research.google.com/colaboratory/faq.html), as recorded in
`config/providers.toml` (`colab-free`):

- At most 12 hours per session; GPUs are not guaranteed and limits are not published.
- The free tier forbids remote proxies, web UIs and distributed workers, which is why
  the design above runs a headless batch and exchanges files through Drive.
- Free Google Drive storage is 15 GB, shared with Gmail and Photos: the command centre
  cleans exchange folders after importing results.

Re-check the FAQ and terms before building this, and update `verified_on` in
`config/providers.toml` (the policy refuses providers whose facts are older than 180 days).
