"""Portable Canvas bundles and local engine readiness and handoff plans."""

import base64
import errno
import html
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path

from .bridges import (
    RAEA_LICENSE,
    RAEA_REPO as RAEA_SOURCE,
    RAYSYNAPSE_LICENSE,
    RAYSYNAPSE_REPO as RAYSYNAPSE_SOURCE,
    _resolve_raea_binary,
    _resolve_raysynapse_sdk,
    generate_godot_files,
    generate_raysynapse_files,
    probe_bridges_and_packs,
)
from .engine import script_issue, xyz
from .storage import (
    APP_ROOT,
    BUNDLE_ASSET_BYTES,
    StudioError,
    asset_bytes,
    contained_path,
    digest,
    directory,
    json_text,
    read_regular,
)

COMMANDS = {
    "godot": ("godot4", "godot", "godot-mono"),
    "material_maker": ("material-maker", "material_maker"),
    "unity_mcp": ("unity-mcp", "unity_mcp"),
    "unreal_mcp": ("unreal-enginewire-mcp", "unreal-mcp", "enginewire"),
    "raea": ("raea",),
}
PACKAGES = {
    "three": ("three",), "playcanvas": ("playcanvas",), "phaser": ("phaser",),
    "rapier": ("@dimforge/rapier3d-compat", "@dimforge/rapier2d-compat", "@dimforge/rapier3d", "rapier"),
    "rigby2d": ("rigby2d",),
    "gelatin": ("gelatin",),
}


def bridge_status(root, data_dir=None):
    effective_data_dir = Path(data_dir) if data_dir is not None else (APP_ROOT / "data")
    return probe_bridges_and_packs(effective_data_dir, root, which_fn=shutil.which)


def bridge_plan(project, target, output_dir, data_dir=None):
    if target not in {"godot", "unity", "unreal", "unity_mcp", "unreal_mcp", "raea", "raysynapse"}:
        raise StudioError(400, "invalid_argument", "Choose Godot, Unity, Unreal, Raea, or RaySynapse.")
    engine = target.removesuffix("_mcp")
    plan = {"target": target, "engine": engine, "project_id": project["project_id"], "revision": project["revision"],
            "output_dir": str(output_dir) if output_dir else None, "files": {}, "steps": []}
    if engine == "godot":
        plan["files"] = generate_godot_files(project)
        plan["steps"] = [
            "Review the starter files.",
            "Install Godot 4 via bridge_install(target='godot') and run bridge_run(target='godot', action='export_and_verify'), or copy the files into a Godot 4 project.",
        ]
    elif engine == "raysynapse":
        effective_data_dir = Path(data_dir) if data_dir is not None else (APP_ROOT / "data")
        rs_info = _resolve_raysynapse_sdk(effective_data_dir)
        plan["files"] = generate_raysynapse_files(project)
        plan.update(
            ready=rs_info is not None,
            path=rs_info["path"] if rs_info else None,
            version=rs_info["version"] if rs_info else None,
            source=RAYSYNAPSE_SOURCE,
            license=RAYSYNAPSE_LICENSE,
            bundled=False,
        )
        plan["steps"] = [
            "Install the shared RaySynapse WebGPU SDK via bridge_install(target='raysynapse', accept_license=True).",
            "Run bridge_run(project_id=..., target='raysynapse', action='export_project') to generate a self-contained WebGPU workspace.",
            "Serve locally with python3 serve.py 8080 and open http://127.0.0.1:8080/ in a WebGPU browser.",
        ]
    else:
        if engine == "raea":
            effective_data_dir = Path(data_dir) if data_dir is not None else (APP_ROOT / "data")
            raea_info = _resolve_raea_binary(effective_data_dir, which_fn=shutil.which)
            command = raea_info["path"] if raea_info else None
            plan.update(
                ready=raea_info is not None,
                command=command,
                path=command,
                version=raea_info["version"] if raea_info else None,
                source=RAEA_SOURCE,
                license=RAEA_LICENSE,
                bundled=False,
            )
            plan["steps"] = [
                "Review the FSL-1.1-ALv2 license terms.",
                "Install the shared raea runtime via bridge_install(target='raea', accept_license=True) or ensure raea is on PATH.",
                "Run bridge_run(project_id=..., target='raea', action='export_and_render') to generate edit.tsx and render out.mp4.",
            ]
        else:
            plan["steps"] = ["Confirm local MCP readiness.", "Create a new target project.", "Review and map scene entities before import."]
        plan["scenes"] = [
            {"id": scene["id"], "entities": [
                {"id": entity["id"], "position": xyz(entity.get("position", [0, 0]))}
                for entity in scene["entities"]
            ]}
            for scene in project["scenes"]
        ]
    return plan


