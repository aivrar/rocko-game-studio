"""Portable Canvas bundles and local engine readiness and handoff plans."""

import base64
import errno
import html
import json
import os
import re
import shutil
import stat
import tempfile
from html.parser import HTMLParser
from itertools import chain
from pathlib import Path
from urllib.parse import unquote

from .bridges import (
    LEGACY_TARGET_ALIASES,
    ROCKO_3D_LICENSE,
    ROCKO_TRAILER_LICENSE,
    _resolve_ffmpeg_binary,
    build_trailer_storyboard,
    generate_godot_files,
    generate_rocko_3d_files,
    probe_bridges_and_packs,
)
from .engine import LICENSE_MARKERS, inspect_project, script_issue, xyz
from .storage import (
    APP_ROOT,
    BUNDLE_ASSET_BYTES,
    PROJECT_BYTES,
    StudioError,
    assert_no_symlinks,
    asset_bytes,
    contained_path,
    digest,
    directory,
    invalid,
    is_link,
    json_text,
    read_regular,
)

COMMANDS = {
    "godot": ("godot4", "godot", "godot-mono"),
    "material_maker": ("material-maker", "material_maker"),
    "unity_mcp": ("unity-mcp", "unity_mcp"),
    "unreal_mcp": ("unreal-enginewire-mcp", "unreal-mcp", "enginewire"),
}
PACKAGES = {
    "three": ("three",),
    "playcanvas": ("playcanvas",),
    "phaser": ("phaser",),
    "rapier": ("@dimforge/rapier3d-compat", "@dimforge/rapier2d-compat", "@dimforge/rapier3d", "rapier"),
}


def bridge_status(root, data_dir=None):
    effective_data_dir = Path(data_dir) if data_dir is not None else (APP_ROOT / "data")
    return probe_bridges_and_packs(effective_data_dir, root, which_fn=shutil.which)


def _summarize_plan_files(files_map):
    """Return bounded file metadata (sizes + SHA-256 digests) instead of large source blobs."""
    summary = {}
    for name, content in sorted(files_map.items()):
        encoded = content.encode("utf-8") if isinstance(content, str) else content
        summary[name] = {
            "path": name,
            "size_bytes": len(encoded),
            "sha256": digest(encoded),
        }
    return summary


def _summarize_plan_scenes(project, limit=20):
    summaries = []
    for scene in project["scenes"][:10]:
        entities = scene.get("entities", [])
        summaries.append({
            "id": scene["id"],
            "entity_count": len(entities),
            "truncated": len(entities) > limit,
            "entities": [
                {"id": entity["id"], "position": xyz(entity.get("position", [0, 0]))}
                for entity in entities[:limit]
            ],
        })
    return summaries


def bridge_plan(project, target, output_dir, data_dir=None):
    valid_targets = {
        "godot", "unity", "unreal", "unity_mcp", "unreal_mcp",
        "rocko_3d", "rocko_trailer", "raea", "raysynapse",
    }
    if target not in valid_targets:
        raise StudioError(
            400, "invalid_argument", "Choose rocko_3d, rocko_trailer, godot, unity, or unreal."
        )
    migrated_from = None
    canonical = target
    if target in LEGACY_TARGET_ALIASES:
        migrated_from = target
        canonical = LEGACY_TARGET_ALIASES[target]
    engine = canonical.removesuffix("_mcp")
    plan = {
        "target": canonical,
        "engine": engine,
        "project_id": project["project_id"],
        "revision": project["revision"],
        "output_dir": str(output_dir) if output_dir else None,
        "files": {},
        "steps": [],
    }
    if migrated_from:
        plan["migrated_from"] = migrated_from
    if engine == "godot":
        plan["files"] = _summarize_plan_files(generate_godot_files(project))
        plan["scenes"] = _summarize_plan_scenes(project)
        plan["steps"] = [
            "Review the starter file manifest (run bridge_run target='godot' to materialize project files).",
            "Install Godot 4 via bridge_install(target='godot') and run bridge_run(target='godot', action='export_and_verify').",
        ]
    elif engine == "rocko_3d":
        plan["files"] = _summarize_plan_files(generate_rocko_3d_files(project))
        plan["scenes"] = _summarize_plan_scenes(project)
        plan.update(
            ready=True,
            path="builtin://rocko_3d",
            version="0.4.0",
            source="rocko-game-studio",
            license=ROCKO_3D_LICENSE,
            bundled=True,
        )
        plan["steps"] = [
            "Run bridge_run(project_id=..., target='rocko_3d', action='export_project') to write the full WebGL2 PBR workspace.",
            "Serve locally with python3 serve.py 8080 and open http://127.0.0.1:8080/ in any modern browser.",
        ]
    elif engine == "rocko_trailer":
        ffmpeg_path = _resolve_ffmpeg_binary(which_fn=shutil.which)
        plan.update(
            ready=True,
            command="ffmpeg" if ffmpeg_path else "stdlib_png_storyboard",
            path=ffmpeg_path or "builtin://rocko_trailer",
            version="0.4.0",
            source="rocko-game-studio",
            license=ROCKO_TRAILER_LICENSE,
            bundled=True,
            ffmpeg_ready=ffmpeg_path is not None,
            storyboard=build_trailer_storyboard(project),
        )
        plan["steps"] = [
            "Run bridge_run(project_id=..., target='rocko_trailer', action='export_and_render') to render deterministic PNG frames and storyboard.png (plus MP4/WebM when ffmpeg is installed).",
            "Optionally install ffmpeg for H.264 MP4 or VP9 WebM encoding.",
        ]
        plan["scenes"] = _summarize_plan_scenes(project)
    else:
        plan["steps"] = ["Confirm local MCP readiness.", "Create a new target project.", "Review and map scene entities before import."]
        plan["scenes"] = _summarize_plan_scenes(project)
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


