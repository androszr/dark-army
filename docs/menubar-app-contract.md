# Menu-bar app: the build check, the log and the rebuild

Moved word for word from `docs/context-host.md`, *dark_army_menubar*.

  - **`build_check.py`** — the build's own decision logic (`panel_freshness`,
    `build_manifest`, `release_gate`, `home_path_verdict`), stdlib only, run by
    `build.sh` as `python -m dark_army_menubar.build_check
    panel|manifest|release|home`. It
    lives here so py2app freezes it with no `setup.py` change, and imports
    nothing from the runtime. It also **decides the release version**
    (`release`): the git tag is the source of truth, a strict build **refuses**
    a tree that is not a checkout, is untagged or is dirty (`--dev` allows an
    unnumbered one), the OS's two version fields take the plain `X.Y.Z` — or
    `0.0.0`, never a development string — and it writes
    `release-manifest.json` into the bundle, numbers and no paths. `setup.py`
    imports it; the runtime never does, and `version.py` keeps its own copy
    of the git rule (pinned equal by `test_release_version.py`). The
    `repo-root` stamp is `--install`-only; a strict zip build refuses a
    `$HOME` checkout and scans the bundle (`home`).
  - **`logsetup.py`** — the log holds a day, not a lifetime. A
    `TimedRotatingFileHandler` at midnight whose `namer`/`rotator` **gzip**
    beside the live file, carrying the day's **mtime** onto the archive;
    retention is `RETENTION_DAYS` (7). `roll_stale_log()` at startup answers
    the stdlib's two timing bugs (rollover dated from the file's mtime; a
    file written today can still *start* weeks ago).
    `build_handler()` runs **inside** `basicConfig(handlers=[…])`. Nothing
    here may raise into startup.
  - **`dev_build.py`** — build status and log warnings compare the selected
    panel's on-disk mtime against Swift source (plus Python and icons when
    frozen), both reading `PanelProcess.executable_path`, the immutable choice
    saved at construction. Selection tries nested app, legacy bare
    executable, checkout release/debug and PATH; missing source or artifact
    yields no build label. The label also says *not security-scanned*, with
    the reason, when the running bundle's `build-manifest.json` says its build
    was not scanned (`security_scan()`, read once at start;
    `docs/security-scan.md`).
    `build.sh` stamps the checkout path into
    `Contents/Resources/repo-root` (before signing) and `find_repo_root()`
    reads it back **verified, not trusted**: no `host/build.sh` there means no
    repo. An installed bundle's rebuild passes **`--install`**; the phone and
    an agent's button reach `_on_rebuild` via `BobDaemon.request_rebuild`;
    the Chief Agent's decision is `daemon_rebuild.py` (`docs/chief-agent.md`).
