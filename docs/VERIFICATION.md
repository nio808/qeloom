# Release record · v0.1.1

The public installer checks out the pinned [application source](https://github.com/nio808/qeloom/commit/ad6507cf19978db90f2b3c11794d384a07e8a6ef) by archive digest. The installer, screenshots and documentation are maintained separately from that payload.

Version 0.1.1 changes the terminal and report palettes and ignores UI events that arrive after detachment. It preserves the 0.1.0 execution and validation logic. The UI test suite checks neutral widget colors and contrast between the active tab and its label.

## What to check

* [Native CI jobs for this application](https://github.com/nio808/qeloom/actions/runs/48942707169) install a locked engine on Ubuntu 24.04 x86-64, Ubuntu 24.04 ARM64, macOS 15 Apple Silicon and macOS 15 Intel. Each job runs a real silicon example, compares the two serial energies with independent standalone inputs, tests two MPI ranks when available and exercises cleanup and regeneration. The job result is authoritative for each platform.
* [Automated tests](../tests/) exercise preservation of comments, CRLF and offsets, malformed inputs, resource bounds, duplicate submission, clean and force stops, a killed controller, missing and truncated results, disagreement between XML and output, post-run tampering, cleanup, preset editing and TUI detachment. Process-failure tests use a controlled stand-in. The separate [smoke script](../scripts/smoke.py) calls real Quantum ESPRESSO.
* On Windows, a temporary Ubuntu 24.04 distribution under WSL2 was used for the local checks. The installer ran under a fresh Linux home with no QE on PATH. The public script fetched the application and engine. The CLI created the silicon project, ran 2×2×2 and 4×4×4, listed the scratch paths, removed scratch and regenerated the report from retained data.

## Silicon reference observations

The two-atom example uses the supplied template, 16 Ry, zero shifts and the downloaded Si.pz-vbc.UPF recorded in setup.py. Independent serial inputs were executed outside the workbench. Their stdout values were −15.64864416 Ry and −15.82527484 Ry. The acceptance tolerance is 0.000002 Ry. The tolerance compares the same calculation across execution paths.

For the interactive WSL2 study, the TUI created the project and selected the bulk preset. Two MPI ranks and one thread per rank were used. The TUI closed during execution, reopened and found the same campaign. All four results were recorded.

| Grid | Energy, Ry per cell | Absolute change, meV/atom | SCF cycles |
| --- | ---: | ---: | ---: |
| 2×2×2 | −15.648644159 | — | 6 |
| 4×4×4 | −15.825274838 | 1201.5914 | 7 |
| 6×6×6 | −15.837356403 | 82.1890 | 6 |
| 8×8×8 | −15.838887984 | 10.4191 | 6 |

The 1 meV/atom target remained unmet. A separate deliberately loose 2000 meV/atom test stopped after the third point and marked the fourth skipped. Neither threshold is presented as a research recommendation. In Chrome the offline chart was tested at desktop and phone widths with point selection, chart switching and keyboard navigation.

## Implementation decisions and limits

* Initial logs from [Ubuntu CI](https://github.com/nio808/qeloom/actions/runs/48935220115) showed a UCX startup failure. Managed Linux profiles use shared memory and self transport for this local-only release.
* [Intel Mac tests](https://github.com/nio808/qeloom/actions/runs/48935755701) showed very slow two-rank MPICH execution. The managed Intel build now uses Open MPI with explicit local slots. Apple Silicon uses MPICH.
* Completion is distinct from attaining a requested energy target. A completed study can have an unmet target. Missing or invalid evidence does not enter the energy table.
* The inventory is scoped to the project template, managed installations and run directories. It is not an OS-wide audit. Data in a modified working tree is not protected against malicious local writers.
* No restart, production-material validation, GPU, cluster or remote execution claim is made.
