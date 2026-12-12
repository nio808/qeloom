# Release record · v1.0.0

The bootstrap downloads the [application commit](https://github.com/nio808/qeloom/commit/926147a39b2b24f0ec0a8b4526283870bed1f791) with SHA-256 `c2e379929fcdd2ed793c9bfa25739c36197defe5ae83e71fe4cd23790dd3a1ba`. See the [native platform checks](https://github.com/nio808/qeloom/actions/runs/48947652652) for the result of each build. The matrix installs from the checked-out source. The separate clean-user WSL2 test used the pinned download and managed engine.

## What was exercised

| Check | Evidence |
| --- | --- |
| Local tests | 44 tests passed on isolated Ubuntu under WSL2. The suite includes CLI and Textual controls, off-host command selection, checksums, interrupted submission, a Slurm receipt stand-in, unsupported data, retry controls, structure import and optional analysis. |
| Fresh user install | A separate non-admin Linux account started with no QE. The release bootstrap downloaded the application, installed QE 7.6 and MPI, then ran a real silicon property chain. |
| Scientific workflow | A silicon SCF was followed by fixed-cell relaxation, verified final SCF, pp.x, bands, bands.x, uniform NSCF, dos.x and projwfc.x. The path, DOS, cell and charge plot opened offline in Chromium. These are code checks with a deliberately small example. |
| Convergence and recovery | A two-point study was extended to four with the first two marked reused. A separate clean stop during a 16×16×16 SCF retained restart files. A fresh attempt resumed and converged to −15.8392418334 Ry per cell. |
| Additional tools | Imported a silicon CIF with SSSP PBE efficiency. Verified the archive hashes against [Materials Cloud](https://archive.materialscloud.org/records/rcyfm-68h65). Ran seven isotropically scaled cells and obtained a bracketed equation-of-state fit. Timed one and two MPI ranks and verified the energy agreement. |
| Fleet | Two isolated QELoom data homes on one WSL2 test machine, one behind a temporary loopback OpenSSH server. Distributed 2³, 4³, 6³ and 8³ across local and SSH, including a held queue, reordering and result collection. All four agreed with the local reference to 0.000002 Ry. A separate remote property chain returned evidence and produced controller-rendered plots. |
| Slurm | A real Slurm 23.11.4 controller and compute daemon were run in an isolated network namespace. Fleet submitted a one-rank 4³ silicon calculation over SSH through sbatch, observed the job and recovered −15.8252748385 Ry per cell into the controller comparison CSV. The job exited with status 0. |

The [earlier Intel Mac run](https://github.com/nio808/qeloom/actions/runs/48947143515) exposed a late refresh after the Fleet table was removed. The release guards the timer and includes an explicit unmount regression test.

## Boundaries

The loopback exercise does not measure a physical Mac-to-PC network. PowerShell passed a peer request into WSL and received a valid response. End-to-end Windows OpenSSH, cross-machine firewall settings and site-specific Slurm policy still need verification on the target systems. Ollama was tested through a simulated response. No third-party AI service is required or configured. Experimental results and material-specific accuracy were outside these software checks.

## Earlier record · v0.1.1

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
