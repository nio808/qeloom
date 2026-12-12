# Why the workbench works this way

QELoom targets someone editing a local input in an IDE who wants to launch, detach and compare runs from the same directory. These notes separate published guidance from our design choices.

## Decisions added for 1.0

* [QE's electronic structure guide](https://www.quantum-espresso.org/Doc/pw_user_guide/node10.html) describes the saved potential, symmetry-path states and uniform sampling used in DOS. The property chain retains its prefix and scratch directory, snapshots every stage and distinguishes a path separation from a global gap. [SeeK-path](https://seekpath.readthedocs.io/en/latest/maindoc.html) documents the primitive-cell assumptions. [The property guide](LAB.md) lists the supported input contract.
* [Choudhary and Tavazza](https://www.sciencedirect.com/science/article/pii/S0927025619300813) study automatic convergence testing. [Nascimento and colleagues](https://arxiv.org/abs/2504.03962) evaluate sampling, smearing and observable-dependent errors. QELoom lets the user extend a reviewed series and set an energy threshold. The two-change rule is a software heuristic.
* [The AiiDAlab-QE paper](https://www.nature.com/articles/s41524-025-01936-4) describes guided modular workflows. [AiiDA-QE's recovery logic](https://aiida-quantumespresso.readthedocs.io/en/stable/topics/workflow_logic.html) informed the diagnostic categories. QELoom leaves parameter changes to the researcher. [QE's restart contract](https://www.quantum-espresso.org/Doc/INPUT_PW.html#restart_mode) informs the explicit clean-stop path.
* [OpenSSH](https://man.openbsd.org/ssh) carries one JSON request per invocation. Machine aliases, trust and credentials stay with SSH. Fleet assigns whole independent calculations. MPI stays within each worker's local transport environment. See [Fleet](FLEET.md) for the supported access routes.

## Scientific decisions

| Evidence | QELoom decision |
| --- | --- |
| Giannozzi et al. describe the iterative PWscf calculation in [Quantum ESPRESSO, section 4.1](https://arxiv.org/pdf/0906.2569). | Show the iteration and estimated accuracy. Never label a fraction of the iteration limit as percent complete. |
| The [PW input reference](https://www.quantum-espresso.org/Doc/INPUT_PW.html) specifies three mesh counts and three offsets for automatic grids, plus separate wavefunction and density cutoffs. | Patch only the three counts in a mesh sweep. Display every changed line. A cutoff study edits only `ecutwfc`. Inspect explicit `ecutrho` as well as any default coupling to `ecutwfc`. |
| QE's [PWscf data files guide](https://www.quantum-espresso.org/Doc/pw_user_guide/node9.html) explains initialization and the EXIT mechanism. | Run each setup separately with `nstep=0`. Use the prefix EXIT file for a graceful request and keep a separate force-cancel action. |
| [Giannozzi et al. 2017](https://arxiv.org/pdf/1709.10010) discuss modular parallelism. The [QE parallelization guide](https://www.quantum-espresso.org/Doc/user_guide/node20.html) describes several distribution levels. | Keep MPI ranks and OpenMP threads explicit. Verify the requested parallel layout from the initialization banner. No fixed pool scaling rule or blanket use of all cores. |
| [Prandini et al. 2018](https://arxiv.org/pdf/1806.05609), especially figure 6 and the discussion of independent convergence patterns, evaluate several observables and multiple density cutoffs. | Report an energy-specific stopping criterion. Never extrapolate it to phonons, stress, bands or forces. Check the UPF family's recommendations before choosing the ladder. |
| [QE troubleshooting](https://www.quantum-espresso.org/Doc/pw_user_guide/node21.html) discusses occupation, smearing, diagonalization and mixing problems. | Expose the complete log, mark unconverged results and stop the study. Avoid automatic changes to the physics. |
| [AiiDAlab-QE](https://pmc.ncbi.nlm.nih.gov/articles/PMC12875877/) illustrates guided simulation setup and extensible workflow modules. The [AiiDA scheduler documentation](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/schedulers.html) describes limitations of direct execution. | A guided review and small local runner suit the first raw-input milestone. This release implements neither an AiiDA plugin nor a general workflow graph. |

The built-in progressions are editable exploration heuristics. There is no material-independent trusted mesh, threshold or cutoff. We chose a short four-point sequence to make the next steps explicit and bound work. A small change can occur by accident in a coarse region. Add finer points and test the physical quantity of interest independently.

### What stays constant

* **Original SCF** uses the supplied settings. Isolate paths and keep the exact source.
* **Bulk mesh** begins at the supplied automatic grid and adds 2, 4 and 6 to each dimension. This preserves parity. For anisotropic cells, edit the list to reflect the reciprocal lattice.
* **XY mesh** uses those increments only on the first two axes. The third dimension and all shifts stay as provided. Select this deliberately for a suitable orientation. It does not infer periodicity from a filename.
* **Cutoff ladder** starts at the supplied wavefunction cutoff. The next proposals are roughly 1.25×, 1.5× and 2× the starting cutoff, rounded up to increasing whole Ry values. Explicit density cutoffs stay unchanged. If absent, the default follows the wavefunction cutoff. Review this choice against the pseudopotentials and computational cost.
* **Project flows** store the point list and resource settings as editable JSON. When you apply one, the current source still supplies geometry, spin, smearing, offsets and pseudopotentials. Review the diff every time.

### Results contract

The engine must exit successfully, print its final energy, convergence and completion, and produce parseable schema XML. We check SCF type, convergence, atom count, cutoff, requested automatic grid including shifts and agreement with the log to 0.000002 Ry. The reader targets the fields observed in QE 7.6. It does not perform a full XML schema validation. Total energy in Hartree is doubled to obtain Ry.

For consecutive validated points we compute the absolute energy difference times 13605.693122994 divided by the number of atoms, yielding meV/atom. A positive stop target requires increasing samples and two successive changes at or below target. The first row has no previous point. Skipped and invalid samples contribute no values. The plot spaces discrete samples by sequence to support nonuniform grids.

## Terminal interaction research

| Reference inspected | Design consequence |
| --- | --- |
| [Yazi](https://github.com/sxyazi/yazi) and [Lazygit](https://github.com/jesseduffield/lazygit) | Keep a stable selection and show a neighboring preview. Selecting an input opens preparation. Only the review dialog submits. |
| [K9s](https://github.com/derailed/k9s) | Function keys return directly to the project, runs, visualizations or machine. Status is always textual, including during refresh. |
| [btop](https://github.com/aristocratos/btop) | Bound the log and show short traces next to machine measurements. Block glyphs are optional decoration. Numeric values remain readable. |
| [Huh](https://github.com/charmbracelet/huh) and [Lip Gloss](https://github.com/charmbracelet/lipgloss) | Group science separately from compute. Use contrasting focus and action colors, quiet secondary text and compact forms on shorter terminals. |
| [Textual command palette](https://textual.textualize.io/guide/command_palette/) and [worker lifecycle](https://textual.textualize.io/guide/workers/) | Add searchable destinations and keep file discovery off the render loop. Detached subprocesses own calculations. |

These are design references, not comparative user-study results. No external terminal artwork or themes are bundled.

## Packaging and machine choices

Managed releases use [conda-forge QE builds](https://anaconda.org/conda-forge/qe/files) and [micromamba](https://mamba.readthedocs.io/en/latest/user_guide/micromamba.html) explicit files. Each platform resolves independently. On managed Linux we restrict [UCX transports](https://openucx.readthedocs.io/en/master/faq.html) to local shared memory and self after a hosted VM failed during interface initialization. MPI performance still depends on the host. For WSL use the [Linux filesystem](https://learn.microsoft.com/windows/wsl/filesystems) for calculation folders.
