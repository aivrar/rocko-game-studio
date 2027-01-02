import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  PIXELFX_PRESETS,
  TEMPLATE_CATALOG,
  buildStandaloneHtml5,
  createStarterProject,
} from '../ui/game_runtime.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const UI_DIR = path.join(ROOT, 'ui');

test('rocko-app.json is valid, <= 64 KiB, zero pip bloat, and v0.4.0', () => {
  const manifestPath = path.join(ROOT, 'rocko-app.json');
  const raw = fs.readFileSync(manifestPath);
  assert.ok(raw.length <= 65536, `Manifest exceeds 64 KiB: ${raw.length}`);
  const manifest = JSON.parse(raw.toString('utf8'));
  assert.equal(manifest.app_id, 'rocko-game-studio');
  assert.equal(manifest.version, '0.4.0');
  assert.deepEqual(manifest.python.requirements, []);
  assert.equal(manifest.tools.length, 18);
});

test('ui/index.html satisfies strict CSP with zero inline scripts, styles, handlers, or CDNs', () => {
  const html = fs.readFileSync(path.join(UI_DIR, 'index.html'), 'utf8');
  assert.match(html, /http-equiv="Content-Security-Policy"/i);
  assert.doesNotMatch(html, /unsafe-inline/i);
  assert.doesNotMatch(html, /unsafe-eval/i);
  assert.doesNotMatch(html, /<style\b/i);
  assert.doesNotMatch(html, /\s+on[a-z]+\s*=/i);
  // Every <script> tag must use src= and have an empty body.
  const scripts = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
  assert.ok(scripts.length > 0, 'Expected module script tag');
  for (const [, attrs, body] of scripts) {
    assert.match(attrs, /\bsrc="/i, 'All scripts must be external local files');
    assert.equal(body.trim(), '', 'Inline script body is forbidden');
  }
});

test('all ui/* files are free of unsafe sinks, external URLs, and removed indie repo URLs', () => {
  const bannedPatterns = [
    'innerHTML',
    'eval(',
    'new Function',
    'fetch(',
    'http://',
    'https://',
    'shinyobjectz/raea',
    'georgevibing/raysynapse',
    'IanCadle/Gelatin',
    'jaisurya-dev-art/rigby2d',
    'FSL-1.1-ALv2',
  ];
  for (const entry of fs.readdirSync(UI_DIR)) {
    const full = path.join(UI_DIR, entry);
    if (!fs.statSync(full).isFile()) continue;
    const text = fs.readFileSync(full, 'utf8');
    for (const bad of bannedPatterns) {
      assert.ok(!text.includes(bad), `${entry} must not contain "${bad}"`);
    }
  }
});

test('all ui/*.js modules pass node --check syntax verification', () => {
  for (const entry of fs.readdirSync(UI_DIR)) {
    if (!entry.endsWith('.js') && !entry.endsWith('.mjs')) continue;
    execFileSync(process.execPath, ['--check', path.join(UI_DIR, entry)], { stdio: 'pipe' });
  }
});

test('ui/app.js implements focus-safe onState live sync and native rocko_3d/rocko_trailer bridges', () => {
  const appJs = fs.readFileSync(path.join(UI_DIR, 'app.js'), 'utf8');
  assert.match(appJs, /onState:\s*\(msg\)\s*=>/);
  assert.match(appJs, /isUserEditingControl\(\)/);
  assert.match(appJs, /shouldDeferLiveSync\(\)/);
  assert.match(appJs, /state\.inspectorDirty/);
  assert.match(appJs, /lastInspectorEntityId/);
  assert.match(appJs, /setTimeout\(flushPendingLiveSync,\s*0\)/);
  assert.match(appJs, /state\.scriptDirty/);
  assert.match(appJs, /runtime\?\.pointer\?\.draggingEntity/);
  assert.match(appJs, /loadBackendProject\([^,]+,\s*true,\s*false\)/);
  assert.match(appJs, /lastStateRevision/);
  assert.match(appJs, /pendingSyncProjectId/);
  assert.match(appJs, /focusout/);
  assert.match(appJs, /pointerup/);
  assert.match(appJs, /rocko_3d/);
  assert.match(appJs, /rocko_trailer/);
  assert.match(appJs, /const packOrder = \['three', 'playcanvas', 'phaser', 'rapier'\]/);
});

test('ui/game_runtime.js provides rocko_3d starter contract, 244 FX presets, and offline HTML5 export', () => {
  assert.equal(PIXELFX_PRESETS.length, 244);
  const templateIds = TEMPLATE_CATALOG.map((t) => t.backend_template);
  assert.ok(templateIds.includes('rocko_3d'));
  assert.ok(!templateIds.includes('raysynapse_3d'));
  assert.ok(!templateIds.includes('gelatin_3d'));

  const proj = createStarterProject('rocko_3d', 'Test PBR World');
  assert.equal(proj.template, 'rocko_3d');
  assert.equal(proj.engine_mode, '3d');
  assert.ok(proj.scenes[0].entities.length >= 2);

  const html = buildStandaloneHtml5(proj);
  assert.ok(html.includes('Test PBR World'));
  assert.ok(!html.includes('https://'));
  assert.ok(!html.includes('http://'));
});
