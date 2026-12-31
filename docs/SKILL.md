# Co-driving Rocko Game Studio

Use this guide when an orchestrator or worker is asked to inspect, modify, audit, install optional runtimes, or run live exports through Rocko Game Studio `v0.3.5`. The tool schemas in `rocko-app.json` define the exact accepted fields.

## Start with a read

Call `runtime_status`, then `project_list`. Use `project_get` to load the target project's complete current state before proposing edits. Record its `revision`, active scene, script hashes, and asset IDs. If there is no project, use `project_create` with a clear name, a unique `project_id`, and one of the supported templates (`phaser_2d`, `threejs_3d`, `playcanvas_3d`, `godot_bridge`, `gelatin_3d`, or `raysynapse_3d`).

`gelatin_3d` is a 3D explorer starter named for Gelatin, Ian Cadle's MIT-licensed, zero-dependency WebGPU/WebGL2/WASM 3D engine for AI agents. Use Studio's headless playtest, portable Canvas HTML5 export, or install the `gelatin` JS pack via `bridge_install`. [IanCadle/Gelatin](https://github.com/IanCadle/Gelatin)

## Tool Side-Effect Matrix (18 Tools)

| Tool | Permissions | Read-Only Context Allowed? | Side Effects & Storage | Concurrency / Preconditions |
| --- | --- | --- | --- | --- |
| `runtime_status` | `data.read` | Yes | Strictly read-only DB health + shared/local/PATH bridge probe | None |
| `project_list` | `data.read` | Yes | Read-only SQLite query (`data/game_studio.sqlite3`) | None |
| `project_get` | `data.read` | Yes | Read-only SQLite project fetch | `project_id` must exist (`404`) |
| `fx_synth` | `data.read` | Yes | Pure in-memory seeded particle/WAV synthesis (optional project read) | Deterministic by `(seed, preset)` |
| `playtest_plan` | `data.read` | Yes | Pure in-memory fixed-step simulation + Playwright spec generation | Optional `expected_revision` (`409`) |
| `preflight` | `data.read`, `workspace.read` | Yes | Read-only structural, license, linked asset hash, and budget check | Optional `expected_revision` (`409`) |
| `build_audit` | `data.read`, `workspace.read` | Yes | Read-only ship-readiness audit (0–100 score + checklist) on saved project and/or exported HTML5 folder off `C:` | At least one of `project_id` or `export_dir` |
| `bridge_status` | `data.read`, `workspace.read` | Yes | Read-only probe across `_shared_runtimes`, `data/runtime`, and `PATH` | Optional `root` must be contained off `C:` |
| `bridge_sync_plan` | `data.read` | Yes | Non-destructive in-memory starter/handoff file generation (no writes) | Optional `expected_revision` (`409`) |
| `game_session_state` (`action="get"`) | `data.read` | Yes | Read-only co-drive lock/cursor/playtest-log fetch | `project_id` must exist |
| `game_session_state` (`lock`/`unlock`/`update`/`log`) | `data.read`, `data.write` | **No (`403`)** | Updates session row in `data/game_studio.sqlite3` | Lock owner check (`409 session_locked`), optional `expected_revision` |
| `project_create` | `data.write`, `workspace.read` | **No (`403`)** | Inserts new project (`revision=1`) into SQLite | Unique `project_id` (`409`), optional existing `root` off `C:` |
| `scene_edit` | `data.read`, `data.write` | **No (`403`)** | Mutates scene/entity/physics/collider/rig in SQLite (`revision+1`) | **Requires** `expected_revision` (`409`) |
| `script_write` | `data.read`, `data.write` | **No (`403`)** | Saves <= 8192B UTF-8 script in SQLite (`revision+1`) | `expected_sha256` on updates (`409`), optional `expected_revision` |
| `asset_import` | `data.read`, `data.write`, `workspace.read` | **No (`403`)** | Links contained asset file or stores procedural metadata in SQLite (`revision+1`) | Unique `asset_id` (`409`), contained path off `C:` |
| `export_html5` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Atomically writes `index.html`, `assets-manifest.json`, `receipt.json` into dedicated `output_dir` | Dedicated empty/identical dir off `C:` (`409`), valid assets |
| `bridge_install` | `data.read`, `data.write`, `network` | **No (`403`)** | Downloads, checksum-verifies, and installs `raea`, `godot`, `raysynapse`, or JS packs off `C:` | **Requires** literal `accept_license: true` (`400 license_required`) |
| `bridge_remove` | `data.read`, `data.write` | **No (`403`)** | Removes managed runtime or JS packs from `_shared_runtimes` / `data/runtime` | Per-target lock (`409 bridge_busy`) |
| `bridge_run` | `data.read`, `data.write`, `workspace.read`, `workspace.write` | **No (`403`)** | Exports workspace into `data/exports/<project_id>/<target>/` and executes `raea`, `godot4`, or `raysynapse` export | Target runtime must be installed (`412 runtime_not_installed`) |

## Make bounded changes

- Send scene and entity changes through `scene_edit`, including the revision you read as `expected_revision`.
- Send script changes through `script_write`, preserving the current script SHA-256 as `expected_sha256` when replacing an existing script.
- Add supported contained files or procedural metadata through `asset_import`. Give imported assets a useful name and declared license.
- Keep paths under `/var/lib/agent-rocko` or `/mnt/e`. Avoid C: drive paths (`/mnt/c`, `C:\`), hidden components, `.git`, secrets, credentials, symlink escapes, and unsupported file formats.
- In read-only contexts, limit work to inspection tools (`project_list`, `project_get`, `fx_synth`, `playtest_plan`, `preflight`, `build_audit`, `bridge_status`, `bridge_sync_plan`, `runtime_status`, and `game_session_state` with `action="get"`). Mutating tools including `bridge_install`, `bridge_remove`, and `bridge_run` reject read-only calls with `403`.

Every successful project mutation advances the revision. A `409` means the state changed after it was read: fetch the project, compare the intended change with current content, and construct a fresh update. Never overwrite a newer revision with a stale full-document copy.

## Validate, audit, and export

Run `playtest_plan` after scene or script edits. Review reported invariant failures and any generated Playwright script; generating a script does not itself run a browser test. Run `preflight` before export and resolve missing assets, undeclared licenses, size limits, or invalid structure. Use `fx_synth` for deterministic effect parameters and WAV output.

Run `build_audit` on a saved `project_id`, an exported HTML5 `export_dir` (off `C:`), or both to compute a concrete **0–100 ship-readiness score** and actionable checklist covering:
1. Missing relative asset, script, CSS/JS import, and `receipt.json` references.
2. Oversized textures (`max_texture_kb`, default `1024`) and audio files (`max_audio_kb`, default `2048`), including embedded base64 data URIs.
3. External CDN leaks (`http://`, `https://`, protocol-relative `//`) that break offline or sandboxed itch.io/Canvas execution.
4. Strict CSP compliance (`Content-Security-Policy` meta header, `'unsafe-eval'`, inline `on*` handlers, `eval()`, `new Function()`, `innerHTML`).
5. Mobile touch/pointer and desktop keyboard input readiness (`viewport` meta, `keydown`/`keyup`, `pointerdown`/`touchstart`).
6. Entity/scene frame-budget warnings (`max_entities_per_scene`, dynamic physics bodies > 40, VFX emitters > 20, rig bones > 120, >1080p fill rate).

Call `export_html5` only with a valid project and a contained output directory, then verify the exported bundle with `build_audit(export_dir=...)`. `export_html5` builds a self-contained portable HTML5 Canvas bundle (`index.html`, `assets-manifest.json`, `receipt.json`). It does **not** compile PWA service workers or Electron/Tauri desktop `.exe` binaries.

## Optional Engine Bridges & Packages (1-Click Install, Remove & Live Run)

`bridge_status` and `runtime_status` are strictly read-only probes across:
1. **Shared runtimes** (`ROCKO_SHARED_RUNTIMES_DIR` or `<data_dir>/../../_shared_runtimes`, off C: — shared automatically between Rocko Motion Studio and Rocko Game Studio),
2. **App runtime** (`<data_dir>/runtime`),
3. **Project root `node_modules`** and system `PATH`.

When the user explicitly asks to install or run an optional engine or JS pack:

- **Raea (`shinyobjectz/raea`, `FSL-1.1-ALv2`):**
  - Zero FSL code is bundled with Rocko Game Studio.
  - Install with `bridge_install(target="raea", accept_license=True)`. Calling without `accept_license=True` returns a structured `license_required` error with repo URL and license terms.
  - Reuses an already-installed shared runtime in `<shared_runtimes>/raea` (with valid `install.json` and executable `bin/raea`) without re-downloading. Otherwise downloads the latest `raea-*-linux-x86_64.tar.gz` + `.sha256` from GitHub, verifies SHA-256 strictly, safely extracts `bin/raea` + companion shared libraries (`libraea_bundle.so`) and `share/` SDK files, runs a `--version`/`--help` smoke check, and writes an atomic `install.json` receipt.
  - Execute live with `bridge_run(project_id=..., target="raea", action="export_and_render", run_check=True)` (or `action="check"`): writes a runnable React/TSX workspace to `<data_dir>/exports/<project_id>/raea/edit.tsx` and executes `raea render edit.tsx -o out.mp4`, returning real output path, byte size, SHA-256, `returncode`, `stdout`, and `stderr`.
  - Remove with `bridge_remove(target="raea")`.

- **Godot 4 (`godotengine/godot`, `MIT`):**
  - Install with `bridge_install(target="godot", accept_license=True)`: downloads the latest `Godot_v*_linux.x86_64.zip` from GitHub releases into `<data_dir>/runtime/godot/`, verifies SHA-256 or `SHA512-SUMS.txt` strictly (failing closed if no checksum asset matches), extracts `bin/godot4`, verifies `--version`, and writes `install.json`.
  - Execute live with `bridge_run(project_id=..., target="godot", action="export_and_verify")`: writes `project.godot`, `main.tscn`, and `main.gd` to `<data_dir>/exports/<project_id>/godot/` and runs `godot4 --headless --path <dir> --quit`, returning real `stdout`, `stderr`, and `returncode`.
  - Remove with `bridge_remove(target="godot")`.

- **RaySynapse WebGPU 3D Engine (`georgevibing/raysynapse`, `MIT`):**
  - Install with `bridge_install(target="raysynapse", accept_license=True)`: downloads the ~5.1 MB prebuilt WebGPU WASM SDK (`raysynapse-*-npm.tgz`) into shared `<shared_runtimes>/raysynapse/sdk/`, verifies SHA-256 strictly against upstream `SHA256SUMS.txt`, extracts ESM modules + WASM + offline agent docs, and writes atomic `install.json` (no C++ compiler or `npm` required).
  - Execute live with `bridge_run(project_id=..., target="raysynapse", action="export_project")`: writes a lightweight (~12 KB) WebGPU 3D workspace (`index.html`, `main.mjs`, `scene-manifest.json`, zero-Node `serve.py`) that mounts the shared SDK directly with zero per-export duplication.
  - Remove with `bridge_remove(target="raysynapse")` (preserves sibling `<shared_runtimes>/raysynapse/viewer/` installed by Rocko 3D Studio).

- **JS Engine Packs (`three`, `playcanvas`, `phaser`, `rapier`, `gelatin`, `rigby2d`, or `"all"`):**
  - Install with `bridge_install(target="js_pack", package_name="three", accept_license=True)` (or `package_name="all"`). Runs real `npm install --prefix <data_dir>/runtime --cache <data_dir>/runtime/.npm-cache --no-audit --no-fund <pkg>` strictly off C: (or pure-Python SRI SHA-512 verified registry tarball extraction when `npm` is absent).
  - Remove with `bridge_remove(target="js_pack", package_name=...)`.

- **Unity / Unreal / Sync Plans:**
  - `bridge_sync_plan` remains read-only and non-destructive, returning Godot starter files or sanitized scene handoff plans for Unity, Unreal, or Raea.

## Co-drive & Boundaries

For shared editing, use `game_session_state` to read session state, acquire a lock with an actor identity before coordinated scene changes, and release it when done. Keep cursor and playtest log entries concise. Report the project ID, resulting revision, validation & `build_audit` findings, export receipts, and live `bridge_run` outputs honestly.

Do not claim that an external engine, Playwright, or desktop `.exe` packager ran unless it actually ran and produced evidence. Never write to C: (`/mnt/c`, `C:\`), follow symlinks out of permitted roots, bypass license/checksum/revision checks, or place secrets in assets. Use `rocko-app.json` as the source of truth when this guide and a tool schema differ.
