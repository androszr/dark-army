# What is loading this Mac

A measured account of what slowed one 16 GB, 8-core Mac on 29 November 2026,
the non-code steps that clear it, and the one command that proves before and
after. Read-only: Dark Army changes no Spotlight, launchd or Chrome setting;
the person does the steps below.

## The plain answer

The code editor was **not the dominant load**. VS Code was 22 processes using
about **3.6%** of the processor and 1.35 GB of memory in total. It is real,
and it is last on the list on purpose. Closing the editor alone will not cure
the sluggishness, the typing lag, the slow card starts or the slow panel. The
tool in `tools/machine_load_probe.py` exists so that each step below is a
number, not a feeling.

## The reading of 29 November 2026

Taken by `ps`, `vm_stat` and `sysctl` while the lag was being felt:

- Load average **18.4 on 8 cores**; 16 GB of RAM with **4.34 of 5 GB swap**
  in use.
- `mds_stores` (Spotlight's indexer) at **128%** CPU.
- `rabbit-agent`, a third-party background agent started from
  `~/.rabbit-agent`, at **99%**.
- `StorageManagementService` plus `ApplicationsStorageExtension` (the storage
  scan System Settings starts) at about **108%** together.
- Chrome at about **3.1 GB** resident.
- Six `claude` command-line processes at about **1.8 GB**.
- Dark Army itself at **9-10%** CPU and 240 MB.
- VS Code: 22 processes, about **1.35 GB**, about **3.6%** CPU; its main
  process had been up 62 days.

## The reading on the day the plan was implemented

Later on 29 November 2026, `python3 tools/machine_load_probe.py snapshot`
(abridged to the lines that matter):

```
load: 8.28 6.13 5.89  on 8 cores
swap: 4320.75 MB used of 5120 MB
memory: 16.0 GB installed; free 60 MB, active 4801 MB, compressed 3556 MB; pageouts 4545942
family Other agent: cpu 98.8%  memory 10.3 MB  processes 2
family Storage scan: cpu 86.4%  memory 85.8 MB  processes 3
family Chrome: cpu 31.9%  memory 3204 MB  processes 32
family Dark Army: cpu 26.5%  memory 385.7 MB  processes 2
family Assistants: cpu 24.5%  memory 744.2 MB  processes 4
family Spotlight: cpu 1.3%  memory 173.6 MB  processes 6
family VS Code: cpu 0.8%  memory 1511.9 MB  processes 18
```

The picture moved but the conclusion did not. The Spotlight re-index had
finished (1.3%), the load had fallen to about 8, and `rabbit-agent` and the
storage scan were still pinned. VS Code was under 1% CPU. **The ranking below
follows this newer reading**; Dark Army's 26.5% was a burst while the test
suite ran beside it, and its steady figure is the 9-10% above.

## The probe

```bash
python3 tools/machine_load_probe.py snapshot --json before.json    # one reading
python3 tools/machine_load_probe.py watch --seconds 60 --json after.json   # an average
python3 tools/machine_load_probe.py compare before.json after.json
```

It prints `load:` (three averages and the core count), `swap:`, `memory:`
(including `pageouts`, which only ever rises when the Mac is paging), the top
twelve processes by CPU and by memory, and a `family` line each for Spotlight,
Storage scan, VS Code, Chrome, Assistants, Dark Army and Other agent (anything
else is `other`). `compare` prints the signed change of each. It reads
`sysctl`, `vm_stat` and `ps` only, sends no signal and walks no folder.

## Six steps, in order of measured CPU

Each step is: why, the step, the check. Take `before.json` first, do one step,
take `after.json` after a minute, and `compare`.

1. **`~/.rabbit-agent` (about 99% CPU, a whole core).**
   *Why:* a background agent that is not Dark Army, not your editor and not the
   system, spinning for 19 days. *The step:* identify it with
   `ps -o command= -p <pid>` and `launchctl list | grep -i rabbit`, then quit it
   or disable its login item. *The check:* the `Other agent` family leaves the
   top twelve and its `family` line reads under 5%.
2. **The storage scan (about 86-108% CPU).**
   *Why:* opening System Settings ▸ General ▸ Storage starts
   `StorageManagementService` and `ApplicationsStorageExtension` and leaves them
   running for as long as the pane is open. *The step:* close System Settings.
   *The check:* the `Storage scan` family reads 0 processes.
3. **Memory and swap (4.3 of 5 GB).**
   *Why:* Chrome at about 3.1 GB and six assistants at about 1.8 GB leave the
   Mac paging, which is what makes typing lag. *The step:* close finished
   sessions (press Close on the row), keep `board_parallel` at 1, trim Chrome
   tabs. *The check:* `swap:` used falls and `pageouts` stops rising between two
   `watch` readings.
4. **Spotlight (128% CPU on the first reading).**
   *Why:* `mds_stores` indexes `node_modules`, `.build`, `.venv` and every
   card worktree under `.worktrees`, and re-indexes when they churn. *The step:*
   check `mdutil -s /`, add `.worktrees`, `node_modules`, `.build`, `.venv` and
   `~/.dark-army` to System Settings ▸ Spotlight ▸ Search Privacy, or let the
   re-index finish. *The check:* the `Spotlight` family stays under 10% over a
   60-second `watch`.
5. **Dark Army itself (9-10% CPU, about 240 MB).**
   *Why:* it is the daemon, the menu bar and the panel together; the figure is
   known and measured by `tools/daemon_churn_probe.py`. *The step:* none here;
   a sustained figure above 10% is its own card. *The check:* the `Dark Army`
   family over a 60-second `watch`.
6. **The editor (last, on purpose).**
   *Why:* about 3.6% CPU and 1.35 GB is real but small, and a main process that
   has been up 62 days is worth restarting. *The step:* quit and reopen VS Code,
   or choose the Terminal launcher in Settings so the editor is optional
   (`docs/terminal-launchers.md`). *The check:* the `VS Code` family's memory
   falls after a restart.
