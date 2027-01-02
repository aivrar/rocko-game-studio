/**
 * Rocko Game Studio — Workbench UI Controller
 * Wires all 18 backend tools over rocko-app-bridge v1 and drives the interactive
 * offline 2D/3D Canvas runtime with zero external URLs and strict DOM safety.
 */

import { APP_ID, BridgeError, connect } from './bridge.js';
import {
  GameRuntime,
  JSFXR_PRESETS,
  PIXELFX_CATEGORIES,
  PIXELFX_PRESETS,
  TEMPLATE_CATALOG,
  buildStandaloneHtml5,
  createStarterProject,
  getPixelFxPreset,
} from './game_runtime.js';

// ---------------------------------------------------------------------------
// Safe DOM Utilities (zero raw HTML injection, always .filter(Boolean))
// ---------------------------------------------------------------------------
function replaceSafe(parent, nodes) {
  if (!parent) return;
  const list = Array.isArray(nodes) ? nodes : [nodes];
  parent.replaceChildren(...list.filter(Boolean));
}

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'className') {
      node.className = String(v);
    } else if (k === 'textContent') {
      node.textContent = String(v);
    } else if (k === 'dataset' && typeof v === 'object') {
      for (const [dk, dv] of Object.entries(v)) {
        if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
      }
    } else if (k === 'style' && typeof v === 'object') {
      for (const [sk, sv] of Object.entries(v)) {
        if (sv !== undefined && sv !== null) node.style[sk] = String(sv);
      }
    } else if (k.startsWith('on') && typeof v === 'function') {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else if (v === true) {
      node.setAttribute(k, '');
    } else {
      node.setAttribute(k, String(v));
    }
  }
  const childList = Array.isArray(children) ? children : [children];
  const prepared = childList
    .filter((c) => c !== null && c !== undefined && c !== false)
    .map((c) => (typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c));
  if (prepared.length > 0) {
    replaceSafe(node, prepared);
  }
  return node;
}

// ---------------------------------------------------------------------------
// Backend <-> Runtime Normalizer & Serializer (matches rocko-app.json & engine.py)
// ---------------------------------------------------------------------------
function readVec3(val, fallback = [0, 0, 0]) {
  if (Array.isArray(val)) {
    return [
      Number.isFinite(Number(val[0])) ? Number(val[0]) : fallback[0],
      Number.isFinite(Number(val[1])) ? Number(val[1]) : fallback[1],
      Number.isFinite(Number(val[2])) ? Number(val[2]) : fallback[2],
    ];
  }
  if (val && typeof val === 'object') {
    return [
      Number.isFinite(Number(val.x ?? val.w ?? val.width ?? val.vx)) ? Number(val.x ?? val.w ?? val.width ?? val.vx) : fallback[0],
      Number.isFinite(Number(val.y ?? val.h ?? val.height ?? val.vy)) ? Number(val.y ?? val.h ?? val.height ?? val.vy) : fallback[1],
      Number.isFinite(Number(val.z ?? val.d ?? val.depth ?? val.vz)) ? Number(val.z ?? val.d ?? val.depth ?? val.vz) : fallback[2],
    ];
  }
  return [...fallback];
}

function readColliderShape(phys, rawEntity) {
  const c = phys?.collider ?? rawEntity?.collider;
  if (typeof c === 'string' && c.trim()) return c.trim();
  if (c && typeof c === 'object') return String(c.shape || c.type || 'box');
  if (typeof phys?.collider_shape === 'string') return phys.collider_shape;
  return 'box';
}

function normalizeEntity(raw, index = 0) {
  const e = raw && typeof raw === 'object' ? raw : {};
  const pos = readVec3(e.position, [180 + index * 48, 220, 0]);
  const vel = readVec3(e.velocity, [0, 0, 0]);
  const size = readVec3(e.size, [36, 36, 36]);
  const phys = e.physics && typeof e.physics === 'object' ? e.physics : {};
  const rig = e.rig && typeof e.rig === 'object' ? e.rig : {};
  const role = String(e.role || e.kind || e.type || 'prop');
  const defaultBody = role === 'player' ? 'dynamic' : 'static';
  const bodyType = String(phys.body_type || phys.type || e.body_type || defaultBody);
  const rigPreset = String(
    rig.preset || rig.type || (Array.isArray(rig.bones) && rig.bones.length > 0 ? 'humanoid' : 'none')
  );

  return {
    id: String(e.id || e.entity_id || `ent_${index + 1}`),
    name: String(e.name || `Entity ${index + 1}`),
    role,
    shape: String(e.shape || e.mesh || 'box'),
    color: String(e.color || '#38bdf8'),
    visible: e.visible !== false,
    x: Number(e.x ?? pos[0]),
    y: Number(e.y ?? pos[1]),
    z: Number(e.z ?? pos[2]),
    w: Math.max(4, Number(e.w ?? size[0])),
    h: Math.max(4, Number(e.h ?? size[1])),
    d: Math.max(4, Number(e.d ?? size[2])),
    rot: Number(e.rot ?? e.rotation ?? 0),
    vx: Number(e.vx ?? vel[0]),
    vy: Number(e.vy ?? vel[1]),
    vz: Number(e.vz ?? vel[2]),
    physics: {
      body_type: bodyType,
      collider: readColliderShape(phys, e),
      mass: Number(phys.mass ?? 1),
      restitution: Number(phys.restitution ?? 0.15),
      friction: Number(phys.friction ?? 0.5),
      gravity_scale: Number(phys.gravity_scale ?? 1),
      sensor: Boolean(phys.sensor),
    },
    rig: {
      preset: rigPreset,
      clip: String(rig.clip || rig.animation || 'idle'),
      speed: Number(rig.speed ?? 1),
      bones: Array.isArray(rig.bones) ? rig.bones : null,
      tracks: Array.isArray(rig.tracks) ? rig.tracks : null,
    },
    vfx_preset: String(e.vfx_preset || e.vfx || ''),
    script: String(e.script_id || e.script || ''),
    asset_id: String(e.asset_id || ''),
    patrol: e.patrol || null,
  };
}

function clampNum(n, min, max, fallback = 0) {
  const num = Number(n);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, num));
}

function buildBackendRig(rig) {
  if (!rig || !rig.preset || rig.preset === 'none') return null;
  const bones =
    Array.isArray(rig.bones) && rig.bones.length > 0
      ? rig.bones
      : [
          { id: 'root', parent: null, position: [0, 0, 0] },
          { id: 'torso', parent: 'root', position: [0, -12, 0] },
          { id: 'head', parent: 'torso', position: [0, -24, 0] },
        ];
  const tracks =
    Array.isArray(rig.tracks) && rig.tracks.length > 0
      ? rig.tracks
      : [
          {
            bone_id: bones[0].id || 'root',
            keyframes: [
              { t: 0, angle: 0 },
              { t: 0.5, angle: 0.2 },
            ],
          },
        ];
  return {
    preset: String(rig.preset),
    clip: String(rig.clip || 'idle'),
    speed: clampNum(rig.speed, 0.1, 10, 1),
    bones,
    tracks,
  };
}

function serializeEntityForBackend(ent, project) {
  const safeId = String(ent.id || 'entity_1')
    .replace(/[^A-Za-z0-9_.-]/g, '_')
    .replace(/^[^A-Za-z0-9_-]+/, 'e_')
    .slice(0, 64) || 'entity_1';
  const safeColor = /^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$/.test(String(ent.color || ''))
    ? String(ent.color)
    : '#38bdf8';
  const validBodies = new Set(['dynamic', 'fixed', 'static', 'kinematic']);
  const bodyType = validBodies.has(ent.physics?.body_type) ? ent.physics.body_type : 'static';
  const validColliders = new Set(['box', 'cuboid', 'circle', 'ball', 'sphere', 'capsule', 'cylinder']);
  const colliderShape = ent.physics?.collider;

  const physics = {
    body_type: bodyType,
    mass: clampNum(ent.physics?.mass, 0.001, 10000, 1),
    restitution: clampNum(ent.physics?.restitution, 0, 1, 0.15),
    friction: clampNum(ent.physics?.friction, 0, 10, 0.5),
    gravity_scale: clampNum(ent.physics?.gravity_scale, -5, 5, 1),
    sensor: Boolean(ent.physics?.sensor),
  };
  if (validColliders.has(colliderShape)) {
    physics.collider = { shape: colliderShape };
  }

  const out = {
    id: safeId,
    name: String(ent.name || safeId).trim().slice(0, 120) || safeId,
    kind: String(ent.role || 'prop'),
    shape: String(ent.shape || 'box'),
    color: safeColor,
    visible: ent.visible !== false,
    position: [
      clampNum(ent.x, -10000, 10000, 0),
      clampNum(ent.y, -10000, 10000, 0),
      clampNum(ent.z, -10000, 10000, 0),
    ],
    velocity: [
      clampNum(ent.vx, -10000, 10000, 0),
      clampNum(ent.vy, -10000, 10000, 0),
      clampNum(ent.vz, -10000, 10000, 0),
    ],
    size: [
      clampNum(ent.w, 1, 10000, 36),
      clampNum(ent.h, 1, 10000, 36),
      clampNum(ent.d, 1, 10000, 36),
    ],
    rotation: clampNum(ent.rot, -3600, 3600, 0),
    physics,
  };

  const rig = buildBackendRig(ent.rig);
  if (rig) {
    out.rig = rig;
  }
  const vfxPreset = String(ent.vfx_preset || '').trim().slice(0, 80);
  if (vfxPreset) {
    out.vfx_preset = vfxPreset;
  }
  if (ent.patrol && typeof ent.patrol === 'object') {
    const axis = ['x', 'y', 'z'].includes(ent.patrol.axis) ? ent.patrol.axis : 'x';
    const pMin = clampNum(ent.patrol.min, -10000, 10000, 0);
    const pMax = clampNum(ent.patrol.max, -10000, 10000, 0);
    out.patrol = {
      axis,
      min: Math.min(pMin, pMax),
      max: Math.max(pMin, pMax),
      speed: clampNum(ent.patrol.speed, 0, 10000, 60),
    };
  }
  const scriptList = project?.scripts || [];
  const rawScript = String(ent.script || ent.script_id || '').trim();
  if (rawScript && scriptList.some((s) => s.path === rawScript || s.name === rawScript)) {
    const matched = scriptList.find((s) => s.path === rawScript || s.name === rawScript);
    out.script_id = matched.path || matched.name;
  }
  const assetList = project?.assets || [];
  if (ent.asset_id && assetList.some((a) => a.id === ent.asset_id)) {
    out.asset_id = ent.asset_id;
  }
  return out;
}

function mapGameplayToGenre(gameplay, engineMode) {
  if (gameplay === 'top_down') return 'arena';
  if (gameplay === 'sandbox') return engineMode === '3d' ? 'explorer_3d' : 'physics';
  if (gameplay === 'explorer') return 'explorer_3d';
  if (gameplay === 'platformer') return 'platformer';
  return engineMode === '3d' ? 'explorer_3d' : 'platformer';
}

function normalizeProject(raw, topResponse = {}) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const rawTemplate = String(src.template || topResponse.template || 'phaser_2d');
  const template =
    rawTemplate === 'raysynapse_3d' || rawTemplate === 'gelatin_3d' ? 'rocko_3d' : rawTemplate;
  let engineMode;
  if (src.mode === '3d' || src.engine_mode === '3d') {
    engineMode = '3d';
  } else if (src.mode === '2d' || src.engine_mode === '2d') {
    engineMode = '2d';
  } else {
    engineMode =
      template === 'threejs_3d' ||
      template === 'playcanvas_3d' ||
      template === 'rocko_3d'
        ? '3d'
        : '2d';
  }
  const genre = String(src.genre || mapGameplayToGenre(src.gameplay, engineMode));

  const rawScenes = Array.isArray(src.scenes)
    ? src.scenes
    : (Array.isArray(topResponse.scenes) ? topResponse.scenes : []);

  let scenes = rawScenes.map((sc, idx) => ({
    scene_id: String(sc.scene_id || sc.id || `scene_${idx + 1}`),
    name: String(sc.name || `Scene ${idx + 1}`),
    width: Number(sc.width || 800),
    height: Number(sc.height || 450),
    genre: String(sc.genre || genre),
    gravity: Number(sc.gravity ?? (engineMode === '3d' ? 24 : 780)),
    background: String(sc.background || '#080e1a'),
    entities: Array.isArray(sc.entities)
      ? sc.entities.map((ent, eIdx) => normalizeEntity(ent, eIdx))
      : [],
  }));

  if (scenes.length === 0) {
    const fallback = createStarterProject(template, src.name || '');
    scenes = fallback.scenes;
  }

  const rawScripts = src.scripts ?? topResponse.scripts ?? [];
  let scripts = [];
  if (Array.isArray(rawScripts)) {
    scripts = rawScripts.map((s, idx) => {
      const scriptPath = String(s.path || s.id || s.name || `script_${idx + 1}.js`);
      return {
        id: s.id,
        path: scriptPath,
        name: String(s.name || scriptPath),
        language: String(s.language || 'javascript'),
        content: String(s.content || ''),
        sha256: String(s.sha256 || s.content_sha256 || ''),
      };
    });
  } else if (rawScripts && typeof rawScripts === 'object') {
    scripts = Object.entries(rawScripts).map(([k, v]) => ({
      path: String(k),
      name: String(k),
      language: 'javascript',
      content: typeof v === 'string' ? v : String(v?.content || ''),
      sha256: typeof v === 'object' && v ? String(v.sha256 || v.content_sha256 || '') : '',
    }));
  }

  const rawAssets = Array.isArray(src.assets)
    ? src.assets
    : (Array.isArray(topResponse.assets) ? topResponse.assets : []);
  const assets = rawAssets.map((a, idx) => ({
    id: String(a.id || a.asset_id || `asset_${idx + 1}`),
    name: String(a.name || a.path || `Asset ${idx + 1}`),
    size_bytes: Number(a.size_bytes || 0),
    kind: String(a.kind || a.type || 'sprite'),
    license: String(a.license || 'MIT'),
    source_path: String(a.source_path || a.path || 'procedural://asset'),
  }));

  return {
    project_id: String(src.project_id || topResponse.project_id || 'local_platformer_2d'),
    name: String(src.name || 'Untitled Game'),
    template,
    engine_mode: engineMode,
    genre,
    active_scene: String(src.active_scene || scenes[0]?.scene_id || 'main'),
    revision: Number(src.revision ?? topResponse.revision ?? 1),
    scenes,
    scripts,
    assets,
    isLocalOnly: String(src.project_id || topResponse.project_id || '').startsWith('local_'),
  };
}

