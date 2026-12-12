# QELoom

[![Platform checks](https://github.com/nio808/qeloom/actions/workflows/checks.yml/badge.svg)](https://github.com/nio808/qeloom/actions/workflows/checks.yml)

**A terminal workbench for Quantum ESPRESSO on your laptop, workstation and trusted SSH machines.** Start in the folder open in your IDE. Import a crystal or edit a QE input. Inspect a calculation plan, delegate work and come back to offline plots.

[Connect a Mac and a Windows PC](docs/FLEET.md) · [Scientific workflows and limits](docs/LAB.md) · [Release checks](docs/VERIFICATION.md)

![Four mesh calculations across two QELoom installations](docs/queue.png)

QELoom opens in black and white. Inverted rows mark the selection, underlined controls show keyboard focus and signed diffs distinguish added and removed lines. Reports and PNG plots use the same monochrome palette.

![QELoom showing a project and the selected silicon input](docs/project.png)

## Install

Use a terminal on macOS, glibc Linux, or **inside Ubuntu on WSL2**. The installer needs curl, tar and sha256sum or shasum. Allow 4 GiB free for the app, runtime, packages and caches, plus space for your calculations.

```sh
curl -fsSL https://raw.githubusercontent.com/nio808/qeloom/v1.0.0/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
qeloom
```

[Inspect the installer](install.sh) before running it. It verifies a pinned source archive and uv binary, installs an isolated Python 3.12 application from the lockfile and links `~/.local/bin/qeloom`. No sudo, no shell configuration edits. Add the export to your shell startup file if needed in later sessions.

The installer uses an existing `pw.x` when available. Otherwise it installs a separate CPU environment with QE 7.6 and MPI from platform-specific package locks. Use **F5 → Set up QE** to select a managed engine later. The banner probe checks startup. Run the starter project to test numerical execution on your machine.

| Preference | Command or environment |
| --- | --- |
| Choose your own engine | `QELOOM_PW=/absolute/path/to/pw.x qeloom` |
| Install only the workbench | Export `QELOOM_ENGINE=none` before installation |
| Request the managed engine | `qeloom setup` |
| Keep registry and managed engines elsewhere | Set `QELOOM_HOME` consistently before installation and use |
| Install a checkout you have reviewed | `QELOOM_SOURCE="$PWD" sh install.sh` in the repository |

On Windows, use a WSL2 Linux shell. Keep active projects under Linux home for best performance. Open the same directory from your IDE's WSL integration. [Microsoft WSL installation guide](https://learn.microsoft.com/windows/wsl/install)

On a Mac, add the PATH line above once to `~/.zshrc` if needed. On Linux or WSL with Bash, use `~/.bashrc`. You can always start directly with `~/.local/bin/qeloom`. On upgrade, let running jobs finish first. Previous app environments and your projects stay on disk.

## Choose a starting point

| Key | Start here |
| --- | --- |
| F1 Project | Scan the current folder, create a silicon example or import a CIF or POSCAR into a fresh directory. |
| F2 Prepare | Review one SCF, mesh study or cutoff ladder. Edit resources and save presets. |
| F3 Runs | Follow progress, inspect files, stop, clean scratch or open an offline report. |
| F4 Visuals | Discover applicable energy, timing, electronic property and diagnostic plots. |
| F5 System | Check local CPU, memory, QE and MPI. Set up a managed engine. |
| F6 Lab | Extend a study, run a property workflow, download SSSP, fit an equation of state, diagnose, resume, compare and export. |
| F7 Fleet | Connect an SSH alias, distribute tasks, pause after current, retrieve evidence and inspect individual results. |

Use Ctrl+P to search actions by name. The navigation buttons work with a mouse. On Mac keyboards with media keys, try Fn with the function key.

## First study in five steps

1. **Project.** Enter an existing input folder and type `qeloom`. In an empty folder select **New project**. This creates an editable silicon example and downloads one SHA-256-checked [Si.pz-vbc.UPF](https://pseudopotentials.quantum-espresso.org/upf_files/Si.pz-vbc.UPF). Existing project trees are never merged.
2. **Prepare.** Edit `01-scf/inputs/silicon.in` in your IDE. Select the file in QELoom and press Enter. Run unchanged SCF settings, or open **Presets**. For the introductory mesh comparison, enter `2,4` under **K-point sweep**. Enter full grids such as `2x2x1,4x4x1,6x6x1` to control each direction.
3. **Review.** Choose MPI ranks, threads per rank and minimum available RAM. Start with one rank and one thread. **Save flow** keeps a named recipe under `flows/` for later use. **Review changes** displays the launch command, paths and diffs. Press **Start campaign** to submit.
4. **Runs.** Watch the initialization, iteration accuracy, sampled memory and log. **Ctrl+Q** closes the TUI. Reopen `qeloom` and press **F3** to return. Keep the host and WSL instance awake. To stop, request a clean exit or explicitly cancel the process group.
5. **Visuals.** Press **F4** and select a project, run folder or log. Choose a supported plot, preview its trend, then generate an offline HTML chart. Hover, move the slider, use arrow keys or click a table row. **Open HTML** in Runs opens the automatic campaign comparison.

![Editing a mesh sweep with resource settings](docs/prepare.png)

**Optional stopping rule.** Leave the target blank to run all points. With three or more increasing points, enter a positive tolerance in meV/atom to stop after two successive absolute energy changes within that threshold. SCF convergence at each point and agreement across meshes are separate verdicts. The example is a smoke test. Choose cutoffs, pseudopotentials, meshes and stopping criteria for your material and observable.

[Preset rationale, scientific papers and design references](docs/RESEARCH.md) · [Developer and agent map](AGENTS.md) · [Release checks](docs/VERIFICATION.md)

## From silicon to an electronic structure report

Select the silicon input under F1. In **F6 → Property workflow** keep the default stages for a bulk example. Review the plan and submit. Open **F3 → Open HTML** on completion. The report shows a rotatable unit cell, a band plot, total DOS and selectable orbital projections.

![Interactive band structure and density of states generated from real silicon outputs](docs/properties.png)

## Delegate a study

Install QELoom on both computers. [Configure key-based SSH](docs/FLEET.md), then use **F7 → Connect a machine**. The following example assumes the other machine has an SSH alias called `mac` and the shell is in the silicon project.

```sh
qeloom connect --host mac
qeloom nodes
qeloom dispatch --targets local,mac --source 01-scf/inputs/silicon.in --meshes 2,4,6,8
qeloom queue
```

The submitting machine coordinates work. Each mesh runs on one machine. Its MPI ranks stay there. F7 can also send an entire property workflow to one direct peer. See [the Fleet guide](docs/FLEET.md) for the Windows OpenSSH bridge to Ubuntu, recovery and Slurm.

## Results live beside your input

```text
qeloom-project.json                    initial template inventory and hashes
pseudos/                                UPFs and source note
01-scf/
  inputs/silicon.in                    editable original
  runs/<campaign-id>/
    plan.json  source.in               exact source snapshot, recipe and launch plan
    state.json  events.log             status and transition history
    001/                               one isolated directory per point
      pw.in  input.diff  pseudos/      executed input, changes and UPF copies
      check.in  check.out  pw.out      setup and production logs
      result.xml  *.exit.json          retained XML and process receipts
      scratch/                         optional working data
      stages/                          workflow inputs, receipts, spectra and structures
    inventory.json                     completion inventory, sizes and hashes
    results.csv  results.json          validated results with units
    report.html  energy.png            interactive and static figures
    provenance.json  plot.json         checksums, formula, versions and plot recipe
flows/                                  saved on demand
02-relax/  03-bands/  04-dos/          planning folders for user files
fleet/<batch>/                         task inputs, retrieved evidence and comparison
```

Standalone inputs use a sibling `runs/` folder. The file's directory resolves relative pseudopotential paths unless overridden. Generated individual plots live under `visuals/` next to the selected log or inside its campaign. Reports are self-contained and can include local engine paths. Review them before sharing.

![Visuals picker with a preview of recorded energies](docs/visuals.png)

## Headless use

```sh
qeloom doctor
qeloom init silicon
cd silicon
file=01-scf/inputs/silicon.in
qeloom plan "$file" --meshes 2,4 --ranks 2
qeloom run "$file" --meshes 2,4 --ranks 2 --wait
qeloom list
qeloom status --json
qeloom logs
qeloom visuals .
qeloom visuals . --plot 1
qeloom report
qeloom clean
```

Use `--cutoffs 16,20,24,32` for a wavefunction-cutoff study in Ry. Use `--key <UUID>` on submission to deduplicate identical requests. Omit `--wait` to detach immediately. The status, logs, report, stop and clean commands accept a unique run-ID prefix. They default to the latest run.

**Storage.** `qeloom clean` previews logical bytes only. `qeloom clean <id> --yes` removes reviewed scratch trees, including checkpoints. The app rejects active runs, missing inventories, links and newly added or modified files. Keep scratch when you might need intermediate data. The source, staged inputs, logs, XML, results and reports remain. The local registry, engine manifests and managed package cache live under `~/.local/share/qeloom`. The app installation lives separately under `~/.local/share/qeloom-app`. After all workers finish, remove only the QELoom launcher symlink and this dedicated app directory to uninstall the UI. Preserve the registry and engines until you no longer need their records.

## Scope of v1.0

* One active CPU campaign per data home. Local sequential studies stop on the first failure. Independent Fleet tasks can continue. The controller uses a POSIX lock, process identity records and atomic receipts. Interrupted work is never silently replayed.
* Use trusted, UTF-8, fresh SCF inputs with `&CONTROL`, `&SYSTEM`, `&ELECTRONS`, explicit species and positions, plain UPF filenames, and `K_POINTS automatic` or `gamma`. A mesh sweep requires automatic sampling. The importer handles a conservative subset of QE syntax. It is not a sandbox.
* The parser targets QE 7.6 schema XML. A valid result needs exit, convergence, completion and numeric agreement. An existing installation with incompatible output may fail validation. Existing standalone logs yield diagnostic traces only.
* Memory is a pre-launch admission check. Sampled process-tree RSS can count shared pages more than once. Closing the terminal leaves the worker independent. Suspend, power loss, WSL shutdown and OS session policies can interrupt it.
* Property workflows start from a supported nonmagnetic bulk SCF input. Fixed-cell relaxation, a final SCF, electron pseudocharge, primitive bulk band paths, tetrahedra DOS and orbital projections have specific input requirements. Sampled path separations carry no experimental or global gap guarantee. See [Lab](docs/LAB.md).
* Direct peers require a trusted, reachable SSH account and QELoom on the other end. A batch can run independent tasks concurrently. Slurm is an experimental single-node SCF adapter. Never run a direct computation on a cluster login node. GPU execution, distributed MPI across personal computers and unattended restart of uncertain jobs are outside this release.

For development, use `uv sync --frozen --python 3.12`, `uv run pytest -q` and `uv run python scripts/smoke.py`. The last command uses real QE and a temporary project. Cite [Quantum ESPRESSO](https://www.quantum-espresso.org/quote/) and your pseudopotential sources when publishing research.
