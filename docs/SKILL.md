# Co-driving Rocko Game Studio

Use this guide when an orchestrator or worker is asked to inspect, modify, install optional runtimes, or run live exports through Rocko Game Studio v0.3.3. The tool schemas in `rocko-app.json` define the exact accepted fields.

## Start with a read

Call `runtime_status`, then `project_list`. Use `project_get` to load the target project's complete current state before proposing edits. Record its `revision`, active scene, script hashes, and asset IDs. If there is no project, use `project_create` with a clear name, a unique `project_id`, and one of the supported templates (`phaser_2d`, `threejs_3d`, `playcanvas_3d`, `godot_bridge`, `gelatin_3d`, or `raysynapse_3d`).

`gelatin_3d` is a 3D explorer starter named for Gelatin, Ian Cadle's MIT-licensed, zero-dependency WebGPU/WebGL2/WASM 3D engine for AI agents. Use Studio's headless playtest, portable Canvas HTML5 export, or install the `gelatin` JS pack via `bridge_install`. [IanCadle/Gelatin](https://github.com/IanCadle/Gelatin)

## Make bounded changes

- Send scene and entity changes through `scene_edit`, including the revision you read as `expected_revision`.
- Send script changes through `script_write`, preserving the current script SHA-256 as `expected_sha256` when replacing an existing script.
- Add supported contained files or procedural metadata through `asset_import`. Give imported assets a useful name and declared license.
- Keep paths under `/var/lib/agent-rocko` or `/mnt/e`. Avoid C: drive paths (`/mnt/c`, `C:\`), hidden components, `.git`, secrets, credentials, symlink escapes, and unsupported file formats.
- In read-only contexts, limit work to inspection tools (`project_list`, `project_get`, `fx_synth`, `playtest_plan`, `preflight`, `bridge_status`, `bridge_sync_plan`, `runtime_status`, and `game_session_state` with `action="get"`). Mutating tools including `bridge_install`, `bridge_remove`, and `bridge_run` reject read-only calls with `403`.

Every successful project mutation advances the revision. A `409` means the state changed after it was read: fetch the project, compare the intended change with current content, and construct a fresh update. Never overwrite a newer revision with a stale full-document copy.

## Validate and export

Run `playtest_plan` after scene or script edits. Review reported invariant failures and any generated Playwright script; generating a script does not itself run a browser test. Run `preflight` before export and resolve missing assets, undeclared licenses, size limits, or invalid structure. Use `fx_synth` for deterministic effect parameters and WAV output.

Call `export_html5` only with a valid project and a contained output directory. `export_html5` builds a self-contained portable HTML5 Canvas bundle (`index.html`, `assets-manifest.json`, `receipt.json`). It does **not** compile PWA service workers or Electron/Tauri desktop `.exe` binaries.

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
  - Install with `bridge_install(target="js_pack", package_name="three", accept_license=True)` (or `package_name="all"`). Runs real `npm install --prefix <data_dir>/runtime --cache <data_dir>/runtime/.npm-cache --no-audit --no-fund <pkg>` strictly off C:.
  - Remove with `bridge_remove(target="js_pack", package_name=...)`.

- **Unity / Unreal / Sync Plans:**
  - `bridge_sync_plan` remains read-only and non-destructive, returning Godot starter files or sanitized scene handoff plans for Unity, Unreal, or Raea.

## Co-drive & Boundaries

For shared editing, use `game_session_state` to read session state, acquire a lock with an actor identity before coordinated scene changes, and release it when done. Keep cursor and playtest log entries concise. Report the project ID, resulting revision, validation findings, export receipts, and live `bridge_run` outputs honestly.

Do not claim that an external engine, Playwright, or desktop `.exe` packager ran unless it actually ran and produced evidence. Never write to C: (`/mnt/c`, `C:\`), follow symlinks out of permitted roots, bypass license/checksum/revision checks, or place secrets in assets. Use `rocko-app.json` as the source of truth when this guide and a tool schema differ.