_TEXTURE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga", ".ktx2", ".dds"})
_AUDIO_EXTS = frozenset({".wav", ".mp3", ".ogg", ".flac", ".m4a", ".mid", ".midi"})
_TEXT_SCAN_EXTS = frozenset({".html", ".htm", ".js", ".mjs", ".css", ".json"})
_MAX_AUDIT_FILES = 200
_MAX_AUDIT_TEXT_BYTES = 2 * 1024 * 1024
_MAX_AUDIT_INDEX_BYTES = BUNDLE_ASSET_BYTES * 4 // 3 + _MAX_AUDIT_TEXT_BYTES
_XML_NAMESPACES = (
    "http://www.w3.org/2000/svg",
    "http://www.w3.org/1999/xhtml",
    "http://www.w3.org/1999/xlink",
    "http://www.w3.org/XML/1998/namespace",
)
_CSS_URL_RE = re.compile(r"""url\(\s*["']?([^"')]+?)["']?\s*\)""", re.IGNORECASE)
_JS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'"]+?\s+from\s+)?|import\s*\(\s*)["'](\.{1,2}/[^"']+)["']"""
)
_JS_REL_ASSET_RE = re.compile(
    r"""["']((?:\./|\.\./|(?:assets|images|img|sprites|audio|sfx|music|models|textures|scripts)/)[^"'\s]+\.(?:png|jpe?g|webp|svg|wav|mp3|ogg|glb|obj|json|mjs|js|css))["']""",
    re.IGNORECASE,
)
_EXTERNAL_URL_RE = re.compile(r"""https?://[^\s"'<>)\]`]+""", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r"""@import\s*["']([^"']+)["']""", re.I)
_DATA_URI_MEDIA_RE = re.compile(
    r"""data:(image|audio)/([a-z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)""",
    re.IGNORECASE,
)
_UNSAFE_EVAL_RE = re.compile(r"""\beval\s*\(|\bnew\s+Function\b|\bdocument\.write\s*\(""")
_UNSAFE_HTML_RE = re.compile(r"""\.(?:innerHTML|outerHTML)\s*\+?=(?!=)""")
_NETWORK_JS_RE = re.compile(r"""\bfetch\s*\(|\bnew\s+XMLHttpRequest\b""")
_KEYBOARD_RE = re.compile(r"\b(?:on)?key(?:down|up)\b", re.I)
_TOUCH_RE = re.compile(r"\b(?:on)?(?:touch(?:start|move|end)|pointer(?:down|move|up))\b", re.I)


class _AuditHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.scripts = []
        self.styles = []
        self.game_data = None
        self.csp = ""
        self.viewport = self.handler = False
        self._script = None
        self._style = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in reversed(attrs)}
        self._style = tag == "style"
        if tag == "meta":
            if a.get("http-equiv", "").lower() == "content-security-policy":
                self.csp = a.get("content", "").strip()
            if a.get("name", "").lower() == "viewport" and a.get("content"):
                self.viewport = True
        if tag == "script":
            self._script = a
        if tag in ("script", "img", "audio", "video", "source", "iframe", "embed", "link"):
            ref = a.get("href" if tag == "link" else "src")
            if ref:
                self.refs.append(ref.strip())
        if "style" in a:
            self.styles.append(a["style"])
        for key in a:
            if re.fullmatch("on[a-z]+", key):
                self.handler = True
                self.scripts.append(key + " " + a[key])

    def handle_endtag(self, tag):
        self._style = False
        if tag == "script":
            self._script = None

    def handle_data(self, data):
        if self._script is not None:
            if self._script.get("id") == "game-data":
                self.game_data = data
            elif self._script.get("type", "").lower() != "application/json":
                self.scripts.append(data)
        elif self._style:
            self.styles.append(data)


_JS_REGEX_PREFIX_KW = frozenset({
    "return", "case", "throw", "in", "of", "typeof", "void",
    "delete", "else", "do", "yield", "await", "new",
})


def _script_code(text):
    """Strip JS // and /* */ comments while preserving quoted/template strings and regex literals."""
    out = []
    i = 0
    n = len(text)
    tpl_braces = []
    prev_sig = ""
    prev_word = ""

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        if ch == "/" and nxt == "/":
            out.append(" ")
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue

        if ch == "/" and nxt == "*":
            out.append(" ")
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i = i + 2 if i + 1 < n else n
            continue

        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                i += 1
                if c == "\\" and i < n:
                    out.append(text[i])
                    i += 1
                elif c == quote or c == "\n":
                    break
            prev_sig = quote
            prev_word = ""
            continue

        if ch == "`":
            out.append(ch)
            i += 1
            entered_expr = False
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    out.append(text[i : i + 2])
                    i += 2
                elif c == "`":
                    out.append(c)
                    i += 1
                    break
                elif c == "$" and i + 1 < n and text[i + 1] == "{":
                    out.append("${")
                    i += 2
                    tpl_braces.append(0)
                    prev_sig = "{"
                    prev_word = ""
                    entered_expr = True
                    break
                else:
                    out.append(c)
                    i += 1
            if not entered_expr:
                prev_sig = "`"
                prev_word = ""
            continue

        if ch == "}" and tpl_braces:
            if tpl_braces[-1] == 0:
                tpl_braces.pop()
                out.append(ch)
                i += 1
                entered_expr = False
                while i < n:
                    c = text[i]
                    if c == "\\" and i + 1 < n:
                        out.append(text[i : i + 2])
                        i += 2
                    elif c == "`":
                        out.append(c)
                        i += 1
                        break
                    elif c == "$" and i + 1 < n and text[i + 1] == "{":
                        out.append("${")
                        i += 2
                        tpl_braces.append(0)
                        prev_sig = "{"
                        prev_word = ""
                        entered_expr = True
                        break
                    else:
                        out.append(c)
                        i += 1
                if not entered_expr:
                    prev_sig = "`"
                    prev_word = ""
                continue
            tpl_braces[-1] -= 1
            out.append(ch)
            i += 1
            prev_sig = "}"
            prev_word = ""
            continue

        if ch == "{" and tpl_braces:
            tpl_braces[-1] += 1
            out.append(ch)
            i += 1
            prev_sig = "{"
            prev_word = ""
            continue

        if ch == "/" and (
            prev_sig in ("", "(", "[", "{", ",", ";", ":", "=", "!", "?", "&", "|", "^", "~", "+", "-", "*", "%", "<", ">")
            or prev_word in _JS_REGEX_PREFIX_KW
        ):
            out.append(ch)
            i += 1
            in_class = False
            while i < n:
                c = text[i]
                out.append(c)
                i += 1
                if c == "\\" and i < n:
                    out.append(text[i])
                    i += 1
                elif c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif (c == "/" and not in_class) or c == "\n":
                    break
            prev_sig = "/"
            prev_word = ""
            continue

        if ch.isalpha() or ch in ("_", "$"):
            start = i
            i += 1
            while i < n and (text[i].isalnum() or text[i] in ("_", "$")):
                i += 1
            word = text[start:i]
            out.append(word)
            prev_word = word
            prev_sig = word[-1]
            continue

        out.append(ch)
        if not ch.isspace():
            prev_sig = ch
            prev_word = ""
        i += 1

    return "".join(out)


