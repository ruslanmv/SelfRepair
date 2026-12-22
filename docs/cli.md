# Command line

`make install` puts `selfrepair-repo` in `.venv/bin`. It works on its own, without the console or a database.

```bash
source .venv/bin/activate
selfrepair-repo --help
```

## Check and repair one repository

| Command | Result |
|---|---|
| `selfrepair-repo scan <url>` | Lists issues and a health score |
| `selfrepair-repo plan <url> -o plan.json` | Writes the repair plan to a file |
| `selfrepair-repo repair <url>` | Asks GitPilot for a patch, MatrixLab to test it, and writes reports |

`<url>` can also be a local path. Add `--branch` if the branch isn't `main`.

`repair` is a dry run unless you add `--no-dry-run`. Look for `stubbed=False` in its output: `stubbed=True` means GitPilot couldn't be reached and no repair ran.

To use the services saved in the console, set `SELFREPAIR_ORG_ID` to your organization's ID and `SELFREPAIR_DATABASE_URL` to its database. Otherwise the [environment variables](configuration.md#ai-services-without-the-console) apply.

## Check many repositories

These commands use `GITHUB_TOKEN` with `GITHUB_ORG` or `GITHUB_USER`, and the matching GitLab and Hugging Face settings.

| Command | Result |
|---|---|
| `selfrepair-repo discover` | Lists the repositories it can see |
| `selfrepair-repo run` | Checks all of them |
| `selfrepair-repo check-repo owner/name` | Checks one |
| `selfrepair-repo publish-site` | Builds the static status pages in `status-site/` |

`DRY_RUN` is `true` and `ALLOW_AUTOFIX_PR` is `false` by default, so these commands don't publish changes.
