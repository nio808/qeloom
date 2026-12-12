# Fleet · a Mac and a PC

A QELoom installation can submit work, receive work, or do both. A batch lives with the person who submitted it. Individual runs also appear in F3 on the machine doing the work. For a larger single calculation, send the workflow to the stronger computer. For a set of independent calculations, assign one task at a time to each computer and let Fleet collect them.

![Choosing an input and machines in the terminal](delegate.png)

## 1 · Install on each computer

On your Mac use Terminal. On your Windows PC use Ubuntu 24.04 in WSL2, logged into the Windows account that owns this distribution. Run the following in each Unix shell.

```sh
curl -fsSL https://raw.githubusercontent.com/nio808/qeloom/v1.0.0/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
qeloom --version
qeloom doctor
```

Both should report 1.0.0 and an executable pw.x. Run the silicon example locally on each before delegating. Keep installation paths at the default for SSH. Make sure each computer can reach the other over a trusted network. Use hostnames or private addresses that work from the submitting shell.

## 2 · Set up access in the directions you want

QELoom uses your existing OpenSSH configuration. Installing the app opens no ports, adds no keys and grants no accounts access. Remote access needs a login you control. Use a private network or private VPN and restrict inbound SSH to trusted devices. Do not forward port 22 from a public router for this workflow. Only use trusted inputs and accounts. A regular SSH account can do more than run QELoom.