def _is_ignored_ref(ref):
    low = ref.strip().lower()
    if not low or low.startswith(("#", "data:", "blob:", "javascript:", "mailto:", "about:")):
        return True
    if low.startswith(("http://", "https://", "//")):
        return True
    return False


def _is_xml_ns(url):
    return url in _XML_NAMESPACES


def _csp_directive_value(csp, directive):
    for part in csp.split(";"):
        tokens = part.strip().split()
        if tokens and tokens[0].lower() == directive.lower():
            return " ".join(tokens[1:])
    return ""


def _audit_file(root, parent, ref, *, receipt=False):
    # Reject drive, UNC and traversal paths before any filesystem lookup.
    name = ref if receipt else unquote(ref.split("#", 1)[0].split("?", 1)[0].strip())
    if not name or name.startswith("/") or any(c in name for c in ":\x00\\"):
        return None
    target = parent
    for part in name.split("/"):
        if part == "..":
            if target == root:
                return None
            target = target.parent
        elif part and part != ".":
            if os.name == "nt" and part.endswith((" ", ".")):
                return None
            target = target / part
    try:
        assert_no_symlinks(target)
        info = os.lstat(target)
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            return target
    except (OSError, StudioError, ValueError):
        pass
    return None


def _base64_size(data):
    compact = "".join(data.split())
    return len(compact.rstrip("=")) * 3 // 4


