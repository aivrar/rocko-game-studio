<div align="center">
  <img src="docs/assets/hero.png" alt="Rocko Game Studio — Playable 2D and 3D Game Workbench for Agent Rocko" width="840" />

  <h1>Rocko Game Studio</h1>

  <p><strong>Co-driven 2D &amp; 3D game creation workbench for <a href="https://github.com/aivrar/AgentRocko">Agent Rocko</a>.</strong><br />
  Build, playtest, synthesize SFX/VFX, import rigged assets from <a href="https://github.com/aivrar/rocko-3d-studio">Rocko 3D Studio</a> &amp; audio from <a href="https://github.com/aivrar/rocko-daw">Rocko DAW</a>, and export portable HTML5 games right inside Canvas.</p>

  <p>
    <a href="https://github.com/aivrar/rocko-game-studio/releases/latest"><img src="https://img.shields.io/github/v/release/aivrar/rocko-game-studio?style=flat-square&color=3159ff" alt="Release" /></a>
    <a href="https://github.com/aivrar/rocko-game-studio/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/aivrar/rocko-game-studio/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22c55e?style=flat-square" alt="MIT License" /></a>
  </p>

  <p>
    <a href="https://github.com/aivrar/AgentRocko"><strong>Agent Rocko</strong></a> ·
    <a href="https://agentrocko.com/projects/#rocko-apps"><strong>All Rocko Apps</strong></a> ·
    <a href="docs/SKILL.md"><strong>Agent Skill Guide</strong></a> ·
    <a href="https://github.com/aivrar/rocko-game-studio/releases/latest"><strong>Release Zip</strong></a>
  </p>
</div>

---

Rocko Game Studio is a local, co-driven workbench for editing and playtesting 2D and 3D game projects inside Agent Rocko's sandboxed Canvas. It provides an interactive 2D/3D viewport, 14 typed Python tools, isolated SQLite project persistence, deterministic PixelFX &amp; jsfxr-style effect generation, portable HTML5 export, and read-only readiness checks for optional local Godot, Unity, and Unreal Engine bridges.

## What it provides

- Project and scene templates for platformer, top-down, physics, and 3D workflows.
- Revision-checked scene edits and SHA-256-checked script writes.
- A project asset tray for contained local files and procedural sprite or material metadata.
- Deterministic PixelFX-style effect data and procedural WAV sound effects.
- Headless scene and script checks, plus a Playwright test plan for exported games.
- Self-contained HTML5 export and sanitized Godot, Unity, and Unreal sync plans.
- Co-drive lock, cursor, active-scene, and playtest-log state.

Optional runtimes are detected in place. The app does not install packages or download engine components. External bridge status is informational and does not execute a target engine.

## Install and run

This app targets the Agent Rocko app host and Python 3.14.7. It uses only the Python standard library. Open `ui/index.html` in the host Canvas and use the app bridge to call the tools listed in `rocko-app.json`. The UI is intended to run in the host's opaque-origin iframe; do not serve it with third-party scripts or add external URLs.

For a local source checkout, the standard-library test suite can be run from the repository root:

```sh
python -m unittest discover -s rocko-game-studio/tests -v
```

## Safe project workflow

1. Call `runtime_status` and `project_list` to check the app and available templates.
2. Create a project with `project_create`, choosing a template and a unique project ID. Keep any project root under `/var/lib/agent-rocko` or `/mnt/e`.
3. Read the current document and revision with `project_get` before editing.
4. Apply `scene_edit`, `script_write`, and `asset_import` using the current `expected_revision` or `expected_sha256`. On a `409` conflict, read the project again and reconcile the edit; do not blindly retry stale data.
5. Use `playtest_plan` and `preflight` to inspect scenes, scripts, assets, licensing, and export readiness.
6. Export with `export_html5` to a contained output directory. Keep the returned SHA-256 receipt with the bundle.
7. Use `bridge_sync_plan` to review target-engine starter files. Copy or apply them yourself after reviewing; the plan does not synchronize into an engine.

Mutating tools reject requests in a `read_only` context. Local paths are checked for containment, restricted components, symlink traversal, and supported file types. Do not put secrets in project roots or assets. Procedural effects are generated without network access.

## Tool surface

The manifest is authoritative for exact argument schemas. The tool groups are project and scene editing (`project_list`, `project_create`, `project_get`, `scene_edit`), scripts and assets (`script_write`, `asset_import`), effects and validation (`fx_synth`, `playtest_plan`, `preflight`), export and engine plans (`export_html5`, `bridge_status`, `bridge_sync_plan`), and collaboration and health (`game_session_state`, `runtime_status`). Read-only operations are marked in the manifest and enforced by the entrypoint.

## License

Released under the MIT License. See [LICENSE](LICENSE).