| Direction | Receiving end | Fleet transport |
| --- | --- | --- |
| PC → Mac | Enable [Remote Login](https://support.apple.com/guide/mac-help/allow-a-remote-computer-to-access-your-mac-mchlp1066/mac) under System Settings → General → Sharing. Select only the intended user. | ssh |
| Mac → Windows PC | Follow [Microsoft OpenSSH Server setup](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse). The receiving Windows user must own Ubuntu-24.04 and have installed QELoom there. | windows |
| Mac → Linux or directly to WSL | Use the Linux account running an SSH service reachable from the Mac. WSL network visibility depends on [Windows and WSL networking](https://learn.microsoft.com/en-us/windows/wsl/networking). | ssh |

Use a key with a passphrase and agent on the sender. If you need a new key, first check that the proposed name is unused. Create it on the sending machine with `ssh-keygen -t ed25519 -f ~/.ssh/qeloom_ed25519`. Authorize only the public key ending in `.pub` on the receiving side. For a Linux or Mac account, append the public line to that user's `~/.ssh/authorized_keys`. Follow [Windows key management](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_keymanagement) for Windows accounts. Administrator accounts can use a different key file with specific permissions. Never copy a private key to the peer. Both directions need independent access.

Add only the relevant block to the sending shell's `~/.ssh/config`, replacing each example address, username and key path. On the PC, configure the Linux SSH client inside WSL. An SSH host alias is a short local name.

```sshconfig
Host mac
    HostName mac.example.invalid
    User your_mac_user
    IdentityFile ~/.ssh/qeloom_ed25519
    IdentitiesOnly yes

Host pc
    HostName pc.example.invalid
    User your_windows_user
    IdentityFile ~/.ssh/qeloom_ed25519
    IdentitiesOnly yes
```

First use ordinary `ssh mac` or `ssh pc` interactively. Verify the host fingerprint against the receiving computer, then exit. Load the sender's key into its running agent with `ssh-add ~/.ssh/qeloom_ed25519` when needed. QELoom uses strict host verification and noninteractive logins, with agent forwarding disabled. Keep remote startup scripts quiet on noninteractive logins.

## 3 · Connect and verify

From Ubuntu on the PC, to reach your Mac:

```sh
ssh -o BatchMode=yes mac '~/.local/bin/qeloom --version'
qeloom connect --host mac
qeloom nodes
```

From your Mac, to reach the Windows SSH service under its normal Windows command shell:

```sh
ssh -o BatchMode=yes pc 'wsl.exe -d Ubuntu-24.04 --cd ~ --exec ./.local/bin/qeloom --version'
qeloom connect --host pc --transport windows
qeloom nodes
```

With SSH terminating directly inside Linux, omit `--transport windows`. The Windows command assumes the exact distribution name Ubuntu-24.04. If you use a different distribution name, connect directly to the Linux account. Run `qeloom connect` again to change the saved transport. F7 → Connect a machine does the same thing. F7 → Machine overview refreshes capabilities on demand.

## 4 · Delegate work

On your Mac, open the folder you want to work in. In F7 select Delegate, use `local,pc` in Machines and `2,4,6,8` for grids. Review the actual host assignments, inputs and UPF list before submitting. The CLI equivalent for a new example is:

```sh
qeloom init silicon
cd silicon
file=01-scf/inputs/silicon.in
qeloom dispatch --targets local,pc --source "$file" --meshes 2,4,6,8 --preview
qeloom dispatch --targets local,pc --source "$file" --meshes 2,4,6,8
qeloom queue
```

Submit the complete property chain to one trusted computer:

```sh
qeloom dispatch --targets pc --source "$file" --steps relax,charge,bands,dos,pdos --grid 4 --empty 4
```

From Ubuntu on the PC, use `local,mac` or `mac` as the target. You can also pass multiple independent inputs separated by a quoted vertical bar, such as `--source 'a.in|b.in'`. The first input determines the project that owns the batch. Use a single common layout of ranks and threads supported by all target computers. Do not address one machine by multiple aliases in the same batch.

## 5 · Control, collection and recovery

- **F7 → Queue** refreshes recorded task state. Select a row to see its recent log and peak sampled memory. **Inspect** opens a finished task. **Report** opens the batch comparison after all lanes return. The comparison uses each task's initial SCF energy. A workflow's final SCF after relaxation appears in its individual report.
- **Pause** holds pending tasks. A task already being submitted may continue. **Resume** reconciles existing IDs. **First** moves a pending task to the front on its assigned host. **Skip** removes a pending task from consideration. **Stop** requests clean exit. **Retry** creates a new ID for a known terminal failure or stop. Retry keeps the archived input. Change science by creating a fresh batch.
- **Peer runs** shows up to 30 campaigns from a remote account. Use the full ID with Remote run detail or Stop remote run. Either authorized computer can inspect and request a stop for a run. Reordering and resuming a batch belong to its original controller.
- Press Ctrl+Q to detach. Keep both OS sessions and the controller awake. A login session policy, reboot, sleep or WSL shutdown can interrupt work. A preflight failure leaves the point pending. Restore access and Resume. If a submission reply is lost, the task is marked unknown. Resume asks for the same ID without a second submission. Check peer records or scheduler accounting if no receipt arrives. Do not assume a lost reply means no work started.
- An account's active run holds one admission lock. A busy peer waits. Work proceeds independently across up to eight distinct hosts per batch with at most 100 tasks. A mesh ladder with sequential early stopping belongs in F2 or F6. Fleet executes all listed independent tasks. No cross-host MPI communicator is created.
- Only the staged input and selected UPFs are sent for execution. Check rights before moving data. Project files travel over SSH. No cloud broker. The controller copies selected outputs, checks SHA-256 evidence, validates the SCF and rebuilds HTML locally. The automatic evidence transfer limit is 128 MiB per task. Large files may need manual collection. Remote scratch stays with the remote account. Clean it through F3 there after checking the collection.

```sh
qeloom batches
qeloom manage --operation pause
qeloom manage --operation first --index 3
qeloom manage --operation resume
qeloom remote --host pc
qeloom monitor --host pc --id FULL_RUN_ID
```

## Slurm · experimental

Use `--targets slurm:cluster` after registering the SSH alias. Only SCF tasks are supported. QELoom requests a single node with the requested tasks, CPUs per task and `--minutes`. The compute node needs the same home paths, environment, QE and a compatible MPI launcher. Check site rules, default partition and allocation first. Sites requiring a custom module environment, explicit accounts or srun-only launchers require a site-specific adapter. Never use a direct target for a login node. The adapter records the [sbatch](https://slurm.schedmd.com/sbatch.html) receipt and observes pending jobs through squeue. Inspect scheduler accounting if the job disappears before QELoom records the run.
