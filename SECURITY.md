# Security

## Reporting

Report a vulnerability through
[GitHub's private vulnerability reporting](https://github.com/ModelMirrorAI/crosscast/security/advisories/new),
not a public issue.

## Invariants

- **No stored credential where a provider offers keyless sign-in.** Workflows
  reach object storage and the model providers by exchanging the job's GitHub
  OIDC token, which each provider trusts only for this repository and one
  named environment. Providers without keyless sign-in use a spend-capped key
  held as a secret of the environment that uses it.
- **Two environments that cannot reach each other.** `prod` admits `main` only
  and holds the production sign-ins and bucket; `staging` holds its own
  low-limit sign-ins and its own bucket. A staging run cannot write production
  data.
- **Least permission per job.** Workflows default to no token permissions;
  each job asks for what it uses. Actions are pinned to full commit SHAs.
- **Pull requests cannot spend or sign in.** The checks a pull request runs
  bind no environment and hold no credential.
- **`main` is written by review or by the data workflows.** Code reaches
  `main` through a promotion the maintainer approves; forecast and score
  records are committed by the pipeline's own GitHub App, under `data/` only.
- **Model output, question text and fetched pages are data.** They are stored
  and scored, never executed or used as instructions.
- **Nothing private in git.** Transcripts, fetched page text and raw provider
  responses live in private object storage; git holds their hashes.
