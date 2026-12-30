# Safety and approvals

What SelfRepair can change, who decides, and what isn't protected yet.

## What can reach your repository

```mermaid
flowchart LR
    fix["Fix from<br/>a scan"] --> deny["Path<br/>allowed?"]
    deny --> tests["Tests<br/>pass?"]
    tests --> person["Admin or<br/>reviewer<br/>approves?"]
    person --> secret["No secrets<br/>found?"]
    secret --> draft["Draft PR on<br/>a new branch"]
    deny -->|No| stop["Stopped.<br/>Nothing is pushed"]
    tests -->|No| stop
    person -->|No| stop
    secret -->|No| stop

    classDef yours fill:#EDE9FE,stroke:#7C3AED,color:#1E1B4B
    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef good fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef halt fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
    class person yours
    class fix,deny,tests,secret core
    class draft good
    class stop halt
```

![A tested fix waiting for a decision, with its diff](assets/repair.jpg)

These hold for every fix:

- **Your default branch is never pushed to**, and nothing is merged.
- **A local folder is never changed.** The fix stays in SelfRepair as a diff.
- **Publishing uses your organization's own token.** Without one that has write access, no PR is opened.
- **`migrations/**` and `infra/prod/**` are off limits** unless you change `deny_paths`.

To let fixes open a draft PR without approval, set `codeowners_required: false` in the repository's `.selfrepair.yml`. See [configuration](configuration.md#per-repository-selfrepairyml).

## Who can do what

| Action | Admin | Reviewer | Viewer |
|---|:---:|:---:|:---:|
| See repositories, findings and repairs | ✅ | ✅ | ✅ |
| Approve, reject, revalidate or publish a fix | ✅ | ✅ | – |
| Comment on an outside issue | ✅ | ✅ | – |
| Connect repositories and services | ✅ | – | – |
| Manage users, see system status and logs | ✅ | – | – |

The first account becomes the admin, unless `SELFREPAIR_BOOTSTRAP_EMAIL` names one. Later accounts start as viewers. The last admin can't be removed.

## Production is the default

If `SELFREPAIR_ENV` is unset, SelfRepair assumes production. `/v1/rpc` and the old API then need `SELFREPAIR_API_KEY`, sign-up is closed, and the organization comes only from the signed-in session. Only `dev`, `test`, `local` and `ci` relax this.

`make start` keeps production mode but opens sign-up and allows connections to services on your computer. Its API listens on all network interfaces, so use it on a trusted network.

## Known limits

Check these before relying on SelfRepair for sensitive code:

- **Your tests run on the worker's machine.** Validation runs the repository's own `make test`. It doesn't receive SelfRepair's keys, but it isn't in a container. Connect only repositories you trust.
- **The secret check needs `gitleaks` on the worker.** Without it, the check is skipped with a warning in the worker log. The scanner container doesn't replace it.
- **Signing is optional.** If `cosign` is installed, SelfRepair signs a record of the commit ID. It doesn't sign the Git commit itself.
- **Semgrep and Trivy use the network** to download rules and vulnerability data.
- **Models that aren't on your computer receive code.** The model picker labels them "Through another service".
- **Some issue actions**, such as triage and suppress, don't yet check which organization the issue belongs to. Don't share one server between organizations that must be kept apart.

Report vulnerabilities privately: [SECURITY.md](../SECURITY.md).
