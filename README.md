<div align="center">
  <img src="docs/assets/hero.png" alt="Rocko Game Studio — Playable 2D and 3D Game Workbench for Agent Rocko" width="840" />

  <h1>Rocko Game Studio</h1>

  <p><strong>Co-driven 2D &amp; 3D game creation workbench for <a href="https://github.com/aivrar/AgentRocko">Agent Rocko</a>.</strong><br />
  Build, playtest, synthesize SFX/VFX, import rigged assets from <a href="https://github.com/aivrar/rocko-3d-studio">Rocko 3D Studio</a> &amp; audio from <a href="https://github.com/aivrar/rocko-daw">Rocko DAW</a>, export portable HTML5 &amp; native MIT Rocko 3D WebGL2 PBR games, render gameplay trailers, and optionally install Godot 4 and standard JS engine packs.</p>

  <p>
    <a href="https://github.com/aivrar/rocko-game-studio/releases/latest"><img src="https://img.shields.io/github/v/release/aivrar/rocko-game-studio?style=flat-square&color=3159ff" alt="Release" /></a>
    <a href="https://github.com/aivrar/rocko-game-studio/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/aivrar/rocko-game-studio/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22c55e?style=flat-square" alt="MIT License" /></a>
  </p>

  <p>
    <a href="https://github.com/aivrar/AgentRocko"><strong>Agent Rocko</strong></a> ·
    <a href="https://agentrocko.com/projects/#rocko-apps"><strong>All Rocko Apps</strong></a> ·
    <a href="docs/SKILL.md"><strong>Agent Skill Guide</strong></a> ·
    <a href="CHANGELOG.md"><strong>Changelog</strong></a>
  </p>
</div>

---

Rocko Game Studio `v0.4.0` is a local, co-driven workbench for editing and playtesting 2D and 3D game projects inside Agent Rocko's sandboxed Canvas. It provides an interactive 2D/3D viewport, 18 typed Python tools, isolated SQLite WAL project persistence with live Canvas state sync, deterministic PixelFX &amp; jsfxr-style effect generation, self-contained HTML5 Canvas export, Build Ship-Readiness Audits (`build_audit`), **built-in native MIT `rocko_3d` &amp; `rocko_trailer` engines**, and optional 1-click install/run support for Godot 4 and standard JS engine packs stored strictly off `C:`.

## What it provides

- Project and scene templates for 2D platformer (`phaser_2d`), top-down arena (`godot_bridge`), physics sandbox (`playcanvas_3d`), 3D explorer (`threejs_3d`), and **`rocko_3d`** (built-in native MIT WebGL2 Cook-Torrance PBR 3D runtime). Legacy saved projects automatically migrate cleanly to `rocko_3d`.
- Revision-checked scene edits (`scene_edit`) and SHA-256-checked script writes (`script_write`).
- Project asset tray (`asset_import`) for contained local GLB/OBJ/WAV/MIDI/PNG/JPEG files and procedural sprite/material metadata.
- Deterministic PixelFX-style particle parameters and retro PCM WAV sound effects (`fx_synth`).
- Headless scene/script invariant checks, Build Ship-Readiness Audits (`0–100` score &amp; checklist for missing relative assets, oversized textures/audio, external CDN leaks, CSP compliance, mobile touch/keyboard input, and entity/scene frame budgets), and generated Playwright verification specs (`playtest_plan`, `preflight`, `build_audit`).
- Self-contained portable HTML5 Canvas export (`export_html5`) with `index.html`, `assets-manifest.json`, and SHA-256 `receipt.json`.
- **Built-in Native MIT Engines (Ready Immediately, Zero Downloads):**
  - **`rocko_3d`:** Self-contained strict-CSP, zero-CDN WebGL2 Cook-Torrance GGX PBR 3D game runtime &amp; project exporter (`index.html`, `styles.css`, `main.mjs`, `scene-manifest.json`, zero-Node `serve.py`) with automatic Canvas2D shaded fallback.
  - **`rocko_trailer`:** Deterministic pure-Python gameplay trailer &amp; promo card renderer generating PNG frames and a 2x2 `storyboard.png` contact sheet from active scene metadata, with optional system `ffmpeg` MP4/WebM encoding.
