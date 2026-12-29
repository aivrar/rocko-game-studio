<div align="center">
  <img src="docs/assets/hero.png" alt="Rocko Game Studio — Playable 2D and 3D Game Workbench for Agent Rocko" width="840" />

  <h1>Rocko Game Studio</h1>

  <p><strong>Co-driven 2D &amp; 3D game creation workbench for <a href="https://github.com/aivrar/AgentRocko">Agent Rocko</a>.</strong><br />
  Build, playtest, synthesize SFX/VFX, import rigged assets from <a href="https://github.com/aivrar/rocko-3d-studio">Rocko 3D Studio</a> &amp; audio from <a href="https://github.com/aivrar/rocko-daw">Rocko DAW</a>, export portable HTML5 &amp; RaySynapse WebGPU games, and 1-click install &amp; run Raea, Godot 4, RaySynapse, and JS engine packs.</p>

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

Rocko Game Studio `v0.3.3` is a local, co-driven workbench for editing and playtesting 2D and 3D game projects inside Agent Rocko's sandboxed Canvas. It provides an interactive 2D/3D viewport, 17 typed Python tools, isolated SQLite project persistence, deterministic PixelFX &amp; jsfxr-style effect generation, self-contained HTML5 Canvas export, and **real 1-click install, remove, and live execution** for optional Raea, Godot 4, RaySynapse WebGPU, and JS engine packs stored strictly off `C:`.

## What it provides