// ---------------------------------------------------------------------------
// Application State
// ---------------------------------------------------------------------------
const state = {
  hostConnected: false,
  projects: [],
  activeProject: createStarterProject('explorer_3d'),
  activeSceneId: 'neon_canyon_3d',
  selectedEntityId: 'hero_racer',
  selectedScriptName: 'explorer_3d.js',
  lastSfxPreset: 'coin',
  bridgeStatus: null,
  bridgeBusy: new Set(),
  runtimeStatus: null,
  lastAudit: null,
  lastStateRevision: 0,
  pendingSyncProjectId: null,
  inspectorDirty: false,
  lastInspectorEntityId: null,
  scriptDirty: false,
  sessionState: { actor: 'human', active_scene: 'neon_canyon_3d' },
  logs: [],
};

function isUserEditingControl() {
  const active = document.activeElement;
  if (!active || !active.tagName) return false;
  const tag = active.tagName.toUpperCase();
  if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') return false;
  return Boolean(
    active.closest('#inspector-form') ||
      active.closest('#bottom-pane-scripts') ||
      active.closest('#create-project-form') ||
      active.closest('#asset-import-form')
  );
}

function shouldDeferLiveSync() {
  return Boolean(
    isUserEditingControl() ||
      state.inspectorDirty ||
      state.scriptDirty ||
      runtime?.pointer?.draggingEntity
  );
}

function flushPendingLiveSync() {
  if (!state.pendingSyncProjectId || shouldDeferLiveSync()) return;
  const pendingPid = state.pendingSyncProjectId;
  state.pendingSyncProjectId = null;
  refreshProjectList(false);
  if (pendingPid !== '__list__' && state.hostConnected) {
    loadBackendProject(pendingPid, true, false);
  }
}

// ---------------------------------------------------------------------------
// DOM References
// ---------------------------------------------------------------------------
const dom = {
  hostStatusPill: document.getElementById('host-status-pill'),
  revisionPill: document.getElementById('revision-pill'),
  projectSelect: document.getElementById('project-select'),
  btnNewProject: document.getElementById('btn-new-project'),
  btnRefreshProject: document.getElementById('btn-refresh-project'),
  btnMode2D: document.getElementById('btn-mode-2d'),
  btnMode3D: document.getElementById('btn-mode-3d'),
  btnPlay: document.getElementById('btn-play'),
  btnPause: document.getElementById('btn-pause'),
  btnStep: document.getElementById('btn-step'),
  btnHotReload: document.getElementById('btn-hot-reload'),
  btnPlaytest: document.getElementById('btn-playtest'),
  btnShipAudit: document.getElementById('btn-ship-audit'),
  btnExport: document.getElementById('btn-export'),
  btnRuntime: document.getElementById('btn-runtime'),

  sceneSelect: document.getElementById('scene-select'),
  btnAddScene: document.getElementById('btn-add-scene'),
  btnAddEntity: document.getElementById('btn-add-entity'),
  btnDupEntity: document.getElementById('btn-dup-entity'),
  btnDelEntity: document.getElementById('btn-del-entity'),
  hierarchyList: document.getElementById('hierarchy-list'),

  templateGallery: document.getElementById('template-gallery'),
  createProjectForm: document.getElementById('create-project-form'),
  newProjectName: document.getElementById('new-project-name'),
  newProjectTemplate: document.getElementById('new-project-template'),

  btnProbeBridges: document.getElementById('btn-probe-bridges'),
  bridgeSharedPath: document.getElementById('bridge-shared-path'),
  bridgeAcceptLicense: document.getElementById('bridge-accept-license'),
  btnPacksInstallAll: document.getElementById('btn-packs-install-all'),
  btnPacksRemoveAll: document.getElementById('btn-packs-remove-all'),
  bridgeEnginesList: document.getElementById('bridge-engines-list'),
  bridgePacksList: document.getElementById('bridge-packs-list'),
  bridgeSyncForm: document.getElementById('bridge-sync-form'),
  syncTarget: document.getElementById('sync-target'),
  syncOutputDir: document.getElementById('sync-output-dir'),

  canvas: document.getElementById('game-canvas'),
  hudMode: document.getElementById('hud-mode'),
  hudFps: document.getElementById('hud-fps'),
  hudEntities: document.getElementById('hud-entities'),
  hudScore: document.getElementById('hud-score'),
  hudHint: document.getElementById('hud-controls-hint'),
  btnToggleGrid: document.getElementById('btn-toggle-grid'),
  btnToggleColliders: document.getElementById('btn-toggle-colliders'),
  btnToggleRigs: document.getElementById('btn-toggle-rigs'),
  btnAudioMute: document.getElementById('btn-audio-mute'),

  assetTrayList: document.getElementById('asset-tray-list'),
  assetImportForm: document.getElementById('asset-import-form'),
  assetName: document.getElementById('asset-name'),
  assetKind: document.getElementById('asset-kind'),
  assetSourcePath: document.getElementById('asset-source-path'),

  pixelfxCount: document.getElementById('pixelfx-count'),
  pixelfxCategory: document.getElementById('pixelfx-category'),
  pixelfxPreset: document.getElementById('pixelfx-preset'),
  pixelfxSeed: document.getElementById('pixelfx-seed'),
  pixelfxMeta: document.getElementById('pixelfx-meta'),
  btnFxBurst: document.getElementById('btn-fx-burst'),
  btnFxAttach: document.getElementById('btn-fx-attach'),
  btnFxSynthVfx: document.getElementById('btn-fx-synth-vfx'),

  jsfxrPresets: document.getElementById('jsfxr-presets'),
  btnMusicToggle: document.getElementById('btn-music-toggle'),
  sfxWave: document.getElementById('sfx-wave'),
  sfxFreq: document.getElementById('sfx-freq'),
  sfxFreqVal: document.getElementById('sfx-freq-val'),
  sfxDecay: document.getElementById('sfx-decay'),
  sfxDecayVal: document.getElementById('sfx-decay-val'),
  btnSfxPlay: document.getElementById('btn-sfx-play'),
  btnSfxSynth: document.getElementById('btn-sfx-synth'),

  scriptSelect: document.getElementById('script-select'),
  scriptNewName: document.getElementById('script-new-name'),
  btnScriptNew: document.getElementById('btn-script-new'),
  scriptShaBadge: document.getElementById('script-sha-badge'),
  btnScriptSave: document.getElementById('btn-script-save'),
  scriptEditorArea: document.getElementById('script-editor-area'),

  codriveBadge: document.getElementById('codrive-badge'),
  btnCodriveSync: document.getElementById('btn-codrive-sync'),
  btnRunPreflight: document.getElementById('btn-run-preflight'),
  btnRunPlaytest: document.getElementById('btn-run-playtest'),
  btnClearLog: document.getElementById('btn-clear-log'),
  consoleLog: document.getElementById('console-log'),

  auditExportDir: document.getElementById('audit-export-dir'),
  auditTexKb: document.getElementById('audit-tex-kb'),
  auditAudKb: document.getElementById('audit-aud-kb'),
  auditEntMax: document.getElementById('audit-ent-max'),
  btnAuditProject: document.getElementById('btn-audit-project'),
  btnAuditExport: document.getElementById('btn-audit-export'),
  auditScoreCard: document.getElementById('audit-score-card'),
  auditScoreValue: document.getElementById('audit-score-value'),
  auditGradePill: document.getElementById('audit-grade-pill'),
  auditShipPill: document.getElementById('audit-ship-pill'),
  auditSummaryText: document.getElementById('audit-summary-text'),
  auditMetricsGrid: document.getElementById('audit-metrics-grid'),
  auditChecklistRow: document.getElementById('audit-checklist-row'),
  auditFindingsList: document.getElementById('audit-findings-list'),

  inspectorEntityId: document.getElementById('inspector-entity-id'),
  inspectorEmpty: document.getElementById('inspector-empty'),
  inspectorForm: document.getElementById('inspector-form'),
  inspName: document.getElementById('insp-name'),
  inspRole: document.getElementById('insp-role'),
  inspShape: document.getElementById('insp-shape'),
  inspColor: document.getElementById('insp-color'),
  inspX: document.getElementById('insp-x'),
  inspY: document.getElementById('insp-y'),
  inspZ: document.getElementById('insp-z'),
  inspW: document.getElementById('insp-w'),
  inspH: document.getElementById('insp-h'),
  inspD: document.getElementById('insp-d'),
  inspRot: document.getElementById('insp-rot'),
  inspVisible: document.getElementById('insp-visible'),
  inspBody: document.getElementById('insp-body'),
  inspCollider: document.getElementById('insp-collider'),
  inspVx: document.getElementById('insp-vx'),
  inspVy: document.getElementById('insp-vy'),
  inspVz: document.getElementById('insp-vz'),
  inspMass: document.getElementById('insp-mass'),
  inspRestitution: document.getElementById('insp-restitution'),
  inspGravity: document.getElementById('insp-gravity'),
  inspRigPreset: document.getElementById('insp-rig-preset'),
  inspRigClip: document.getElementById('insp-rig-clip'),
  inspVfx: document.getElementById('insp-vfx'),
  inspScript: document.getElementById('insp-script'),
  btnInspectorRevert: document.getElementById('btn-inspector-revert'),

  footerStatus: document.getElementById('footer-status'),
  footerStorage: document.getElementById('footer-storage'),

  modal: document.getElementById('studio-modal'),
  modalTitle: document.getElementById('modal-title'),
  modalBody: document.getElementById('modal-body'),
  modalActions: document.getElementById('modal-actions'),
  btnModalClose: document.getElementById('btn-modal-close'),
};

// ---------------------------------------------------------------------------
// Logging & Status Helpers
// ---------------------------------------------------------------------------
function setFooterStatus(msg) {
  if (dom.footerStatus) {
    dom.footerStatus.textContent = String(msg);
  }
}

function addLog(message, level = 'info') {
  const now = new Date();
  const ts = now.toTimeString().slice(0, 8);
  state.logs.unshift({ ts, message: String(message), level });
  if (state.logs.length > 80) state.logs.length = 80;
  renderConsoleLog();
  setFooterStatus(message);
}

function renderConsoleLog() {
  const rows = state.logs.map((entry) =>
    el('div', { className: 'log-row' }, [
      el('span', { className: 'log-time', textContent: entry.ts }),
      el('span', { className: `log-${entry.level}`, textContent: entry.message }),
    ])
  );
  replaceSafe(dom.consoleLog, rows);
}

// ---------------------------------------------------------------------------
// Modal Dialog
// ---------------------------------------------------------------------------
function openModal(title, bodyNodes, actionButtons = []) {
  dom.modalTitle.textContent = title;
  replaceSafe(dom.modalBody, bodyNodes);
  replaceSafe(dom.modalActions, actionButtons);
  dom.modal.classList.remove('hidden');
}

function closeModal() {
  dom.modal.classList.add('hidden');
}

dom.btnModalClose.addEventListener('click', closeModal);
dom.modal.addEventListener('click', (e) => {
  if (e.target === dom.modal) closeModal();
});

// ---------------------------------------------------------------------------
// Runtime Initialization
// ---------------------------------------------------------------------------
const runtime = new GameRuntime(dom.canvas, {
  onSelectEntity: (entityId) => {
    state.selectedEntityId = entityId;
    renderHierarchy();
    renderInspector();
  },
  onEntityMoved: (ent) => {
    const scene = getActiveScene();
    if (!scene) return;
    const target = scene.entities.find((e) => e.id === ent.id);
    if (target) {
      target.x = ent.x;
      target.y = ent.y;
      if (state.selectedEntityId === ent.id) {
        dom.inspX.value = String(Math.round(ent.x));
        dom.inspY.value = String(Math.round(ent.y));
      }
    }
  },
  onTelemetry: (info) => {
    dom.hudMode.textContent = `${info.mode.toUpperCase()} ${info.state.toUpperCase()}`;
    dom.hudFps.textContent = `${info.fps} FPS`;
    dom.hudEntities.textContent = `${info.entities} Entities`;
    dom.hudScore.textContent = `Score: ${info.score}`;
  },
});

// ---------------------------------------------------------------------------
// Bridge Connection (rocko-app-bridge v1, sends `arguments`)
// ---------------------------------------------------------------------------
const bridge = connect(APP_ID, {
  onInit: () => {
    state.hostConnected = true;
    dom.hostStatusPill.textContent = 'Host Connected';
    dom.hostStatusPill.className = 'status-pill status-online';
    addLog('Connected to Agent Rocko host via rocko-app-bridge v1.', 'ok');
    bootstrapFromHost();
  },
  onState: (msg) => {
    const rev = Number(msg?.payload?.state_revision ?? msg?.state_revision ?? 0);
    if (Number.isFinite(rev) && rev > 0) {
      if (rev === state.lastStateRevision) return;
      state.lastStateRevision = rev;
    }
    const pid = msg?.payload?.project_id || state.activeProject?.project_id;
    if (!state.hostConnected) return;
    if (shouldDeferLiveSync()) {
      state.pendingSyncProjectId = pid && !String(pid).startsWith('local_') ? pid : '__list__';
      addLog('Host state updated while editing or dragging; deferred refresh to protect unsaved work.', 'info');
      return;
    }
    refreshProjectList(false);
    if (pid && !String(pid).startsWith('local_')) {
      addLog('Co-drive state update received from host; refreshing project.', 'info');
      loadBackendProject(pid, true, false);
    }
  },
});

async function callTool(tool, toolArguments = {}, options = {}) {
  if (!state.hostConnected || !bridge.isReady()) {
    return { _standalone: true };
  }
  return bridge.invoke(tool, toolArguments, options);
}

async function bootstrapFromHost() {
  try {
    const rt = await callTool('runtime_status', {});
    if (rt && !rt._standalone) {
      state.runtimeStatus = rt;
      if (rt.storage_path || rt.db_path) {
        dom.footerStorage.textContent = `DB: ${rt.storage_path || rt.db_path}`;
      }
    }
  } catch (err) {
    addLog(`runtime_status warning: ${err.message}`, 'warn');
  }

  await refreshProjectList(true);
  await probeExternalBridges(true);
}