PLAYWRIGHT_SCRIPT = """import {test, expect} from '@playwright/test';
import {spawnSync} from 'node:child_process';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

test('exported game loads and accepts controls', async ({page}) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(pathToFileURL(resolve(process.env.ROCKO_GAME_HTML || 'index.html')).href);
  const scripts = JSON.parse(await page.locator('#game-data').textContent()).project.scripts;
  for (const script of scripts.filter(item => item.language === 'javascript')) {
    const checked = spawnSync(process.execPath, ['--input-type=module', '--check'],
      {input: script.content, encoding: 'utf8', timeout: 5000});
    expect(checked.status, script.path + '\\n' + checked.stderr).toBe(0);
  }
  const canvas = page.locator('canvas');
  await expect(canvas).toBeVisible();
  await page.getByRole('button', {name: 'Pause'}).click();
  const start = Number(await canvas.getAttribute('data-frame'));
  await page.getByRole('button', {name: 'Step'}).click();
  await expect(canvas).toHaveAttribute('data-frame', String(start + 1));
  await page.getByRole('button', {name: 'Restart'}).click();
  await expect(canvas).toHaveAttribute('data-frame', '0');
  expect(errors).toEqual([]);
});
"""

CANVAS_RUNTIME = """
'use strict';
const bundle = JSON.parse(document.querySelector('#game-data').textContent);
const project = bundle.project;
const canvas = document.querySelector('canvas');
const ctx = canvas.getContext('2d');
const scenePicker = document.querySelector('select');
const status = document.querySelector('#status');
const playButton = document.querySelector('#play');
const keys = new Set();
const clamp = (n, a, b) => Math.min(b, Math.max(a, n));
const vector = (v, fallback = [0, 0, 0]) => {
  if (Array.isArray(v)) return [v[0], v[1], v[2] ?? fallback[2]];
  if (v && typeof v === 'object') return [v.x, v.y, v.z ?? fallback[2]];
  return [...fallback];
};
const sprites = new Map();
const behaviors = new Map(bundle.behaviors.map(item => [item.id, item.behavior]));
const materials = new Map();
for (const asset of bundle.assets) {
  if (asset.kind === 'sprite' && asset.data) {
    const sprite = new Image();
    sprite.src = 'data:' + asset.media_type + ';base64,' + asset.data;
    sprites.set(asset.id, sprite);
  }
  const tint = asset.procedural?.color || asset.procedural?.colors?.[0];
  if (typeof tint === 'string' && /^#[a-f0-9]{3}([a-f0-9]{3})?$/i.test(tint)) materials.set(asset.id, tint);
  if (asset.kind === 'audio' && asset.media_type === 'audio/wav' && asset.data) {
    const button = document.createElement('button');
    button.textContent = 'Play ' + asset.name;
    button.addEventListener('click', () => {
      const audio = new Audio('data:audio/wav;base64,' + asset.data);
      audio.play().catch(() => {});
    });
    document.querySelector('#audio').append(button);
  }
}
for (const scene of project.scenes) {
  const option = document.createElement('option');
  option.value = scene.id;
  option.textContent = scene.name;
  scenePicker.append(option);
}
scenePicker.value = project.active_scene;
let scene, entities, player, goal, frame, won, grounded;
let running = true;
const spatial = project.mode === '3d';
const platformer = project.gameplay === 'platformer';
function reset() {
  scene = project.scenes.find(item => item.id === scenePicker.value) || project.scenes[0];
  canvas.width = clamp(Math.round(scene.width), 1, 1200);
  canvas.height = clamp(Math.round(scene.height), 1, 800);
  entities = scene.entities.map(item => {
    const behavior = behaviors.get(item.script_id || item.script) || {};
    return {
      ...item, p: vector(item.position), v: vector(behavior.velocity || item.velocity),
      s: vector(item.size, [32, 32, 32]), spin: behavior.spin || 0, angle: 0
    };
  });
  player = entities.find(item => item.kind === 'player' || item.id === 'player');
  goal = entities.find(item => item.kind === 'goal' || item.id === 'goal');
  frame = 0;
  won = false;
  grounded = false;
  draw();
}
function tick() {
  frame += 1;
  const movement = (first, second) => Number(first.some(key => keys.has(key))) - Number(second.some(key => keys.has(key)));
  const dx = movement(['ArrowRight', 'KeyD'], ['ArrowLeft', 'KeyA']);
  const dy = movement(['ArrowDown', 'KeyS'], ['ArrowUp', 'KeyW']);
  const width = scene.width;
  const height = scene.height;
  for (const entity of entities) {
    const physics = entity.physics || {};
    const body = physics.body_type || physics.type;
    if (body === 'fixed' || body === 'static') continue;
    entity.angle += entity.spin / 60;
    if (entity === player) {
      entity.p[0] += dx * 3.8;
      if (spatial) entity.p[2] += dy * 4.3;
      else if (!platformer) entity.p[1] += dy * 3.8;
      else if (grounded && (keys.has('Space') || dy < 0)) {
        entity.v[1] = -410;
        grounded = false;
      }
    }
    const oldBottom = entity.p[1] + entity.s[1] / 2;
    if (platformer && (entity === player || body === 'dynamic')) entity.v[1] += 880 / 60;
    for (let axis = 0; axis < 3; axis++) entity.p[axis] += entity.v[axis] / 60;
    if (spatial) {
      for (const axis of [0, 2]) {
        if (Math.abs(entity.p[axis]) > 380 && body === 'dynamic') entity.v[axis] *= -(physics.restitution ?? 0.7);
        entity.p[axis] = clamp(entity.p[axis], -380, 380);
      }
      continue;
    }
    if (entity === player && platformer) grounded = false;
    if (platformer && entity.v[1] >= 0) {
      let floor = height;
      for (const solid of entities) {
        const fixed = solid.physics?.body_type || solid.physics?.type;
        const top = solid.p[1] - solid.s[1] / 2;
        if ((fixed === 'fixed' || fixed === 'static') && oldBottom <= top + 0.01 &&
            Math.abs(solid.p[0] - entity.p[0]) < (entity.s[0] + solid.s[0]) / 2) floor = Math.min(floor, top);
      }
      if (entity.p[1] + entity.s[1] / 2 >= floor) {
        entity.p[1] = floor - entity.s[1] / 2;
        entity.v[1] = 0;
        if (entity === player) grounded = true;
      }
    }
    entity.p[0] = clamp(entity.p[0], 0, width);
    entity.p[1] = clamp(entity.p[1], 0, height);
  }
  if (player && goal) {
    const axis = spatial ? 2 : 1;
    won ||= Math.hypot(player.p[0] - goal.p[0], player.p[axis] - goal.p[axis]) < (player.s[0] + goal.s[0]) / 2;
  }
}
function projectPoint(x, y, z) {
  const scale = 480 / Math.max(100, 640 + z);
  return [canvas.width / 2 + x * scale, canvas.height * 0.63 + (y + z * 0.39) * scale];
}
function polygon(points, fill, edge) {
  ctx.beginPath();
  points.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  if (fill) {
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
  }
  ctx.strokeStyle = edge;
  ctx.stroke();
}
function drawCube(entity) {
  const [x, y, z] = entity.p;
  const [w, h, d] = entity.s.map(n => n / 2);
  const point = (a, b, c) => projectPoint(x + a, y + b - h, z + c);
  const shade = materials.get(entity.asset_id) || entity.color || '#818cf8';
  polygon([point(-w, -h, -d), point(w, -h, -d), point(w, -h, d), point(-w, -h, d)], shade, '#e2e8f0');
  polygon([point(-w, -h, d), point(w, -h, d), point(w, h, d), point(-w, h, d)], shade, '#64748b');
  polygon([point(w, -h, -d), point(w, -h, d), point(w, h, d), point(w, h, -d)], shade, '#64748b');
}
function draw() {
  ctx.fillStyle = '#111827';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (spatial) {
    for (let i = -360; i <= 360; i += 40) {
      polygon([projectPoint(-380, 0, i), projectPoint(380, 0, i)], null, '#334155');
      polygon([projectPoint(i, 0, -380), projectPoint(i, 0, 380)], null, '#334155');
    }
    [...entities].sort((a, b) => b.p[2] - a.p[2]).forEach(drawCube);
  } else {
    ctx.save();
    ctx.scale(canvas.width / scene.width, canvas.height / scene.height);
    for (const entity of entities) {
      const [x, y] = entity.p;
      const [width, height] = entity.s;
      const sprite = sprites.get(entity.asset_id);
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(entity.angle);
      if (sprite?.complete && sprite.naturalWidth) ctx.drawImage(sprite, -width / 2, -height / 2, width, height);
      else {
        ctx.fillStyle = materials.get(entity.asset_id) || entity.color || '#818cf8';
        ctx.fillRect(-width / 2, -height / 2, width, height);
      }
      ctx.restore();
    }
    ctx.restore();
  }
  canvas.dataset.frame = String(frame);
  status.textContent = won ? 'Goal reached!' : '';
}
canvas.addEventListener('keydown', event => {
  if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Space', 'KeyW', 'KeyA', 'KeyS', 'KeyD'].includes(event.code)) {
    keys.add(event.code);
    event.preventDefault();
  }
});
window.addEventListener('keyup', event => keys.delete(event.code));
canvas.addEventListener('blur', () => keys.clear());
playButton.addEventListener('click', () => {
  running = !running;
  playButton.textContent = running ? 'Pause' : 'Play';
  if (running) canvas.focus();
});
document.querySelector('#step').addEventListener('click', () => { if (!running) { tick(); draw(); } });
document.querySelector('#restart').addEventListener('click', reset);
scenePicker.addEventListener('change', reset);
reset();
let last = null;
let accumulator = 0;
function animate(now) {
  if (last === null) last = now;
  if (running) {
    accumulator += Math.min(100, now - last);
    while (accumulator >= 1000 / 60) {
      tick();
      accumulator -= 1000 / 60;
    }
    draw();
  }
  last = now;
  requestAnimationFrame(animate);
}
requestAnimationFrame(animate);
"""