- Project and scene templates for 2D platformer (`phaser_2d`), top-down arena (`godot_bridge`), physics sandbox (`playcanvas_3d`), 3D explorer (`threejs_3d`), `gelatin_3d` (inspired by [IanCadle/Gelatin](https://github.com/IanCadle/Gelatin)), and `raysynapse_3d` (photometric WebGPU starter for [georgevibing/raysynapse](https://github.com/georgevibing/raysynapse)).
- Revision-checked scene edits (`scene_edit`) and SHA-256-checked script writes (`script_write`).
- Project asset tray (`asset_import`) for contained local GLB/OBJ/WAV/MIDI/PNG/JPEG files and procedural sprite/material metadata.
- Deterministic PixelFX-style particle parameters and retro PCM WAV sound effects (`fx_synth`).
- Headless scene/script invariant checks and generated Playwright verification specs (`playtest_plan`, `preflight`).
- Self-contained portable HTML5 Canvas export (`export_html5`) with `index.html`, `assets-manifest.json`, and SHA-256 `receipt.json`.
  - **Honest export scope:** `export_html5` outputs a portable single-page HTML5 Canvas bundle (usable offline or uploaded to itch.io). Rocko Game Studio does **not** compile PWA service workers or Electron/Tauri desktop `.exe` binaries.
- **1-Click Engine Bridges &amp; Packages (`bridge_install`, `bridge_remove`, `bridge_run`, `bridge_status`, `bridge_sync_plan`):**
  - **Shared runtime storage (off `C:`):** Portable shared runtimes resolve to `ROCKO_SHARED_RUNTIMES_DIR` or `<data_dir>/../../_shared_runtimes`, rejecting any `C:` drive paths (`/mnt/c`, `C:\`), `..` traversal, and symlinks. `raea` installed in Rocko Motion Studio or Rocko Game Studio is automatically shared by both with zero duplicate downloads.
  - **Raea ([shinyobjectz/raea](https://github.com/shinyobjectz/raea), `FSL-1.1-ALv2`):** Zero FSL code is bundled. Opt-in `bridge_install(target="raea", accept_license=True)` enforces explicit license confirmation, verifies SHA-256 strictly against the GitHub release `.sha256` asset, safely extracts `bin/raea`, companion shared libraries (`libraea_bundle.so`), and `share/` SDK files into `_shared_runtimes/raea/`, runs a `--version`/`--help` smoke check, and writes an atomic `install.json`. Live `bridge_run(project_id=..., target="raea", action="export_and_render")` writes a runnable `edit.tsx` scene workspace to `data/exports/<project_id>/raea/` and executes `raea render edit.tsx -o out.mp4` (plus optional `raea check`), returning real output path, size, SHA-256, exit code, and logs.
  - **Godot 4 ([godotengine/godot](https://github.com/godotengine/godot), `MIT`):** Opt-in `bridge_install(target="godot", accept_license=True)` downloads the latest Linux x86_64 `Godot_v*_linux.x86_64.zip` release into `data/runtime/godot/`, verifies SHA-256 or `SHA512-SUMS.txt` strictly (failing closed if no checksum asset matches), extracts `bin/godot4`, verifies `--version`, and writes `install.json`. Live `bridge_run(project_id=..., target="godot", action="export_and_verify")` writes `project.godot`, `main.tscn`, and `main.gd` to `data/exports/<project_id>/godot/` and executes `godot4 --headless --path <dir> --quit`.
  - **RaySynapse WebGPU 3D Engine ([georgevibing/raysynapse](https://github.com/georgevibing/raysynapse), `MIT`):** Opt-in `bridge_install(target="raysynapse", accept_license=True)` downloads the prebuilt ~5.1 MB `raysynapse-*-npm.tgz` WebGPU WASM SDK into shared `_shared_runtimes/raysynapse/sdk/` (strictly verified against upstream `SHA256SUMS.txt`, no C++ compiler or `npm` required). Live `bridge_run(project_id=..., target="raysynapse", action="export_project")` generates a lightweight (~12 KB) WebGPU 3D workspace (`index.html`, `main.mjs`, `scene-manifest.json`, zero-Node `serve.py`) that mounts the shared SDK directly with zero per-export byte duplication. Sibling Rocko 3D Studio installs the separate 2.4 MB WebGPU Model Viewer into `_shared_runtimes/raysynapse/viewer/` with zero overlap or duplication.
  - **JS Engine Packs (`three`, `playcanvas`, `phaser`, `rapier` → `@dimforge/rapier3d-compat`, `gelatin` → `@gelatin/engine`, `rigby2d` → `@rigby2d/pixi-js`, or `"all"`):** Opt-in `bridge_install(target="js_pack", package_name=..., accept_license=True)` works even with **zero Node.js / `npm` installed** via pure-Python SRI SHA-512 verified `registry.npmjs.org` tarballs (or native Linux `npm` when present, never relying on `/mnt/c/` interop), installing strictly off `C:` into `data/runtime/node_modules/`.
  - **Read-only external probes &amp; sync plans:** `bridge_status` and `runtime_status` never download or modify files; `bridge_sync_plan` returns non-destructive starter files or manual scene handoff plans for Godot, Raea, Unity MCP, and Unreal EngineWire MCP.
- Co-drive lock, cursor, active-scene, and playtest-log state (`game_session_state`).

## Install and run

This app targets the Agent Rocko app host and Python 3.14.7 using only the Python standard library (`requirements: []`). Open `ui/index.html` in the host Canvas and use the app bridge to call the 17 tools listed in `rocko-app.json`. The UI runs in the host's opaque-origin iframe with strict CSP and zero external CDN URLs.

For a local source checkout, run the pure-stdlib test suite from the repository root:

```sh
python3 -m unittest discover -s tests -v
```

## Safe project workflow

1. Call `runtime_status` and `project_list` to inspect health, templates, shared runtimes, and bridge readiness.
2. Create a project with `project_create`, choosing a template and a unique project ID. Keep any project root under `/var/lib/agent-rocko` or `/mnt/e`.
3. Read the current document and revision with `project_get` before editing.
4. Apply `scene_edit`, `script_write`, and `asset_import` using the current `expected_revision` or `expected_sha256`. On a `409` conflict, read the project again and reconcile the edit.
5. Use `playtest_plan` and `preflight` to inspect scenes, scripts, assets, licensing, and export readiness.
6. Export a portable web bundle with `export_html5`, or install and run an optional runtime via `bridge_install` and `bridge_run` (or use the **Bridges** tab's 1-Click Install &amp; Run controls with the license confirmation checkbox).

Mutating tools (`project_create`, `scene_edit`, `script_write`, `asset_import`, `export_html5`, `bridge_install`, `bridge_remove`, `bridge_run`, and write actions on `game_session_state`) reject requests in a `read_only` context. Local paths are checked for containment, `C:` prohibition, restricted components, and symlink traversal.

## Tool surface (17 Tools)

The manifest (`rocko-app.json`) is authoritative for exact argument schemas:

- **Projects &amp; Scenes:** `project_list`, `project_create`, `project_get`, `scene_edit`
- **Scripts &amp; Assets:** `script_write`, `asset_import`
- **Effects &amp; QA:** `fx_synth`, `playtest_plan`, `preflight`
- **Export &amp; Managed Bridges:** `export_html5`, `bridge_status`, `bridge_sync_plan`, `bridge_install`, `bridge_remove`, `bridge_run`
- **Collaboration &amp; Health:** `game_session_state`, `runtime_status`

## Part of the Agent Rocko Ecosystem

This app is built for [**Agent Rocko**](https://github.com/aivrar/AgentRocko) — an open-source, MIT-licensed local-first multi-agent AI desktop workspace for Windows and Linux. Install any official app directly from **Apps → Discover** inside Agent Rocko or browse [`topic:agent-rocko-app`](https://github.com/topics/agent-rocko-app).

### Official MIT Rocko Apps (11 Apps)

| Project | Version | What It Does | Links |
| --- | --- | --- | --- |
| [**Agent Rocko**](https://github.com/aivrar/AgentRocko) | **Core Hub** | Local-first multi-agent AI desktop workspace (Windows &amp; Linux), Canvas apps, Role/Skill Packs &amp; GPU creative studios | [Website](https://agentrocko.com/) · [Wiki](https://github.com/aivrar/AgentRocko/wiki) · [Windows `.exe`](https://github.com/aivrar/AgentRocko/releases/latest) |
| [**Rocko App Manager**](https://github.com/aivrar/rocko-app-manager) | `v1.2.1` | Starter hub &amp; visual App Builder — pin apps, wrap GitHub repos, design `rocko-app.json` blueprints | [Wiki](https://github.com/aivrar/rocko-app-manager/wiki) · [Releases](https://github.com/aivrar/rocko-app-manager/releases) |
| [**Rocko DAW**](https://github.com/aivrar/rocko-daw) | `v0.3.2` | AI-native multi-track DAW — Web Audio synth, piano roll, per-track FX rack, deterministic 44.1 kHz game SFX WAVs, MIDI, FluidSynth &amp; ACE-Step 1.5 | [Wiki](https://github.com/aivrar/rocko-daw/wiki) · [Releases](https://github.com/aivrar/rocko-daw/releases) |
| [**Rocko 3D Studio**](https://github.com/aivrar/rocko-3d-studio) | `v0.4.1` | 3D Asset Factory — 18 backends (Ashen Engine, RaySynapse WebGPU Viewer, TRELLIS.2, TripoSR, UniRig, Hunyuan3D-2, HY-Motion, NeRFStudio), CPU procedural PBR modeling &amp; Canvas 3D preview | [Wiki](https://github.com/aivrar/rocko-3d-studio/wiki) · [Releases](https://github.com/aivrar/rocko-3d-studio/releases) |
| **Rocko Game Studio** *(this app)* | `v0.3.3` | Co-driven 2D &amp; 3D playable game workbench (Phaser/Three.js/PlayCanvas/Gelatin 3D/RaySynapse 3D/Rapier/Rigby2D/PixelFX/jsfxr), live Canvas playtest, portable HTML5 + RaySynapse WebGPU exports &amp; 1-click install/live run for Raea, Godot 4, RaySynapse &amp; JS packs | [Wiki](https://github.com/aivrar/rocko-game-studio/wiki) · [Releases](https://github.com/aivrar/rocko-game-studio/releases) |
| [**Rocko CAD Studio**](https://github.com/aivrar/rocko-cad-studio) | `v0.2.2` | Code-first parametric mechanical CAD &amp; 3D printing workbench in millimeters — 3D Canvas preview, printability checks, CadQuery scripts, opt-in OpenSCAD CLI bridge &amp; binary STL/OBJ export | [Wiki](https://github.com/aivrar/rocko-cad-studio/wiki) · [Releases](https://github.com/aivrar/rocko-cad-studio/releases) |
| [**Rocko Motion Studio**](https://github.com/aivrar/rocko-motion-studio) | `v0.2.2` | Code-first 60 FPS motion graphics, explainers &amp; launch video workbench — 7 shot recipes incl. Ashen Core 3D cinematic shot, beat-synced timeline, Brand Kits, `brag_from_repo`, external renderer handoffs &amp; VME export | [Wiki](https://github.com/aivrar/rocko-motion-studio/wiki) · [Releases](https://github.com/aivrar/rocko-motion-studio/releases) |
| [**Rocko Code IDE**](https://github.com/aivrar/rocko-code-ide) | `v0.1.1` | VS Code-inspired co-driven codebase workbench — live diffs, SHA-256 locking, local Git, diagnostics, bounded runner &amp; Stage 2 OpenVSCode status | [Wiki](https://github.com/aivrar/rocko-code-ide/wiki) · [Releases](https://github.com/aivrar/rocko-code-ide/releases) |
| [**Rocko LoRA Studio**](https://github.com/aivrar/rocko-lora-studio) | `v0.1.2` | Flux, Wan 2.1, and SDXL LoRA training studio wrapping `ostris/ai-toolkit` with captioning | [Wiki](https://github.com/aivrar/rocko-lora-studio/wiki) · [Releases](https://github.com/aivrar/rocko-lora-studio/releases) |
| [**Rocko Talking Studio**](https://github.com/aivrar/rocko-talking-studio) | `v0.2.2` | Audio-driven lip-sync &amp; portrait expression studio — MuseTalk lip-sync + LivePortrait expression/gaze/head-pose animation &amp; combined pipeline | [Wiki](https://github.com/aivrar/rocko-talking-studio/wiki) · [Releases](https://github.com/aivrar/rocko-talking-studio/releases) |
| [**Rocko Torrent**](https://github.com/aivrar/rocko-torrent) | `v0.1.3` | BitTorrent &amp; open-weight AI model downloader — PirateFace, NostrFace, magnets, optional seeding &amp; static GGUF safety scanning | [Wiki](https://github.com/aivrar/rocko-torrent/wiki) · [Releases](https://github.com/aivrar/rocko-torrent/releases) |
| [**Rocko Train Studio**](https://github.com/aivrar/rocko-train-studio) | `v0.2.2` | Full-spectrum local trainer — LLM QLoRA/GRPO, VLM, ACE-Step 1.5, TTS, Whisper, diffusion + AnyFlow preset &amp; pre-training GGUF safety checks | [Wiki](https://github.com/aivrar/rocko-train-studio/wiki) · [Releases](https://github.com/aivrar/rocko-train-studio/releases) |

### Official Curated MIT Skill Packs (6 Packs · `v2.0.0` · `74` Deep Skills, `140` Lessons · [`topic:agent-rocko-skill`](https://github.com/topics/agent-rocko-skill))

Install directly inside Agent Rocko via **Work → Role Packs → Discover &amp; Import → Search GitHub (Skill Packs)**:

| Skill Pack | Version | Included Craft | Links |
| --- | --- | --- | --- |
| [**Rocko GameDev Skills**](https://github.com/aivrar/rocko-gamedev-skills) | `v2.0.0` | 24 deep skills, 40 lessons — photoreal Three.js/WebGPU, every visual style, GPU/CPU speed &amp; compression, all engines, combat feel, procedural worlds, adaptive audio &amp; rollback netcode | [Wiki](https://github.com/aivrar/rocko-gamedev-skills/wiki) · [Release](https://github.com/aivrar/rocko-gamedev-skills/releases/latest) |
| [**Rocko 3D Blender Skills**](https://github.com/aivrar/rocko-3d-blender-skills) | `v2.0.0` | 12 deep skills, 24 lessons — metric GLB, UV/PBR cage baking, rigging/blendshapes, watertight LODs, bpy automation, Geometry Nodes, CAD decimation &amp; Blender MCP/Ashen handoff | [Wiki](https://github.com/aivrar/rocko-3d-blender-skills/wiki) · [Release](https://github.com/aivrar/rocko-3d-blender-skills/releases/latest) |
| [**Rocko Motion Video Skills**](https://github.com/aivrar/rocko-motion-video-skills) | `v2.0.0` | 10 deep skills, 20 lessons — damped beat-reactor envelopes, spring/easing choreography, 3D/Ashen shots, VME/FFmpeg bt709 rendering, -14 LUFS audio ducking &amp; shortform cuts | [Wiki](https://github.com/aivrar/rocko-motion-video-skills/wiki) · [Release](https://github.com/aivrar/rocko-motion-video-skills/releases/latest) |
| [**Rocko UI Craft Skills**](https://github.com/aivrar/rocko-ui-craft-skills) | `v2.0.0` | 10 deep skills, 20 lessons — OKLCH/WCAG/APCA color systems, fluid typography, concentric surfaces/shadows/icons, purposeful motion, UX copy/tokens &amp; zero-jank Canvas UI | [Wiki](https://github.com/aivrar/rocko-ui-craft-skills/wiki) · [Release](https://github.com/aivrar/rocko-ui-craft-skills/releases/latest) |
| [**Rocko Gemini Dev Skills**](https://github.com/aivrar/rocko-gemini-dev-skills) | `v2.0.0` | 10 deep skills, 20 lessons — context caching, multimodal verification, structured tool loops, thinking budgets, streaming retries, eval harnesses &amp; Search/Code grounding | [Wiki](https://github.com/aivrar/rocko-gemini-dev-skills/wiki) · [Release](https://github.com/aivrar/rocko-gemini-dev-skills/releases/latest) |
| [**Rocko Game Modding Skills**](https://github.com/aivrar/rocko-game-modding-skills) | `v2.0.0` | 8 deep skills, 16 lessons — sandbox isolation, Unreal/Unity/Godot/Bethesda loaders, DDS/BC7 normals, skeleton retargeting, audio banks, digest rollback &amp; VME showcases | [Wiki](https://github.com/aivrar/rocko-game-modding-skills/wiki) · [Release](https://github.com/aivrar/rocko-game-modding-skills/releases/latest) |

> **Explore more:** [agentrocko.com](https://agentrocko.com/) · [User Manual](https://agentrocko.com/manual/) · [All Projects](https://agentrocko.com/projects/) · [Rocko Apps Guide](https://github.com/aivrar/AgentRocko/wiki/Rocko-Apps) · [Role &amp; Skill Packs Guide](https://github.com/aivrar/AgentRocko/wiki/Role-and-Skill-Packs)

## License

Released under the MIT License. See [LICENSE](LICENSE).