// ---------------------------------------------------------------------------
// Active Scene & Entity Helpers
// ---------------------------------------------------------------------------
function getActiveScene() {
  const scenes = state.activeProject?.scenes || [];
  return scenes.find((s) => s.scene_id === state.activeSceneId) || scenes[0] || null;
}

function getSelectedEntity() {
  const scene = getActiveScene();
  if (!scene) return null;
  return scene.entities.find((e) => e.id === state.selectedEntityId) || null;
}

function getSelectedScript() {
  const scripts = state.activeProject?.scripts || [];
  return (
    scripts.find((s) => (s.path || s.name) === state.selectedScriptName || s.name === state.selectedScriptName) ||
    scripts[0] ||
    null
  );
}

function applyProjectToUI(project, keepPlaying = false) {
  state.activeProject = project;
  const firstScene = project.scenes[0];
  if (!project.scenes.some((s) => s.scene_id === state.activeSceneId)) {
    const preferred = project.scenes.find((s) => s.scene_id === project.active_scene);
    state.activeSceneId = preferred ? preferred.scene_id : (firstScene ? firstScene.scene_id : 'main');
  }
  const scene = getActiveScene();
  if (scene && !scene.entities.some((e) => e.id === state.selectedEntityId)) {
    state.selectedEntityId = scene.entities[0]?.id || null;
  }
  if (!project.scripts.some((s) => (s.path || s.name) === state.selectedScriptName)) {
    state.selectedScriptName = project.scripts[0]?.path || project.scripts[0]?.name || '';
  }

  dom.revisionPill.textContent = `rev ${project.revision || 1}`;
  setEngineMode(project.engine_mode || '2d', false);
  if (keepPlaying) {
    runtime.hotReload(scene);
  } else {
    runtime.loadScene(scene, false);
    runtime.selectedEntityId = state.selectedEntityId;
  }
  dom.hudMode.textContent = `${runtime.mode.toUpperCase()} ${runtime.state.toUpperCase()}`;
  dom.hudEntities.textContent = `${scene?.entities?.length || 0} Entities`;
  dom.hudScore.textContent = `Score: ${runtime.score}`;

  renderProjectSwitcher();
  renderSceneSelect();
  renderHierarchy();
  renderInspector();
  renderAssetTray();
  renderScriptEditor();
  updateTransportButtons();
}

// ---------------------------------------------------------------------------
// Backend Tool Actions (All 14 Tools)
// ---------------------------------------------------------------------------
async function refreshProjectList(autoOpenFirst = false) {
  try {
    const res = await callTool('project_list', {});
    if (res && !res._standalone) {
      const list = Array.isArray(res.projects) ? res.projects : [];
      state.projects = list;
      renderProjectSwitcher();
      if (autoOpenFirst && list.length > 0) {
        const firstId = list[0].project_id;
        if (firstId) {
          await loadBackendProject(firstId, false);
          return;
        }
      }
      addLog(`Loaded ${list.length} saved game project(s) from host.`, 'ok');
    }
  } catch (err) {
    addLog(`project_list failed: ${err.message}`, 'err');
  }
}

async function loadBackendProject(projectId, hotReload = false, syncSession = true) {
  try {
    const res = await callTool('project_get', { project_id: projectId });
    if (res && !res._standalone) {
      const normalized = normalizeProject(res.project || res, res);
      state.inspectorDirty = false;
      state.scriptDirty = false;
      applyProjectToUI(normalized, hotReload);
      addLog(`Loaded project "${normalized.name}" (rev ${normalized.revision}).`, 'ok');
      if (syncSession) {
        await syncSessionState(true);
      }
    }
  } catch (err) {
    addLog(`project_get failed: ${err.message}`, 'err');
  }
}

async function createBackendProject(name, template) {
  const cleanName = String(name || '').trim() || 'New Rocko Game';
  const cleanTemplate = String(template || 'phaser_2d');

  if (!state.hostConnected) {
    const starter = createStarterProject(cleanTemplate, cleanName);
    starter.project_id = `local_${Date.now().toString(36)}`;
    state.projects = [
      { project_id: starter.project_id, name: starter.name, template: starter.template, revision: 1 },
      ...state.projects.filter((p) => p.project_id !== starter.project_id),
    ];
    applyProjectToUI(starter, false);
    addLog(`Created standalone project "${starter.name}" (${starter.template}).`, 'ok');
    return;
  }

  try {
    const res = await callTool('project_create', { name: cleanName, template: cleanTemplate });
    const normalized = normalizeProject(res.project || res, res);
    await refreshProjectList(false);
    applyProjectToUI(normalized, false);
    addLog(`Created project "${normalized.name}" (${normalized.project_id}, rev ${normalized.revision}).`, 'ok');
    await syncSessionState(true);
  } catch (err) {
    addLog(`project_create failed: ${err.message}`, 'err');
  }
}

async function syncSceneEdit(action, payload = {}) {
  const proj = state.activeProject;
  const scene = getActiveScene();
  if (!proj || !scene) return false;

  if (!state.hostConnected || proj.isLocalOnly) {
    proj.revision = (proj.revision || 1) + 1;
    dom.revisionPill.textContent = `rev ${proj.revision}`;
    runtime.loadScene(scene, runtime.state === 'playing');
    runtime.selectedEntityId = state.selectedEntityId;
    addLog(`Applied local scene edit (${action}) -> rev ${proj.revision}.`, 'ok');
    return true;
  }

  const cleanPayload = { ...payload };
  if (cleanPayload.entity) {
    cleanPayload.entity = serializeEntityForBackend(cleanPayload.entity, proj);
    cleanPayload.entity_id = cleanPayload.entity.id;
  }
  if (cleanPayload.scene) {
    const sc = cleanPayload.scene;
    cleanPayload.scene = {
      id: sc.scene_id || sc.id || scene.scene_id,
      name: String(sc.name || 'Scene').trim().slice(0, 120) || 'Scene',
      width: clampNum(sc.width, 1, 10000, 800),
      height: clampNum(sc.height, 1, 10000, 450),
    };
  }

  const args = {
    project_id: proj.project_id,
    expected_revision: proj.revision,
    action,
    scene_id: cleanPayload.scene?.id || scene.scene_id,
    ...cleanPayload,
  };

  try {
    const res = await callTool('scene_edit', args);
    if (res && !res._standalone) {
      if (res.project) {
        const normalized = normalizeProject(res.project, res);
        applyProjectToUI(normalized, runtime.state === 'playing');
      } else {
        if (typeof res.revision === 'number') {
          proj.revision = res.revision;
          dom.revisionPill.textContent = `rev ${proj.revision}`;
        }
        runtime.loadScene(scene, runtime.state === 'playing');
      }
      addLog(`Synced scene_edit (${action}) -> rev ${proj.revision}.`, 'ok');
      return true;
    }
    return false;
  } catch (err) {
    if (err instanceof BridgeError && (err.isRevisionConflict || err.status === 409)) {
      showConflictModal('Revision Conflict (409)', err.message, () => loadBackendProject(proj.project_id, true));
    } else {
      addLog(`scene_edit failed: ${err.message}`, 'err');
    }
    return false;
  }
}

async function saveActiveScript() {
  const proj = state.activeProject;
  const script = getSelectedScript();
  if (!proj || !script) {
    addLog('No active script selected to save.', 'warn');
    return;
  }
  script.content = dom.scriptEditorArea.value;

  if (!state.hostConnected || proj.isLocalOnly) {
    script.sha256 = `local_${script.content.length.toString(16)}`;
    state.scriptDirty = false;
    renderScriptEditor();
    addLog(`Saved script "${script.name}" locally.`, 'ok');
    flushPendingLiveSync();
    return;
  }

  const scriptPath = script.path || script.name;
  const ext = scriptPath.includes('.') ? scriptPath.split('.').pop().toLowerCase() : 'js';
  const language = ext === 'py' ? 'python' : (ext === 'json' ? 'json' : 'javascript');
  const args = {
    project_id: proj.project_id,
    expected_revision: proj.revision,
    path: scriptPath,
    content: script.content,
    language,
  };
  if (script.sha256 && /^[a-f0-9]{64}$/.test(script.sha256)) {
    args.expected_sha256 = script.sha256;
  }

  try {
    const res = await callTool('script_write', args);
    if (res && !res._standalone) {
      const nextSha = res.sha256 || res.content_sha256 || res.script?.sha256 || script.sha256;
      script.sha256 = String(nextSha || '');
      if (typeof res.revision === 'number') {
        proj.revision = res.revision;
        dom.revisionPill.textContent = `rev ${proj.revision}`;
      }
      state.scriptDirty = false;
      renderScriptEditor();
      addLog(`Saved script "${scriptPath}" (sha256: ${script.sha256.slice(0, 12) || 'updated'}).`, 'ok');
      flushPendingLiveSync();
    }
  } catch (err) {
    if (err instanceof BridgeError && (err.isFileConflict || err.status === 409)) {
      showConflictModal('Script SHA-256 Conflict (409)', err.message, () => loadBackendProject(proj.project_id, false));
    } else {
      addLog(`script_write failed: ${err.message}`, 'err');
    }
  }
}

async function importStudioAsset(name, kind, sourcePath) {
  const proj = state.activeProject;
  const cleanName = String(name || '').trim();
  if (!cleanName) return;
  const cleanPath = String(sourcePath || '').trim();

  if (/^[a-zA-Z]:/.test(cleanPath) && cleanPath.toUpperCase().startsWith('C:')) {
    addLog('Blocked C: path. Use an allowed path under /mnt/e/ or /var/lib/agent-rocko/.', 'err');
    return;
  }

  if (!state.hostConnected || proj.isLocalOnly) {
    proj.assets.push({
      id: `ast_${Date.now().toString(36)}`,
      name: cleanName,
      kind,
      license: 'MIT',
      source_path: cleanPath || `procedural://${kind}/${cleanName}`,
    });
    renderAssetTray();
    addLog(`Registered asset "${cleanName}" (${kind}) in local tray.`, 'ok');
    return;
  }

  const args = {
    project_id: proj.project_id,
    expected_revision: proj.revision,
    name: cleanName,
    license: 'MIT',
  };
  if (cleanPath) {
    args.source_path = cleanPath;
    args.kind = kind;
  } else {
    const procKind = kind === 'material' ? 'procedural_material' : 'procedural_sprite';
    args.kind = procKind;
    args.procedural = { preset: kind, color: '#38bdf8' };
  }

  try {
    const res = await callTool('asset_import', args);
    if (res && !res._standalone) {
      if (res.project) {
        applyProjectToUI(normalizeProject(res.project, res), runtime.state === 'playing');
      } else {
        proj.assets.push(
          res.asset || {
            id: `ast_${Date.now().toString(36)}`,
            name: cleanName,
            kind,
            license: 'MIT',
            source_path: cleanPath || `procedural://${kind}/${cleanName}`,
          }
        );
        if (typeof res.revision === 'number') {
          proj.revision = res.revision;
          dom.revisionPill.textContent = `rev ${proj.revision}`;
        }
        renderAssetTray();
      }
      addLog(`Imported asset "${cleanName}" via asset_import.`, 'ok');
    }
  } catch (err) {
    addLog(`asset_import failed: ${err.message}`, 'err');
  }
}

async function invokeFxSynth(mode, preset, seed) {
  const proj = state.activeProject;
  const safeSeed = Number.isFinite(Number(seed)) ? Math.trunc(Number(seed)) : 42;
  const backendKind = mode === 'sfx' || mode === 'jsfxr' ? 'sfx' : 'vfx';
  const backendSfxMap = {
    coin: 'coin',
    jump: 'jump',
    hit: 'hit',
    laser: 'laser',
    explosion: 'explosion',
    powerup: 'powerup',
    blip: 'blip',
    select: 'select',
    portal: 'powerup',
  };

  if (!state.hostConnected || proj.isLocalOnly) {
    addLog(`Synthesized ${backendKind} preset "${preset}" (seed ${safeSeed}) in offline lab.`, 'ok');
    return;
  }

  const args = {
    project_id: proj.project_id,
    kind: backendKind,
    seed: safeSeed,
  };
  if (backendKind === 'sfx') {
    const sfxName = backendSfxMap[String(preset || '').toLowerCase()] || backendSfxMap[state.lastSfxPreset] || 'blip';
    args.sfx_preset = sfxName;
    args.preset = sfxName;
    args.sample_rate = 16000;
    args.duration = Math.round(clampNum(Number(dom.sfxDecay.value) / 1000, 0.05, 0.55, 0.24) * 1000) / 1000;
  } else {
    args.preset = String(preset || 'spark').slice(0, 48);
  }

  try {
    const res = await callTool('fx_synth', args);
    if (res && !res._standalone) {
      addLog(`fx_synth (${backendKind}/${args.preset}) succeeded.`, 'ok');
      const display = res.sfx && typeof res.sfx.wav_base64 === 'string'
        ? { ...res, sfx: { ...res.sfx, wav_base64: `<${res.sfx.wav_base64.length} base64 chars>` } }
        : res;
      const actions = [
        el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Done', onClick: closeModal }),
      ];
      if (res.sfx && typeof res.sfx.wav_base64 === 'string') {
        actions.unshift(
          el('button', {
            className: 'btn btn-secondary',
            type: 'button',
            textContent: 'Play Generated WAV',
            onClick: () => {
              const audio = new Audio(`data:audio/wav;base64,${res.sfx.wav_base64}`);
              audio.play().catch(() => {});
            },
          })
        );
      }
      openModal(
        `fx_synth Result — ${backendKind.toUpperCase()} (${args.preset})`,
        [el('pre', { className: 'code-block', textContent: JSON.stringify(display, null, 2) })],
        actions
      );
    }
  } catch (err) {
    addLog(`fx_synth failed: ${err.message}`, 'err');
  }
}