def collect_assets(project, *, include_data):
    records, issues = [], []
    total = 0
    for asset in sorted(project["assets"], key=lambda item: item["id"]):
        record = {key: value for key, value in asset.items() if key != "path"}
        if asset.get("path"):
            try:
                payload = asset_bytes(contained_path(asset["path"]))
                if digest(payload) != asset["sha256"]:
                    raise StudioError(409, "asset_changed", "Asset changed since import.")
                total += len(payload)
                if total > BUNDLE_ASSET_BYTES:
                    raise StudioError(413, "asset_budget", "Linked assets exceed the bundle size budget.")
                if include_data:
                    record["data"] = base64.b64encode(payload).decode("ascii")
            except StudioError as error:
                issues.append({"asset_id": asset["id"], "check": error.info["code"], "message": str(error)})
        records.append(record)
    return records, issues, total


def make_bundle(project, assets):
    display = {key: value for key, value in project.items() if key not in {"root", "assets", "scripts"}}
    behaviors = [
        {"id": script["id"], "behavior": json.loads(script["content"])}
        for script in project["scripts"] if script["language"] == "json" and script_issue(script) is None
    ]
    display["scripts"] = project["scripts"]
    data = json_text({"project": display, "assets": assets, "behaviors": behaviors}).replace("<", "\\u003c")
    title = html.escape(project["name"])
    runtime_hash = base64.b64encode(bytes.fromhex(digest(CANVAS_RUNTIME.encode()))).decode("ascii")
    html_text = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{runtime_hash}'; style-src 'unsafe-inline'; img-src data:; media-src data:; base-uri 'none'; form-action 'none'">
