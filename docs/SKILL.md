# Co-driving Rocko Game Studio

Use this guide when an orchestrator or worker is asked to inspect, modify, audit, export, or render through Rocko Game Studio `v0.4.0`. The tool schemas in `rocko-app.json` define the exact accepted fields.

## Start with a read

Call `runtime_status`, then `project_list`. Use `project_get` to load the target project's complete current state before proposing edits. Record its `revision`, active scene, script hashes, and asset IDs. If there is no project, use `project_create` with a clear name, a unique `project_id`, and one of the supported templates (`phaser_2d`, `threejs_3d`, `playcanvas_3d`, `godot_bridge`, or `rocko_3d`).

Legacy saved projects with template `raysynapse_3d` or `gelatin_3d` auto-migrate cleanly to `rocko_3d` with a `migrated_from` notice.

## Tool Side-Effect Matrix (18 Tools)

| Tool | Permissions | Read-Only Context Allowed? | Side Effects & Storage | Concurrency / Preconditions |
| --- | --- | --- | --- | --- |
| `runtime_status` | `data.read` | Yes | Strictly read-only DB health + built-in/local/PATH bridge probe | None |
| `project_list` | `data.read` | Yes | Read-only SQLite query (`data/game_studio.sqlite3`) | None |
| `project_get` | `data.read` | Yes | Read-only SQLite project fetch | `project_id` must exist (`404`) |
| `fx_synth` | `data.read` | Yes | Pure in-memory seeded particle/WAV synthesis (optional project read) | Deterministic by `(seed, preset)` |
| `playtest_plan` | `data.read` | Yes | Pure in-memory fixed-step simulation + Playwright spec generation | Optional `expected_revision` (`409`) |
| `preflight` | `data.read`, `workspace.read` | Yes | Read-only structural, license, linked asset hash, and budget check | Optional `expected_revision` (`409`) |
| `build_audit` | `data.read`, `workspace.read` | Yes | Read-only ship-readiness audit (0–100 score + checklist) on saved project and/or exported HTML5 folder off `C:` | At least one of `project_id` or `export_dir` |
| `bridge_status` | `data.read`, `workspace.read` | Yes | Read-only probe across built-in engines, `_shared_runtimes`, `data/runtime`, and `PATH` | Optional `root` must be contained off `C:` |
| `bridge_sync_plan` | `data.read` | Yes | Non-destructive in-memory starter/handoff file generation (no writes) | Optional `expected_revision` (`409`) |
| `game_session_state` (`action="get"`) | `data.read` | Yes | Read-only co-drive lock/cursor/playtest-log fetch | `project_id` must exist |
| `game_session_state` (`lock`/`unlock`/`update`/`log`) | `data.read`, `data.write` | **No (`403`)** | Updates session row and bumps `app_state.state_revision` | Lock owner check (`409 session_locked`), optional `expected_revision` |
| `project_create` | `data.write`, `workspace.read` | **No (`403`)** | Inserts new project (`revision=1`) and bumps `state_revision` | Unique `project_id` (`409`), optional existing `root` off `C:` |
| `scene_edit` | `data.read`, `data.write` | **No (`403`)** | Mutates scene/entity/physics/collider/rig (`revision+1`) and bumps `state_revision` | **Requires** `expected_revision` (`409`) |
| `script_write` | `data.read`, `data.write` | **No (`403`)** | Saves <= 8192B UTF-8 script (`revision+1`) and bumps `state_revision` | `expected_sha256` on updates (`409`), optional `expected_revision` |
| `asset_import` | `data.read`, `data.write`, `workspace.read` | **No (`403`)** | Links contained asset file or stores procedural metadata (`revision+1`) and bumps `state_revision` | Unique `asset_id` (`409`), contained path off `C:` |
| `export_html5` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Atomically writes `index.html`, `assets-manifest.json`, `receipt.json` and bumps `state_revision` | Dedicated empty/identical dir off `C:` (`409`), valid assets |
| `bridge_install` | `data.read`, `data.write`, `network` | **No (`403`)** | Downloads, checksum-verifies, and installs `godot` or JS packs (`three`, `playcanvas`, `phaser`, `rapier`) off `C:` and bumps `state_revision` | **Requires** literal `accept_license: true` (`400 license_required`) |
| `bridge_remove` | `data.read`, `data.write` | **No (`403`)** | Removes managed optional runtime, JS packs, or leftover legacy runtime folders and bumps `state_revision` | Per-target lock (`409 bridge_busy`) |
| `bridge_run` | `data.read`, `data.write`, `workspace.read`, `workspace.write` | **No (`403`)** | Exports workspace into `data/exports/<project_id>/<target>/`, runs `rocko_3d`, `rocko_trailer`, or `godot4`, and bumps `state_revision` | Optional `godot` must be installed (`412 runtime_not_installed`) |

## Built-In Native MIT Engines & Optional Bridges

- **`rocko_3d` (Built-In, MIT, Zero Downloads):**
  - Execute with `bridge_run(project_id=..., target="rocko_3d", action="export_project")`: writes a strict-CSP, zero-CDN WebGL2 Cook-Torrance GGX PBR workspace (`index.html`, `styles.css`, `main.mjs`, `scene-manifest.json`, zero-Node `serve.py`) with Canvas2D shaded fallback.
- **`rocko_trailer` (Built-In, MIT, Zero Downloads):**
  - Execute with `bridge_run(project_id=..., target="rocko_trailer", action="export_and_render", fps=30, duration_frames=90)` (or `action="check"`): generates deterministic PNG frames and a 2x2 `storyboard.png` contact sheet, encoding MP4/WebM via system `ffmpeg` when installed (or returning `encoder: "stdlib_png_storyboard"` fallback).
- **Godot 4 (`godotengine/godot`, `MIT`, Optional):**
  - Install with `bridge_install(target="godot", accept_license=True)` and verify headless with `bridge_run(project_id=..., target="godot", action="export_and_verify")`.
- **JS Engine Packs (`three`, `playcanvas`, `phaser`, `rapier`, or `"all"`):**
  - Install with `bridge_install(target="js_pack", package_name="three", accept_license=True)` strictly off `C:` using native Linux `npm` or pure-Python SRI SHA-512 verified `registry.npmjs.org` tarballs.
- **Legacy Aliases & Safe Cleanup:**
  - `bridge_run` and `bridge_sync_plan` route legacy `raea` -> `rocko_trailer` and `raysynapse` -> `rocko_3d` with `"migrated_from"` notices.
  - `bridge_install` refuses removed third-party indie targets (`raea`, `raysynapse`, `gelatin`, `rigby2d`) with `410 deprecated_backend` and zero network access.
  - `bridge_remove` safely cleans up leftover legacy `_shared_runtimes/raea`, `data/runtime/raea`, or `_shared_runtimes/raysynapse/sdk` directories on disk (preserving sibling `viewer/` folders).

## Boundaries

Use `rocko-app.json` as the source of truth when this guide and a tool schema differ. Never write to `C:` (`/mnt/c`, `C:\`), follow symlinks out of permitted roots, bypass license/checksum/revision checks, or claim an external engine ran unless it actually produced output evidence.