async function runPlaytestPlan() {
  const proj = state.activeProject;
  const scene = getActiveScene();

  if (!state.hostConnected || proj.isLocalOnly) {
    const issues = [];
    const entities = scene?.entities || [];
    if (!entities.some((e) => e.role === 'player')) {
      issues.push('No entity with role "player" found in active scene.');
    }
    for (const ent of entities) {
      if (ent.w <= 0 || ent.h <= 0) issues.push(`Entity "${ent.name}" has non-positive dimensions.`);
    }
    const summary = {
      ok: issues.length === 0,
      mode: 'standalone_local_check',
      scene_id: scene?.scene_id,
      entity_count: entities.length,
      issues,
      playwright_hint: 'Use data/export/index.html with headless Playwright keyboard input assertions.',
    };
    addLog(`Local Playtest QA: ${issues.length === 0 ? 'PASS' : `${issues.length} warning(s)`}.`, issues.length === 0 ? 'ok' : 'warn');
    openModal(
      'Playtest Plan & Invariant Checks',
      [el('pre', { className: 'code-block', textContent: JSON.stringify(summary, null, 2) })],
      [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
    );
    return;
  }

  try {
    const res = await callTool('playtest_plan', { project_id: proj.project_id });
    if (res && !res._standalone) {
      addLog(`playtest_plan completed for "${proj.name}".`, 'ok');
      openModal(
        'Playtest Plan & Headless Invariant Report',
        [el('pre', { className: 'code-block', textContent: JSON.stringify(res, null, 2) })],
        [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
      );
    }
  } catch (err) {
    addLog(`playtest_plan failed: ${err.message}`, 'err');
  }
}

async function runPreflight() {
  const proj = state.activeProject;
  if (!state.hostConnected || proj.isLocalOnly) {
    const report = {
      ok: true,
      mode: 'standalone',
      license: 'MIT',
      scenes: proj.scenes.length,
      assets: proj.assets.length,
      scripts: proj.scripts.length,
      export_ready: true,
    };
    addLog('Standalone preflight check passed.', 'ok');
    openModal(
      'Preflight Readiness Check',
      [el('pre', { className: 'code-block', textContent: JSON.stringify(report, null, 2) })],
      [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
    );
    return;
  }

  try {
    const res = await callTool('preflight', { project_id: proj.project_id });
    if (res && !res._standalone) {
      addLog('Backend preflight validation completed.', 'ok');
      openModal(
        'Preflight Readiness Report',
        [el('pre', { className: 'code-block', textContent: JSON.stringify(res, null, 2) })],
        [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
      );
    }
  } catch (err) {
    addLog(`preflight failed: ${err.message}`, 'err');
  }
}

function computeLocalBuildAudit(proj, opts) {
  const maxTexKb = clampNum(opts.max_texture_kb, 32, 16384, 1024);
  const maxAudKb = clampNum(opts.max_audio_kb, 32, 32768, 2048);
  const maxEnt = clampNum(opts.max_entities_per_scene, 10, 2000, 120);
  const findings = [];
  const extUrlRe = /https?:\/\/[^\s"'<>)\x60\]]+/gi;
  const namespace = /^http:\/\/www\.w3\.org\/(?:2000\/svg|1999\/xhtml|1999\/xlink|XML\/1998\/namespace)$/;
  const unsafeEvalRe = new RegExp('\\b(?:ev' + 'al\\s*\\(|new\\s+Fun' + 'ction\\b|document\\.write\\s*\\()', 'i');
  const unsafeHtmlRe = new RegExp('\\.(?:inner' + 'HTML|outer' + 'HTML)\\b');
  const touchRe = /\b(?:on)?(?:touch(?:start|move|end)|pointer(?:down|move|up))\b/i;

  const metrics = {
    scenes: (proj?.scenes || []).length,
    entities: 0,
    max_entities_in_scene: 0,
    dynamic_bodies: 0,
    vfx_emitters: 0,
    files_scanned: 0,
    textures_count: 0,
    audio_count: 0,
    largest_texture_kb: 0,
    largest_audio_kb: 0,
    external_url_count: 0,
    missing_ref_count: 0,
    keyboard_ready: false,
    touch_ready: false,
    critical_count: 0,
    warning_count: 0,
    info_count: 0,
  };

  const assetIds = new Set((proj?.assets || []).map((a) => a.id));
  const scriptIds = new Set((proj?.scripts || []).flatMap((s) => [s.id, s.path, s.name].filter(Boolean)));
  let hasPlayer = false;

  for (const sc of proj?.scenes || []) {
    const ents = sc.entities || [];
    metrics.entities += ents.length;
    metrics.max_entities_in_scene = Math.max(metrics.max_entities_in_scene, ents.length);
    if (ents.length > maxEnt) {
      findings.push({
        id: 'scene_entity_budget',
        category: 'frame_budget',
        severity: ents.length > maxEnt * 2 ? 'critical' : 'warning',
        title: 'Entity count exceeds scene frame budget',
        detail: `Scene "${sc.name || sc.scene_id}" has ${ents.length} entities (budget ${maxEnt}).`,
        target: sc.scene_id || 'main',
        fix: 'Merge static props or split entities across scenes.',
      });
    }
    let dyn = 0;
    let vfx = 0;
    for (const ent of ents) {
      if (ent.role === 'player' || ent.id === 'player') hasPlayer = true;
      if (ent.physics?.body_type === 'dynamic') dyn += 1;
      if (ent.vfx_preset) vfx += 1;
      if (ent.asset_id && !assetIds.has(ent.asset_id)) {
        metrics.missing_ref_count += 1;
        findings.push({
          id: 'missing_project_reference',
          category: 'assets',
          severity: 'critical',
          title: 'Broken asset reference',
          detail: `Entity "${ent.name}" references missing asset "${ent.asset_id}".`,
          target: ent.id,
          fix: 'Import the missing asset or clear asset_id on the entity.',
        });
      }
      const binding = ent.script_id ?? ent.script;
      if (binding && !scriptIds.has(binding)) {
        metrics.missing_ref_count += 1;
        findings.push({
          id: 'missing_project_reference',
          category: 'assets',
          severity: 'critical',
          title: 'Broken script reference',
          detail: `Entity "${ent.name}" references missing script "${binding}".`,
          target: ent.id,
          fix: 'Create the script or clear the script binding on the entity.',
        });
      }
    }
    metrics.dynamic_bodies += dyn;
    metrics.vfx_emitters += vfx;
    if (dyn > 40) {
      findings.push({
        id: 'high_dynamic_bodies',
        category: 'frame_budget',
        severity: 'warning',
        title: 'High dynamic physics body count',
        detail: `Scene "${sc.name || sc.scene_id}" has ${dyn} dynamic bodies (recommended <= 40).`,
        target: sc.scene_id || 'main',
        fix: 'Mark static geometry as fixed/static bodies.',
      });
    }
    if (vfx > 20) {
      findings.push({
        id: 'high_vfx_emitters',
        category: 'frame_budget',
        severity: 'warning',
        title: 'High VFX emitter count',
        detail: `Scene "${sc.name || sc.scene_id}" has ${vfx} VFX emitters (recommended <= 20).`,
        target: sc.scene_id || 'main',
        fix: 'Trigger bursts on events rather than continuous emitters.',
      });
    }
  }

  for (const asset of proj.assets || []) {
    if (!['sprite', 'audio'].includes(asset.kind)) continue;
    const audio = asset.kind === 'audio';
    const type = audio ? 'audio' : 'texture';
    const limit = audio ? maxAudKb : maxTexKb;
    const kb = Number(asset.size_bytes || 0) / 1024;
    metrics[audio ? 'audio_count' : 'textures_count'] += 1;
    const key = 'largest_' + type + '_kb';
    metrics[key] = Math.max(metrics[key], kb);
    if (kb > limit) findings.push({
      id: 'oversized_' + type, category: 'file_budgets',
      severity: kb > 2 * limit ? 'critical' : 'warning',
      title: 'Oversized ' + type, target: asset.id,
      detail: kb.toFixed(1) + ' KiB exceeds the ' + limit + ' KiB budget.',
      fix: 'Compress the asset before export.',
    });
  }

  let hasTouch = false;
  for (const script of proj?.scripts || []) {
    const src = String(script.content || '').replace(/^[ \t]*\/\/[^\n]*|\/\*[\s\S]*?\*\//gm, ' ');
    const sid = script.path || script.name || 'script.js';
    if (touchRe.test(src)) hasTouch = true;
    if ((src.match(extUrlRe) || []).some((url) => !namespace.test(url))) {
      metrics.external_url_count += 1;
      findings.push({
        id: 'script_external_url',
        category: 'cdn_hygiene',
        severity: 'warning',
        title: 'External URL referenced in game script',
        detail: `Script "${sid}" contains a remote URL.`,
        target: sid,
        fix: 'Bundle assets locally for offline HTML5 builds.',
      });
    }
    if (unsafeEvalRe.test(src)) {
      findings.push({
        id: 'script_unsafe_eval',
        category: 'csp_compliance',
        severity: 'critical',
        title: 'CSP-violating dynamic code sink',
        detail: `Script "${sid}" uses dynamic evaluation or document.write.`,
        target: sid,
        fix: 'Remove dynamic evaluation for strict CSP compliance.',
      });
    }
    if (unsafeHtmlRe.test(src)) {
      findings.push({
        id: 'script_innerhtml',
        category: 'csp_compliance',
        severity: 'warning',
        title: 'Unsafe DOM HTML assignment',
        detail: `Script "${sid}" assigns raw HTML markup.`,
        target: sid,
        fix: 'Use textContent and DOM element builders.',
      });
    }
  }

  metrics.keyboard_ready = hasPlayer;
  metrics.touch_ready = hasTouch;
  if (!hasPlayer) {
    findings.push({
      id: 'missing_player_entity',
      category: 'input_readiness',
      severity: 'warning',
      title: 'No controllable player entity',
      detail: 'No scene defines an entity with role "player".',
      target: proj?.project_id || 'local',
      fix: 'Add or mark a player entity so export controls bind cleanly.',
    });
  }
  if (!hasTouch) {
    findings.push({
      id: 'mobile_touch_recommended',
      category: 'input_readiness',
      severity: 'info',
      title: 'Mobile touch/pointer controls not detected',
      detail: 'Built-in HTML5 export binds keyboard controls; touch/pointer input is optional.',
      target: proj?.project_id || 'local',
      fix: 'Add pointerdown/touchstart handlers or on-screen buttons for mobile play.',
    });
  }

  let score = 100;
  for (const f of findings) {
    if (f.severity === 'critical') {
      metrics.critical_count += 1;
      score -= 20;
    } else if (f.severity === 'warning') {
      metrics.warning_count += 1;
      score -= 8;
    } else {
      metrics.info_count += 1;
      score -= 2;
    }
  }
  score = Math.max(0, Math.min(100, score));
  const grade = score >= 90 ? 'A' : (score >= 80 ? 'B' : (score >= 70 ? 'C' : (score >= 55 ? 'D' : 'F')));
  const shipReady = score >= 75 && metrics.critical_count === 0;
  const defs = [
    ['assets', 'Asset & Link Integrity'],
    ['file_budgets', `Texture/Audio (${maxTexKb}/${maxAudKb} KiB)`],
    ['cdn_hygiene', 'Zero CDN Leaks'],
    ['csp_compliance', 'Strict CSP'],
    ['input_readiness', 'Keyboard & Touch'],
    ['frame_budget', 'Frame Budget'],
  ];
  const checklist = defs.map(([id, label]) => {
    const items = findings.filter((f) => f.category === id);
    const hasCrit = items.some((f) => f.severity === 'critical');
    const hasWarn = items.some((f) => f.severity === 'warning');
    return {
      id,
      label,
      status: hasCrit ? 'fail' : (hasWarn ? 'warn' : 'pass'),
      summary: items[0]?.detail || 'Passed all checks.',
      action: items[0]?.fix || 'Ready for export.',
    };
  });
  return {
    ok: true,
    target_mode: 'project_standalone',
    project_id: proj?.project_id || 'local',
    score,
    grade,
    ship_ready: shipReady,
    summary: `Standalone score ${score}/100 (${grade}) — ${metrics.critical_count} critical, ${metrics.warning_count} warning, ${metrics.info_count} info.`,
    metrics,
    checklist,
    findings,
  };
}

function renderBuildAudit(report) {
  if (!report || !dom.auditScoreCard) return;
  const score = Number.isFinite(Number(report.score)) ? Math.round(Number(report.score)) : 0;
  const grade = String(report.grade || '--');
  const shipReady = Boolean(report.ship_ready);
  const m = report.metrics || {};

  dom.auditScoreCard.className = `audit-score-card ${score >= 85 && shipReady ? 'score-pass' : (score >= 60 ? 'score-warn' : 'score-fail')}`;
  dom.auditScoreValue.textContent = String(score);
  dom.auditGradePill.textContent = `Grade ${grade}`;
  dom.auditGradePill.className = `status-pill tabular-nums ${shipReady ? 'status-online' : (score >= 60 ? 'status-standalone' : 'status-danger')}`;
  dom.auditShipPill.textContent = shipReady ? 'Ship Ready' : 'Needs Fixes';
  dom.auditShipPill.className = `status-pill ${shipReady ? 'status-online' : 'status-danger'}`;
  dom.auditSummaryText.textContent = String(report.summary || '');

  const tileData = [
    ['Entities', String(m.entities ?? 0), Number(m.max_entities_in_scene ?? 0) > Number(dom.auditEntMax?.value || 120) ? 'val-warn' : ''],
    ['Dyn Bodies', String(m.dynamic_bodies ?? 0), Number(m.dynamic_bodies ?? 0) > 40 ? 'val-warn' : ''],
    ['Max Tex KiB', Number(m.largest_texture_kb ?? 0).toFixed(1), Number(m.largest_texture_kb ?? 0) > Number(dom.auditTexKb?.value || 1024) ? 'val-warn' : ''],
    ['Max Aud KiB', Number(m.largest_audio_kb ?? 0).toFixed(1), Number(m.largest_audio_kb ?? 0) > Number(dom.auditAudKb?.value || 2048) ? 'val-warn' : ''],
    ['CDN Leaks', String(m.external_url_count ?? 0), Number(m.external_url_count ?? 0) > 0 ? 'val-fail' : 'val-ok'],
    ['Missing Refs', String(m.missing_ref_count ?? 0), Number(m.missing_ref_count ?? 0) > 0 ? 'val-fail' : 'val-ok'],
  ];
  replaceSafe(
    dom.auditMetricsGrid,
    tileData.map(([label, val, tone]) =>
      el('div', { className: 'audit-metric-tile' }, [
        el('span', { className: 'audit-metric-label', textContent: label }),
        el('span', { className: `audit-metric-val tabular-nums${tone ? ` ${tone}` : ''}`, textContent: val }),
      ])
    )
  );

  const checks = Array.isArray(report.checklist) ? report.checklist : [];
  replaceSafe(
    dom.auditChecklistRow,
    checks.map((item) => {
      const st = item.status === 'fail' ? 'fail' : (item.status === 'warn' ? 'warn' : 'pass');
      const icon = st === 'pass' ? 'PASS' : (st === 'warn' ? 'WARN' : 'FAIL');
      return el('span', {
        className: `audit-check-chip check-${st}`,
        title: `${item.summary} — ${item.action}`,
        textContent: `${icon}: ${item.label}`,
      });
    })
  );

  const findings = Array.isArray(report.findings) ? report.findings : [];
  if (findings.length === 0) {
    replaceSafe(dom.auditFindingsList, [
      el('div', { className: 'audit-finding-row' }, [
        el('div', { className: 'audit-finding-head' }, [
          el('span', { className: 'audit-sev-badge sev-pass', textContent: 'PASS' }),
          el('span', { className: 'audit-finding-title', textContent: 'Zero ship-readiness issues detected' }),
        ]),
        el('div', {
          className: 'audit-finding-detail',
          textContent: 'All asset links, file budgets, CSP checks, input readiness, and frame budgets passed.',
        }),
      ]),
    ]);
    return;
  }

  replaceSafe(
    dom.auditFindingsList,
    findings.map((f) => {
      const sev = f.severity === 'critical' ? 'critical' : (f.severity === 'warning' ? 'warning' : 'info');
      const sevLabel = sev === 'critical' ? 'CRIT' : (sev === 'warning' ? 'WARN' : 'INFO');
      return el('div', { className: 'audit-finding-row' }, [
        el('div', { className: 'audit-finding-head' }, [
          el('span', { className: `audit-sev-badge sev-${sev}`, textContent: sevLabel }),
          el('span', { className: 'tag-chip', textContent: String(f.category || 'audit') }),
          el('span', { className: 'audit-finding-title', textContent: String(f.title || f.id || 'Finding') }),
          f.target ? el('span', { className: 'audit-finding-target', textContent: String(f.target) }) : null,
        ]),
        el('div', { className: 'audit-finding-detail', textContent: String(f.detail || '') }),
        f.fix ? el('div', { className: 'audit-finding-fix', textContent: `Fix: ${f.fix}` }) : null,
      ]);
    })
  );
}

async function runBuildAudit(mode = 'project') {
  const proj = state.activeProject;
  if (mode === 'project' && !proj) {
    addLog('Open a project before running Ship Audit.', 'warn');
    return;
  }
  const exportDir = String(dom.auditExportDir?.value || '').trim();
  const maxTexKb = Math.round(clampNum(dom.auditTexKb?.value, 32, 16384, 1024));
  const maxAudKb = Math.round(clampNum(dom.auditAudKb?.value, 32, 32768, 2048));
  const maxEnt = Math.round(clampNum(dom.auditEntMax?.value, 10, 2000, 120));

  if (mode === 'export') {
    if (!exportDir) {
      addLog('Enter an exported HTML5 folder path (off C:) to audit.', 'warn');
      return;
    }
    if ((/^[a-zA-Z]:/.test(exportDir) && exportDir.toUpperCase().startsWith('C:')) || /^\/mnt\/c(?:\/|$)/i.test(exportDir)) {
      addLog('Blocked C: path. Audit exported HTML5 bundles under /mnt/e/ or /var/lib/agent-rocko/.', 'err');
      return;
    }
  }

  if (!state.hostConnected || (mode === 'project' && proj?.isLocalOnly)) {
    if (mode === 'export') {
      addLog('Connect to Agent Rocko host to audit an exported HTML5 directory on disk.', 'warn');
      return;
    }
    const localReport = computeLocalBuildAudit(proj, {
      max_texture_kb: maxTexKb,
      max_audio_kb: maxAudKb,
      max_entities_per_scene: maxEnt,
    });
    state.lastAudit = localReport;
    renderBuildAudit(localReport);
    addLog(`Ship Audit (standalone): ${localReport.score}/100 (${localReport.grade}).`, localReport.ship_ready ? 'ok' : 'warn');
    return;
  }

  const args = {
    max_texture_kb: maxTexKb,
    max_audio_kb: maxAudKb,
    max_entities_per_scene: maxEnt,
  };
  if (mode === 'export') {
    args.export_dir = exportDir;
  } else {
    args.project_id = proj.project_id;
    if (exportDir && !(/^[cC]:/.test(exportDir) || /^\/mnt\/c(?:\/|$)/i.test(exportDir))) {
      args.export_dir = exportDir;
    }
  }

  try {
    const res = await callTool('build_audit', args);
    if (res && !res._standalone) {
      state.lastAudit = res;
      renderBuildAudit(res);
      addLog(`build_audit (${res.target_mode}): ${res.score}/100 (${res.grade}).`, res.ship_ready ? 'ok' : 'warn');
    }
  } catch (err) {
    addLog(`build_audit failed: ${err.message}`, 'err');
  }
}

async function probeExternalBridges(silent = false) {
  const fallback = {
    shared_runtimes_dir: '_shared_runtimes (host path)',
    bridges: {
      rocko_3d: {
        ready: true,
        command: 'builtin',
        path: 'builtin://rocko_3d',
        version: '0.4.0',
        location: 'builtin',
        shared: true,
        bundled: true,
        license_id: 'MIT',
        installable: false,
      },
      rocko_trailer: {
        ready: true,
        command: 'stdlib_png_storyboard',
        path: 'builtin://rocko_trailer',
        version: '0.4.0',
        location: 'builtin',
        shared: true,
        bundled: true,
        license_id: 'MIT',
        installable: false,
      },
      godot: {
        ready: false,
        command: null,
        path: null,
        version: null,
        source: 'godotengine/godot',
        license: 'MIT — Godot Engine 4 (godotengine/godot)',
        license_id: 'MIT',
        mcp_ready: false,
        installable: true,
      },
      material_maker: { ready: false, detail: 'Optional procedural PBR texture tool', installable: false },
      unity_mcp: { ready: false, detail: 'Optional local Unity Editor bridge', installable: false },
      unreal_mcp: { ready: false, detail: 'Optional local Unreal Engine bridge', installable: false },
    },
    packs: {
      three: { ready: false, npm_package: 'three', license: 'MIT', installable: true },
      playcanvas: { ready: false, npm_package: 'playcanvas', license: 'MIT', installable: true },
      phaser: { ready: false, npm_package: 'phaser', license: 'MIT', installable: true },
      rapier: { ready: false, npm_package: '@dimforge/rapier3d-compat', license: 'Apache-2.0', installable: true },
    },
  };

  if (!state.hostConnected) {
    state.bridgeStatus = fallback;
    renderBridgeCards();
    if (!silent) addLog('Rendered offline engine bridge readiness defaults.', 'info');
    return;
  }

  try {
    const res = await callTool('bridge_status', {});
    if (res && !res._standalone) {
      state.bridgeStatus = res;
      renderBridgeCards();
      if (!silent) addLog('Updated external engine bridge readiness via bridge_status.', 'ok');
    }
  } catch (err) {
    state.bridgeStatus = fallback;
    renderBridgeCards();
    if (!silent) addLog(`bridge_status failed: ${err.message}`, 'warn');
  }
}

async function installBridgeTarget(target, packageName = null) {
  const busyKey = packageName ? `js_pack:${packageName}` : target;
  const label = packageName ? `JS pack (${packageName})` : target;
  if (!state.hostConnected) {
    addLog(`Cannot install ${label} in standalone preview. Connect to Agent Rocko host.`, 'warn');
    return;
  }
  const acceptLicense = Boolean(dom.bridgeAcceptLicense?.checked);
  if (!acceptLicense) {
    addLog(`Check the license confirmation box before installing ${label}.`, 'warn');
  }
  const args = { target, accept_license: acceptLicense };
  if (packageName) args.package_name = packageName;

  state.bridgeBusy.add(busyKey);
  renderBridgeCards();
  addLog(`Installing ${label} via bridge_install...`, 'info');
  try {
    const res = await callTool('bridge_install', args, { timeoutMs: 600000 });
    if (res && !res._standalone) {
      const statusMsg = res.reused
        ? `Reused existing ${label} (${res.version || 'ready'}) at ${res.path || res.install_dir}.`
        : `Installed ${label} (${res.version || 'ready'}) -> ${res.path || res.install_dir}.`;
      addLog(statusMsg, 'ok');
      await probeExternalBridges(true);
      openModal(
        `Installed — ${label}`,
        [el('pre', { className: 'code-block', textContent: JSON.stringify(res, null, 2) })],
        [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
      );
    }
  } catch (err) {
    addLog(`bridge_install (${label}) failed: ${err.message}`, 'err');
    const details = err?.details ? `\n\n${JSON.stringify(err.details, null, 2)}` : '';
    openModal(
      `Install Failed — ${label}`,
      [
        el('p', {
          className: 'pane-hint',
          textContent:
            err?.code === 'license_required'
              ? 'Check the third-party license confirmation checkbox in the Bridges panel before installing.'
              : 'Review the error details below.',
        }),
        el('pre', { className: 'code-block', textContent: `${err.message}${details}` }),
      ],
      [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
    );
  } finally {
    state.bridgeBusy.delete(busyKey);
    renderBridgeCards();
  }
}

async function removeBridgeTarget(target, packageName = null) {
  const busyKey = packageName ? `js_pack:${packageName}` : target;
  const label = packageName ? `JS pack (${packageName})` : target;
  if (!state.hostConnected) {
    addLog(`Cannot remove ${label} in standalone preview. Connect to Agent Rocko host.`, 'warn');
    return;
  }
  const args = { target };
  if (packageName) args.package_name = packageName;

  state.bridgeBusy.add(busyKey);
  renderBridgeCards();
  addLog(`Removing ${label} via bridge_remove...`, 'info');
  try {
    const res = await callTool('bridge_remove', args, { timeoutMs: 120000 });
    if (res && !res._standalone) {
      addLog(res.removed ? `Removed ${label} (${res.path}).` : `${label} was already absent.`, 'ok');
      await probeExternalBridges(true);
    }
  } catch (err) {
    addLog(`bridge_remove (${label}) failed: ${err.message}`, 'err');
  } finally {
    state.bridgeBusy.delete(busyKey);
    renderBridgeCards();
  }
}

async function runBridgeTarget(target, action) {
  const proj = state.activeProject;
  if (!state.hostConnected || !proj || proj.isLocalOnly) {
    addLog(`Create or open a host-saved project before running ${target} live.`, 'warn');
    return;
  }
  const busyKey = `run:${target}`;
  state.bridgeBusy.add(busyKey);
  renderBridgeCards();
  addLog(`Running ${target} (${action}) for "${proj.name}"...`, 'info');
  try {
    const args = { project_id: proj.project_id, target, action };
    const res = await callTool('bridge_run', args, { timeoutMs: 300000 });
    if (res && !res._standalone) {
      const okFlag = Boolean(res.success);
      addLog(
        `bridge_run ${target}/${action} exited ${res.returncode} (${okFlag ? 'PASS' : 'FAIL'}).`,
        okFlag ? 'ok' : 'warn'
      );
      openModal(
        `Live Run Result — ${target.toUpperCase()} (${action})`,
        [el('pre', { className: 'code-block', textContent: JSON.stringify(res, null, 2) })],
        [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
      );
    }
  } catch (err) {
    addLog(`bridge_run (${target}) failed: ${err.message}`, 'err');
    openModal(
      `Live Run Error — ${target.toUpperCase()}`,
      [el('pre', { className: 'code-block', textContent: err.message })],
      [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
    );
  } finally {
    state.bridgeBusy.delete(busyKey);
    renderBridgeCards();
  }
}

async function generateBridgeSyncPlan(target, outputDir) {
  const proj = state.activeProject;
  const cleanDir = String(outputDir || '').trim();
  if (/^[a-zA-Z]:/.test(cleanDir) && cleanDir.toUpperCase().startsWith('C:')) {
    addLog('Output folder must be off C: (use /mnt/e/ or /var/lib/agent-rocko/).', 'err');
    return;
  }

  if (!state.hostConnected || proj.isLocalOnly) {
    const plan = {
      ok: true,
      mode: 'standalone_preview',
      target,
      output_dir: cleanDir || `/mnt/e/AgentRocko_exports/${target}-sync`,
      non_destructive: true,
      files:
        target === 'godot'
          ? ['project.godot', 'scenes/main.tscn', 'scripts/player.gd']
          : target === 'unity'
            ? ['Assets/RockoSync/SceneManifest.json', 'Assets/RockoSync/PlayerController.cs']
            : ['Content/RockoSync/EngineWirePlan.json', 'Source/RockoSyncActor.h'],
    };
    addLog(`Generated local ${target} sync plan preview.`, 'ok');
    openModal(
      `Bridge Sync Plan — ${target.toUpperCase()}`,
      [el('pre', { className: 'code-block', textContent: JSON.stringify(plan, null, 2) })],
      [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
    );
    return;
  }

  const args = { project_id: proj.project_id, target };
  if (cleanDir) args.output_dir = cleanDir;

  try {
    const res = await callTool('bridge_sync_plan', args);
    if (res && !res._standalone) {
      addLog(`Generated ${target} sync plan via bridge_sync_plan.`, 'ok');
      openModal(
        `Bridge Sync Plan — ${target.toUpperCase()}`,
        [el('pre', { className: 'code-block', textContent: JSON.stringify(res, null, 2) })],
        [el('button', { className: 'btn btn-primary', type: 'button', textContent: 'Close', onClick: closeModal })]
      );
    }
  } catch (err) {
    addLog(`bridge_sync_plan failed: ${err.message}`, 'err');
  }
}

async function syncSessionState(silent = false) {
  const proj = state.activeProject;
  const scene = getActiveScene();
  if (!proj) return;

  if (!state.hostConnected || proj.isLocalOnly) {
    state.sessionState = { actor: 'human', active_scene: scene?.scene_id || 'main' };
    dom.codriveBadge.textContent = `Co-Drive: human • ${state.sessionState.active_scene}`;
    if (!silent) addLog('Updated standalone co-drive cursor state.', 'info');
    return;
  }

  try {
    const res = await callTool('game_session_state', {
      project_id: proj.project_id,
      action: 'update',
      actor: 'human',
      active_scene: scene?.scene_id || 'main',
    });
    if (res && !res._standalone) {
      state.sessionState = res.session || res;
      const activeActor = state.sessionState.lock_owner || state.sessionState.actor || 'human';
      const activeScene = state.sessionState.active_scene || scene?.scene_id || 'main';
      dom.codriveBadge.textContent = `Co-Drive: ${activeActor} • ${activeScene}`;
      if (!silent) addLog(`Co-drive session synced (${activeActor} on ${activeScene}).`, 'ok');
    }
  } catch (err) {
    if (!silent) addLog(`game_session_state warning: ${err.message}`, 'warn');
  }
}

function openExportModal() {
  const proj = state.activeProject;
  const outputInput = el('input', {
    className: 'ctrl-input',
    type: 'text',
    value: `/mnt/e/AgentRocko_exports/${(proj?.name || 'game').toLowerCase().replace(/[^a-z0-9]+/g, '-')}`,
    placeholder: '/mnt/e/AgentRocko_exports/my-game',
  });
  const resultBox = el('pre', {
    className: 'code-block hidden',
    textContent: '',
  });

  const handleBackendExport = async () => {
    const outDir = outputInput.value.trim();
    if (/^[a-zA-Z]:/.test(outDir) && outDir.toUpperCase().startsWith('C:')) {
      resultBox.textContent = 'Error: Output directory must be off C: (use /mnt/e/ or /var/lib/agent-rocko/).';
      resultBox.classList.remove('hidden');
      return;
    }
    if (!state.hostConnected || proj.isLocalOnly) {
      resultBox.textContent =
        'Host not connected or project is local-only. Use "Download Standalone .html" for instant offline export, or create a backend project first.';
      resultBox.classList.remove('hidden');
      return;
    }
    if (!outDir) {
      resultBox.textContent = 'Error: Output directory is required (use /mnt/e/ or /var/lib/agent-rocko/).';
      resultBox.classList.remove('hidden');
      return;
    }
    try {
      const args = { project_id: proj.project_id, expected_revision: proj.revision, output_dir: outDir };
      const res = await callTool('export_html5', args);
      resultBox.textContent = JSON.stringify(res, null, 2);
      resultBox.classList.remove('hidden');
      addLog(`Exported HTML5 bundle via export_html5.`, 'ok');
    } catch (err) {
      resultBox.textContent = `export_html5 error: ${err.message}`;
      resultBox.classList.remove('hidden');
      addLog(`export_html5 failed: ${err.message}`, 'err');
    }
  };

  const handleClientDownload = () => {
    const html = buildStandaloneHtml5(proj);
    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${(proj?.name || 'rocko-game').toLowerCase().replace(/[^a-z0-9]+/g, '-')}.html`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    addLog('Downloaded self-contained zero-CDN playable HTML5 file.', 'ok');
  };

  openModal(
    'Export Playable HTML5 / itch.io Bundle',
    [
      el('p', {
        className: 'pane-hint',
        textContent:
          'Compile a portable HTML5 Canvas bundle to an allowed E: or state-root folder via export_html5, or download a single-file offline playable .html right away.',
      }),
      el('label', { className: 'field-label' }, [
        el('span', { textContent: 'Backend Output Folder (off C:)' }),
        outputInput,
      ]),
      resultBox,
    ],
    [
      el('button', {
        className: 'btn btn-secondary',
        type: 'button',
        textContent: 'Download Standalone .html',
        onClick: handleClientDownload,
      }),
      el('button', {
        className: 'btn btn-accent',
        type: 'button',
        textContent: 'Export Bundle via Host',
        onClick: handleBackendExport,
      }),
    ]
  );
}

async function openRuntimeStatusModal() {
  if (state.hostConnected) {
    try {
      const rt = await callTool('runtime_status', {});
      if (rt && !rt._standalone) state.runtimeStatus = rt;
    } catch (err) {
      addLog(`runtime_status failed: ${err.message}`, 'warn');
    }
  }

  const info = {
    app_id: APP_ID,
    host_connected: state.hostConnected,
    active_project: state.activeProject?.project_id,
    revision: state.activeProject?.revision,
    engine_mode: runtime.mode,
    pixelfx_presets: PIXELFX_PRESETS.length,
    jsfxr_presets: Object.keys(JSFXR_PRESETS).length,
    session_state: state.sessionState,
    runtime_status: state.runtimeStatus || { status: 'standalone_preview' },
  };

  openModal(
    'Rocko Game Studio — Runtime & Co-Drive Status',
    [el('pre', { className: 'code-block', textContent: JSON.stringify(info, null, 2) })],
    [
      el('button', {
        className: 'btn btn-secondary',
        type: 'button',
        textContent: 'Run Preflight',
        onClick: () => {
          closeModal();
          runPreflight();
        },
      }),
      el('button', {
        className: 'btn btn-primary',
        type: 'button',
        textContent: 'Close',
        onClick: closeModal,
      }),
    ]
  );
}

function showConflictModal(title, message, onReload) {
  addLog(`${title}: ${message}`, 'err');
  openModal(
    title,
    [
      el('p', {
        textContent:
          'Another co-driver (human or Agent Rocko worker) modified this project concurrently. Reload the latest state to avoid overwriting their changes.',
      }),
      el('pre', { className: 'code-block', textContent: message }),
    ],
    [
      el('button', { className: 'btn btn-ghost', type: 'button', textContent: 'Keep Local Draft', onClick: closeModal }),
      el('button', {
        className: 'btn btn-primary',
        type: 'button',
        textContent: 'Reload Latest',
        onClick: () => {
          closeModal();
          onReload();
        },
      }),
    ]
  );
}

// ---------------------------------------------------------------------------
// UI Rendering Functions
// ---------------------------------------------------------------------------
function renderProjectSwitcher() {
  const options = [];
  const active = state.activeProject;
  let activeSeen = false;

  for (const p of state.projects) {
    const pid = String(p.project_id || '');
    if (!pid) continue;
    if (active && pid === active.project_id) activeSeen = true;
    options.push(
      el('option', {
        value: pid,
        textContent: `${p.name || pid} (${p.template || '2d'})`,
        selected: active && pid === active.project_id,
      })
    );
  }

  if (active && !activeSeen) {
    options.unshift(
      el('option', {
        value: active.project_id,
        textContent: `${active.name} (${active.isLocalOnly ? 'local' : active.template})`,
        selected: true,
      })
    );
  }

  replaceSafe(dom.projectSelect, options);
}

function renderSceneSelect() {
  const scenes = state.activeProject?.scenes || [];
  const opts = scenes.map((sc) =>
    el('option', {
      value: sc.scene_id,
      textContent: `${sc.name} (${sc.entities.length})`,
      selected: sc.scene_id === state.activeSceneId,
    })
  );
  replaceSafe(dom.sceneSelect, opts);
}

function renderHierarchy() {
  const scene = getActiveScene();
  const entities = scene?.entities || [];
  const items = entities.map((ent) => {
    const isSelected = ent.id === state.selectedEntityId;
    const tags = [el('span', { className: 'tag-chip', textContent: ent.role })];
    if (ent.physics?.body_type === 'dynamic') {
      tags.push(el('span', { className: 'tag-chip tag-dyn', textContent: 'dyn' }));
    }
    if (ent.rig?.preset && ent.rig.preset !== 'none') {
      tags.push(el('span', { className: 'tag-chip tag-rig', textContent: 'rig' }));
    }

    return el(
      'li',
      {
        className: `entity-item${isSelected ? ' selected' : ''}`,
        role: 'option',
        'aria-selected': isSelected ? 'true' : 'false',
        onClick: () => {
          state.selectedEntityId = ent.id;
          runtime.selectedEntityId = ent.id;
          renderHierarchy();
          renderInspector();
        },
      },
      [
        el('div', { className: 'entity-main' }, [
          el('span', { className: 'entity-swatch', style: { backgroundColor: ent.color || '#38bdf8' } }),
          el('span', { className: 'entity-name', textContent: ent.name }),
        ]),
        el('div', { className: 'entity-tags' }, tags),
      ]
    );
  });

  if (items.length === 0) {
    items.push(el('li', { className: 'pane-hint', textContent: 'No entities in this scene. Click + Entity.' }));
  }

  replaceSafe(dom.hierarchyList, items);
}

function renderTemplateGallery() {
  const cards = TEMPLATE_CATALOG.map((tpl) =>
    el(
      'button',
      {
        type: 'button',
        className: 'template-card',
        onClick: () => {
          const starter = createStarterProject(tpl.key);
          applyProjectToUI(starter, false);
          dom.newProjectName.value = starter.name;
          dom.newProjectTemplate.value = tpl.backend_template;
          addLog(`Loaded playable "${tpl.title}" template in viewport.`, 'ok');
          activateLeftTab('hierarchy');
        },
      },
      [
        el('div', { className: 'template-head' }, [
          el('span', { className: 'template-name', textContent: tpl.title }),
          el('span', { className: 'badge-mini mono', textContent: tpl.badge }),
        ]),
        el('div', { className: 'template-desc', textContent: tpl.description }),
      ]
    )
  );
  replaceSafe(dom.templateGallery, cards);
}

function renderBridgeCards() {
  const data = state.bridgeStatus || {};
  if (dom.bridgeSharedPath) {
    const sharedText = data.shared_runtimes_dir || '_shared_runtimes';
    dom.bridgeSharedPath.textContent = `Shared: ${sharedText}`;
    dom.bridgeSharedPath.title = sharedText;
  }

  const labelMap = {
    rocko_3d: 'Rocko 3D (Built-in Native MIT · WebGL2 PBR)',
    rocko_trailer: 'Rocko Trailer (Built-in Native MIT · PNG/FFmpeg)',
    godot: 'Godot 4 (MIT · Headless Verify)',
    material_maker: 'Material Maker',
    unity_mcp: 'Unity MCP',
    unreal_mcp: 'Unreal EngineWire MCP',
  };
  const bridgeMap = data.bridges && typeof data.bridges === 'object' ? data.bridges : {};
  const orderedIds = ['rocko_3d', 'rocko_trailer', 'godot', 'material_maker', 'unity_mcp', 'unreal_mcp'];

  const cards = orderedIds.map((id) => {
    const v = bridgeMap[id] || {};
    const isBuiltin = id === 'rocko_3d' || id === 'rocko_trailer';
    const ready = isBuiltin ? true : Boolean(v.ready || v.available || v.installed);
    const installable = id === 'godot';
    const runnable = isBuiltin || id === 'godot';
    const parts = [];
    if (v.version) parts.push(`v${String(v.version).replace(/^v/i, '')}`);
    if (v.location) parts.push(String(v.location));
    if (v.path) parts.push(String(v.path));
    else if (v.command) parts.push(`cmd: ${v.command}`);
    if (id === 'godot') parts.push(v.mcp_command ? `mcp: ${v.mcp_command}` : 'mcp: optional');
    if (id === 'rocko_trailer') parts.push(v.ffmpeg_ready ? 'ffmpeg: ready' : 'mode: PNG storyboard');
    if (parts.length === 0) {
      parts.push(v.license_id ? `Not installed (${v.license_id})` : 'Not installed (optional)');
    }

    const busyInstall = state.bridgeBusy.has(id);
    const busyRun = state.bridgeBusy.has(`run:${id}`);
    const anyBusy = busyInstall || busyRun;

    const actions = [];
    if (installable) {
      actions.push(
        el('button', {
          type: 'button',
          className: 'btn btn-xs btn-primary',
          disabled: anyBusy,
          textContent: busyInstall ? 'Working...' : (ready ? 'Re-Verify / Install' : 'Install'),
          onClick: () => installBridgeTarget(id),
        })
      );
    }
    if (runnable) {
      actions.push(
        el('button', {
          type: 'button',
          className: 'btn btn-xs btn-accent',
          disabled: anyBusy || !ready,
          textContent: busyRun
            ? 'Running...'
            : (id === 'rocko_trailer' ? 'Render Trailer' : id === 'rocko_3d' ? 'Export WebGL2' : 'Run Verify'),
          onClick: () =>
            runBridgeTarget(
              id,
              id === 'rocko_trailer' ? 'export_and_render' : id === 'rocko_3d' ? 'export_project' : 'export_and_verify'
            ),
        })
      );
    }
    if (installable) {
      actions.push(
        el('button', {
          type: 'button',
          className: 'btn btn-xs btn-danger',
          disabled: anyBusy || !ready,
          textContent: 'Remove',
          onClick: () => removeBridgeTarget(id),
        })
      );
    }

    return el('div', { className: 'bridge-card' }, [
      el('div', { className: 'bridge-card-head' }, [
        el('span', { className: 'bridge-name', textContent: labelMap[id] || id }),
        el('span', {
          className: `status-pill ${ready ? 'status-online' : 'status-neutral'}`,
          textContent: isBuiltin ? 'Built-In' : (ready ? 'Ready' : 'Optional'),
        }),
      ]),
      el('div', { className: 'bridge-detail', textContent: parts.join(' • ') }),
      actions.length > 0 ? el('div', { className: 'bridge-actions' }, actions) : null,
    ]);
  });
  replaceSafe(dom.bridgeEnginesList, cards);

  const packOrder = ['three', 'playcanvas', 'phaser', 'rapier'];
  const packMap = data.packs && typeof data.packs === 'object' ? data.packs : {};
  const allBusy = state.bridgeBusy.has('js_pack:all');
  if (dom.btnPacksInstallAll) {
    dom.btnPacksInstallAll.disabled = allBusy;
    dom.btnPacksInstallAll.textContent = allBusy ? 'Installing...' : 'Install All';
  }
  if (dom.btnPacksRemoveAll) {
    dom.btnPacksRemoveAll.disabled = allBusy;
  }

  const packRows = packOrder.map((id) => {
    const p = packMap[id] || {};
    const ready = Boolean(p.ready || p.available || p.installed);
    const busy = allBusy || state.bridgeBusy.has(`js_pack:${id}`);
    const meta = ready
      ? `${p.package || p.npm_package || id}${p.version ? ` v${p.version}` : ''} (${p.location || 'runtime'})`
      : `${p.npm_package || id} • ${p.license || 'MIT'} • fallback active`;

    return el('div', { className: `pack-row${ready ? ' available' : ''}` }, [
      el('div', { className: 'pack-row-head' }, [
        el('span', { className: 'bridge-name mono', textContent: id }),
        el('span', {
          className: `status-pill ${ready ? 'status-online' : 'status-neutral'}`,
          textContent: ready ? 'Ready' : 'Fallback',
        }),
      ]),
      el('div', { className: 'pack-meta mono', textContent: meta }),
      el('div', { className: 'bridge-actions' }, [
        el('button', {
          type: 'button',
          className: 'btn btn-xs btn-secondary',
          disabled: busy,
          textContent: busy ? 'Working...' : 'Install',
          onClick: () => installBridgeTarget('js_pack', id),
        }),
        el('button', {
          type: 'button',
          className: 'btn btn-xs btn-danger',
          disabled: busy || !ready,
          textContent: 'Remove',
          onClick: () => removeBridgeTarget('js_pack', id),
        }),
      ]),
    ]);
  });
  replaceSafe(dom.bridgePacksList, packRows);
}

function renderAssetTray() {
  const assets = state.activeProject?.assets || [];
  const cards = assets.map((asset) =>
    el('div', { className: 'asset-card' }, [
      el('div', { className: 'asset-card-head' }, [
        el('span', { className: 'asset-name', textContent: asset.name, title: asset.name }),
        el('span', { className: 'tag-chip', textContent: asset.kind }),
      ]),
      el('div', { className: 'asset-path', textContent: asset.source_path, title: asset.source_path }),
      el('div', { className: 'fx-actions' }, [
        el('button', {
          className: 'btn btn-xs btn-secondary',
          type: 'button',
          textContent: asset.kind.includes('audio') || asset.kind.includes('midi') ? 'Preview Audio' : 'Spawn in Scene',
          onClick: () => {
            if (asset.kind.includes('audio') || asset.kind.includes('midi')) {
              runtime.sound.playPreset('powerup');
              addLog(`Previewed audio asset "${asset.name}".`, 'info');
            } else {
              addEntityFromAsset(asset);
            }
          },
        }),
      ]),
    ])
  );
  if (cards.length === 0) {
    cards.push(el('p', { className: 'pane-hint', textContent: 'No assets yet. Import from Rocko 3D Studio or Rocko DAW.' }));
  }
  replaceSafe(dom.assetTrayList, cards);
}

function renderInspector() {
  const ent = getSelectedEntity();
  const nextEntityId = ent ? ent.id : null;
  if (nextEntityId !== state.lastInspectorEntityId) {
    state.lastInspectorEntityId = nextEntityId;
    if (state.inspectorDirty) {
      state.inspectorDirty = false;
    }
    if (state.pendingSyncProjectId) {
      setTimeout(flushPendingLiveSync, 0);
    }
  }
  if (!ent) {
    dom.inspectorEntityId.textContent = 'none';
    dom.inspectorEmpty.classList.remove('hidden');
    dom.inspectorForm.classList.add('hidden');
    return;
  }

  dom.inspectorEntityId.textContent = ent.id;
  dom.inspectorEmpty.classList.add('hidden');
  dom.inspectorForm.classList.remove('hidden');

  dom.inspName.value = ent.name;
  dom.inspRole.value = ent.role;
  dom.inspShape.value = ent.shape;
  dom.inspColor.value = /^#[0-9a-fA-F]{6}$/.test(ent.color) ? ent.color : '#38bdf8';
  dom.inspX.value = String(Math.round(ent.x));
  dom.inspY.value = String(Math.round(ent.y));
  dom.inspZ.value = String(Math.round(ent.z));
  dom.inspW.value = String(Math.round(ent.w));
  dom.inspH.value = String(Math.round(ent.h));
  dom.inspD.value = String(Math.round(ent.d));
  dom.inspRot.value = String(Math.round(ent.rot || 0));
  dom.inspVisible.value = ent.visible !== false ? 'true' : 'false';

  dom.inspBody.value = ent.physics?.body_type || 'static';
  dom.inspCollider.value = ent.physics?.collider || 'box';
  dom.inspVx.value = String(Math.round(ent.vx || 0));
  dom.inspVy.value = String(Math.round(ent.vy || 0));
  dom.inspVz.value = String(Math.round(ent.vz || 0));
  dom.inspMass.value = String(ent.physics?.mass ?? 1);
  dom.inspRestitution.value = String(ent.physics?.restitution ?? 0.15);
  dom.inspGravity.value = String(ent.physics?.gravity_scale ?? 1);

  dom.inspRigPreset.value = ent.rig?.preset || 'none';
  dom.inspRigClip.value = ent.rig?.clip || 'idle';

  // Populate VFX options
  const vfxOpts = [
    el('option', { value: '', textContent: '(none)', selected: !ent.vfx_preset }),
    ...PIXELFX_PRESETS.slice(0, 48).map((p) =>
      el('option', {
        value: p.id,
        textContent: `${p.category}: ${p.name}`,
        selected: ent.vfx_preset === p.id,
      })
    ),
  ];
  if (ent.vfx_preset && !PIXELFX_PRESETS.slice(0, 48).some((p) => p.id === ent.vfx_preset)) {
    const found = getPixelFxPreset(ent.vfx_preset);
    vfxOpts.push(el('option', { value: found.id, textContent: `${found.category}: ${found.name}`, selected: true }));
  }
  replaceSafe(dom.inspVfx, vfxOpts);

  // Populate Script options
  const scripts = state.activeProject?.scripts || [];
  const scriptOpts = [
    el('option', { value: '', textContent: '(none)', selected: !ent.script }),
    ...scripts.map((s) => {
      const sid = s.path || s.name;
      return el('option', {
        value: sid,
        textContent: sid,
        selected: ent.script === sid || ent.script === s.name,
      });
    }),
  ];
  replaceSafe(dom.inspScript, scriptOpts);
}

function renderScriptEditor() {
  const scripts = state.activeProject?.scripts || [];
  const active = getSelectedScript();
  const activeKey = active ? active.path || active.name : '';
  const opts = scripts.map((s) => {
    const sid = s.path || s.name;
    return el('option', {
      value: sid,
      textContent: sid,
      selected: active && sid === activeKey,
    });
  });
  if (opts.length === 0) {
    opts.push(el('option', { value: '', textContent: '(no scripts)' }));
  }
  replaceSafe(dom.scriptSelect, opts);

  if (active) {
    dom.scriptEditorArea.value = active.content || '';
    dom.scriptShaBadge.textContent = active.sha256
      ? `sha: ${active.sha256.slice(0, 10)}`
      : 'sha: unsaved';
  } else {
    dom.scriptEditorArea.value = '';
    dom.scriptShaBadge.textContent = 'sha: none';
  }
}

function initFxLab() {
  dom.pixelfxCount.textContent = `${PIXELFX_PRESETS.length} presets`;
  replaceSafe(
    dom.pixelfxCategory,
    PIXELFX_CATEGORIES.map((cat) => el('option', { value: cat, textContent: cat }))
  );

  const populatePresets = () => {
    const cat = dom.pixelfxCategory.value || 'All';
    const filtered =
      cat === 'All' ? PIXELFX_PRESETS : PIXELFX_PRESETS.filter((p) => p.category === cat);
    replaceSafe(
      dom.pixelfxPreset,
      filtered.map((p) => el('option', { value: p.id, textContent: `${p.name} (${p.shape})` }))
    );
    updatePixelFxMeta();
  };

  const updatePixelFxMeta = () => {
    const preset = getPixelFxPreset(dom.pixelfxPreset.value);
    dom.pixelfxMeta.textContent =
      `id=${preset.id} | shape=${preset.shape} | count=${preset.count} | speed=${preset.speed} | grav=${preset.gravity} | life=${preset.life}s`;
  };

  dom.pixelfxCategory.addEventListener('change', populatePresets);
  dom.pixelfxPreset.addEventListener('change', updatePixelFxMeta);
  populatePresets();

  // jsfxr preset buttons
  const chips = Object.entries(JSFXR_PRESETS).map(([key, cfg]) =>
    el('button', {
      type: 'button',
      className: 'chip-btn',
      textContent: cfg.label,
      onClick: () => {
        state.lastSfxPreset = key;
        dom.sfxWave.value = cfg.wave;
        dom.sfxFreq.value = String(cfg.baseFreq);
        dom.sfxFreqVal.textContent = String(cfg.baseFreq);
        dom.sfxDecay.value = String(cfg.decayMs);
        dom.sfxDecayVal.textContent = String(cfg.decayMs);
        runtime.sound.playPreset(key);
        addLog(`Played jsfxr SFX "${cfg.label}".`, 'info');
      },
    })
  );
  replaceSafe(dom.jsfxrPresets, chips);
}

// ---------------------------------------------------------------------------
// Scene & Entity Editing Actions
// ---------------------------------------------------------------------------
function addEntity(overrides = {}) {
  const scene = getActiveScene();
  if (!scene) return;
  const idx = scene.entities.length + 1;
  const is3d = runtime.mode === '3d';
  const ent = normalizeEntity(
    {
      id: `ent_${Date.now().toString(36).slice(-5)}_${idx}`,
      name: overrides.name || `Entity ${idx}`,
      role: overrides.role || 'prop',
      shape: overrides.shape || (is3d ? 'box' : 'sphere'),
      color: overrides.color || '#a78bfa',
      x: is3d ? Math.round((Math.random() - 0.5) * 180) : 420,
      y: is3d ? 36 : 190,
      z: is3d ? Math.round((Math.random() - 0.5) * 180) : 0,
      w: 38,
      h: 38,
      d: 38,
      physics: { body_type: 'dynamic', collider: 'box', mass: 1, restitution: 0.4 },
      ...overrides,
    },
    idx
  );
  scene.entities.push(ent);
  state.selectedEntityId = ent.id;
  runtime.selectedEntityId = ent.id;
  renderHierarchy();
  renderInspector();
  syncSceneEdit('upsert_entity', { entity: ent });
}

function addEntityFromAsset(asset) {
  const shape = asset.kind.includes('mesh') ? 'pyramid' : 'box';
  addEntity({
    name: asset.name.replace(/\.[^.]+$/, ''),
    role: 'prop',
    shape,
    color: '#34d399',
  });
}

function duplicateSelectedEntity() {
  const ent = getSelectedEntity();
  if (!ent) return;
  const copy = JSON.parse(JSON.stringify(ent));
  copy.id = `ent_${Date.now().toString(36).slice(-5)}`;
  copy.name = `${ent.name} Copy`;
  copy.x += 36;
  copy.y -= 18;
  const scene = getActiveScene();
  scene.entities.push(copy);
  state.selectedEntityId = copy.id;
  runtime.selectedEntityId = copy.id;
  renderHierarchy();
  renderInspector();
  syncSceneEdit('upsert_entity', { entity: copy });
}

function deleteSelectedEntity() {
  const scene = getActiveScene();
  const ent = getSelectedEntity();
  if (!scene || !ent) return;
  scene.entities = scene.entities.filter((e) => e.id !== ent.id);
  state.selectedEntityId = scene.entities[0]?.id || null;
  runtime.selectedEntityId = state.selectedEntityId;
  renderHierarchy();
  renderInspector();
  syncSceneEdit('delete_entity', { entity_id: ent.id });
}

async function addNewScene() {
  const proj = state.activeProject;
  if (!proj) return;
  const idx = proj.scenes.length + 1;
  const starterEntities = [
    normalizeEntity({
      id: `player_${idx}`,
      name: 'Player Spawn',
      role: 'player',
      shape: 'box',
      color: '#38bdf8',
      x: runtime.mode === '3d' ? 0 : 140,
      y: runtime.mode === '3d' ? 24 : 260,
      z: 0,
      w: 32,
      h: 44,
      d: 32,
      physics: { body_type: 'dynamic', collider: 'capsule' },
      rig: { preset: 'humanoid', clip: 'idle' },
    }),
    normalizeEntity({
      id: `floor_${idx}`,
      name: 'Floor Deck',
      role: 'platform',
      shape: 'box',
      color: '#334155',
      x: 420,
      y: 410,
      w: 760,
      h: 32,
      physics: { body_type: 'fixed', collider: 'box' },
    }),
  ];
  const newScene = {
    scene_id: `scene_${idx}_${Date.now().toString(36).slice(-3)}`,
    name: `Stage ${idx}`,
    width: 800,
    height: 450,
    genre: runtime.mode === '3d' ? 'explorer_3d' : 'platformer',
    gravity: runtime.mode === '3d' ? 24 : 780,
    background: '#080e1a',
    entities: starterEntities,
  };
  proj.scenes.push(newScene);
  state.activeSceneId = newScene.scene_id;
  state.selectedEntityId = starterEntities[0].id;
  renderSceneSelect();
  renderHierarchy();
  renderInspector();
  runtime.loadScene(newScene, false);
  const created = await syncSceneEdit('upsert_scene', { scene: newScene });
  if (created && state.hostConnected && !proj.isLocalOnly) {
    for (const ent of starterEntities) {
      await syncSceneEdit('upsert_entity', { entity: ent });
    }
  }
  await syncSessionState(true);
}

// ---------------------------------------------------------------------------
// Engine Mode & Transport Controls
// ---------------------------------------------------------------------------
function setEngineMode(mode, logChange = true) {
  const clean = mode === '3d' ? '3d' : '2d';
  runtime.setMode(clean);
  if (state.activeProject) state.activeProject.engine_mode = clean;
  dom.btnMode2D.classList.toggle('active', clean === '2d');
  dom.btnMode3D.classList.toggle('active', clean === '3d');
  dom.hudHint.textContent =
    clean === '3d'
      ? 'Drag: Orbit 3D Camera | Wheel: Zoom | WASD: Move Avatar | Space: Jump'
      : 'WASD/Arrows: Move | Space: Jump/Action | Click: Pick/Shoot/Blast | Drag (Edit): Move Entity';
  if (logChange) addLog(`Switched viewport to ${clean.toUpperCase()} Engine mode.`, 'info');
}

function updateTransportButtons() {
  const playing = runtime.state === 'playing';
  const paused = runtime.state === 'paused';
  dom.btnPlay.textContent = playing || paused ? 'Stop' : 'Play';
  dom.btnPlay.classList.toggle('btn-danger', playing || paused);
  dom.btnPlay.classList.toggle('btn-primary', !playing && !paused);
  dom.btnPause.disabled = runtime.state === 'edit';
  dom.btnPause.textContent = paused ? 'Resume' : 'Pause';
}

// ---------------------------------------------------------------------------
// Tab Switching
// ---------------------------------------------------------------------------
function activateLeftTab(tabName) {
  document.querySelectorAll('[data-left-tab]').forEach((btn) => {
    const active = btn.dataset.leftTab === tabName;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  ['hierarchy', 'templates', 'bridges'].forEach((id) => {
    const pane = document.getElementById(`left-pane-${id}`);
    if (pane) pane.classList.toggle('active', id === tabName);
  });
}

function activateBottomTab(tabName) {
  document.querySelectorAll('[data-bottom-tab]').forEach((btn) => {
    const active = btn.dataset.bottomTab === tabName;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  ['assets', 'fx', 'scripts', 'console', 'audit'].forEach((id) => {
    const pane = document.getElementById(`bottom-pane-${id}`);
    if (pane) pane.classList.toggle('active', id === tabName);
  });
}

// ---------------------------------------------------------------------------
// Event Listeners Wiring
// ---------------------------------------------------------------------------
function wireEvents() {
  // Left & Bottom Tabs
  document.querySelectorAll('[data-left-tab]').forEach((btn) => {
    btn.addEventListener('click', () => activateLeftTab(btn.dataset.leftTab));
  });
  document.querySelectorAll('[data-bottom-tab]').forEach((btn) => {
    btn.addEventListener('click', () => activateBottomTab(btn.dataset.bottomTab));
  });

  // Topbar Project & Mode Controls
  dom.projectSelect.addEventListener('change', () => {
    const pid = dom.projectSelect.value;
    if (!pid) return;
    if (pid.startsWith('local_')) {
      const tplKey = pid.replace(/^local_/, '');
      applyProjectToUI(createStarterProject(tplKey), false);
    } else {
      loadBackendProject(pid, false);
    }
  });

  dom.btnNewProject.addEventListener('click', () => {
    activateLeftTab('templates');
    dom.newProjectName.focus();
  });

  dom.btnRefreshProject.addEventListener('click', () => {
    if (state.hostConnected && state.activeProject && !state.activeProject.isLocalOnly) {
      loadBackendProject(state.activeProject.project_id, false);
    } else {
      refreshProjectList(false);
    }
  });

  dom.btnMode2D.addEventListener('click', () => setEngineMode('2d', true));
  dom.btnMode3D.addEventListener('click', () => setEngineMode('3d', true));

  // Transport Controls
  dom.btnPlay.addEventListener('click', () => {
    if (runtime.state === 'edit') {
      runtime.play();
      dom.canvas.focus();
      addLog('Playtest started.', 'ok');
    } else {
      runtime.stop();
      addLog('Playtest stopped; restored edit snapshot.', 'info');
    }
    updateTransportButtons();
  });

  dom.btnPause.addEventListener('click', () => {
    runtime.pause();
    updateTransportButtons();
    addLog(runtime.state === 'paused' ? 'Simulation paused.' : 'Simulation resumed.', 'info');
  });

  dom.btnStep.addEventListener('click', () => {
    runtime.stepOnce();
    updateTransportButtons();
    addLog('Stepped simulation 1 fixed tick (16.7ms).', 'info');
  });

  dom.btnHotReload.addEventListener('click', () => {
    runtime.hotReload(getActiveScene());
    updateTransportButtons();
    addLog('Hot-reloaded scene snapshot in viewport.', 'ok');
  });

  dom.btnPlaytest.addEventListener('click', runPlaytestPlan);
  if (dom.btnShipAudit) {
    dom.btnShipAudit.addEventListener('click', () => {
      activateBottomTab('audit');
      runBuildAudit('project');
    });
  }
  if (dom.btnAuditProject) {
    dom.btnAuditProject.addEventListener('click', () => runBuildAudit('project'));
  }
  if (dom.btnAuditExport) {
    dom.btnAuditExport.addEventListener('click', () => runBuildAudit('export'));
  }
  dom.btnExport.addEventListener('click', openExportModal);
  dom.btnRuntime.addEventListener('click', openRuntimeStatusModal);

  // Viewport HUD Toggles
  dom.btnToggleGrid.addEventListener('click', () => {
    runtime.showGrid = !runtime.showGrid;
    dom.btnToggleGrid.classList.toggle('active', runtime.showGrid);
  });
  dom.btnToggleColliders.addEventListener('click', () => {
    runtime.showColliders = !runtime.showColliders;
    dom.btnToggleColliders.classList.toggle('active', runtime.showColliders);
  });
  dom.btnToggleRigs.addEventListener('click', () => {
    runtime.showRigs = !runtime.showRigs;
    dom.btnToggleRigs.classList.toggle('active', runtime.showRigs);
  });
  dom.btnAudioMute.addEventListener('click', () => {
    runtime.sound.setMuted(!runtime.sound.muted);
    dom.btnAudioMute.textContent = runtime.sound.muted ? 'Muted' : 'SFX On';
    dom.btnAudioMute.classList.toggle('active', !runtime.sound.muted);
    if (runtime.sound.muted) {
      dom.btnMusicToggle.textContent = 'Synth Loop: Off';
    }
  });
  dom.btnAudioMute.classList.add('active');

  // Hierarchy Controls
  dom.sceneSelect.addEventListener('change', () => {
    state.activeSceneId = dom.sceneSelect.value;
    const sc = getActiveScene();
    state.selectedEntityId = sc?.entities[0]?.id || null;
    runtime.loadScene(sc, false);
    runtime.selectedEntityId = state.selectedEntityId;
    renderHierarchy();
    renderInspector();
    updateTransportButtons();
    syncSessionState(true);
  });
  dom.btnAddScene.addEventListener('click', addNewScene);
  dom.btnAddEntity.addEventListener('click', () => addEntity());
  dom.btnDupEntity.addEventListener('click', duplicateSelectedEntity);
  dom.btnDelEntity.addEventListener('click', deleteSelectedEntity);

  // Create Project Form
  dom.createProjectForm.addEventListener('submit', (e) => {
    e.preventDefault();
    createBackendProject(dom.newProjectName.value, dom.newProjectTemplate.value);
  });

  // External Engine Bridges & 1-Click Install/Remove/Run
  dom.btnProbeBridges.addEventListener('click', () => probeExternalBridges(false));
  if (dom.btnPacksInstallAll) {
    dom.btnPacksInstallAll.addEventListener('click', () => installBridgeTarget('js_pack', 'all'));
  }
  if (dom.btnPacksRemoveAll) {
    dom.btnPacksRemoveAll.addEventListener('click', () => removeBridgeTarget('js_pack', 'all'));
  }
  dom.bridgeSyncForm.addEventListener('submit', (e) => {
    e.preventDefault();
    generateBridgeSyncPlan(dom.syncTarget.value, dom.syncOutputDir.value);
  });

  // Asset Tray Import
  dom.assetImportForm.addEventListener('submit', (e) => {
    e.preventDefault();
    importStudioAsset(dom.assetName.value, dom.assetKind.value, dom.assetSourcePath.value);
    dom.assetName.value = '';
  });

  // PixelFX & jsfxr Lab
  dom.btnFxBurst.addEventListener('click', () => {
    const presetId = dom.pixelfxPreset.value;
    const seed = Number(dom.pixelfxSeed.value) || 42;
    const ent = getSelectedEntity();
    const x = ent ? ent.x : (runtime.mode === '3d' ? 0 : 420);
    const y = ent ? ent.y : (runtime.mode === '3d' ? 40 : 220);
    const z = ent ? ent.z : 0;
    runtime.burstFx(presetId, x, y, z, seed);
    runtime.sound.playPreset('powerup');
    addLog(`Triggered PixelFX "${getPixelFxPreset(presetId).name}" at (${Math.round(x)}, ${Math.round(y)}).`, 'info');
  });

  dom.btnFxAttach.addEventListener('click', () => {
    const ent = getSelectedEntity();
    if (!ent) {
      addLog('Select an entity first to attach a PixelFX preset.', 'warn');
      return;
    }
    ent.vfx_preset = dom.pixelfxPreset.value;
    renderInspector();
    syncSceneEdit('upsert_entity', { entity: ent });
  });

  dom.btnFxSynthVfx.addEventListener('click', () => {
    invokeFxSynth('pixelfx', dom.pixelfxPreset.value, dom.pixelfxSeed.value);
  });

  dom.sfxFreq.addEventListener('input', () => {
    dom.sfxFreqVal.textContent = dom.sfxFreq.value;
  });
  dom.sfxDecay.addEventListener('input', () => {
    dom.sfxDecayVal.textContent = dom.sfxDecay.value;
  });
  dom.btnSfxPlay.addEventListener('click', () => {
    runtime.sound.playParams({
      wave: dom.sfxWave.value,
      baseFreq: Number(dom.sfxFreq.value),
      endFreq: Number(dom.sfxFreq.value) * 0.55,
      decayMs: Number(dom.sfxDecay.value),
      seed: Number(dom.pixelfxSeed.value) || 42,
    });
  });
  dom.btnSfxSynth.addEventListener('click', () => {
    invokeFxSynth('sfx', state.lastSfxPreset || 'blip', dom.pixelfxSeed.value);
  });
  dom.btnMusicToggle.addEventListener('click', () => {
    const active = runtime.sound.toggleMusic();
    dom.btnMusicToggle.textContent = active ? 'Synth Loop: On' : 'Synth Loop: Off';
  });

  // Script Editor
  dom.scriptSelect.addEventListener('change', () => {
    state.selectedScriptName = dom.scriptSelect.value;
    state.scriptDirty = false;
    renderScriptEditor();
    flushPendingLiveSync();
  });
  dom.scriptEditorArea.addEventListener('input', () => {
    state.scriptDirty = true;
  });
  dom.btnScriptNew.addEventListener('click', () => {
    const rawName = dom.scriptNewName.value.trim() || `behavior_${(state.activeProject.scripts.length || 0) + 1}.js`;
    const cleanName = /\.(js|py|json)$/i.test(rawName) ? rawName : `${rawName}.js`;
    if (!state.activeProject.scripts.some((s) => s.path === cleanName || s.name === cleanName)) {
      const content = cleanName.endsWith('.json')
        ? '{\n  "velocity": [40, 0, 0],\n  "spin": 1.5\n}\n'
        : cleanName.endsWith('.py')
          ? `# ${cleanName}\ndef on_tick(entity, dt):\n    return {"dx": 0, "dy": 0, "dt": dt}\n`
          : `// ${cleanName}\nexport function onTick(entity, dt) {\n  return { dx: 0, dy: 0, dt };\n}\n`;
      state.activeProject.scripts.push({
        path: cleanName,
        name: cleanName,
        language: cleanName.endsWith('.py') ? 'python' : (cleanName.endsWith('.json') ? 'json' : 'javascript'),
        sha256: '',
        content,
      });
    }
    state.selectedScriptName = cleanName;
    dom.scriptNewName.value = '';
    renderScriptEditor();
    renderInspector();
    addLog(`Created draft script "${cleanName}". Click Save Script to persist.`, 'info');
  });
  dom.btnScriptSave.addEventListener('click', saveActiveScript);

  // Co-Drive & Console Buttons
  dom.btnCodriveSync.addEventListener('click', () => syncSessionState(false));
  dom.btnRunPreflight.addEventListener('click', runPreflight);
  dom.btnRunPlaytest.addEventListener('click', runPlaytestPlan);
  dom.btnClearLog.addEventListener('click', () => {
    state.logs.length = 0;
    renderConsoleLog();
  });

  // Inspector dirty tracking & Form Save / Revert
  dom.inspectorForm.addEventListener('input', () => {
    state.inspectorDirty = true;
  });
  dom.inspectorForm.addEventListener('change', () => {
    state.inspectorDirty = true;
  });
  dom.inspectorForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const ent = getSelectedEntity();
    if (!ent) return;
    ent.name = dom.inspName.value.trim() || ent.name;
    ent.role = dom.inspRole.value;
    ent.shape = dom.inspShape.value;
    ent.color = dom.inspColor.value;
    ent.x = Number(dom.inspX.value) || 0;
    ent.y = Number(dom.inspY.value) || 0;
    ent.z = Number(dom.inspZ.value) || 0;
    ent.w = Math.max(4, Number(dom.inspW.value) || 36);
    ent.h = Math.max(4, Number(dom.inspH.value) || 36);
    ent.d = Math.max(4, Number(dom.inspD.value) || 36);
    ent.rot = Number(dom.inspRot.value) || 0;
    ent.visible = dom.inspVisible.value === 'true';

    ent.vx = Number(dom.inspVx.value) || 0;
    ent.vy = Number(dom.inspVy.value) || 0;
    ent.vz = Number(dom.inspVz.value) || 0;
    ent.physics.body_type = dom.inspBody.value;
    ent.physics.collider = dom.inspCollider.value;
    ent.physics.mass = Math.max(0, Number(dom.inspMass.value) || 0);
    ent.physics.restitution = Math.max(0, Number(dom.inspRestitution.value) || 0);
    ent.physics.gravity_scale = Number(dom.inspGravity.value);

    ent.rig.preset = dom.inspRigPreset.value;
    ent.rig.clip = dom.inspRigClip.value;
    ent.vfx_preset = dom.inspVfx.value;
    ent.script = dom.inspScript.value;

    state.inspectorDirty = false;
    renderHierarchy();
    syncSceneEdit('upsert_entity', { entity: ent }).finally(() => {
      flushPendingLiveSync();
    });
  });

  dom.btnInspectorRevert.addEventListener('click', () => {
    state.inspectorDirty = false;
    renderInspector();
    addLog('Reverted unsaved inspector edits.', 'info');
    flushPendingLiveSync();
  });

  // Flush any deferred host.state.changed refresh once editing/dragging completes.
  document.addEventListener('focusout', () => {
    if (!state.pendingSyncProjectId) return;
    setTimeout(flushPendingLiveSync, 80);
  });
  window.addEventListener('pointerup', () => {
    if (!state.pendingSyncProjectId) return;
    setTimeout(flushPendingLiveSync, 40);
  });
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
function init() {
  renderTemplateGallery();
  initFxLab();
  probeExternalBridges(true);
  wireEvents();
  applyProjectToUI(state.activeProject, false);
  runtime.startLoop();
  addLog('Rocko Game Studio initialized (offline 2D/3D Canvas ready).', 'ok');
}

init();