<title>{title}</title>
<style>body{{background:#0f172a;color:#f1f5f9;font:16px system-ui;margin:1rem auto;padding:0 1rem;max-width:75rem}}canvas{{display:block;width:100%;height:auto;background:#111827;border:1px solid #64748b}}button,select{{margin:.3rem;padding:.5rem}}</style>
</head><body><h1>{title}</h1>
<p>Focus the canvas. Move with arrow keys or WASD. Use Space to jump in platformer mode.</p>
<label>Scene <select></select></label><button id="play">Pause</button><button id="step">Step</button><button id="restart">Restart</button>
<canvas tabindex="0" aria-label="Game viewport"></canvas><p id="status" role="status"></p><div id="audio"></div>
<script id="game-data" type="application/json">{data}</script><script>{CANVAS_RUNTIME}</script>
</body></html>
"""
    manifest = {"project_id": project["project_id"], "revision": project["revision"],
                "assets": [{key: value for key, value in asset.items() if key != "data"} for asset in assets]}
    return {"index.html": html_text.encode(), "assets-manifest.json": (json_text(manifest) + "\n").encode()}


def write_bundle(output, files):
    """Publish a complete directory in one rename and allow byte-identical retries."""
    with directory(output.parent, create=True) as parent:
        if isinstance(parent, int):
            try:
                existing = os.stat(output.name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                if stat.S_ISLNK(existing.st_mode):
                    raise StudioError(400, "invalid_argument", "Export directory cannot be a link.")
            anchor = f"/proc/self/fd/{parent}"
            with tempfile.TemporaryDirectory(prefix=".game-studio-", dir=anchor) as stage:
                for name, payload in files.items():
                    (Path(stage) / name).write_bytes(payload)
                try:
                    os.rename(Path(stage).name, output.name, src_dir_fd=parent, dst_dir_fd=parent)
                except OSError as error:
                    if error.errno not in {errno.EEXIST, errno.ENOTEMPTY, errno.ENOTDIR, errno.EISDIR}:
                        raise
                    try:
                        existing = os.open(output.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                        try:
                            if set(os.listdir(existing)) == files.keys() and all(
                                read_regular(existing, name, len(payload)) == payload for name, payload in files.items()
                            ):
                                return
                        finally:
                            os.close(existing)
                    except (OSError, StudioError):
                        pass
                    raise StudioError(409, "output_exists", "Use an empty export directory or retry with identical content.") from None
            return

        target = Path(parent) / output.name
        try:
            existing = os.lstat(target)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if stat.S_ISLNK(existing.st_mode):
                raise StudioError(400, "invalid_argument", "Export directory cannot be a link.")
            if not stat.S_ISDIR(existing.st_mode):
                raise StudioError(409, "output_exists", "Use an empty export directory or retry with identical content.")
        with tempfile.TemporaryDirectory(prefix=".game-studio-", dir=str(parent)) as stage:
            stage_path = Path(stage)
            for name, payload in files.items():
                (stage_path / name).write_bytes(payload)
            if existing is not None:
                entries = set(os.listdir(target))
                if not entries:
                    try:
                        os.rmdir(target)
                    except OSError:
                        raise StudioError(409, "output_exists", "Use an empty export directory or retry with identical content.") from None
                else:
                    try:
                        if entries == files.keys() and all(
                            read_regular(target, name, len(payload)) == payload for name, payload in files.items()
                        ):
                            return
                    except (OSError, StudioError):
                        pass
                    raise StudioError(409, "output_exists", "Use an empty export directory or retry with identical content.")
            try:
                os.rename(stage_path, target)
            except OSError as error:
                if error.errno not in {errno.EEXIST, errno.ENOTEMPTY, errno.ENOTDIR, errno.EISDIR, errno.EACCES}:
                    raise
                raise StudioError(409, "output_exists", "Use an empty export directory or retry with identical content.") from None


def export_project(project, output):
    assets, issues, _ = collect_assets(project, include_data=True)
    if issues:
        raise StudioError(409, "asset_unavailable", issues[0]["message"], asset_id=issues[0]["asset_id"])
    files = make_bundle(project, assets)
    receipt = {
        "project_id": project["project_id"], "revision": project["revision"],
        "files": [{"path": name, "sha256": digest(payload), "size_bytes": len(payload)}
                  for name, payload in sorted(files.items())],
    }
    files["receipt.json"] = (json_text(receipt) + "\n").encode()
    write_bundle(output, files)
    return {
        "revision": project["revision"], "output_dir": str(output), "index_path": str(output / "index.html"),
        "assets_manifest_path": str(output / "assets-manifest.json"), "receipt_path": str(output / "receipt.json"),
        "sha256": digest(files["index.html"]), "receipt": receipt,
    }
