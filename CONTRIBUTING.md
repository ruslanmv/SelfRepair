# Contributing

1. Branch from `ultimate`, the development branch.
2. Run `make install`.
3. Make a small, focused change, with a test for each fix or feature.
4. Run `make verify`: linters, unit tests and the console build.
5. Open a pull request into `ultimate`. Only the owner releases to `master`.

Never commit secrets or private repository data. This repository is public.

| To add | Start with |
|---|---|
| A scanner | [Scanner plugins](plugins/scanners/README.md) |
| A fixer | `selfrepair/sdk/fixer.py` and the examples in `selfrepair/fixers/` |
| A console page | [Console](frontend/README.md) |
| Anything else | [Architecture](docs/architecture.md) |

Report vulnerabilities privately: [SECURITY.md](SECURITY.md).
