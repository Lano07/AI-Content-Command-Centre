# Kaggle worker (Milestone 3, planned)

Not built yet. The provider `kaggle-free` is registered as `planned`, so the policy
refuses jobs for it until the integration exists and the operator switches it on.

## Planned design

- The command centre pushes a notebook run through the official Kaggle API and later
  downloads its outputs: unattended batches with no inbound connection to your PC.
- The notebook runs the shared worker runtime (`cloud-workers/shared/`, standard library
  only) with the same job manifest (`accc.job/1`) and handlers.
- The Kaggle API token is a secret: it will be stored in `.env`, never in notebook
  source or Git. Connecting the account needs your explicit approval first.

## Free quota facts (checked 4 December 2026)

From the [Kaggle notebooks documentation](https://www.kaggle.com/docs/notebooks), as
recorded in `config/providers.toml` (`kaggle-free`):

- About 30 GPU hours per week (the number varies; see your account settings).
- Sessions of up to 12 hours on a T4 or P100 GPU.
- Phone verification is needed for GPU and internet access.

Re-check the documentation and terms before building this, and update `verified_on` in
`config/providers.toml` (the policy refuses providers whose facts are older than 180 days).
