# Changelog

All notable changes to Rocko Game Studio are documented in this file.

## v0.4.0

- Replaced external third-party indie renderer and engine dependencies with 100% built-in MIT native Rocko engines:
  - Added **`rocko_3d`**: built-in native MIT WebGL2 Cook-Torrance GGX PBR 3D game runtime and portable strict-CSP workspace exporter with Canvas2D shaded fallback (replaces `raysynapse` / `raysynapse_3d` and `gelatin_3d`).
  - Added **`rocko_trailer`**: built-in native MIT gameplay trailer and promo storyboard renderer producing deterministic PNG frames, a 2x2 `storyboard.png` contact sheet, and optional FFmpeg MP4/WebM encoding (replaces `raea`).
- Kept industry-standard optional bridges and JS packs: **Godot 4** (`godotengine/godot`, MIT), external editor probing (`material_maker`, `unity_mcp`, `unreal_mcp`), and standard JS engine packs (`three`, `playcanvas`, `phaser`, `rapier`).
- Removed indie JS packs (`gelatin`, `rigby2d`) from install catalogs and UI.
- Added safe migration aliases: legacy saved projects using `raysynapse_3d` or `gelatin_3d` auto-migrate cleanly to `rocko_3d` (`migrated_from`); legacy `bridge_run` / `bridge_sync_plan` calls for `raea` and `raysynapse` route cleanly to `rocko_trailer` and `rocko_3d`; `bridge_install` rejects removed indie repos with `410 deprecated_backend` and zero network calls; `bridge_remove` still safely cleans up leftover legacy runtime directories on disk.
- Added persistent `app_state.state_revision` increments on every mutating, export, and bridge operation so Agent Rocko's Canvas host automatically emits `host.state.changed`.
- Upgraded UI `onState` live-sync with `state_revision` deduplication and active edit-focus preservation (`isUserEditingControl()` + `focusout` flush).
- Centralized Linux/WSL2 `POSIX_FADV_DONTNEED` page-cache eviction (`storage.evict_page_cache`) across downloads, SHA-256 hashing, and archive extraction.
- Added `tests/ui.test.mjs` covering manifest cap, strict CSP, JS syntax, `onState` live-sync contract, and `rocko_3d` runtime contract.
- Fixed all `ruff` lint errors (`0` errors across `src` and `tests`).

## v0.3.6

- Previous release with Build Ship-Readiness Audits (`build_audit`), HTML5 portable Canvas export, SQLite WAL persistence, and optional bridge installers.
