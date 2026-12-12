# Agent map

Start with README.md, docs/LAB.md, docs/FLEET.md, docs/RESEARCH.md and tests/test_runner.py. Add input contracts, fixtures and validation with each new workflow.

| Task | Files under src/qeloom |
| --- | --- |
| Navigation, form rendering, selection | ui.py, panels.py, style.tcss |
| Template, discovery and named presets | project.py, silicon.in, flows.py |
| Parse supported input and patch only spans | inputs.py |
| Resources, installation and profile locks | machine.py, setup.py, profiles/ |
| Headless commands | cli.py |
| Shared application API and staging | campaign.py |
| Atomic JSON, identifiers and admission | store.py |
| Sequence, stopping, recovery | runner.py |
| Process groups, monitoring, receipts | supervisor.py |
| Energy and XML agreement | science.py |
| Exports and offline interactions | reports.py, report.html |
| File accountability | inventory.py |
| Lab and Fleet forms, shared CLI catalog | toolbox.py, commands.py |
| UPF library, structure import | materials.py |
| Append verified points, copy restart checkpoint | continuation.py |
| Stage graph, scientific extraction, visualizations | pipeline.py, observables.py, spectra.py |
| Volume fit and installed analysis entry points | analysis.py |
| Diagnostics, benchmark and verified export | insights.py |
| Batch queue, receipts, remote collection | fleet.py |
| SSH protocol, WSL bridge and scheduler adapter | peer.py |

## Invariants

* The TUI and CLI both call the campaign API. Neither is the lifetime owner.
* One active campaign per local data home. Persist the plan before starting a worker. Never retry on an uncertain submission.
* Each staged point has independent scratch. A new submission gets fresh directories. Never edit a source input.
* Do not relax convergence or artifact checks to get a green test. Missing values remain missing.
* Cleanup can remove only registered, unchanged point scratch trees. Never follow links.
* Keep data, credentials, downloaded pseudopotentials and local profiles out of Git.
* The submitter owns the batch. Serialize submissions per alias and keep exact task IDs across disconnects. Never interpret unknown remote state as permission to replay a task.
* Keep SSH commands fixed. Only JSON goes on stdin. New returned products need filename and integrity checks. Render HTML on the controller.

## Commands

Work on Linux, macOS or WSL2 with uv. Use `uv sync --frozen --python 3.12`, `uv run pytest -q`, `uv run ruff format --check src tests scripts` and `uv run ruff check --select E4,E7,E9,F,I src tests scripts`. Use `uv run qeloom` for the current directory. Test real QE with `uv run python scripts/smoke.py` after setup. This uses a temporary project, downloads the example UPF if needed and needs an idle data home. Run `uv run scripts/lock_qe.py` only to intentionally refresh all QE profiles. Review the explicit hashes.

When cutting a release, push the app commit first. Verify its codeload SHA-256 and update the source commit and digest in install.sh. Run the public installer in a clean environment, check the CI matrix and tag the bootstrap commit. Never point a released installer at mutable application code.