def audit_build(
    *,
    project=None,
    export_dir=None,
    max_texture_kb=1024,
    max_audio_kb=2048,
    max_entities_per_scene=120,
):
    """Audit a saved game project and/or exported HTML5 directory for ship readiness."""
    findings = []
    seen_finding_keys = set()

    def add_finding(category, severity, fid, title, detail, target, fix):
        key = (fid, str(target))
        if key in seen_finding_keys:
            return
        seen_finding_keys.add(key)
        findings.append({
            "id": fid,
            "category": category,
            "severity": severity,
            "title": title,
            "detail": detail[:240],
            "target": str(target)[:160],
            "fix": fix[:220],
        })

    metrics = {
        "scenes": 0,
        "entities": 0,
        "max_entities_in_scene": 0,
        "dynamic_bodies": 0,
        "rig_bones": 0,
        "vfx_emitters": 0,
        "files_scanned": 0,
        "textures_count": 0,
        "audio_count": 0,
        "total_bytes": 0,
        "largest_texture_kb": 0.0,
        "largest_audio_kb": 0.0,
        "external_url_count": 0,
        "missing_ref_count": 0,
        "csp_meta_present": False,
        "viewport_meta_present": False,
        "keyboard_ready": False,
        "touch_ready": False,
        "critical_count": 0,
        "warning_count": 0,
        "info_count": 0,
    }

    max_tex_bytes = max_texture_kb * 1024
    max_aud_bytes = max_audio_kb * 1024
    embedded_project = None
    export_path = None

    def _audit_project_structure(proj, source_label):
        report = inspect_project(proj, frames=0)
        for issue in report["issues"]:
            chk = issue.get("check", "scene")
            tgt = issue.get("entity_id") or issue.get("script_id") or issue.get("scene_id") or source_label
            if chk == "missing_reference":
                metrics["missing_ref_count"] += 1
                add_finding(
                    "assets", "critical", "missing_project_reference",
                    "Broken asset or script reference",
                    issue["message"], tgt,
                    "Import the missing asset/script or clear the stale reference on the entity.",
                )
            elif chk == "script_syntax":
                add_finding(
                    "csp_compliance", "critical", "invalid_script_syntax",
                    "Script syntax error",
                    issue["message"], tgt,
                    "Fix the syntax error via script_write and re-run playtest_plan.",
                )
            elif chk == "bounds":
                add_finding(
                    "frame_budget", "warning", "entity_out_of_bounds",
                    "Entity outside scene bounds",
                    issue["message"], tgt,
                    "Move the entity back inside scene width/height bounds.",
                )
            else:
                add_finding(
                    "frame_budget", "critical", f"project_{chk}",
                    f"Project structure issue ({chk})",
                    issue["message"], tgt,
                    "Repair the scene or entity definition via scene_edit.",
                )

        has_player = False
        for scene in proj.get("scenes", []):
            metrics["scenes"] += 1
            ents = scene.get("entities", [])
            ent_count = len(ents)
            metrics["entities"] += ent_count
            metrics["max_entities_in_scene"] = max(metrics["max_entities_in_scene"], ent_count)
            scene_id = scene.get("id", "main")
            width = scene.get("width", 800)
            height = scene.get("height", 450)
            if width * height > 1920 * 1080:
                add_finding(
                    "frame_budget", "warning", "oversized_viewport",
                    "Scene resolution exceeds 1080p fill budget",
                    f"Scene '{scene_id}' is {int(width)}x{int(height)} ({int(width * height)} px).",
                    scene_id,
                    "Keep logical canvas resolution <= 1920x1080 and scale via CSS for stable 60 FPS.",
                )
            if ent_count > max_entities_per_scene * 2:
                add_finding(
                    "frame_budget", "critical", "scene_entity_overload",
                    "Severe entity count overload",
                    f"Scene '{scene_id}' has {ent_count} entities (limit {max_entities_per_scene}).",
                    scene_id,
                    "Pool/cull off-screen entities or merge static geometry into fewer props.",
                )
            elif ent_count > max_entities_per_scene:
                add_finding(
                    "frame_budget", "warning", "scene_entity_budget",
                    "Entity count exceeds scene frame budget",
                    f"Scene '{scene_id}' has {ent_count} entities (budget {max_entities_per_scene}).",
                    scene_id,
                    "Batch static platforms/decor or split the level across multiple scenes.",
                )

            scene_dyn = 0
            scene_vfx = 0
            scene_bones = 0
            for ent in ents:
                if ent.get("kind") == "player" or ent.get("id") == "player":
                    has_player = True
                phys = ent.get("physics") or {}
                btype = phys.get("body_type", phys.get("type"))
                if btype == "dynamic":
                    scene_dyn += 1
                if ent.get("vfx") or ent.get("vfx_preset"):
                    scene_vfx += 1
                rig = ent.get("rig")
                if isinstance(rig, dict) and isinstance(rig.get("bones"), list):
                    scene_bones += len(rig["bones"])

            metrics["dynamic_bodies"] += scene_dyn
            metrics["vfx_emitters"] += scene_vfx
            metrics["rig_bones"] += scene_bones
            if scene_dyn > 40:
                add_finding(
                    "frame_budget", "warning", "high_dynamic_bodies",
                    "High dynamic physics body count",
                    f"Scene '{scene_id}' has {scene_dyn} dynamic bodies (recommended <= 40).",
                    scene_id,
                    "Convert non-moving obstacles to 'fixed'/'static' bodies to reduce collision cost.",
                )
            if scene_vfx > 20:
                add_finding(
                    "frame_budget", "warning", "high_vfx_emitters",
                    "Too many concurrent VFX emitters",
                    f"Scene '{scene_id}' attaches VFX presets to {scene_vfx} entities (recommended <= 20).",
                    scene_id,
                    "Trigger particle bursts on demand instead of keeping > 20 continuous emitters active.",
                )
            if scene_bones > 120:
                add_finding(
                    "frame_budget", "warning", "high_rig_bones",
                    "High skeletal bone count in scene",
                    f"Scene '{scene_id}' totals {scene_bones} rig bones (recommended <= 120).",
                    scene_id,
                    "Simplify background character rigs or disable off-screen bone updates.",
                )

        if not has_player:
            add_finding(
                "input_readiness", "warning", "missing_player_entity",
                "No controllable player entity found",
                "None of the scenes define an entity with kind='player' or id='player'.",
                source_label,
                "Add or mark a player entity so keyboard/touch controls bind automatically on export.",
            )

        # Audit project scripts for CSP, CDN leaks, input coverage, and relative asset refs
        script_has_kbd = False
        script_has_touch = False
        proj_root = None
        if proj is project and proj.get("root"):
            try:
                candidate = contained_path(proj["root"])
                assert_no_symlinks(candidate)
                proj_root = candidate
            except StudioError:
                proj_root = None
        for script in proj.get("scripts", []):
            sid = script.get("path") or script.get("id") or "script"
            src = _script_code(script.get("content") or "")
            if _KEYBOARD_RE.search(src):
                script_has_kbd = True
            if _TOUCH_RE.search(src):
                script_has_touch = True
            for match in _EXTERNAL_URL_RE.finditer(src):
                url = match.group(0)
                if not _is_xml_ns(url):
                    metrics["external_url_count"] += 1
                    add_finding(
                        "cdn_hygiene", "critical" if _NETWORK_JS_RE.search(src) else "warning",
                        "script_external_url",
                        "External URL referenced in game script",
                        f"Script '{sid}' references external URL '{url[:90]}'.",
                        sid,
                        "Bundle local assets via asset_import instead of loading remote URLs.",
                    )
                    break
            if script.get("language") == "javascript":
                if _UNSAFE_EVAL_RE.search(src):
                    add_finding(
                        "csp_compliance", "critical", "script_unsafe_eval",
                        "CSP-violating dynamic code sink in script",
                        f"Script '{sid}' uses eval(), new Function(), or document.write().",
                        sid,
                        "Replace dynamic code execution with static functions or JSON behavior configs.",
                    )
                if _UNSAFE_HTML_RE.search(src):
                    add_finding(
                        "csp_compliance", "warning", "script_innerhtml",
                        "Unsafe DOM HTML sink in script",
                        f"Script '{sid}' writes to innerHTML/outerHTML.",
                        sid,
                        "Use textContent and document.createElement() to prevent XSS and CSP issues.",
                    )
                if _NETWORK_JS_RE.search(src):
                    add_finding(
                        "cdn_hygiene", "warning", "script_network_call",
                        "Runtime network call in offline game script",
                        f"Script '{sid}' calls fetch() or XMLHttpRequest, which fails under connect-src 'none'.",
                        sid,
                        "Embed game data in project JSON/assets so the exported build works 100% offline.",
                    )
                if proj_root is not None and proj_root.is_dir():
                    for ref_match in _JS_REL_ASSET_RE.finditer(src):
                        ref_val = ref_match.group(1)
                        resolved = _audit_file(proj_root, proj_root, ref_val)
                        if resolved is None:
                            metrics["missing_ref_count"] += 1
                            add_finding(
                                "assets", "critical", "script_missing_rel_asset",
                                "Missing relative asset referenced by script",
                                f"Script '{sid}' references '{ref_val}', which was not found under project root.",
                                f"{sid}:{ref_val}",
                                "Create or import the missing file at the relative path or update the script.",
                            )

        if export_dir is None:
            metrics["keyboard_ready"] = has_player or script_has_kbd
            metrics["touch_ready"] = script_has_touch
            if not script_has_touch:
                add_finding(
                    "input_readiness", "info", "mobile_touch_recommended",
                    "Mobile touch/pointer controls not detected",
                    "Built-in export_html5 runtime binds keyboard (WASD/Arrows/Space), but no touch/pointer handlers were detected.",
                    source_label,
                    "Add pointerdown/touchstart controls or on-screen D-pad buttons if shipping to mobile web.",
                )

    # 1. Audit saved project (if provided)
    if project is not None:
        _audit_project_structure(project, project["project_id"])
        doc_bytes = len(json_text(project).encode("utf-8"))
        metrics["total_bytes"] += doc_bytes
        if doc_bytes > PROJECT_BYTES:
            add_finding(
                "file_budgets", "critical", "project_json_budget",
                "Project document exceeds storage budget",
                f"Project JSON is {doc_bytes} bytes (max {PROJECT_BYTES}).",
                project["project_id"],
                "Trim unused scenes/scripts or move large data into linked assets.",
            )
        _, asset_issues, linked_bytes = collect_assets(project, include_data=False)
        metrics["total_bytes"] += linked_bytes
        for a_issue in asset_issues:
            metrics["missing_ref_count"] += 1
            add_finding(
                "assets", "critical", f"asset_{a_issue.get('check', 'missing')}",
                "Linked asset missing or out of sync",
                a_issue["message"],
                a_issue.get("asset_id", project["project_id"]),
                "Re-import the asset via asset_import so its path and SHA-256 digest are current.",
            )
        for asset in project.get("assets", []):
            aid = asset.get("id", "asset")
            kind = asset.get("kind", "")
            size_b = int(asset.get("size_bytes", 0) or 0)
            if asset.get("license", "").upper() in LICENSE_MARKERS:
                add_finding(
                    "assets", "warning", "undeclared_asset_license",
                    "Asset license not declared",
                    f"Asset '{aid}' has license '{asset.get('license', 'NOASSERTION')}'.",
                    aid,
                    "Set an explicit SPDX license (e.g. MIT, CC0-1.0, CC-BY-4.0) before publishing.",
                )
            ext = Path(str(asset.get("path") or asset.get("name") or "")).suffix.lower()
            if kind == "sprite" or ext in _TEXTURE_EXTS:
                metrics["textures_count"] += 1
                kb = round(size_b / 1024.0, 1)
                metrics["largest_texture_kb"] = max(metrics["largest_texture_kb"], kb)
                if size_b > max_tex_bytes:
                    sev = "critical" if size_b > max_tex_bytes * 2 else "warning"
                    add_finding(
                        "file_budgets", sev, "oversized_texture",
                        "Oversized texture asset",
                        f"Texture '{aid}' is {kb} KiB (budget {max_texture_kb} KiB).",
                        aid,
                        "Resize texture dimensions or compress to WebP/optimized PNG.",
                    )
            elif kind == "audio" or ext in _AUDIO_EXTS:
                metrics["audio_count"] += 1
                kb = round(size_b / 1024.0, 1)
                metrics["largest_audio_kb"] = max(metrics["largest_audio_kb"], kb)
                if size_b > max_aud_bytes:
                    sev = "critical" if size_b > max_aud_bytes * 2 else "warning"
                    add_finding(
                        "file_budgets", sev, "oversized_audio",
                        "Oversized audio asset",
                        f"Audio '{aid}' is {kb} KiB (budget {max_audio_kb} KiB).",
                        aid,
                        "Lower sample rate (e.g. 22050 Hz mono) or compress background loops to OGG/MP3.",
                    )

    # 2. Audit exported HTML5 directory (if provided)
    if export_dir is not None:
        export_path = contained_path(export_dir)
        assert_no_symlinks(export_path)
        try:
            with directory(export_path):
                pass
        except FileNotFoundError:
            raise StudioError(404, "not_found", "Export directory does not exist.") from None
        except OSError:
            raise invalid("Export directory must be an accessible directory inside an allowed root.") from None

        index_file = _audit_file(export_path, export_path, "index.html")
        if not index_file:
            metrics["missing_ref_count"] += 1
            add_finding(
                "assets", "critical", "missing_index_html",
                "Missing index.html entrypoint",
                "Exported HTML5 folder does not contain an index.html file at its root.",
                str(export_path.name),
                "Run export_html5 or ensure index.html sits at the root of the release folder.",
            )

        kbd_ok = touch_ok = False
        file_count = 0
        for root_str, dirs, files in os.walk(export_path, followlinks=False):
            cur_dir = Path(root_str)
            safe_dirs = []
            for dname in sorted(dirs):
                dpath = cur_dir / dname
                try:
                    dinfo = os.lstat(dpath)
                except OSError:
                    continue
                if is_link(dinfo):
                    add_finding(
                        "assets", "critical", "symlink_in_export",
                        "Symbolic link inside export bundle",
                        f"Directory '{dpath.relative_to(export_path).as_posix()}' is a symlink.",
                        dpath.relative_to(export_path).as_posix(),
                        "Replace symlinks with real copied files before shipping.",
                    )
                    continue
                if not dname.startswith("."):
                    safe_dirs.append(dname)
            dirs[:] = safe_dirs

            for fname in sorted(files):
                if file_count >= _MAX_AUDIT_FILES:
                    add_finding("assets", "critical", "audit_incomplete", "File count exceeds scan limit",
                                "Only the first 200 files were inspected.", "export_dir", "Reduce the bundle file count.")
                    break
                fpath = cur_dir / fname
                rel = fpath.relative_to(export_path).as_posix()
                try:
                    finfo = os.lstat(fpath)
                except OSError:
                    continue
                if is_link(finfo) or not stat.S_ISREG(finfo.st_mode) or finfo.st_nlink != 1:
                    add_finding(
                        "assets", "critical", "symlink_in_export",
                        "Non-regular file or symlink in export",
                        f"Entry '{rel}' is not a regular file.",
                        rel,
                        "Remove symlinks and special files from the export folder.",
                    )
                    continue
                file_count += 1
                size_b = finfo.st_size
                metrics["files_scanned"] += 1
                metrics["total_bytes"] += size_b
                ext = fpath.suffix.lower()

                if ext in _TEXTURE_EXTS:
                    metrics["textures_count"] += 1
                    kb = round(size_b / 1024.0, 1)
                    metrics["largest_texture_kb"] = max(metrics["largest_texture_kb"], kb)
                    if size_b > max_tex_bytes:
                        sev = "critical" if size_b > max_tex_bytes * 2 else "warning"
                        add_finding(
                            "file_budgets", sev, "oversized_texture",
                            "Oversized texture file in export",
                            f"Texture '{rel}' is {kb} KiB (budget {max_texture_kb} KiB).",
                            rel,
                            "Downscale or compress texture to stay under the web texture budget.",
                        )
                elif ext in _AUDIO_EXTS:
                    metrics["audio_count"] += 1
                    kb = round(size_b / 1024.0, 1)
                    metrics["largest_audio_kb"] = max(metrics["largest_audio_kb"], kb)
                    if size_b > max_aud_bytes:
                        sev = "critical" if size_b > max_aud_bytes * 2 else "warning"
                        add_finding(
                            "file_budgets", sev, "oversized_audio",
                            "Oversized audio file in export",
                            f"Audio '{rel}' is {kb} KiB (budget {max_audio_kb} KiB).",
                            rel,
                            "Compress audio to OGG/MP3 or reduce PCM sample rate.",
                        )

                if ext not in _TEXT_SCAN_EXTS:
                    continue
                if size_b > _MAX_AUDIT_TEXT_BYTES:
                    add_finding(
                        "file_budgets", "warning", "oversized_bundle_text",
                        "Large HTML/JS bundle file",
                        f"File '{rel}' is {round(size_b / 1024.0, 1)} KiB (> 2048 KiB single-file budget).",
                        rel,
                        "Split large embedded base64 assets into external compressed files.",
                    )
                    if rel != "index.html" or size_b > _MAX_AUDIT_INDEX_BYTES:
                        add_finding("assets", "critical", "audit_incomplete", "File exceeds scan limit",
                                    "Audit could not inspect the entire bundle.", rel, "Split large files and retry.")
                        continue
                with directory(cur_dir) as parent:
                    text = read_regular(parent, fname, size_b).decode("utf-8", errors="replace")

                if rel == "receipt.json":
                    try:
                        rec = json.loads(text)
                        if not isinstance(rec, dict) or not isinstance(rec.get("files"), list) or len(rec["files"]) > _MAX_AUDIT_FILES:
                            raise ValueError
                        checked = {}
                        for entry in rec["files"]:
                            if not isinstance(entry, dict):
                                raise ValueError
                            rpath = entry.get("path")
                            if not isinstance(rpath, str):
                                raise ValueError
                            resolved = _audit_file(export_path, export_path, rpath, receipt=True)
                            if resolved is None:
                                metrics["missing_ref_count"] += 1
                                add_finding(
                                    "assets", "critical", "receipt_missing_file",
                                    "Receipt lists missing bundle file",
                                    f"receipt.json lists '{rpath}', which does not exist in export_dir.",
                                    rpath,
                                    "Re-export the bundle via export_html5 to regenerate a clean receipt.",
                                )
                            elif entry.get("sha256"):
                                if resolved not in checked:
                                    with directory(resolved.parent) as parent:
                                        checked[resolved] = digest(read_regular(parent, resolved.name, _MAX_AUDIT_INDEX_BYTES))
                                actual_sha = checked[resolved]
                                if actual_sha != entry["sha256"]:
                                    add_finding(
                                        "assets", "critical", "receipt_sha_mismatch",
                                        "Export file digest mismatch",
                                        f"File '{rpath}' SHA-256 does not match receipt.json.",
                                        rpath,
                                        "Re-export the bundle cleanly so files and receipt digests match.",
                                    )
                    except (ValueError, RecursionError, OSError, StudioError):
                        add_finding(
                            "assets", "warning", "invalid_receipt_json",
                            "Malformed receipt.json",
                            "receipt.json could not be parsed as valid JSON.",
                            "receipt.json",
                            "Re-export the HTML5 bundle via export_html5.",
                        )
                    continue

                if ext != ".json":
                    for dm in _DATA_URI_MEDIA_RE.finditer(text):
                        mtype, _, b64 = dm.groups()
                        est_bytes = _base64_size(b64)
                        kb = round(est_bytes / 1024.0, 1)
                        if mtype.lower() == "image":
                            metrics["textures_count"] += 1
                            metrics["largest_texture_kb"] = max(metrics["largest_texture_kb"], kb)
                            if est_bytes > max_tex_bytes:
                                add_finding(
                                    "file_budgets", "warning", "oversized_inline_texture",
                                    "Oversized inline data:image URI",
                                    f"Inline image in '{rel}' is ~{kb} KiB (budget {max_texture_kb} KiB).",
                                    rel,
                                    "Compress the inline image or move it to an optimized asset file.",
                                )
                        else:
                            metrics["audio_count"] += 1
                            metrics["largest_audio_kb"] = max(metrics["largest_audio_kb"], kb)
                            if est_bytes > max_aud_bytes:
                                add_finding(
                                    "file_budgets", "warning", "oversized_inline_audio",
                                    "Oversized inline data:audio URI",
                                    f"Inline audio in '{rel}' is ~{kb} KiB (budget {max_audio_kb} KiB).",
                                    rel,
                                    "Compress audio or reduce sample rate to stay within budget.",
                                )

                if ext in {".html", ".htm"}:
                    page = _AuditHTML()
                    try:
                        page.feed(text)
                        page.close()
                    except AssertionError:
                        raise invalid("Malformed HTML declaration.") from None
                    if page.game_data is not None:
                        try:
                            gd = json.loads(page.game_data)
                            if not isinstance(gd, dict) or not isinstance(gd.get("assets", []), list):
                                raise ValueError
                            if isinstance(gd.get("project"), dict):
                                embedded_project = {
                                    **gd["project"],
                                    "assets": gd["project"].get("assets", gd.get("assets", [])),
                                    "scripts": gd["project"].get("scripts", []),
                                    "scenes": gd["project"].get("scenes", []),
                                }
                            for emb_asset in gd.get("assets", []):
                                if not isinstance(emb_asset, dict):
                                    continue
                                b64 = emb_asset.get("data")
                                if isinstance(b64, str) and b64:
                                    est_bytes = _base64_size(b64)
                                    ekind = emb_asset.get("kind", "")
                                    ename = emb_asset.get("name") or emb_asset.get("id") or "embedded"
                                    if ekind == "sprite":
                                        metrics["textures_count"] += 1
                                        kb = round(est_bytes / 1024.0, 1)
                                        metrics["largest_texture_kb"] = max(metrics["largest_texture_kb"], kb)
                                        if est_bytes > max_tex_bytes:
                                            add_finding(
                                                "file_budgets", "warning", "oversized_embedded_texture",
                                                "Oversized embedded texture in bundle",
                                                f"Embedded sprite '{ename}' is ~{kb} KiB (budget {max_texture_kb} KiB).",
                                                ename,
                                                "Resize or compress the sprite before export.",
                                            )
                                    elif ekind == "audio":
                                        metrics["audio_count"] += 1
                                        kb = round(est_bytes / 1024.0, 1)
                                        metrics["largest_audio_kb"] = max(metrics["largest_audio_kb"], kb)
                                        if est_bytes > max_aud_bytes:
                                            add_finding(
                                                "file_budgets", "warning", "oversized_embedded_audio",
                                                "Oversized embedded audio in bundle",
                                                f"Embedded audio '{ename}' is ~{kb} KiB (budget {max_audio_kb} KiB).",
                                                ename,
                                                "Shorten or compress audio before embedding in index.html.",
                                            )
                        except (ValueError, TypeError, RecursionError):
                            add_finding("assets", "critical", "invalid_game_data", "Malformed game data",
                                        "Cannot parse embedded game data.", rel, "Re-export the bundle.")

                    clean_html = _script_code("\n".join(page.scripts))
                    if rel == "index.html":
                        if page.viewport:
                            metrics["viewport_meta_present"] = True
                        else:
                            add_finding(
                                "input_readiness", "warning", "missing_viewport_meta",
                                "Missing responsive viewport meta tag",
                                "index.html lacks <meta name='viewport' content='width=device-width,initial-scale=1'>.",
                                "index.html",
                                "Add a viewport meta tag so mobile browsers scale the canvas cleanly.",
                            )
                        if page.csp:
                            metrics["csp_meta_present"] = True
                            csp_val = page.csp
                            script_src = _csp_directive_value(csp_val, "script-src") or _csp_directive_value(csp_val, "default-src")
                            if "'unsafe-eval'" in csp_val.lower():
                                add_finding(
                                    "csp_compliance", "critical", "csp_unsafe_eval",
                                    "CSP allows 'unsafe-eval'",
                                    "Content-Security-Policy permits 'unsafe-eval'.",
                                    "index.html",
                                    "Remove 'unsafe-eval' from Content-Security-Policy.",
                                )
                            element_src = _csp_directive_value(csp_val, "script-src-elem") or script_src
                            attr_src = _csp_directive_value(csp_val, "script-src-attr") or script_src
                            if not script_src or any(
                                {"'unsafe-inline'", "*", "https:", "http:", "data:"}.intersection(src.lower().split())
                                for src in (element_src, attr_src)
                            ):
                                add_finding(
                                    "csp_compliance", "critical", "csp_weak_script_src",
                                    "Permissive CSP script-src directive",
                                    "CSP lacks a script restriction or allows broad script sources.",
                                    "index.html",
                                    "Use script-src 'self' or a SHA-256 hash instead of 'unsafe-inline' or '*'.",
                                )
                        else:
                            add_finding(
                                "csp_compliance", "critical", "missing_csp_meta",
                                "Missing Content-Security-Policy meta tag",
                                "index.html does not declare a Content-Security-Policy meta header.",
                                "index.html",
                                "Add a strict <meta http-equiv='Content-Security-Policy'> header restricting script-src and default-src.",
                            )

                    if page.handler:
                        add_finding(
                            "csp_compliance", "critical", "inline_event_handler",
                            "Inline HTML event handler violates strict CSP",
                            f"'{rel}' contains an inline on* event attribute (e.g. onclick=).",
                            rel,
                            "Move event wiring into addEventListener() inside an external or hash-pinned script.",
                        )
                    if _UNSAFE_EVAL_RE.search(clean_html):
                        add_finding(
                            "csp_compliance", "critical", "unsafe_eval_in_html",
                            "Unsafe eval/Function/document.write in HTML",
                            f"'{rel}' calls eval(), new Function(), or document.write().",
                            rel,
                            "Eliminate dynamic code evaluation for strict CSP compatibility.",
                        )
                    if _UNSAFE_HTML_RE.search(clean_html):
                        add_finding(
                            "csp_compliance", "warning", "innerhtml_in_html",
                            "innerHTML/outerHTML sink in HTML script",
                            f"'{rel}' assigns to innerHTML/outerHTML.",
                            rel,
                            "Use textContent and DOM creation helpers instead of innerHTML.",
                        )

                    for ref in page.refs:
                        if ref.lower().startswith(("http://", "https://", "//")):
                            if not _is_xml_ns(ref):
                                metrics["external_url_count"] += 1
                                add_finding(
                                    "cdn_hygiene", "critical", "cdn_leak_html",
                                    "External CDN asset leak in HTML",
                                    f"'{rel}' loads remote resource '{ref[:90]}'.",
                                    rel,
                                    "Vendor the asset locally inside the export folder for offline & sandbox reliability.",
                                )
                        elif not _is_ignored_ref(ref):
                            resolved = _audit_file(export_path, fpath.parent, ref)
                            if resolved is None:
                                metrics["missing_ref_count"] += 1
                                add_finding(
                                    "assets", "critical", "missing_relative_asset",
                                    "Missing relative asset in HTML",
                                    f"'{rel}' references missing file '{ref}'.",
                                    f"{rel} -> {ref}",
                                    "Include the referenced asset at the expected relative path or fix the path.",
                                )

                is_html = ext in {".html", ".htm"}
                if ext == ".css" or is_html:
                    css = "\n".join(page.styles) if is_html else text
                    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
                    for m in chain(_CSS_URL_RE.finditer(css), _CSS_IMPORT_RE.finditer(css)):
                        ref = m.group(1).strip()
                        if ref.lower().startswith(("http://", "https://", "//")):
                            metrics["external_url_count"] += 1
                            add_finding(
                                "cdn_hygiene", "critical", "cdn_leak_css",
                                "External CDN URL in CSS",
                                f"'{rel}' loads remote CSS asset '{ref[:90]}'.",
                                rel,
                                "Bundle fonts/images locally inside the export directory.",
                            )
                        elif not _is_ignored_ref(ref):
                            resolved = _audit_file(export_path, fpath.parent, ref)
                            if resolved is None:
                                metrics["missing_ref_count"] += 1
                                add_finding(
                                    "assets", "critical", "missing_css_asset",
                                    "Missing relative asset in CSS",
                                    f"'{rel}' url('{ref}') does not exist.",
                                    f"{rel} -> {ref}",
                                    "Copy the missing asset into the bundle or fix the relative CSS url().",
                                )

                if ext in {".js", ".mjs"}:
                    text = _script_code(text)
                    if _UNSAFE_EVAL_RE.search(text):
                        add_finding(
                            "csp_compliance", "critical", "unsafe_eval_in_js",
                            "Unsafe eval/Function/document.write in JS",
                            f"'{rel}' calls eval(), new Function(), or document.write().",
                            rel,
                            "Remove dynamic evaluation so the bundle runs under strict CSP.",
                        )
                    if _UNSAFE_HTML_RE.search(text):
                        add_finding(
                            "csp_compliance", "warning", "innerhtml_in_js",
                            "innerHTML/outerHTML usage in JS",
                            f"'{rel}' writes to innerHTML/outerHTML.",
                            rel,
                            "Switch to textContent and DOM element builders.",
                        )
                if ext in {".js", ".mjs"} or is_html:
                    js = clean_html if is_html else text
                    kbd_ok |= bool(_KEYBOARD_RE.search(js))
                    touch_ok |= bool(_TOUCH_RE.search(js))
                    for m in _EXTERNAL_URL_RE.finditer(js):
                        url = m.group(0)
                        if not _is_xml_ns(url):
                            metrics["external_url_count"] += 1
                            add_finding(
                                "cdn_hygiene", "critical", "cdn_leak_js",
                                "External URL leak in JavaScript",
                                f"'{rel}' references external URL '{url[:90]}'.",
                                rel,
                                "Vendor external scripts/data locally instead of fetching from remote hosts.",
                            )
                            break
                    import_refs = {m.group(1) for m in _JS_IMPORT_RE.finditer(js)}
                    asset_refs = {m.group(1) for m in _JS_REL_ASSET_RE.finditer(js)} - import_refs
                    for ref in sorted(import_refs):
                        if _is_ignored_ref(ref):
                            continue
                        resolved = _audit_file(export_path, fpath.parent, ref)
                        if resolved is None:
                            metrics["missing_ref_count"] += 1
                            add_finding(
                                "assets", "critical", "missing_js_asset",
                                "Missing relative import or asset in JS",
                                f"'{rel}' references missing relative path '{ref}'.",
                                f"{rel} -> {ref}",
                                "Ensure the imported module or asset file is included in the export directory.",
                            )
                    asset_base = fpath.parent if is_html else export_path
                    for ref in sorted(asset_refs):
                        if _is_ignored_ref(ref):
                            continue
                        resolved = _audit_file(export_path, asset_base, ref)
                        if resolved is None and not is_html and ref.startswith(("./", "../")):
                            resolved = _audit_file(export_path, fpath.parent, ref)
                        if resolved is None:
                            metrics["missing_ref_count"] += 1
                            add_finding(
                                "assets", "critical", "missing_js_asset",
                                "Missing relative import or asset in JS",
                                f"'{rel}' references missing relative path '{ref}'.",
                                f"{rel} -> {ref}",
                                "Ensure the imported module or asset file is included in the export directory.",
                            )

        if project is None and embedded_project is not None:
            try:
                _audit_project_structure(embedded_project, "index.html#game-data")
            except (KeyError, AttributeError, TypeError, ValueError, IndexError, OverflowError, StudioError):
                add_finding("assets", "critical", "invalid_game_data", "Malformed game data",
                            "Invalid embedded project structure.", "index.html", "Re-export the bundle.")

        metrics["keyboard_ready"] = kbd_ok
        metrics["touch_ready"] = touch_ok
        if index_file:
            if not kbd_ok and not touch_ok:
                add_finding(
                    "input_readiness", "warning", "no_input_handlers",
                    "No keyboard or touch input handlers detected",
                    "Exported HTML/JS files do not attach keydown/keyup or pointer/touch listeners.",
                    "index.html",
                    "Bind keyboard (Arrow/WASD/Space) and pointer/touch events to the game canvas.",
                )
            elif not kbd_ok:
                add_finding(
                    "input_readiness", "warning", "keyboard_input_missing",
                    "Keyboard controls not detected",
                    "Exported HTML/JS files lack keydown/keyup listeners for desktop play.",
                    "index.html",
                    "Add keydown/keyup listeners with preventDefault() on Arrow/Space keys and canvas tabindex='0'.",
                )
            elif not touch_ok:
                add_finding(
                    "input_readiness", "info", "mobile_touch_missing",
                    "Mobile touch/pointer controls not detected",
                    "Desktop keyboard controls are present, but no touchstart/pointerdown handlers were detected.",
                    "index.html",
                    "Add pointerdown/touchstart handlers or an on-screen touch pad for mobile web players.",
                )

    penalties = {"critical": 20, "warning": 8, "info": 2}
    score = 100
    for f in findings:
        sev = f["severity"]
        metrics[f"{sev}_count"] += 1
        score -= penalties[sev]
    score = max(0, min(100, score))

    grade = "A" if score >= 90 else ("B" if score >= 80 else ("C" if score >= 70 else ("D" if score >= 55 else "F")))
    ship_ready = score >= 75 and metrics["critical_count"] == 0

    category_defs = (
        ("assets", "Asset & Link Integrity", "Verify all relative asset, script, and receipt references resolve cleanly."),
        ("file_budgets", "Texture & Audio Budgets", f"Keep textures <= {max_texture_kb} KiB and audio <= {max_audio_kb} KiB."),
        ("cdn_hygiene", "Zero External CDN Leaks", "Bundle all scripts, fonts, and media locally for offline & itch.io delivery."),
        ("csp_compliance", "Strict CSP Compliance", "Enforce strict CSP meta headers with zero eval(), inline handlers, or unsafe-eval."),
        ("input_readiness", "Keyboard & Mobile Touch Input", "Provide viewport meta, keyboard focus controls, and touch/pointer support."),
        ("frame_budget", "Scene & Entity Frame Budget", f"Keep scenes <= {max_entities_per_scene} entities, <= 40 dynamic bodies, and <= 20 VFX emitters."),
    )
    categories = {}
    checklist = []
    for cid, label_text, default_action in category_defs:
        cat_findings = [f for f in findings if f["category"] == cid]
        crit = sum(1 for f in cat_findings if f["severity"] == "critical")
        warn = sum(1 for f in cat_findings if f["severity"] == "warning")
        info = sum(1 for f in cat_findings if f["severity"] == "info")
        status = "fail" if crit > 0 else ("warn" if warn > 0 else "pass")
        categories[cid] = {
            "status": status,
            "critical": crit,
            "warning": warn,
            "info": info,
            "findings": len(cat_findings),
        }
        if cat_findings:
            summary_text = cat_findings[0]["detail"]
            action_text = cat_findings[0]["fix"]
        else:
            summary_text = "Passed all checks."
            action_text = default_action
        checklist.append({
            "id": cid,
            "label": label_text,
            "status": status,
            "summary": summary_text,
            "action": action_text,
        })

    target_mode = "both" if (project is not None and export_dir is not None) else ("project" if project is not None else "export_dir")
    out = {
        "target_mode": target_mode,
        "score": score,
        "grade": grade,
        "ship_ready": ship_ready,
        "summary": (
            f"Ship-readiness {score}/100 ({grade}) — "
            f"{metrics['critical_count']} critical, {metrics['warning_count']} warning, {metrics['info_count']} info."
        ),
        "categories": categories,
        "metrics": metrics,
        "checklist": checklist,
        "findings": findings[:40],
    }
    if project is not None:
        out["project_id"] = project["project_id"]
        out["revision"] = project["revision"]
    if export_path is not None:
        out["export_dir"] = str(export_path)
    return out
