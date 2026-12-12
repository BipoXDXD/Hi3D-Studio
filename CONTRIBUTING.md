# Contributing

Hi3D Studio is a community-maintained, unofficial MCP server. Prefer small changes
with a reproducible bug and a focused regression test. Read the
[known limitations](docs/known-limitations.md) before opening an issue.

## Repository layout

- `src/hi3d_studio_mcp/`: MCP protocol, cloud bridges and local Blender tools.
- `tests/test_*.py`: offline tests with synthetic data and mocked cloud services.
- `tests/integration_*.py`: real-Blender tests with temporary workspaces.
- `docs/`: operational evidence, revalidation and current support boundaries.
- `scripts/`: repository checks and implementation notes.

## Development and checks

Use Python 3.11+ (3.14 is the default in `.python-version`) and [uv](https://docs.astral.sh/uv/):
`uv sync --locked` creates the environment from `uv.lock`.
Agents must obtain permission before installing applications, dependencies or
models on a user's computer. Never install a slicer merely to satisfy a test.

With dependencies already available, run from the repository root:

```bash
uv run python scripts/check_repository.py
scripts/test.sh -v
uv run hi3d-studio-mcp --list-tools
```

No test may be skipped: `scripts/test.sh` fails unless the run ends with a bare `OK`.
The paid-call guard tests start the official CLI against a local fixture server, so they
need Node 18+ and `@hi3d/hi3d-cli` (for example
`npm install --prefix ~/.local/share/hi3d-api @hi3d/hi3d-cli@2.1.2`, or set
`HI3D_CLI_MJS` to its `bin/hi3d-cli.mjs`). Optional integration tests require Blender
already installed:

```bash
uv run python -m unittest discover -s tests -p 'integration_*.py' -v
```

Use temporary workspaces and synthetic scenes. Never test against a user's live
scene or private models. Do not add automatic installation or paid calls to tests.

## Change requirements

- Preserve subscription-only billing and account identity guards.
- Never automatically retry a paid submission after an ambiguous error.
- Bind task recovery to account and task; mark cached results explicitly.
- Preserve neighboring objects and existing files during local operations.
- Add regression tests for behavior changes. Do not invent tests for docs-only work.
- Update relevant documentation and the changelog; distinguish offline, local
  Blender, live free queries and paid end-to-end evidence.
- Keep stdout limited to MCP NDJSON responses.
- Do not commit credentials, signed URLs, personal paths, private models or raw
  account responses. Use minimal synthetic reproductions.

Bug reports should include versions, tool name, sanitized arguments, expected
behavior and actual error. Do not regenerate a paid model to report a query failure.
Use [SECURITY.md](SECURITY.md) for vulnerabilities or credential exposure.

CI builds a wheel and checks offline tests and the catalog on Linux, macOS and
Windows. It does not certify every Blender release, client UI, cloud parameter
combination or physical printing workflow.
