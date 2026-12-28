# Co-driving Rocko Game Studio

Use this guide when an orchestrator or worker is asked to inspect or modify a project through Rocko Game Studio v0.2.1. The tool schemas in `rocko-app.json` define the exact accepted fields.

## Start with a read

Call `runtime_status`, then `project_list`. Use `project_get` to load the target project's complete current state before proposing edits. Record its `revision`, active scene, script hashes, and asset IDs. If there is no project, use `project_create` with a clear name, a unique `project_id`, and one of the supported templates (`phaser_2d`, `threejs_3d`, `playcanvas_3d`, `godot_bridge`, or `gelatin_3d`).

`gelatin_3d` is a 3D explorer starter named for Gelatin, Ian Cadle's MIT-licensed, zero-dependency WebGPU/WebGL2/WASM 3D engine for AI agents. Use Studio's headless playtest and portable Canvas HTML5 export for this template. [IanCadle/Gelatin](https://github.com/IanCadle/Gelatin)

## Make bounded changes

- Send scene and entity changes through `scene_edit`, including the revision you read as `expected_revision`.
- Send script changes through `script_write`, preserving the current script SHA-256 as `expected_sha256` when replacing an existing script.
- Add supported contained files or procedural metadata through `asset_import`. Give imported assets a useful name and declared license.
- Keep paths under `/var/lib/agent-rocko` or `/mnt/e`. Avoid hidden components, `.git`, secrets, credentials, symlink escapes, and unsupported file formats.
- In read-only contexts, limit work to inspection tools. Mutating tools must reject the operation.

Every successful project mutation advances the revision. A `409` means the state changed after it was read: fetch the project, compare the intended change with current content, and construct a fresh update. Never overwrite a newer revision with a stale full-document copy.

## Validate and hand off

Run `playtest_plan` after scene or script edits. Review reported invariant failures and any generated Playwright script; generating a script does not itself run a browser test. Run `preflight` before export and resolve missing assets, undeclared licenses, size limits, or invalid structure. Use `fx_synth` for deterministic effect parameters and WAV output.

Call `export_html5` only with a valid project and a contained output directory. Review the bundle manifest and SHA-256 receipt. `bridge_status` only probes what is locally present; it must not install or download anything. `bridge_sync_plan` returns starter content or a sanitized plan for review. Treat it as a proposal, not an automatic sync operation.

For an optional `raea` handoff, check `bridge_status` or `runtime_status`, then call `bridge_sync_plan` with `target="raea"` to review steps and scene mappings. Studio uses a read-only `shutil.which("raea")` PATH check and bundles zero FSL code. The bridge reports `FSL-1.1-ALv2 (converts to Apache-2.0 after 2 years) — user-installed external React/TS + Rust/Bevy GPU runtime` for the target. [shinyobjectz/raea](https://github.com/shinyobjectz/raea)

For shared editing, use `game_session_state` to read session state, acquire a lock with an actor identity before coordinated scene changes, and release it when done. Keep cursor and playtest log entries concise. Report the project ID, resulting revision, validation findings, and export receipt to the coordinating agent.

## Boundaries

Do not claim that an external engine or Playwright ran unless it actually ran and produced evidence. Do not write outside the app's permitted roots, bypass revision or hash checks, install dependencies, or place secrets in assets. Use the manifest as the source of truth when this guide and a tool schema differ.
