# Operations

Everyday tasks for running SelfRepair on your own machine or server.

## Start, stop and check

| Task | Command |
|---|---|
| Start everything and update the database | `make start` |
| See what is running | `make status` |
| Follow the logs | `make logs` |
| Stop the app, keep the database running | `make stop` |
| Stop the app and the database | `make stop-all` |

If a port is busy, the next free one is used. The program that holds the port is left alone.

## Accounts

- **First account:** sign up in the console. It becomes the admin.
- **Create an admin, or reset their password:** `make bootstrap-admin ADMIN_EMAIL=you@example.com`. It asks for the password.
- **Change a role, deactivate or delete someone:** console → **Users**. Deactivating signs them out.

SelfRepair can't send email, so there is no password-reset link.

## From scan to pull request

1. **Repos:** select a repository and choose **Scan**.
2. **Jobs:** follow the steps live. The bell shows the result.
3. **Repairs:** open a fix, check **Diff**, then choose **Approve**.
4. **Publish PR:** opens a draft on GitHub or GitLab. If the code has changed since, choose **Rerun validation** first.

For a local folder, copy the fix from **Diff**. There is nowhere to open a pull request.

Publishing needs a token with write access: **Repos → Connect repo**, then choose GitHub or GitLab.

## Update SelfRepair

```bash
make stop
git pull
make install
make start
```

`make start` applies new database migrations. To apply them yourself, run `make migrate`.

## Back up

Keep both of these:

- **The Postgres database**, which holds everything the console shows.
- **`state/secret.key`**, or your own `SELFREPAIR_SECRET_KEY`. Without it, saved tokens can't be read and must be entered again.

> [!WARNING]
> `make docker-down` deletes the database along with the containers. To keep your data, use `make stop-all`.

## When something fails

| You see | Do this |
|---|---|
| **Scan failed**, "no scanner could run" | Start Docker, and check that the user running the worker can use it |
| A scan finds problems but makes no fix | Expected for now: the bundled scanners don't report what the [built-in fixers](../README.md#what-works-today) handle |
| "Approve this fix first" | An admin or reviewer has to approve it in **Repairs** |
| "The fix no longer applies" | The code changed. Scan the repository again |
| "The access token may be read-only" | Connect a token that can write to the repository |
| A job stays **queued** | The worker isn't running. Check `make status` and `make logs-worker` |
| Sign-in fails after an update | Run `make migrate`, then try again |

Installation errors are covered in [INSTALL.md](INSTALL.md#common-errors).
