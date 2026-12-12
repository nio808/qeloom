# Lab · research workflows

F1 provides the input selection. F3 provides the run selection. On F6, open the top selector to browse actions, tab through fields, then review. Ctrl+P finds actions by name. Keep an IDE beside the terminal for editing source inputs. QELoom records execution copies separately.

![QELoom Lab with a bulk property workflow](lab.png)

## Start with a structure

```sh
qeloom recommend --elements Si,O --family efficiency
qeloom import --file Si.cif --dest ./Si-bulk --family efficiency --grid 4
qeloom pseudos --folder ./pseudos --elements Si,O --family precision
```

Import accepts one fully occupied periodic CIF, POSCAR, CONTCAR or .vasp structure. It uses [ASE](https://docs.ase-lib.org/ase/io/io.html) to generate an editable bulk input with explicit cell vectors and crystal coordinates. Check cell orientation, symmetry, composition, constraints, site order, magnetic state, charge, occupations, cutoff and sampling. A crystal file cannot determine all of these. The default assumes fixed occupations. `--occupations metal` supplies a starting cold-smearing example. Test smearing and sampling jointly. Import refuses an existing destination.

The [SSSP 1.3.0 PBE archive](https://archive.materialscloud.org/records/rcyfm-68h65) comes in efficiency and precision families. QELoom verifies the pinned SHA-256 of each downloaded metadata file and archive, then checks the library checksum and header of each selected UPF. First install downloads roughly 60 MiB. The cache is under the QELoom data home. Only selected UPFs and their receipt go into the project. The two proposed cutoffs are the maxima of the recommendations across species. Recheck numerical convergence for your observable. Cite the library and upstream sources and review their licenses before redistribution.

## Continue a calculation

From a project containing the silicon starter:

```sh
file=01-scf/inputs/silicon.in
qeloom run "$file" --meshes 2,4,6,8 --tolerance 1 --wait
qeloom extend --target 1 --count 4 --seconds 7200 --disk 10 --preview
qeloom extend --target 1 --count 4 --seconds 7200 --disk 10 --wait
```

The second plan copies the verified results and receipts leading up to the first unfinished point. Its new points repeat the last grid increment. Supply `--extra 10,12,14` or explicit anisotropic grids to override. Cutoff studies work similarly. If the original input, pseudopotentials or launch details changed, start a fresh series. With a positive target, the worker stops after two consecutive absolute energy changes meet it. Context such as offsets, spin, geometry and pseudopotential family must stay comparable. A plateau can be accidental. Validate denser points independently.

Wall time and scratch GiB are sampled soft limits. They request a clean stop and can be exceeded. Leave headroom, especially during postprocessing. A cleanly stopped SCF may be resumed with `qeloom restart --run ID --preview` followed by the same command without preview. Retain the original scratch. Recovery checks the launcher and engine hashes, process layout, stop evidence, inventory, saved XML and restart marker. It copies checkpoint files into a new attempt. Compatibility is ultimately determined by QE. Force-cancelled jobs, killed processes, property chains and volume studies need a new calculation.

## Electronic properties

```sh
qeloom workflow --source "$file" --steps relax,charge,bands,dos,pdos \
  --grid 6 --empty 8 --spacing 0.08 --ranks 1 --threads 1 --wait
```

Choose an ordered subset of these steps. The workflow always begins with the selected SCF. For a DOS-only run use `--steps dos`. For a band structure without relaxation use `--steps bands`. PDOS requires DOS. The supported contract is nonmagnetic bulk with automatic k-points and retained wavefunctions. Use a primitive cell for SeeK-path. The preset does not infer slab periodicity, spin treatment or whether the starting cell is appropriate.

| Stage | Operation and retained evidence |
| --- | --- |
| relax | Fixed-cell BFGS relaxation of contiguous, unconstrained positions. Both electronic and ionic XML convergence must pass. A fresh final SCF at the resulting coordinates is verified before derived properties. |
| charge | [pp.x](https://www.quantum-espresso.org/Doc/INPUT_PP.html) writes electron pseudocharge as a CUBE. The offline isosurface uses a subsampled grid. Grid indices do not measure Cartesian distance. The viewer limits input to 160 MiB. |
| bands | [SeeK-path](https://seekpath.readthedocs.io/en/latest/maindoc.html) supplies a path in the original reciprocal basis. QELoom checks the eigenvalue table against bands.x. The separation label requires fixed integer occupations and empty states. Inspect the VBM and CBM coordinates in properties.json. This value is specific to the path and chosen DFT treatment. |
| dos | A uniform unshifted NSCF mesh, tetrahedra occupations and dos.x. This preset rejects explicit degauss. Test the grid and empty-band count for the required energy window. |
| pdos | [projwfc.x](https://www.quantum-espresso.org/Doc/INPUT_PROJWFC.html) projects states onto atomic orbitals. Toggle traces in the legend. The figure uses the total projected weight per atom and orbital channel. |

F3 opens the combined report. F4 can regenerate it or select individual diagnostic traces. Stage inputs, logs, receipts and XML snapshots are retained under `001/stages/` inside the run. The original report, CSV, comparison and Fleet energy column always describe the initial SCF. Find the final relaxed energy in properties.json and properties.html. The electronic figure uses QE's energy reference in eV. The report includes no experimental-gap inference.

## Equation of state

```sh
qeloom eos --source "$file" --percent 94,96,98,100,102,104,106 --wait
```

The percentages represent volume relative to the source. The plan scales lengths by the cube root of that ratio while keeping fractional coordinates fixed. It supports `celldm(1)` with crystal or alat coordinates, or explicit angstrom or bohr cell vectors with crystal positions. At least five samples are required. The tool verifies the sampled volumes from QE XML and uses [ASE's Birch–Murnaghan fit](https://docs.ase-lib.org/_modules/ase/eos.html). The minimum must be bracketed and the fitted bulk modulus positive. Inspect the residuals, sample range and numerical convergence before interpreting the fit. A fixed-shape scan omits internal relaxation.

## Diagnose, measure, compare and export

- `qeloom diagnose --run ID` shows the relevant log and deterministic suggestions. Inspect the actual input before retrying. `qeloom explain --run ID --model MODEL` explicitly sends this text, including local paths and a log excerpt, to [Ollama](https://docs.ollama.com/api/generate) on 127.0.0.1:11434. Use a locally installed offline model. QELoom never executes model output. Ollama is optional and has its own configuration.
- `qeloom benchmark --source "$file" --layouts 1x1,2x1` runs full calculations. It checks energies before comparing observed times. Repeat larger representative cases because startup cost dominates tiny jobs. Keep the benchmark command open until all layouts finish.
- `qeloom compare --run ID --other ID2` compares the last validated initial SCF in each run, including launch and pseudopotential changes. `qeloom storage` reports logical scratch usage. Preview `qeloom clean ID` before removing anything.
- `qeloom export --run ID` writes a checksum-verified ZIP beside the run. It includes executed inputs and UPFs, receipts, outputs and reports. Scratch is excluded. Check licensing, machine paths and logs before sharing.

## Add a custom analysis

`qeloom analyze --name timing` renders a performance report, and `--name list` shows the available analyses for a completed run. Developers can install a trusted Python package in the same environment with this entry point in its pyproject.toml:

```toml
[project.entry-points."qeloom.analysis"]
cycle_count = "my_package:cycle_count"
```

```python
def cycle_count(rows):
    return {row["point"]: row["iterations"] for row in rows}
```

Invoke `qeloom analyze --run ID --name cycle_count`. The function receives verified SCF records and returns JSON-serializable data, saved with the plan hash under visuals/. Python plugins execute with the user's full permissions. QELoom never loads a plugin by scanning project files. Use a development checkout when adding packages. The installer creates a fresh locked environment on upgrades.