- **Optional Industry-Standard Engine Bridges &amp; JS Packs (`bridge_install`, `bridge_remove`, `bridge_run`, `bridge_status`, `bridge_sync_plan`):**
  - **Godot 4 ([godotengine/godot](https://github.com/godotengine/godot), `MIT`):** Opt-in `bridge_install(target="godot", accept_license=True)` downloads the Linux x86_64 release into `data/runtime/godot/`, verifies SHA-256 or `SHA512-SUMS.txt` strictly (failing closed if missing), extracts `bin/godot4`, verifies `--version`, and writes `install.json`. Live `bridge_run(project_id=..., target="godot", action="export_and_verify")` writes `project.godot`, `main.tscn`, and `main.gd` and runs headless verification.
  - **JS Engine Packs (`three`, `playcanvas`, `phaser`, `rapier` → `@dimforge/rapier3d-compat`, or `"all"`):** Opt-in `bridge_install(target="js_pack", package_name=..., accept_license=True)` works with native Linux `npm` or pure-Python SRI SHA-512 verified `registry.npmjs.org` tarballs (zero Node.js required), strictly off `C:`.
  - **Read-only external probes &amp; sync plans:** `bridge_status` and `runtime_status` never download or modify files; `bridge_sync_plan` returns non-destructive starter files or manual scene handoff plans for `rocko_3d`, `rocko_trailer`, Godot 4, Unity MCP, and Unreal EngineWire MCP.
- Co-drive lock, cursor, active-scene, playtest-log state (`game_session_state`), and persistent `app_state.state_revision` updates for focus-safe live Canvas refresh.

## Install and run

This app targets the Agent Rocko app host and Python 3.14.7 using only the Python standard library (`requirements: []`). Open `ui/index.html` in the host Canvas and use the app bridge to call the 18 tools listed in `rocko-app.json`. The UI runs in the host's opaque-origin iframe with strict CSP and zero external CDN URLs.

For a local source checkout, run both the Python and Node test suites from the repository root:

```sh
python3 -W error::ResourceWarning -m unittest discover -s tests -v
node --test tests/ui.test.mjs
```

## Safe project workflow

1. Call `runtime_status` and `project_list` to inspect health, templates, shared runtimes, and bridge readiness.
2. Create a project with `project_create`, choosing a template and a unique project ID. Keep any project root under `/var/lib/agent-rocko` or `/mnt/e`.
3. Read the current document and revision with `project_get` before editing.
4. Apply `scene_edit`, `script_write`, and `asset_import` using the current `expected_revision` or `expected_sha256`. On a `409` conflict, read the project again and reconcile the edit.
5. Use `playtest_plan`, `preflight`, and `build_audit` to inspect scenes, scripts, assets, licensing, CSP/CDN hygiene, input readiness, frame budgets, and export readiness.
6. Export a portable bundle with `export_html5`, run built-in `rocko_3d` / `rocko_trailer` via `bridge_run`, or install optional Godot 4 / JS packs via `bridge_install`.

Mutating tools reject requests in a `read_only` context. Local paths are checked for containment, `C:` prohibition, restricted components, and symlink traversal.

## Tool surface (18 Tools)

The manifest (`rocko-app.json`) is authoritative for exact argument schemas:

- **Projects &amp; Scenes:** `project_list`, `project_create`, `project_get`, `scene_edit`
- **Scripts &amp; Assets:** `script_write`, `asset_import`
- **Effects, Audit &amp; QA:** `fx_synth`, `playtest_plan`, `preflight`, `build_audit`
- **Export &amp; Managed Bridges:** `export_html5`, `bridge_status`, `bridge_sync_plan`, `bridge_install`, `bridge_remove`, `bridge_run`
- **Collaboration &amp; Health:** `game_session_state`, `runtime_status`

---

## Part of the Agent Rocko Ecosystem

This app is built for [**Agent Rocko**](https://github.com/aivrar/AgentRocko) — an open-source, MIT-licensed local-first multi-agent AI desktop workspace for Windows and Linux. Browse all 22 official apps in [**Rocko App Manager**](https://github.com/aivrar/rocko-app-manager) or install directly from **Apps → Discover** (`topic:agent-rocko-app`) and **Work → Role Packs** (`topic:agent-rocko-skill`).

## License

MIT — see [LICENSE](LICENSE).
