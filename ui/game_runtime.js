/**
 * Rocko Game Studio — Offline Playable 2D/3D Canvas Runtime
 * Includes:
 * - 244 deterministic PixelFX-style procedural particle presets
 * - jsfxr-style Web Audio retro SFX + Tone.js-inspired Web Audio synth loop
 * - Rigby2D-inspired articulated 2D character rig evaluator & renderer
 * - 2D Engine Mode (Platformer, Top-Down Arena, Physics Sandbox)
 * - 3D Engine Mode (Perspective Canvas 3D renderer, orbit/zoom, gizmo, shadows)
 * - Self-contained zero-CDN HTML5 single-file exporter
 */

// ---------------------------------------------------------------------------
// Deterministic PRNG
// ---------------------------------------------------------------------------
export function mulberry32(seed) {
  let a = (Number(seed) || 1) >>> 0;
  return function next() {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---------------------------------------------------------------------------
// 244 Procedural PixelFX Particle Presets
// ---------------------------------------------------------------------------
const FX_CATEGORIES = [
  {
    name: 'Combat',
    count: 31,
    shapes: ['spark', 'shard', 'ring', 'pixel'],
    palettes: [
      ['#ff4d4d', '#ff9f1c', '#fff3b0'],
      ['#f97316', '#facc15', '#fef08a'],
      ['#ef4444', '#fb7185', '#ffffff'],
      ['#38bdf8', '#818cf8', '#f8fafc'],
    ],
    nouns: ['Blast', 'Burst', 'Impact', 'Shrapnel', 'Shockwave', 'Flash', 'Slash', 'Pulse'],
    gravityBase: 140,
  },
  {
    name: 'Magic',
    count: 31,
    shapes: ['star', 'ring', 'spark', 'pixel'],
    palettes: [
      ['#a855f7', '#38bdf8', '#f0abfc'],
      ['#ec4899', '#f472b6', '#fdf2f8'],
      ['#22d3ee', '#34d399', '#ecfeff'],
      ['#818cf8', '#c084fc', '#fef9c3'],
    ],
    nouns: ['Arcane', 'Rune', 'Nova', 'Aether', 'Sigil', 'Wisp', 'Portal', 'Prism'],
    gravityBase: -35,
  },
  {
    name: 'Nature',
    count: 31,
    shapes: ['pixel', 'smoke', 'star', 'shard'],
    palettes: [
      ['#22c55e', '#86efac', '#fef08a'],
      ['#f97316', '#ef4444', '#fde047'],
      ['#38bdf8', '#7dd3fc', '#e0f2fe'],
      ['#a3e635', '#4ade80', '#dcfce7'],
    ],
    nouns: ['Ember', 'Leaf', 'Pollen', 'Splash', 'Geyser', 'Spore', 'Flame', 'Mist'],
    gravityBase: 60,
  },
  {
    name: 'Retro',
    count: 31,
    shapes: ['pixel', 'star', 'ring', 'spark'],
    palettes: [
      ['#facc15', '#fde047', '#ffffff'],
      ['#4ade80', '#22d3ee', '#f8fafc'],
      ['#fb7185', '#f43f5e', '#ffe4e6'],
      ['#38bdf8', '#facc15', '#f472b6'],
    ],
    nouns: ['CoinPop', '1Up', 'PixelBoom', 'Warp', 'Combo', 'BitSpray', 'BossHit', 'Chiptune'],
    gravityBase: 90,
  },
  {
    name: 'Sci-Fi',
    count: 30,
    shapes: ['bolt', 'ring', 'spark', 'shard'],
    palettes: [
      ['#06b6d4', '#38bdf8', '#e0f2fe'],
      ['#10b981', '#34d399', '#d1fae5'],
      ['#6366f1', '#22d3ee', '#f8fafc'],
      ['#f43f5e', '#fb923c', '#fff7ed'],
    ],
    nouns: ['Plasma', 'Ion', 'Laser', 'WarpCore', 'Thruster', 'Shield', 'EMP', 'Holo'],
    gravityBase: 0,
  },
  {
    name: 'UI',
    count: 30,
    shapes: ['star', 'ring', 'pixel', 'spark'],
    palettes: [
      ['#fbbf24', '#fde68a', '#ffffff'],
      ['#34d399', '#6ee7b7', '#ecfdf5'],
      ['#38bdf8', '#93c5fd', '#eff6ff'],
      ['#f472b6', '#c084fc', '#faf5ff'],
    ],
    nouns: ['Confetti', 'LevelUp', 'Ping', 'Sparkle', 'Reward', 'Badge', 'Chime', 'Halo'],
    gravityBase: 45,
  },
  {
    name: 'Weather',
    count: 30,
    shapes: ['smoke', 'pixel', 'bolt', 'shard'],
    palettes: [
      ['#e2e8f0', '#cbd5e1', '#ffffff'],
      ['#60a5fa', '#93c5fd', '#dbeafe'],
      ['#94a3b8', '#64748b', '#cbd5e1'],
      ['#fde047', '#38bdf8', '#ffffff'],
    ],
    nouns: ['Snow', 'Rain', 'Storm', 'Fog', 'Hail', 'Gust', 'Lightning', 'Ash'],
    gravityBase: 110,
  },
  {
    name: 'Physics',
    count: 30,
    shapes: ['shard', 'spark', 'smoke', 'pixel'],
    palettes: [
      ['#fbbf24', '#f97316', '#fef3c7'],
      ['#94a3b8', '#cbd5e1', '#f8fafc'],
      ['#38bdf8', '#0ea5e9', '#bae6fd'],
      ['#a78bfa', '#f472b6', '#f5f3ff'],
    ],
    nouns: ['Debris', 'Ricochet', 'Friction', 'Dust', 'Bounce', 'Shatter', 'Impulse', 'Trail'],
    gravityBase: 220,
  },
];

const FX_MODIFIERS = ['Micro', 'Core', 'Hyper', 'Twin', 'Turbo', 'Nova', 'Soft', 'Pulse'];

function generatePixelFxPresets() {
  const list = [];
  let idx = 0;
  for (const cat of FX_CATEGORIES) {
    for (let i = 0; i < cat.count; i += 1) {
      const rng = mulberry32((idx + 1) * 7919);
      const noun = cat.nouns[i % cat.nouns.length];
      const mod = FX_MODIFIERS[Math.floor(i / cat.nouns.length) % FX_MODIFIERS.length];
      const palette = cat.palettes[i % cat.palettes.length];
      const shape = cat.shapes[i % cat.shapes.length];
      const id = `${cat.name.toLowerCase().replace(/[^a-z0-9]/g, '')}_${String(i + 1).padStart(2, '0')}`;
      list.push({
        index: idx,
        id,
        name: `${mod} ${noun} ${String(i + 1).padStart(2, '0')}`,
        category: cat.name,
        shape,
        palette,
        count: 16 + Math.floor(rng() * 34),
        speed: 75 + Math.floor(rng() * 210),
        spread: Math.round((0.5 + rng() * 5.78) * 100) / 100,
        gravity: Math.round(cat.gravityBase + (rng() - 0.5) * 120),
        drag: Math.round((0.91 + rng() * 0.08) * 1000) / 1000,
        life: Math.round((0.35 + rng() * 0.9) * 100) / 100,
        size: Math.round((2.5 + rng() * 5.5) * 10) / 10,
        swirl: Math.round(((rng() - 0.5) * 4.2) * 100) / 100,
      });
      idx += 1;
    }
  }
  return list;
}

export const PIXELFX_PRESETS = generatePixelFxPresets(); // Exactly 244 presets
export const PIXELFX_CATEGORIES = ['All', ...FX_CATEGORIES.map((c) => c.name)];

export function getPixelFxPreset(idOrName) {
  if (!idOrName) return PIXELFX_PRESETS[0];
  const lower = String(idOrName).toLowerCase();
  return (
    PIXELFX_PRESETS.find((p) => p.id === lower || p.name.toLowerCase() === lower) ||
    PIXELFX_PRESETS.find((p) => p.name.toLowerCase().includes(lower)) ||
    PIXELFX_PRESETS[0]
  );
}

// ---------------------------------------------------------------------------
// jsfxr Procedural Web Audio SFX + Tone.js-Inspired Step Synth
// ---------------------------------------------------------------------------
export const JSFXR_PRESETS = {
  jump: { label: 'Jump', wave: 'square', baseFreq: 260, endFreq: 680, decayMs: 180, gain: 0.18 },
  laser: { label: 'Laser', wave: 'sawtooth', baseFreq: 980, endFreq: 190, decayMs: 160, gain: 0.16 },
  coin: { label: 'Coin', wave: 'square', baseFreq: 880, endFreq: 1320, decayMs: 210, gain: 0.16, step: true },
  explosion: { label: 'Explosion', wave: 'noise', baseFreq: 220, endFreq: 45, decayMs: 420, gain: 0.24 },
  powerup: { label: 'Powerup', wave: 'triangle', baseFreq: 330, endFreq: 990, decayMs: 360, gain: 0.2, step: true },
  hit: { label: 'Hit', wave: 'noise', baseFreq: 360, endFreq: 90, decayMs: 140, gain: 0.22 },
  blip: { label: 'UI Blip', wave: 'sine', baseFreq: 620, endFreq: 740, decayMs: 90, gain: 0.14 },
  portal: { label: 'Portal', wave: 'triangle', baseFreq: 420, endFreq: 1180, decayMs: 520, gain: 0.2 },
};

export class SoundEngine {
  constructor() {
    this.ctx = null;
    this.muted = false;
    this.musicTimer = null;
    this.musicStep = 0;
    this.musicPlaying = false;
  }

  ensureContext() {
    if (this.muted || typeof window === 'undefined') return null;
    if (!this.ctx) {
      const AudioCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtor) return null;
      try {
        this.ctx = new AudioCtor();
      } catch (_err) {
        return null;
      }
    }
    if (this.ctx && this.ctx.state === 'suspended') {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  setMuted(flag) {
    this.muted = Boolean(flag);
    if (this.muted && this.musicPlaying) {
      this.stopMusic();
    }
  }

  playPreset(name, overrides = {}) {
    const base = JSFXR_PRESETS[name] || JSFXR_PRESETS.blip;
    this.playParams({ ...base, ...overrides });
  }

  playParams(params = {}) {
    const ctx = this.ensureContext();
    if (!ctx) return;

    const now = ctx.currentTime;
    const wave = params.wave || 'square';
    const baseFreq = Math.max(40, Math.min(2400, Number(params.baseFreq) || 440));
    const endFreq = Math.max(35, Math.min(2800, Number(params.endFreq) || baseFreq * 0.65));
    const duration = Math.max(0.04, Math.min(1.5, (Number(params.decayMs) || 200) / 1000));
    const peakGain = Math.max(0.02, Math.min(0.35, Number(params.gain) || 0.18));

    const gainNode = ctx.createGain();
    gainNode.gain.setValueAtTime(0.0001, now);
    gainNode.gain.linearRampToValueAtTime(peakGain, now + 0.01);
    gainNode.gain.exponentialRampToValueAtTime(0.0001, now + duration);
    gainNode.connect(ctx.destination);

    if (wave === 'noise') {
      const sampleCount = Math.max(1, Math.floor(ctx.sampleRate * duration));
      const buffer = ctx.createBuffer(1, sampleCount, ctx.sampleRate);
      const data = buffer.getChannelData(0);
      const rng = mulberry32(Number(params.seed) || 1337);
      for (let i = 0; i < sampleCount; i += 1) {
        data[i] = rng() * 2 - 1;
      }
      const src = ctx.createBufferSource();
      src.buffer = buffer;

      const filter = ctx.createBiquadFilter();
      filter.type = 'lowpass';
      filter.frequency.setValueAtTime(baseFreq * 3.2, now);
      filter.frequency.exponentialRampToValueAtTime(Math.max(80, endFreq * 2), now + duration);

      src.connect(filter);
      filter.connect(gainNode);
      src.start(now);
      src.stop(now + duration + 0.02);
      return;
    }

    const osc = ctx.createOscillator();
    osc.type = ['square', 'sawtooth', 'triangle', 'sine'].includes(wave) ? wave : 'square';
    osc.frequency.setValueAtTime(baseFreq, now);
    if (params.step) {
      osc.frequency.setValueAtTime(endFreq, now + duration * 0.42);
    } else {
      osc.frequency.exponentialRampToValueAtTime(endFreq, now + duration);
    }
    osc.connect(gainNode);
    osc.start(now);
    osc.stop(now + duration + 0.02);
  }

  toggleMusic() {
    if (this.musicPlaying) {
      this.stopMusic();
      return false;
    }
    this.startMusic();
    return this.musicPlaying;
  }

  startMusic() {
    if (this.muted || this.musicPlaying) return;
    const ctx = this.ensureContext();
    if (!ctx) return;
    this.musicPlaying = true;
    const notes = [261.63, 329.63, 392.0, 523.25, 392.0, 329.63, 293.66, 440.0];
    const bass = [130.81, 130.81, 164.81, 164.81, 146.83, 146.83, 196.0, 196.0];
    this.musicTimer = setInterval(() => {
      if (!this.musicPlaying || this.muted) return;
      const idx = this.musicStep % notes.length;
      this.playParams({
        wave: 'triangle',
        baseFreq: notes[idx],
        endFreq: notes[idx] * 1.01,
        decayMs: 140,
        gain: 0.07,
      });
      if (idx % 2 === 0) {
        this.playParams({
          wave: 'sine',
          baseFreq: bass[idx],
          endFreq: bass[idx],
          decayMs: 220,
          gain: 0.08,
        });
      }
      this.musicStep += 1;
    }, 175);
  }

  stopMusic() {
    this.musicPlaying = false;
    if (this.musicTimer !== null) {
      clearInterval(this.musicTimer);
      this.musicTimer = null;
    }
  }
}

// ---------------------------------------------------------------------------
// Particle Pool
// ---------------------------------------------------------------------------
class ParticleSystem {
  constructor() {
    this.particles = [];
    this.maxParticles = 600;
  }

  clear() {
    this.particles.length = 0;
  }

  emit(presetId, x, y, z = 0, seed = 42) {
    const preset = typeof presetId === 'object' ? presetId : getPixelFxPreset(presetId);
    const rng = mulberry32((Number(seed) || 42) + Math.floor(x * 7 + y * 13));
    const count = Math.min(preset.count || 24, 64);

    for (let i = 0; i < count; i += 1) {
      if (this.particles.length >= this.maxParticles) {
        this.particles.shift();
      }
      const angle = (rng() - 0.5) * preset.spread + (preset.gravity < 0 ? -Math.PI / 2 : 0);
      const fullAngle = preset.spread > 4 ? rng() * Math.PI * 2 : angle;
      const spd = preset.speed * (0.4 + rng() * 0.85);
      const color = preset.palette[i % preset.palette.length];
      this.particles.push({
        x,
        y,
        z,
        vx: Math.cos(fullAngle) * spd,
        vy: Math.sin(fullAngle) * spd,
        vz: (rng() - 0.5) * spd * 0.7,
        gravity: preset.gravity,
        drag: preset.drag,
        swirl: preset.swirl,
        age: 0,
        life: preset.life * (0.65 + rng() * 0.55),
        size: preset.size * (0.65 + rng() * 0.6),
        shape: preset.shape,
        color,
      });
    }
  }

  update(dt) {
    for (let i = this.particles.length - 1; i >= 0; i -= 1) {
      const p = this.particles[i];
      p.age += dt;
      if (p.age >= p.life) {
        this.particles.splice(i, 1);
        continue;
      }
      if (p.swirl) {
        const s = p.swirl * dt;
        const nvx = p.vx * Math.cos(s) - p.vy * Math.sin(s);
        const nvy = p.vx * Math.sin(s) + p.vy * Math.cos(s);
        p.vx = nvx;
        p.vy = nvy;
      }
      p.vy += p.gravity * dt;
      p.vx *= p.drag;
      p.vy *= p.drag;
      p.vz *= p.drag;
      p.x += p.vx * dt;
      p.y += p.vy * dt;
      p.z += p.vz * dt;
    }
  }

  draw2D(ctx) {
    for (const p of this.particles) {
      const t = 1 - p.age / p.life;
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, t));
      ctx.fillStyle = p.color;
      ctx.strokeStyle = p.color;
      const sz = Math.max(1, p.size * (0.45 + t * 0.75));
      if (p.shape === 'ring') {
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(p.x, p.y, sz * (1.8 - t * 0.8), 0, Math.PI * 2);
        ctx.stroke();
      } else if (p.shape === 'star') {
        ctx.translate(p.x, p.y);
        ctx.rotate(p.age * 5);
        ctx.fillRect(-sz, -1.2, sz * 2, 2.4);
        ctx.fillRect(-1.2, -sz, 2.4, sz * 2);
      } else if (p.shape === 'smoke') {
        ctx.globalAlpha *= 0.55;
        ctx.beginPath();
        ctx.arc(p.x, p.y, sz * 1.4, 0, Math.PI * 2);
        ctx.fill();
      } else if (p.shape === 'bolt') {
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(p.x - p.vx * 0.04, p.y - p.vy * 0.04);
        ctx.stroke();
      } else {
        ctx.fillRect(p.x - sz * 0.5, p.y - sz * 0.5, sz, sz);
      }
      ctx.restore();
    }
  }
}

// ---------------------------------------------------------------------------
// Starter Playable Templates
// ---------------------------------------------------------------------------
function makeEntity(overrides) {
  return {
    id: overrides.id || `ent_${Math.random().toString(36).slice(2, 7)}`,
    name: overrides.name || 'Entity',
    role: overrides.role || 'prop',
    shape: overrides.shape || 'box',
    color: overrides.color || '#38bdf8',
    visible: overrides.visible !== false,
    x: Number(overrides.x ?? 0),
    y: Number(overrides.y ?? 0),
    z: Number(overrides.z ?? 0),
    w: Number(overrides.w ?? 36),
    h: Number(overrides.h ?? 36),
    d: Number(overrides.d ?? 36),
    rot: Number(overrides.rot ?? 0),
    vx: Number(overrides.vx ?? 0),
    vy: Number(overrides.vy ?? 0),
    vz: Number(overrides.vz ?? 0),
    physics: {
      body_type: overrides.physics?.body_type || 'static',
      collider: overrides.physics?.collider || 'box',
      mass: Number(overrides.physics?.mass ?? 1),
      restitution: Number(overrides.physics?.restitution ?? 0.15),
      friction: Number(overrides.physics?.friction ?? 0.5),
      gravity_scale: Number(overrides.physics?.gravity_scale ?? 1),
      sensor: Boolean(overrides.physics?.sensor),
    },
    rig: {
      preset: overrides.rig?.preset || 'none',
      clip: overrides.rig?.clip || 'idle',
      speed: Number(overrides.rig?.speed ?? 1),
    },
    vfx_preset: overrides.vfx_preset || '',
    script: overrides.script || '',
    patrol: overrides.patrol || null,
  };
}

export const TEMPLATE_CATALOG = [
  {
    key: 'platformer_2d',
    backend_template: 'phaser_2d',
    engine_mode: '2d',
    genre: 'platformer',
    title: '2D Platformer',
    badge: 'phaser_2d',
    description: 'Side-scrolling arcade run & jump with Rigby2D hero, coins, bounce pad, moving platform, and goal portal.',
  },
  {
    key: 'topdown_arena',
    backend_template: 'phaser_2d',
    engine_mode: '2d',
    genre: 'topdown',
    title: 'Top-Down Arena',
    badge: 'phaser_2d',
    description: 'WASD + Space plasma arena with patrolling drones, knockback physics, and PixelFX explosions.',
  },
  {
    key: 'explorer_3d',
    backend_template: 'threejs_3d',
    engine_mode: '3d',
    genre: 'explorer_3d',
    title: '3D Explorer',
    badge: 'threejs_3d',
    description: 'Orbit/zoom 3D Canvas viewport with shaded meshes, XYZ gizmo, WASD avatar, and glowing beacon portal.',
  },
  {
    key: 'physics_sandbox',
    backend_template: 'playcanvas_3d',
    engine_mode: '2d',
    genre: 'physics',
    title: 'Physics Sandbox',
    badge: 'playcanvas_3d',
    description: 'Rapier-style rigidbody playground with bouncy orbs, stacked crates, and click shockwave impulses.',
  },
  {
    key: 'raysynapse_3d',
    backend_template: 'raysynapse_3d',
    engine_mode: '3d',
    genre: 'explorer_3d',
    title: 'RaySynapse 3D (WebGPU)',
    badge: 'raysynapse_3d',
    description: 'Photometric WebGPU 3D starter ready for 1-click RaySynapse WASM export with cascaded shadows and studio lighting.',
  },
  {
    key: 'godot_bridge',
    backend_template: 'godot_bridge',
    engine_mode: '3d',
    genre: 'explorer_3d',
    title: 'Godot 4 Bridge Starter',
    badge: 'godot_bridge',
    description: 'Scene-graph starter ready for non-destructive project.godot + .tscn + .gd sync planning.',
  },
];

export function createStarterProject(templateKey = 'platformer_2d', customName = '') {
  const meta =
    TEMPLATE_CATALOG.find((t) => t.key === templateKey || t.backend_template === templateKey) ||
    TEMPLATE_CATALOG[0];

  if (meta.key === 'topdown_arena') {
    return {
      project_id: `local_${meta.key}`,
      name: customName || 'Neon Arena 2D',
      template: 'phaser_2d',
      engine_mode: '2d',
      genre: 'topdown',
      revision: 1,
      scenes: [
        {
          scene_id: 'arena_main',
          name: 'Cyber Arena',
          genre: 'topdown',
          gravity: 0,
          background: '#090d18',
          entities: [
            makeEntity({
              id: 'player_1',
              name: 'Pilot Rig',
              role: 'player',
              shape: 'box',
              color: '#38bdf8',
              x: 420,
              y: 230,
              w: 32,
              h: 36,
              physics: { body_type: 'dynamic', collider: 'circle', mass: 1, gravity_scale: 0 },
              rig: { preset: 'humanoid', clip: 'idle' },
              vfx_preset: 'scifi_01',
              script: 'player_arena.js',
            }),
            makeEntity({
              id: 'enemy_1',
              name: 'Scout Drone A',
              role: 'enemy',
              shape: 'sphere',
              color: '#f43f5e',
              x: 190,
              y: 130,
              w: 30,
              h: 30,
              physics: { body_type: 'dynamic', collider: 'circle', mass: 1, gravity_scale: 0 },
              rig: { preset: 'drone', clip: 'run' },
              vfx_preset: 'combat_01',
              patrol: { axis: 'x', min: 120, max: 320, speed: 95 },
            }),
            makeEntity({
              id: 'enemy_2',
              name: 'Scout Drone B',
              role: 'enemy',
              shape: 'sphere',
              color: '#fb7185',
              x: 650,
              y: 310,
              w: 30,
              h: 30,
              physics: { body_type: 'dynamic', collider: 'circle', mass: 1, gravity_scale: 0 },
              rig: { preset: 'drone', clip: 'run' },
              vfx_preset: 'combat_02',
              patrol: { axis: 'y', min: 110, max: 340, speed: 105 },
            }),
            makeEntity({
              id: 'pillar_1',
              name: 'Cover Pillar L',
              role: 'platform',
              shape: 'box',
              color: '#334155',
              x: 280,
              y: 230,
              w: 44,
              h: 96,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'pillar_2',
              name: 'Cover Pillar R',
              role: 'platform',
              shape: 'box',
              color: '#334155',
              x: 560,
              y: 230,
              w: 44,
              h: 96,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'orb_1',
              name: 'Energy Cell 1',
              role: 'collectible',
              shape: 'sphere',
              color: '#34d399',
              x: 150,
              y: 330,
              w: 22,
              h: 22,
              physics: { body_type: 'static', collider: 'circle', sensor: true },
              vfx_preset: 'magic_01',
            }),
            makeEntity({
              id: 'orb_2',
              name: 'Energy Cell 2',
              role: 'collectible',
              shape: 'sphere',
              color: '#facc15',
              x: 690,
              y: 120,
              w: 22,
              h: 22,
              physics: { body_type: 'static', collider: 'circle', sensor: true },
              vfx_preset: 'retro_01',
            }),
          ],
        },
      ],
      scripts: [
        {
          name: 'player_arena.js',
          sha256: '',
          content:
            '// Top-Down Arena Controller\nexport const config = { moveSpeed: 235, fireCooldown: 0.22, boltSpeed: 460 };\n',
        },
      ],
      assets: [
        { id: 'ast_1', name: 'pilot_rig.rigby2d.json', kind: 'sprite', source_path: 'procedural://rigby2d/humanoid' },
        { id: 'ast_2', name: 'laser_burst.wav', kind: 'wav_audio', source_path: 'procedural://jsfxr/laser' },
      ],
    };
  }

  if (meta.key === 'explorer_3d' || meta.key === 'godot_bridge' || meta.key === 'raysynapse_3d') {
    return {
      project_id: `local_${meta.key}`,
      name:
        customName ||
        (meta.key === 'godot_bridge'
          ? 'Godot Bridge World'
          : meta.key === 'raysynapse_3d'
            ? 'RaySynapse WebGPU Showcase'
            : 'Neon Canyon Circuit'),
      template: meta.backend_template,
      engine_mode: '3d',
      genre: 'explorer_3d',
      revision: 1,
      scenes: [
        {
          scene_id: 'neon_canyon_3d',
          name: 'Neon Canyon Circuit',
          genre: 'explorer_3d',
          gravity: 24,
          background: '#060c1a',
          entities: [
            makeEntity({
              id: 'hero_racer',
              name: 'Valkyrie Hyper-Racer',
              role: 'player',
              shape: 'vehicle',
              color: '#38bdf8',
              x: 0,
              y: 16,
              z: 158,
              w: 52,
              h: 26,
              d: 82,
              physics: { body_type: 'dynamic', collider: 'capsule', mass: 1 },
              rig: { preset: 'humanoid', clip: 'idle' },
              vfx_preset: 'scifi_03',
              script: 'explorer_3d.js',
            }),
            makeEntity({
              id: 'rival_racer',
              name: 'Crimson Interceptor',
              role: 'enemy',
              shape: 'vehicle',
              color: '#f43f5e',
              x: -64,
              y: 16,
              z: 36,
              w: 48,
              h: 24,
              d: 76,
              physics: { body_type: 'kinematic', collider: 'box' },
              patrol: { axis: 'z', min: -120, max: 95, speed: 68 },
              vfx_preset: 'combat_01',
            }),
            makeEntity({
              id: 'gate_start',
              name: 'Circuit Start Gantry',
              role: 'prop',
              shape: 'gate',
              color: '#22d3ee',
              x: 0,
              y: 58,
              z: 88,
              w: 176,
              h: 116,
              d: 24,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'gate_mid',
              name: 'Apex Plasma Arch',
              role: 'prop',
              shape: 'gate',
              color: '#a855f7',
              x: 0,
              y: 62,
              z: -48,
              w: 186,
              h: 124,
              d: 24,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'warp_core_goal',
              name: 'Warp Core Portal',
              role: 'goal',
              shape: 'portal',
              color: '#34d399',
              x: 0,
              y: 72,
              z: -210,
              w: 132,
              h: 142,
              d: 30,
              physics: { body_type: 'static', collider: 'box', sensor: true },
              vfx_preset: 'magic_07',
            }),
            makeEntity({
              id: 'booster_1',
              name: 'Boost Pad Alpha',
              role: 'prop',
              shape: 'booster',
              color: '#06b6d4',
              x: 0,
              y: 3,
              z: 36,
              w: 46,
              h: 6,
              d: 62,
              physics: { body_type: 'static', collider: 'box', sensor: true },
            }),
            makeEntity({
              id: 'booster_2',
              name: 'Boost Pad Beta',
              role: 'prop',
              shape: 'booster',
              color: '#f59e0b',
              x: 46,
              y: 3,
              z: -98,
              w: 44,
              h: 6,
              d: 62,
              physics: { body_type: 'static', collider: 'box', sensor: true },
            }),
            makeEntity({
              id: 'booster_3',
              name: 'Boost Pad Gamma',
              role: 'prop',
              shape: 'booster',
              color: '#22d3ee',
              x: -44,
              y: 3,
              z: -152,
              w: 44,
              h: 6,
              d: 58,
              physics: { body_type: 'static', collider: 'box', sensor: true },
            }),
            makeEntity({
              id: 'pylon_fl',
              name: 'Canyon Pylon NW',
              role: 'prop',
              shape: 'pillar',
              color: '#0ea5e9',
              x: -146,
              y: 64,
              z: 132,
              w: 40,
              h: 128,
              d: 40,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'pylon_fr',
              name: 'Canyon Pylon NE',
              role: 'prop',
              shape: 'pillar',
              color: '#0ea5e9',
              x: 146,
              y: 64,
              z: 132,
              w: 40,
              h: 128,
              d: 40,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'pylon_ml',
              name: 'Relay Spire W',
              role: 'prop',
              shape: 'pillar',
              color: '#6366f1',
              x: -168,
              y: 78,
              z: -8,
              w: 46,
              h: 156,
              d: 46,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'pylon_mr',
              name: 'Relay Spire E',
              role: 'prop',
              shape: 'pillar',
              color: '#6366f1',
              x: 168,
              y: 78,
              z: -8,
              w: 46,
              h: 156,
              d: 46,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'pylon_bl',
              name: 'Sanctum Obelisk W',
              role: 'prop',
              shape: 'pillar',
              color: '#8b5cf6',
              x: -158,
              y: 86,
              z: -142,
              w: 48,
              h: 172,
              d: 48,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'pylon_br',
              name: 'Sanctum Obelisk E',
              role: 'prop',
              shape: 'pillar',
              color: '#8b5cf6',
              x: 158,
              y: 86,
              z: -142,
              w: 48,
              h: 172,
              d: 48,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'citadel_tower_l',
              name: 'Citadel Megastructure W',
              role: 'prop',
              shape: 'box',
              color: '#1e293b',
              x: -240,
              y: 105,
              z: -185,
              w: 84,
              h: 210,
              d: 84,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'citadel_tower_r',
              name: 'Citadel Megastructure E',
              role: 'prop',
              shape: 'box',
              color: '#1e293b',
              x: 240,
              y: 105,
              z: -185,
              w: 84,
              h: 210,
              d: 84,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'crystal_1',
              name: 'Aether Crystal Alpha',
              role: 'collectible',
              shape: 'pyramid',
              color: '#facc15',
              x: 68,
              y: 38,
              z: 66,
              w: 36,
              h: 58,
              d: 36,
              physics: { body_type: 'kinematic', collider: 'sphere', sensor: true },
              vfx_preset: 'magic_04',
            }),
            makeEntity({
              id: 'crystal_2',
              name: 'Aether Crystal Beta',
              role: 'collectible',
              shape: 'pyramid',
              color: '#22d3ee',
              x: -74,
              y: 42,
              z: -24,
              w: 36,
              h: 58,
              d: 36,
              physics: { body_type: 'kinematic', collider: 'sphere', sensor: true },
              vfx_preset: 'magic_01',
            }),
            makeEntity({
              id: 'crystal_3',
              name: 'Aether Crystal Gamma',
              role: 'collectible',
              shape: 'pyramid',
              color: '#f472b6',
              x: 78,
              y: 44,
              z: -116,
              w: 38,
              h: 62,
              d: 38,
              physics: { body_type: 'kinematic', collider: 'sphere', sensor: true },
              vfx_preset: 'magic_02',
            }),
            makeEntity({
              id: 'crystal_4',
              name: 'Aether Crystal Apex',
              role: 'collectible',
              shape: 'pyramid',
              color: '#34d399',
              x: 0,
              y: 46,
              z: -146,
              w: 40,
              h: 64,
              d: 40,
              physics: { body_type: 'kinematic', collider: 'sphere', sensor: true },
              vfx_preset: 'magic_05',
            }),
            makeEntity({
              id: 'patrol_drone_1',
              name: 'Sentinel Drone A',
              role: 'enemy',
              shape: 'sphere',
              color: '#fb7185',
              x: 56,
              y: 52,
              z: 18,
              w: 38,
              h: 34,
              d: 38,
              physics: { body_type: 'kinematic', collider: 'sphere' },
              patrol: { axis: 'x', min: -92, max: 92, speed: 62 },
            }),
            makeEntity({
              id: 'patrol_drone_2',
              name: 'Sentinel Drone B',
              role: 'enemy',
              shape: 'sphere',
              color: '#f97316',
              x: -58,
              y: 58,
              z: -94,
              w: 38,
              h: 34,
              d: 38,
              physics: { body_type: 'kinematic', collider: 'sphere' },
              patrol: { axis: 'x', min: -102, max: 102, speed: 74 },
            }),
            makeEntity({
              id: 'beacon_pit_l',
              name: 'Start Beacon L',
              role: 'prop',
              shape: 'pillar',
              color: '#f97316',
              x: -106,
              y: 36,
              z: 178,
              w: 26,
              h: 72,
              d: 26,
              physics: { body_type: 'static', collider: 'box' },
            }),
            makeEntity({
              id: 'beacon_pit_r',
              name: 'Start Beacon R',
              role: 'prop',
              shape: 'pillar',
              color: '#f97316',
              x: 106,
              y: 36,
              z: 178,
              w: 26,
              h: 72,
              d: 26,
              physics: { body_type: 'static', collider: 'box' },
            }),
          ],
        },
      ],
      scripts: [
        {
          name: 'explorer_3d.js',
          sha256: '',
          content:
            '// Neon Canyon Circuit — Hyper-Racer Physics & Orbit Config\nexport const circuit = { speed: 185, boostMultiplier: 1.55, jumpImpulse: 225, cameraDistance: 455 };\n',
        },
      ],
      assets: [
        { id: 'ast_3d_1', name: 'valkyrie_racer.glb', kind: 'glb_mesh', source_path: '/mnt/e/Rocko3D/valkyrie_racer.glb' },
        { id: 'ast_3d_2', name: 'neon_canyon_synth.midi', kind: 'midi_track', source_path: '/mnt/e/RockoDAW/neon_canyon_synth.mid' },
        { id: 'ast_3d_3', name: 'plasma_afterburner.wav', kind: 'wav_audio', source_path: 'procedural://jsfxr/powerup' },
      ],
    };
  }

  if (meta.key === 'physics_sandbox') {
    return {
      project_id: `local_${meta.key}`,
      name: customName || 'Rapier Physics Lab',
      template: 'playcanvas_3d',
      engine_mode: '2d',
      genre: 'physics',
      revision: 1,
      scenes: [
        {
          scene_id: 'sandbox_1',
          name: 'Impulse Arena',
          genre: 'physics',
          gravity: 560,
          background: '#0b1120',
          entities: [
            makeEntity({
              id: 'floor_phys',
              name: 'Arena Floor',
              role: 'platform',
              shape: 'box',
              color: '#334155',
              x: 420,
              y: 410,
              w: 780,
              h: 34,
              physics: { body_type: 'static', collider: 'box', restitution: 0.7 },
            }),
            makeEntity({
              id: 'wall_l',
              name: 'Left Bumper',
              role: 'platform',
              shape: 'box',
              color: '#1e293b',
              x: 36,
              y: 230,
              w: 24,
              h: 360,
              physics: { body_type: 'static', collider: 'box', restitution: 0.85 },
            }),
            makeEntity({
              id: 'wall_r',
              name: 'Right Bumper',
              role: 'platform',
              shape: 'box',
              color: '#1e293b',
              x: 804,
              y: 230,
              w: 24,
              h: 360,
              physics: { body_type: 'static', collider: 'box', restitution: 0.85 },
            }),
            makeEntity({
              id: 'orb_a',
              name: 'Bouncy Orb A',
              role: 'player',
              shape: 'sphere',
              color: '#38bdf8',
              x: 240,
              y: 120,
              w: 38,
              h: 38,
              vx: 110,
              vy: -40,
              physics: { body_type: 'dynamic', collider: 'circle', mass: 1, restitution: 0.86 },
              vfx_preset: 'physics_01',
            }),
            makeEntity({
              id: 'orb_b',
              name: 'Bouncy Orb B',
              role: 'prop',
              shape: 'sphere',
              color: '#34d399',
              x: 420,
              y: 90,
              w: 42,
              h: 42,
              vx: -75,
              vy: 20,
              physics: { body_type: 'dynamic', collider: 'circle', mass: 1.3, restitution: 0.82 },
              vfx_preset: 'physics_04',
            }),
            makeEntity({
              id: 'crate_1',
              name: 'Crate Alpha',
              role: 'prop',
              shape: 'box',
              color: '#f59e0b',
              x: 580,
              y: 220,
              w: 48,
              h: 48,
              physics: { body_type: 'dynamic', collider: 'box', mass: 2, restitution: 0.45 },
            }),
            makeEntity({
              id: 'crate_2',
              name: 'Crate Beta',
              role: 'prop',
              shape: 'box',
              color: '#fb923c',
              x: 580,
              y: 150,
              w: 44,
              h: 44,
              physics: { body_type: 'dynamic', collider: 'box', mass: 1.6, restitution: 0.5 },
            }),
            makeEntity({
              id: 'crate_3',
              name: 'Energy Crystal',
              role: 'collectible',
              shape: 'pyramid',
              color: '#a78bfa',
              x: 340,
              y: 165,
              w: 36,
              h: 36,
              vx: 60,
              physics: { body_type: 'dynamic', collider: 'box', mass: 0.8, restitution: 0.9 },
            }),
          ],
        },
      ],
      scripts: [
        {
          name: 'physics_rules.js',
          sha256: '',
          content:
            '// Rapier-Compatible Physics Sandbox Config\nexport const sandbox = { gravityY: 560, clickBlastImpulse: 340 };\n',
        },
      ],
      assets: [
        { id: 'ast_p1', name: 'bounce_hit.wav', kind: 'wav_audio', source_path: 'procedural://jsfxr/hit' },
      ],
    };
  }

  // Default: 2D Platformer (phaser_2d)
  return {
    project_id: `local_${meta.key}`,
    name: customName || 'Neon Runner 2D',
    template: 'phaser_2d',
    engine_mode: '2d',
    genre: 'platformer',
    revision: 1,
    scenes: [
      {
        scene_id: 'level_1',
        name: 'Level 1 — Neon Rooftops',
        genre: 'platformer',
        gravity: 780,
        background: '#080e1a',
        entities: [
          makeEntity({
            id: 'hero',
            name: 'Runner Hero',
            role: 'player',
            shape: 'box',
            color: '#38bdf8',
            x: 110,
            y: 310,
            w: 30,
            h: 44,
            physics: { body_type: 'dynamic', collider: 'capsule', mass: 1, restitution: 0.05 },
            rig: { preset: 'humanoid', clip: 'idle', speed: 1 },
            vfx_preset: 'retro_01',
            script: 'player_controller.js',
          }),
          makeEntity({
            id: 'ground_main',
            name: 'Main Deck',
            role: 'platform',
            shape: 'box',
            color: '#1e293b',
            x: 420,
            y: 416,
            w: 790,
            h: 34,
            physics: { body_type: 'static', collider: 'box' },
          }),
          makeEntity({
            id: 'plat_1',
            name: 'Sky Ledge A',
            role: 'platform',
            shape: 'box',
            color: '#334155',
            x: 270,
            y: 325,
            w: 135,
            h: 20,
            physics: { body_type: 'static', collider: 'box' },
          }),
          makeEntity({
            id: 'plat_moving',
            name: 'Hover Lift',
            role: 'platform',
            shape: 'box',
            color: '#0ea5e9',
            x: 485,
            y: 255,
            w: 120,
            h: 18,
            physics: { body_type: 'kinematic', collider: 'box' },
            patrol: { axis: 'x', min: 405, max: 570, speed: 85 },
          }),
          makeEntity({
            id: 'plat_2',
            name: 'Goal Terrace',
            role: 'platform',
            shape: 'box',
            color: '#334155',
            x: 705,
            y: 195,
            w: 140,
            h: 20,
            physics: { body_type: 'static', collider: 'box' },
          }),
          makeEntity({
            id: 'coin_1',
            name: 'Star Coin 1',
            role: 'collectible',
            shape: 'sphere',
            color: '#facc15',
            x: 270,
            y: 285,
            w: 22,
            h: 22,
            physics: { body_type: 'static', collider: 'circle', sensor: true },
            vfx_preset: 'retro_01',
          }),
          makeEntity({
            id: 'coin_2',
            name: 'Star Coin 2',
            role: 'collectible',
            shape: 'sphere',
            color: '#facc15',
            x: 485,
            y: 212,
            w: 22,
            h: 22,
            physics: { body_type: 'static', collider: 'circle', sensor: true },
            vfx_preset: 'retro_02',
          }),
          makeEntity({
            id: 'bot_patrol',
            name: 'Sentry Drone',
            role: 'enemy',
            shape: 'sphere',
            color: '#f43f5e',
            x: 560,
            y: 378,
            w: 30,
            h: 30,
            physics: { body_type: 'kinematic', collider: 'circle' },
            rig: { preset: 'drone', clip: 'run', speed: 1.2 },
            patrol: { axis: 'x', min: 390, max: 670, speed: 110 },
          }),
          makeEntity({
            id: 'goal_gate',
            name: 'Exit Portal',
            role: 'goal',
            shape: 'portal',
            color: '#34d399',
            x: 725,
            y: 146,
            w: 38,
            h: 64,
            physics: { body_type: 'static', collider: 'box', sensor: true },
            vfx_preset: 'magic_07',
          }),
        ],
      },
    ],
    scripts: [
      {
        name: 'player_controller.js',
        sha256: '',
        content:
          '// Rocko Game Studio — 2D Platformer Controller\nexport const playerConfig = {\n  moveSpeed: 230,\n  jumpVelocity: -415,\n  gravity: 780,\n  coyoteMs: 110,\n};\n',
      },
    ],
    assets: [
      { id: 'ast_hero', name: 'runner_rig.rigby2d.json', kind: 'sprite', source_path: 'procedural://rigby2d/humanoid' },
      { id: 'ast_jump', name: 'jump_retro.wav', kind: 'wav_audio', source_path: 'procedural://jsfxr/jump' },
      { id: 'ast_theme', name: 'neon_rooftops.mid', kind: 'midi_track', source_path: '/mnt/e/RockoDAW/neon_rooftops.mid' },
    ],
  };
}

// ---------------------------------------------------------------------------
// Rigby2D-Inspired Articulated 2D Rig Renderer
// ---------------------------------------------------------------------------
function drawRig2D(ctx, ent, time, showBones) {
  const preset = ent.rig?.preset || 'none';
  const clip = ent.rig?.clip || 'idle';
  const spd = (ent.rig?.speed || 1) * (clip === 'run' ? 9 : clip === 'attack' ? 12 : 3.5);
  const phase = time * spd;

  ctx.save();
  ctx.translate(ent.x, ent.y);
  if (ent.rot) {
    ctx.rotate((ent.rot * Math.PI) / 180);
  }

  if (preset === 'drone') {
    const hover = Math.sin(phase) * 4;
    const r = Math.min(ent.w, ent.h) * 0.45;
    ctx.fillStyle = ent.color;
    ctx.beginPath();
    ctx.arc(0, hover, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#0f172a';
    ctx.beginPath();
    ctx.arc(r * 0.25, hover - 1, r * 0.38, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#fef08a';
    ctx.beginPath();
    ctx.arc(r * 0.35, hover - 1, r * 0.16, 0, Math.PI * 2);
    ctx.fill();
    // Rotor wings
    const wing = Math.sin(phase * 3) * 5;
    ctx.strokeStyle = '#e2e8f0';
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.moveTo(-r * 1.4, hover - r - 2 + wing * 0.3);
    ctx.lineTo(r * 1.4, hover - r - 2 - wing * 0.3);
    ctx.stroke();
    if (showBones) {
      drawBoneJoint(ctx, 0, hover);
      drawBoneJoint(ctx, 0, hover - r - 2);
    }
    ctx.restore();
    return;
  }

  if (preset === 'turret') {
    const aim = Math.sin(phase * 0.6) * 0.45;
    ctx.fillStyle = '#334155';
    ctx.fillRect(-ent.w * 0.45, 0, ent.w * 0.9, ent.h * 0.45);
    ctx.save();
    ctx.rotate(aim);
    ctx.fillStyle = ent.color;
    ctx.fillRect(0, -5, ent.w * 0.65, 10);
    ctx.beginPath();
    ctx.arc(0, 0, ent.w * 0.3, 0, Math.PI * 2);
    ctx.fill();
    if (showBones) {
      drawBoneSegment(ctx, 0, 0, ent.w * 0.6, 0);
    }
    ctx.restore();
    ctx.restore();
    return;
  }

  // Humanoid articulated rig
  const facing = ent.vx < -5 ? -1 : 1;
  ctx.scale(facing, 1);
  const bob = clip === 'run' ? Math.abs(Math.sin(phase)) * -3.5 : Math.sin(phase) * 1.8;
  const legSwing = clip === 'run' ? Math.sin(phase) * 9 : clip === 'jump' ? 6 : 0;
  const armSwing = clip === 'attack' ? -12 : clip === 'run' ? -Math.sin(phase) * 8 : Math.sin(phase) * 2;
  const halfH = ent.h * 0.5;

  const hipY = 4 + bob;
  const shoulderY = -halfH * 0.35 + bob;
  const headY = -halfH * 0.68 + bob;

  // Back leg & arm
  ctx.strokeStyle = '#94a3b8';
  ctx.lineWidth = 4;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(-2, hipY);
  ctx.lineTo(-2 - legSwing, halfH - 2);
  ctx.stroke();

  // Torso
  ctx.fillStyle = ent.color;
  ctx.fillRect(-7, shoulderY, 14, hipY - shoulderY + 3);

  // Front leg
  ctx.strokeStyle = '#e2e8f0';
  ctx.beginPath();
  ctx.moveTo(2, hipY);
  ctx.lineTo(2 + legSwing, halfH - 2);
  ctx.stroke();

  // Arm
  ctx.strokeStyle = '#f8fafc';
  ctx.lineWidth = 3.5;
  ctx.beginPath();
  ctx.moveTo(2, shoulderY + 3);
  ctx.lineTo(6 + armSwing, hipY + 2);
  ctx.stroke();

  // Head + Visor
  ctx.fillStyle = '#f8fafc';
  ctx.beginPath();
  ctx.arc(0, headY, 7.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#0ea5e9';
  ctx.fillRect(1, headY - 3, 6.5, 4);

  if (showBones) {
    drawBoneSegment(ctx, 0, hipY, 0, shoulderY);
    drawBoneSegment(ctx, 0, shoulderY, 0, headY);
    drawBoneSegment(ctx, 2, hipY, 2 + legSwing, halfH - 2);
    drawBoneSegment(ctx, 2, shoulderY + 3, 6 + armSwing, hipY + 2);
  }
  ctx.restore();
}

function drawBoneSegment(ctx, x1, y1, x2, y2) {
  ctx.save();
  ctx.strokeStyle = '#c084fc';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
  drawBoneJoint(ctx, x1, y1);
  drawBoneJoint(ctx, x2, y2);
  ctx.restore();
}

function drawBoneJoint(ctx, x, y) {
  ctx.fillStyle = '#f5d0fe';
  ctx.beginPath();
  ctx.arc(x, y, 2.4, 0, Math.PI * 2);
  ctx.fill();
}

// ---------------------------------------------------------------------------
// Software 3D Mesh Primitives & Lighting Helpers
// ---------------------------------------------------------------------------
function hexToRgb(hex) {
  const clean = String(hex || '#38bdf8').replace('#', '');
  const full = clean.length === 3
    ? clean.split('').map((c) => c + c).join('')
    : clean.padEnd(6, '0').slice(0, 6);
  const num = parseInt(full, 16);
  if (Number.isNaN(num)) return [56, 189, 248];
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
}

function shadeColor(hex, intensity) {
  const [r, g, b] = hexToRgb(hex);
  const k = Math.max(0.22, Math.min(1.25, intensity));
  return `rgb(${Math.min(255, Math.round(r * k))}, ${Math.min(255, Math.round(g * k))}, ${Math.min(255, Math.round(b * k))})`;
}

function mixRgb(a, b, t) {
  const k = Math.max(0, Math.min(1, t));
  return [
    Math.round(a[0] + (b[0] - a[0]) * k),
    Math.round(a[1] + (b[1] - a[1]) * k),
    Math.round(a[2] + (b[2] - a[2]) * k),
  ];
}

function rgbCss(rgb, alpha = 1) {
  if (alpha >= 0.995) return `rgb(${rgb[0]},${rgb[1]},${rgb[2]})`;
  return `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${alpha.toFixed(3)})`;
}

function makeBoxPart(cx, cy, cz, w, h, d, color, opts = {}) {
  const hw = w * 0.5;
  const hh = h * 0.5;
  const hd = d * 0.5;
  const verts = [
    [cx - hw, cy - hh, cz - hd],
    [cx + hw, cy - hh, cz - hd],
    [cx + hw, cy + hh, cz - hd],
    [cx - hw, cy + hh, cz - hd],
    [cx - hw, cy - hh, cz + hd],
    [cx + hw, cy - hh, cz + hd],
    [cx + hw, cy + hh, cz + hd],
    [cx - hw, cy + hh, cz + hd],
  ];
  const faces = [
    [4, 5, 6, 7],
    [1, 0, 3, 2],
    [0, 4, 7, 3],
    [5, 1, 2, 6],
    [3, 7, 6, 2],
    [0, 1, 5, 4],
  ];
  return { center: [cx, cy, cz], verts, faces, color, ...opts };
}

function makeTaperedPart(cx, cy, cz, bw, bd, tw, td, h, color, opts = {}) {
  const hh = h * 0.5;
  const verts = [
    [cx - bw * 0.5, cy - hh, cz - bd * 0.5],
    [cx + bw * 0.5, cy - hh, cz - bd * 0.5],
    [cx + bw * 0.5, cy - hh, cz + bd * 0.5],
    [cx - bw * 0.5, cy - hh, cz + bd * 0.5],
    [cx - tw * 0.5, cy + hh, cz - td * 0.5],
    [cx + tw * 0.5, cy + hh, cz - td * 0.5],
    [cx + tw * 0.5, cy + hh, cz + td * 0.5],
    [cx - tw * 0.5, cy + hh, cz + td * 0.5],
  ];
  const faces = [
    [3, 2, 6, 7],
    [1, 0, 4, 5],
    [0, 3, 7, 4],
    [2, 1, 5, 6],
    [4, 7, 6, 5],
    [0, 1, 2, 3],
  ];
  return { center: [cx, cy, cz], verts, faces, color, ...opts };
}

function makePrismPart(cx, cy, cz, rBot, rTop, h, sides, color, opts = {}) {
  const hh = h * 0.5;
  const verts = [];
  for (let i = 0; i < sides; i += 1) {
    const a = (i / sides) * Math.PI * 2 + Math.PI / sides;
    verts.push([cx + Math.cos(a) * rBot, cy - hh, cz + Math.sin(a) * rBot]);
  }
  for (let i = 0; i < sides; i += 1) {
    const a = (i / sides) * Math.PI * 2 + Math.PI / sides;
    verts.push([cx + Math.cos(a) * rTop, cy + hh, cz + Math.sin(a) * rTop]);
  }
  const faces = [];
  const topFace = [];
  const botFace = [];
  for (let i = 0; i < sides; i += 1) {
    const n = (i + 1) % sides;
    faces.push([i, n, n + sides, i + sides]);
    topFace.push(sides + i);
    botFace.push(sides - 1 - i);
  }
  faces.push(topFace);
  faces.push(botFace);
  return { center: [cx, cy, cz], verts, faces, color, ...opts };
}

function makeWedgePart(cx, cy, cz, w, h, d, color, opts = {}) {
  // Aero nose wedge pointing toward -Z (forward into circuit)
  const hw = w * 0.5;
  const hh = h * 0.5;
  const hd = d * 0.5;
  const nw = hw * 0.24;
  const nh = hh * 0.18;
  const verts = [
    [cx - hw, cy - hh, cz + hd],
    [cx + hw, cy - hh, cz + hd],
    [cx + hw * 0.85, cy + hh, cz + hd],
    [cx - hw * 0.85, cy + hh, cz + hd],
    [cx - nw, cy - hh * 0.55, cz - hd],
    [cx + nw, cy - hh * 0.55, cz - hd],
    [cx + nw * 0.65, cy + nh, cz - hd],
    [cx - nw * 0.65, cy + nh, cz - hd],
  ];
  const faces = [
    [0, 1, 2, 3],
    [5, 4, 7, 6],
    [3, 2, 6, 7],
    [0, 4, 5, 1],
    [0, 3, 7, 4],
    [1, 5, 6, 2],
  ];
  return { center: [cx, cy, cz], verts, faces, color, ...opts };
}

function makeSweptWing(side, cx, cy, cz, span, thick, chord, color, opts = {}) {
  const s = side;
  const ht = thick * 0.5;
  const hc = chord * 0.5;
  const verts = [
    [cx, cy - ht, cz - hc * 0.55],
    [cx, cy - ht, cz + hc * 0.55],
    [cx, cy + ht, cz + hc * 0.48],
    [cx, cy + ht, cz - hc * 0.45],
    [cx + s * span, cy - ht * 0.5, cz + hc * 0.15],
    [cx + s * span, cy - ht * 0.5, cz + hc * 0.92],
    [cx + s * span, cy + ht * 0.45, cz + hc * 0.86],
    [cx + s * span, cy + ht * 0.45, cz + hc * 0.22],
  ];
  const faces = [
    [3, 2, 6, 7],
    [0, 4, 5, 1],
    [0, 3, 7, 4],
    [1, 5, 6, 2],
    [4, 7, 6, 5],
  ];
  return { center: [cx + s * span * 0.5, cy, cz + hc * 0.25], verts, faces, color, ...opts };
}

function resolveVisualKind(ent) {
  const s = String(ent.shape || 'box').toLowerCase();
  const role = String(ent.role || ent.kind || 'prop').toLowerCase();
  const name = String(ent.name || '').toLowerCase();
  if (s === 'vehicle' || s === 'racer' || (role === 'player' && s === 'box')) return 'vehicle';
  if (s === 'gate' || s === 'arch' || name.includes('gantry') || name.includes('arch')) return 'gate';
  if (s === 'portal' || role === 'goal') return 'portal';
  if (s === 'booster' || s === 'pad' || name.includes('boost')) return 'booster';
  if (s === 'pillar' || s === 'pylon' || name.includes('pylon') || name.includes('spire') || name.includes('beacon') || name.includes('obelisk')) return 'pillar';
  if (s === 'pyramid' || s === 'crystal' || role === 'collectible') return 'crystal';
  if (s === 'sphere' || s === 'drone' || role === 'enemy') return 'drone';
  return 'monolith';
}

function build3DParts(ent, elapsed) {
  const w = ent.w || 40;
  const h = ent.h || 40;
  const d = ent.d || ent.w || 40;
  const baseColor = ent.color || '#38bdf8';
  const kind = resolveVisualKind(ent);
  const parts = [];
  const halos = [];

  if (kind === 'vehicle') {
    const hull = '#e2e8f0';
    const chassis = '#1e293b';
    const trim = baseColor;
    const canopy = '#0c4a6e';
    const exhaust = baseColor === '#f43f5e' ? '#fb7185' : '#22d3ee';
    const pulse = 0.85 + 0.25 * Math.sin(elapsed * 14);
    // Lower dark carbon belly chassis
    parts.push(makeTaperedPart(0, -h * 0.18, d * 0.04, w * 0.44, d * 0.72, w * 0.36, d * 0.62, h * 0.34, chassis, { metal: 0.7 }));
    // Tapered chamfered main fuselage nose
    parts.push(makeWedgePart(0, h * 0.04, -d * 0.08, w * 0.46, h * 0.46, d * 0.86, hull, { specular: 0.9 }));
    // Dorsal glowing livery racing stripe
    parts.push(makeBoxPart(0, h * 0.30, -d * 0.05, w * 0.09, h * 0.08, d * 0.56, trim, { emissive: 0.85 }));
    // Tinted reflective glass cockpit canopy
    parts.push(makeWedgePart(0, h * 0.36, d * 0.04, w * 0.30, h * 0.34, d * 0.44, canopy, { specular: 1.5, glass: true }));
    // Swept delta side wings + canted winglets + glowing cyan tips
    for (const side of [-1, 1]) {
      parts.push(makeSweptWing(side, side * w * 0.16, -h * 0.05, -d * 0.05, w * 0.42, h * 0.16, d * 0.58, trim, { specular: 0.75 }));
      // Wingtip canted vertical fin
      parts.push(makeBoxPart(side * w * 0.56, h * 0.12, d * 0.24, w * 0.06, h * 0.44, d * 0.30, chassis, { metal: 0.8 }));
      parts.push(makeBoxPart(side * w * 0.58, h * 0.26, d * 0.24, w * 0.04, h * 0.08, d * 0.28, exhaust, { emissive: 1.0 }));
      // Sculpted twin rear thruster nacelles
      parts.push(makeTaperedPart(side * w * 0.24, h * 0.04, d * 0.22, w * 0.18, d * 0.42, w * 0.16, d * 0.38, h * 0.36, '#334155', { metal: 0.9 }));
      // Glowing plasma exhaust core cones
      parts.push(makeBoxPart(side * w * 0.24, h * 0.04, d * 0.46, w * 0.13, h * 0.20, d * 0.12 * pulse, '#e0f2fe', { emissive: 1.0 }));
      halos.push({ x: side * w * 0.24, y: h * 0.04, z: d * 0.52, r: w * 0.32 * pulse, color: exhaust, alpha: 0.72 });
    }
    halos.push({ x: 0, y: -h * 0.32, z: 0, r: w * 0.55, color: trim, alpha: 0.28, floorGlow: true });
    return { parts, halos };
  }

  if (kind === 'gate') {
    const legW = Math.max(14, w * 0.11);
    const span = w * 0.5 - legW * 0.5;
    // Left & right stepped architectural gantry legs
    for (const side of [-1, 1]) {
      parts.push(makeTaperedPart(side * span, -h * 0.36, 0, legW * 1.45, d * 1.35, legW * 1.15, d * 1.1, h * 0.28, '#1e293b', { metal: 0.7 }));
      parts.push(makeBoxPart(side * span, h * 0.02, 0, legW, h * 0.78, d * 0.85, '#334155', { metal: 0.6 }));
      // Illuminated inner neon light strip
      parts.push(makeBoxPart(side * (span - legW * 0.52), h * 0.02, 0, legW * 0.22, h * 0.74, d * 0.32, baseColor, { emissive: 1.0 }));
      // Cantilevered shoulder wing
      parts.push(makeBoxPart(side * (span + legW * 0.65), h * 0.38, 0, legW * 1.0, h * 0.12, d * 0.95, '#0f172a', { metal: 0.8 }));
      halos.push({ x: side * (span - legW * 0.45), y: h * 0.12, z: 0, r: legW * 2.2, color: baseColor, alpha: 0.48 });
    }
    // Overhead truss crown & glowing horizontal marquee bar
    parts.push(makeBoxPart(0, h * 0.44, 0, w * 1.08, h * 0.13, d * 1.12, '#0f172a', { metal: 0.75 }));
    parts.push(makeBoxPart(0, h * 0.36, 0, w * 0.92, h * 0.06, d * 0.52, baseColor, { emissive: 1.0 }));
    parts.push(makeBoxPart(0, h * 0.52, 0, w * 0.64, h * 0.05, d * 0.6, '#475569', { specular: 0.8 }));
    halos.push({ x: 0, y: h * 0.37, z: 0, r: w * 0.28, color: baseColor, alpha: 0.55 });
    return { parts, halos };
  }

  if (kind === 'portal') {
    const legW = Math.max(16, w * 0.15);
    const span = w * 0.46;
    const spin = elapsed * 1.4;
    // Heavy plinth base
    parts.push(makeTaperedPart(0, -h * 0.44, 0, w * 1.18, d * 1.8, w * 0.98, d * 1.3, h * 0.14, '#1e293b', { metal: 0.8 }));
    // Flanking monolith pylons
    for (const side of [-1, 1]) {
      parts.push(makeTaperedPart(side * span, 0, 0, legW * 1.25, d * 1.1, legW * 0.82, d * 0.8, h * 0.86, '#334155', { metal: 0.7 }));
      parts.push(makeBoxPart(side * (span - legW * 0.45), 0, 0, legW * 0.22, h * 0.74, d * 0.38, baseColor, { emissive: 1.0 }));
    }
    // Crown arch
    parts.push(makeTaperedPart(0, h * 0.44, 0, w * 1.1, d * 1.0, w * 0.75, d * 0.7, h * 0.14, '#1e293b', { metal: 0.8 }));
    // Segmented rotating holographic energy ring inside the portal
    const ringR = Math.min(w, h) * 0.32;
    const segs = 8;
    for (let i = 0; i < segs; i += 1) {
      const a = spin + (i / segs) * Math.PI * 2;
      const sx = Math.cos(a) * ringR;
      const sy = Math.sin(a) * ringR;
      parts.push(makeBoxPart(sx, sy, 0, ringR * 0.30, ringR * 0.16, d * 0.24, i % 2 === 0 ? baseColor : '#e0f2fe', { emissive: 1.0 }));
    }
    // Inner translucent warp energy core diamond
    parts.push(makePrismPart(0, 0, 0, ringR * 0.55, 0.01, ringR * 0.75, 6, baseColor, { emissive: 0.9, alpha: 0.42 }));
    halos.push({ x: 0, y: 0, z: 0, r: Math.max(w, h) * 0.62, color: baseColor, alpha: 0.68 });
    halos.push({ x: 0, y: 0, z: 0, r: Math.max(w, h) * 0.28, color: '#ffffff', alpha: 0.55 });
    return { parts, halos };
  }

  if (kind === 'booster') {
    // Low beveled cyber deck + 3 pulsing animated chevrons
    parts.push(makeTaperedPart(0, 0, 0, w * 1.04, d * 1.04, w * 0.94, d * 0.96, Math.max(4, h), '#1e293b', { metal: 0.85 }));
    for (const side of [-1, 1]) {
      parts.push(makeBoxPart(side * w * 0.46, h * 0.35, 0, w * 0.08, h * 0.5, d * 0.92, baseColor, { emissive: 0.95 }));
    }
    for (let i = -1; i <= 1; i += 1) {
      const phase = ((elapsed * 2.4 - i * 0.33) % 1 + 1) % 1;
      const bright = phase < 0.45 ? '#e0f2fe' : baseColor;
      parts.push(makeBoxPart(0, h * 0.48, i * d * 0.28, w * 0.62, 2.2, d * 0.13, bright, { emissive: 1.0 }));
    }
    halos.push({ x: 0, y: h * 0.5, z: 0, r: w * 0.75, color: baseColor, alpha: 0.42, floorGlow: true });
    return { parts, halos };
  }

  if (kind === 'pillar') {
    const r = Math.min(w, d) * 0.48;
    // Octagonal armored plinth base
    parts.push(makePrismPart(0, -h * 0.40, 0, r * 1.25, r * 0.98, h * 0.20, 6, '#1e293b', { metal: 0.75 }));
    // Tapered central structural shaft
    parts.push(makePrismPart(0, -h * 0.02, 0, r * 0.84, r * 0.56, h * 0.64, 6, '#334155', { metal: 0.65 }));
    // Two illuminated energy collar rings
    parts.push(makePrismPart(0, -h * 0.14, 0, r * 0.86, r * 0.82, h * 0.06, 6, baseColor, { emissive: 1.0 }));
    parts.push(makePrismPart(0, h * 0.18, 0, r * 0.72, r * 0.68, h * 0.06, 6, baseColor, { emissive: 1.0 }));
    // Twin side fin buttresses
    for (const side of [-1, 1]) {
      parts.push(makeBoxPart(side * r * 0.82, -h * 0.08, 0, r * 0.28, h * 0.52, r * 0.34, '#475569', { specular: 0.7 }));
    }
    // Crown spire + glowing beacon crystal tip
    parts.push(makePrismPart(0, h * 0.38, 0, r * 0.62, r * 0.22, h * 0.16, 6, '#0f172a', { metal: 0.8 }));
    parts.push(makePrismPart(0, h * 0.50, 0, r * 0.28, 0.01, h * 0.16, 6, '#e0f2fe', { emissive: 1.0 }));
    halos.push({ x: 0, y: h * 0.50, z: 0, r: r * 2.1, color: baseColor, alpha: 0.62 });
    return { parts, halos };
  }

  if (kind === 'crystal') {
    const r = Math.min(w, d) * 0.44;
    const bob = Math.sin(elapsed * 3.2 + (ent.x || 0) * 0.05) * 6;
    // Upper + lower faceted bipyramid gem
    parts.push(makePrismPart(0, bob + h * 0.22, 0, r, 0.01, h * 0.48, 6, baseColor, { specular: 1.6, emissive: 0.45 }));
    parts.push(makePrismPart(0, bob - h * 0.22, 0, 0.01, r, h * 0.46, 6, baseColor, { specular: 1.3, emissive: 0.35 }));
    // Orbiting metallic containment shards
    for (let i = 0; i < 3; i += 1) {
      const a = elapsed * 2.1 + (i * Math.PI * 2) / 3;
      parts.push(makeBoxPart(Math.cos(a) * r * 1.45, bob, Math.sin(a) * r * 1.45, r * 0.26, h * 0.16, r * 0.26, '#e2e8f0', { emissive: 0.75 }));
    }
    halos.push({ x: 0, y: bob, z: 0, r: r * 2.4, color: baseColor, alpha: 0.56 });
    return { parts, halos };
  }

  if (kind === 'drone') {
    const r = Math.min(w, d) * 0.44;
    const hover = Math.sin(elapsed * 4.2 + (ent.z || 0) * 0.05) * 4;
    // Upper & lower geodesic domes
    parts.push(makePrismPart(0, hover + h * 0.22, 0, r * 0.92, r * 0.46, h * 0.38, 8, '#334155', { metal: 0.85 }));
    parts.push(makePrismPart(0, hover - h * 0.22, 0, r * 0.44, r * 0.92, h * 0.36, 8, '#1e293b', { metal: 0.85 }));
    // Glowing equatorial core ring
    parts.push(makePrismPart(0, hover, 0, r * 1.06, r * 1.06, h * 0.16, 8, baseColor, { emissive: 0.95 }));
    // Scanner visor eye facing forward (+Z)
    parts.push(makeBoxPart(0, hover + h * 0.05, r * 0.92, r * 0.52, h * 0.18, r * 0.24, '#fef08a', { emissive: 1.0 }));
    // Twin angled stabilizer wings
    for (const side of [-1, 1]) {
      parts.push(makeBoxPart(side * r * 1.28, hover + h * 0.06, 0, r * 0.52, h * 0.12, r * 0.62, '#475569', { specular: 0.8 }));
    }
    halos.push({ x: 0, y: hover, z: r * 0.8, r: r * 1.9, color: baseColor, alpha: 0.58 });
    return { parts, halos };
  }

  // Default: Stepped Neo-Brutalist Megastructure / Monolith with lit window bands
  const accent = baseColor === '#1e293b' || baseColor === '#334155' ? '#38bdf8' : baseColor;
  const hullDark = '#182235';
  const hullMid = baseColor === '#1e293b' ? '#25334a' : baseColor;
  parts.push(makeTaperedPart(0, -h * 0.36, 0, w * 1.12, d * 1.12, w * 0.98, d * 0.98, h * 0.28, hullDark, { metal: 0.7 }));
  parts.push(makeTaperedPart(0, 0.04 * h, 0, w * 0.94, d * 0.94, w * 0.80, d * 0.80, h * 0.56, hullMid, { specular: 0.75 }));
  // Glowing horizontal architectural window/trim bands
  parts.push(makeBoxPart(0, -h * 0.08, 0, w * 0.94, h * 0.045, d * 0.94, accent, { emissive: 0.95 }));
  parts.push(makeBoxPart(0, h * 0.10, 0, w * 0.88, h * 0.045, d * 0.88, accent, { emissive: 0.95 }));
  parts.push(makeBoxPart(0, h * 0.26, 0, w * 0.82, h * 0.045, d * 0.82, '#e0f2fe', { emissive: 0.9 }));
  // Setback penthouse + comms mast
  parts.push(makeTaperedPart(0, h * 0.40, 0, w * 0.62, d * 0.62, w * 0.48, d * 0.48, h * 0.16, hullDark, { metal: 0.85 }));
  parts.push(makeBoxPart(0, h * 0.54, 0, w * 0.08, h * 0.18, d * 0.08, accent, { emissive: 1.0 }));
  halos.push({ x: 0, y: h * 0.62, z: 0, r: Math.max(w, d) * 0.55, color: accent, alpha: 0.5 });
  return { parts, halos };
}

// ---------------------------------------------------------------------------
// Playable Game Runtime Controller
// ---------------------------------------------------------------------------
export class GameRuntime {
  constructor(canvas, callbacks = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.callbacks = callbacks;

    this.sound = new SoundEngine();
    this.particles = new ParticleSystem();

    this.mode = '2d'; // '2d' | '3d'
    this.state = 'edit'; // 'edit' | 'playing' | 'paused'
    this.scene = null;
    this.baseSceneSnapshot = null;
    this.selectedEntityId = null;

    this.showGrid = true;
    this.showColliders = true;
    this.showRigs = true;

    this.keys = new Set();
    this.projectiles = [];
    this.score = 0;
    this.elapsed = 0;
    this.fps = 60;
    this.frameCount = 0;
    this.fpsAccum = 0;
    this.lastTime = 0;
    this.accumulator = 0;
    this.rafId = null;
    this.coyoteTimer = 0;
    this.fireCooldown = 0;
    this.winBanner = '';
    this.winBannerTimer = 0;

    // 3D Orbit Camera — heroic low-angle framing down the Neon Canyon Circuit
    this.cam = {
      yaw: 0.28,
      pitch: 0.27,
      distance: 415,
      targetX: 0,
      targetY: 40,
      targetZ: -8,
    };

    // Pointer interaction
    this.pointer = {
      down: false,
      x: 0,
      y: 0,
      lastX: 0,
      lastY: 0,
      draggingEntity: false,
      dragOffsetX: 0,
      dragOffsetY: 0,
    };

    this.projectedCenters3D = new Map();
    this.bindEvents();
    this.resize();
  }

  bindEvents() {
    this.onResize = () => this.resize();
    this.onKeyDown = (e) => {
      if (document.activeElement && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
        return;
      }
      const key = e.key.toLowerCase();
      if (['arrowup', 'arrowdown', 'arrowleft', 'arrowright', ' '].includes(key)) {
        if (this.state === 'playing' || document.activeElement === this.canvas) {
          e.preventDefault();
        }
      }
      this.keys.add(key);
      if (key === ' ' && this.state === 'playing') {
        this.triggerPrimaryAction();
      }
    };
    this.onKeyUp = (e) => {
      this.keys.delete(e.key.toLowerCase());
    };
    this.onPointerDown = (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      this.canvas.focus();
      this.pointer.down = true;
      this.pointer.x = x;
      this.pointer.y = y;
      this.pointer.lastX = x;
      this.pointer.lastY = y;

      if (this.state === 'playing' && this.mode === '2d') {
        const world = this.screenToWorld2D(x, y);
        if (this.scene?.genre === 'physics') {
          this.applyBlastImpulse2D(world.x, world.y);
          return;
        }
        if (this.scene?.genre === 'topdown') {
          this.fireProjectile2D(world.x, world.y);
          return;
        }
      }

      const hit = this.pickEntity(x, y);
      if (hit) {
        this.selectedEntityId = hit.id;
        if (this.mode === '2d' && this.state === 'edit') {
          const world = this.screenToWorld2D(x, y);
          this.pointer.draggingEntity = true;
          this.pointer.dragOffsetX = hit.x - world.x;
          this.pointer.dragOffsetY = hit.y - world.y;
        }
        if (typeof this.callbacks.onSelectEntity === 'function') {
          this.callbacks.onSelectEntity(hit.id);
        }
      } else {
        this.pointer.draggingEntity = false;
      }
    };

    this.onPointerMove = (e) => {
      if (!this.pointer.down) return;
      const rect = this.canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const dx = x - this.pointer.lastX;
      const dy = y - this.pointer.lastY;
      this.pointer.lastX = x;
      this.pointer.lastY = y;

      if (this.mode === '3d') {
        this.cam.yaw -= dx * 0.008;
        this.cam.pitch = Math.max(0.12, Math.min(1.35, this.cam.pitch + dy * 0.008));
        return;
      }

      if (this.pointer.draggingEntity && this.state === 'edit' && this.selectedEntityId) {
        const ent = this.getSelectedEntity();
        if (ent) {
          const world = this.screenToWorld2D(x, y);
          ent.x = Math.round(world.x + this.pointer.dragOffsetX);
          ent.y = Math.round(world.y + this.pointer.dragOffsetY);
          if (typeof this.callbacks.onEntityMoved === 'function') {
            this.callbacks.onEntityMoved(ent);
          }
        }
      }
    };

    this.onPointerUp = () => {
      this.pointer.down = false;
      this.pointer.draggingEntity = false;
    };

    this.onWheel = (e) => {
      if (this.mode !== '3d') return;
      e.preventDefault();
      this.cam.distance = Math.max(160, Math.min(980, this.cam.distance + e.deltaY * 0.35));
    };

    window.addEventListener('resize', this.onResize);
    window.addEventListener('keydown', this.onKeyDown);
    window.addEventListener('keyup', this.onKeyUp);
    this.canvas.addEventListener('pointerdown', this.onPointerDown);
    window.addEventListener('pointermove', this.onPointerMove);
    window.addEventListener('pointerup', this.onPointerUp);
    this.canvas.addEventListener('wheel', this.onWheel, { passive: false });
  }

  destroy() {
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    this.sound.stopMusic();
    window.removeEventListener('resize', this.onResize);
    window.removeEventListener('keydown', this.onKeyDown);
    window.removeEventListener('keyup', this.onKeyUp);
    this.canvas.removeEventListener('pointerdown', this.onPointerDown);
    window.removeEventListener('pointermove', this.onPointerMove);
    window.removeEventListener('pointerup', this.onPointerUp);
    this.canvas.removeEventListener('wheel', this.onWheel);
  }

  resize() {
    const parent = this.canvas.parentElement;
    if (!parent) return;
    const rect = parent.getBoundingClientRect();
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(320, Math.floor(rect.width));
    const h = Math.max(200, Math.floor(rect.height));
    if (this.canvas.width !== Math.floor(w * dpr) || this.canvas.height !== Math.floor(h * dpr)) {
      this.canvas.width = Math.floor(w * dpr);
      this.canvas.height = Math.floor(h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    this.viewW = w;
    this.viewH = h;
  }

  setMode(mode) {
    this.mode = mode === '3d' ? '3d' : '2d';
  }

  loadScene(scene, preserveState = false) {
    this.scene = JSON.parse(JSON.stringify(scene || { scene_id: 'main', name: 'Main', entities: [] }));
    if (!Array.isArray(this.scene.entities)) {
      this.scene.entities = [];
    }
    this.baseSceneSnapshot = JSON.parse(JSON.stringify(this.scene));
    if (!preserveState) {
      this.state = 'edit';
      this.score = 0;
      this.projectiles.length = 0;
      this.particles.clear();
      this.winBanner = '';
    }
    if (!this.scene.entities.some((e) => e.id === this.selectedEntityId)) {
      this.selectedEntityId = this.scene.entities[0]?.id || null;
    }
    for (const ent of this.scene.entities) {
      ent._collected = false;
      ent._grounded = false;
      ent._dir = 1;
      ent._spawnX = ent.x;
      ent._spawnY = ent.y;
      ent._spawnZ = ent.z;
    }
  }

  getSelectedEntity() {
    if (!this.scene) return null;
    return this.scene.entities.find((e) => e.id === this.selectedEntityId) || null;
  }

  startLoop() {
    if (this.rafId !== null) return;
    this.lastTime = performance.now();
    const tick = (now) => {
      const rawDt = Math.min(0.05, Math.max(0.001, (now - this.lastTime) / 1000));
      this.lastTime = now;
      this.frameCount += 1;
      this.fpsAccum += rawDt;
      if (this.fpsAccum >= 0.4) {
        this.fps = Math.round(this.frameCount / this.fpsAccum);
        this.frameCount = 0;
        this.fpsAccum = 0;
        if (typeof this.callbacks.onTelemetry === 'function') {
          this.callbacks.onTelemetry({
            fps: this.fps,
            mode: this.mode,
            state: this.state,
            entities: this.scene?.entities?.length || 0,
            score: this.score,
          });
        }
      }

      if (this.state === 'playing') {
        this.accumulator += rawDt;
        const fixedDt = 1 / 60;
        let steps = 0;
        while (this.accumulator >= fixedDt && steps < 4) {
          this.stepPhysics(fixedDt);
          this.accumulator -= fixedDt;
          steps += 1;
        }
      } else {
        this.elapsed += rawDt * 0.65;
        this.particles.update(rawDt);
      }

      this.render();
      this.rafId = requestAnimationFrame(tick);
    };
    this.rafId = requestAnimationFrame(tick);
  }

  play() {
    if (this.state === 'edit') {
      this.baseSceneSnapshot = JSON.parse(JSON.stringify(this.scene));
      this.score = 0;
      this.projectiles.length = 0;
      this.winBanner = '';
    }
    this.state = 'playing';
    this.sound.playPreset('blip');
  }

  pause() {
    if (this.state === 'playing') {
      this.state = 'paused';
    } else if (this.state === 'paused') {
      this.state = 'playing';
    }
  }

  stop() {
    this.state = 'edit';
    if (this.baseSceneSnapshot) {
      this.loadScene(this.baseSceneSnapshot, false);
    }
  }

  stepOnce() {
    if (this.state === 'edit') {
      this.baseSceneSnapshot = JSON.parse(JSON.stringify(this.scene));
      this.state = 'paused';
    }
    this.stepPhysics(1 / 60);
    this.render();
  }

  hotReload(scene) {
    const wasPlaying = this.state === 'playing';
    this.loadScene(scene || this.baseSceneSnapshot, false);
    if (wasPlaying) {
      this.state = 'playing';
    }
    this.burstFx('scifi_05', 420, 220, 0, 77);
    this.sound.playPreset('powerup');
  }

  burstFx(presetId, x, y, z = 0, seed = 42) {
    this.particles.emit(presetId, x, y, z, seed);
  }

  // 2D coordinate transform (logical 840x450 virtual stage centered/scaled cleanly)
  getStageTransform2D() {
    const logicalW = 840;
    const logicalH = 450;
    const scale = Math.min(this.viewW / logicalW, this.viewH / logicalH);
    const offsetX = (this.viewW - logicalW * scale) * 0.5;
    const offsetY = (this.viewH - logicalH * scale) * 0.5;
    return { logicalW, logicalH, scale, offsetX, offsetY };
  }

  screenToWorld2D(sx, sy) {
    const { scale, offsetX, offsetY } = this.getStageTransform2D();
    return {
      x: (sx - offsetX) / scale,
      y: (sy - offsetY) / scale,
    };
  }

  pickEntity(sx, sy) {
    if (!this.scene) return null;
    if (this.mode === '3d') {
      let best = null;
      let bestDist = 44;
      for (const ent of this.scene.entities) {
        if (!ent.visible) continue;
        const proj = this.projectedCenters3D.get(ent.id);
        if (!proj) continue;
        const dist = Math.hypot(proj.x - sx, proj.y - sy);
        if (dist < bestDist) {
          bestDist = dist;
          best = ent;
        }
      }
      return best;
    }

    const w = this.screenToWorld2D(sx, sy);
    for (let i = this.scene.entities.length - 1; i >= 0; i -= 1) {
      const e = this.scene.entities[i];
      if (!e.visible || e._collected) continue;
      if (
        w.x >= e.x - e.w * 0.5 - 6 &&
        w.x <= e.x + e.w * 0.5 + 6 &&
        w.y >= e.y - e.h * 0.5 - 6 &&
        w.y <= e.y + e.h * 0.5 + 6
      ) {
        return e;
      }
    }
    return null;
  }

  triggerPrimaryAction() {
    if (!this.scene) return;
    const player = this.scene.entities.find((e) => e.role === 'player');
    if (!player) return;

    if (this.mode === '3d') {
      if (player.y <= (player.h || 40) * 0.5 + 2) {
        player.vy = 215;
        this.sound.playPreset('jump');
        this.particles.emit(player.vfx_preset || 'scifi_01', player.x, player.y, player.z, 19);
      }
      return;
    }

    if (this.scene.genre === 'topdown') {
      this.fireProjectile2D(player.x + 200, player.y);
    } else if (this.scene.genre === 'physics') {
      this.applyBlastImpulse2D(player.x, player.y);
    } else if (player._grounded || this.coyoteTimer > 0) {
      player.vy = -415;
      player._grounded = false;
      this.coyoteTimer = 0;
      if (player.rig && player.rig.preset !== 'none') {
        player.rig.clip = 'jump';
      }
      this.sound.playPreset('jump');
      this.particles.emit(player.vfx_preset || 'retro_01', player.x, player.y + player.h * 0.5, 0, 12);
    }
  }

  fireProjectile2D(targetX, targetY) {
    if (this.fireCooldown > 0 || !this.scene) return;
    const player = this.scene.entities.find((e) => e.role === 'player');
    if (!player) return;
    const dx = targetX - player.x;
    const dy = targetY - player.y;
    const len = Math.hypot(dx, dy) || 1;
    this.projectiles.push({
      x: player.x + (dx / len) * 18,
      y: player.y + (dy / len) * 18,
      vx: (dx / len) * 460,
      vy: (dy / len) * 460,
      life: 1.4,
    });
    this.fireCooldown = 0.2;
    this.sound.playPreset('laser');
    this.particles.emit('scifi_03', player.x, player.y, 0, 31);
  }

  applyBlastImpulse2D(wx, wy) {
    if (!this.scene) return;
    for (const ent of this.scene.entities) {
      if (ent.physics?.body_type !== 'dynamic') continue;
      const dx = ent.x - wx;
      const dy = ent.y - wy;
      const dist = Math.max(24, Math.hypot(dx, dy));
      if (dist < 260) {
        const force = (1 - dist / 260) * 440;
        ent.vx += (dx / dist) * force;
        ent.vy += (dy / dist) * force - 140;
      }
    }
    this.sound.playPreset('explosion');
    this.particles.emit('combat_01', wx, wy, 0, 99);
  }

  stepPhysics(dt) {
    this.elapsed += dt;
    this.particles.update(dt);
    if (this.fireCooldown > 0) this.fireCooldown = Math.max(0, this.fireCooldown - dt);
    if (this.coyoteTimer > 0) this.coyoteTimer = Math.max(0, this.coyoteTimer - dt);
    if (this.winBannerTimer > 0) {
      this.winBannerTimer = Math.max(0, this.winBannerTimer - dt);
      if (this.winBannerTimer === 0) this.winBanner = '';
    }
    if (!this.scene) return;

    if (this.mode === '3d') {
      this.stepPhysics3D(dt);
    } else {
      this.stepPhysics2D(dt);
    }
  }

  stepPhysics3D(dt) {
    const moveSpeed = 165;
    const forward = (this.keys.has('w') || this.keys.has('arrowup') ? 1 : 0) -
      (this.keys.has('s') || this.keys.has('arrowdown') ? 1 : 0);
    const strafe = (this.keys.has('d') || this.keys.has('arrowright') ? 1 : 0) -
      (this.keys.has('a') || this.keys.has('arrowleft') ? 1 : 0);

    for (const ent of this.scene.entities) {
      if (!ent.visible || ent._collected) continue;

      if (ent.patrol) {
        const axis = ent.patrol.axis || 'x';
        const spd = ent.patrol.speed || 60;
        ent[axis] += (ent._dir || 1) * spd * dt;
        if (ent[axis] > ent.patrol.max) {
          ent[axis] = ent.patrol.max;
          ent._dir = -1;
        } else if (ent[axis] < ent.patrol.min) {
          ent[axis] = ent.patrol.min;
          ent._dir = 1;
        }
      }

      if (ent.role === 'collectible') {
        ent.rot = (ent.rot + 75 * dt) % 360;
      }

      if (ent.role === 'player') {
        const sinY = Math.sin(this.cam.yaw);
        const cosY = Math.cos(this.cam.yaw);
        const fx = -sinY;
        const fz = -cosY;
        const rx = cosY;
        const rz = -sinY;
        ent.vx = (fx * forward + rx * strafe) * moveSpeed;
        ent.vz = (fz * forward + rz * strafe) * moveSpeed;
        ent.vy -= 520 * dt;
        ent.x += ent.vx * dt;
        ent.y += ent.vy * dt;
        ent.z += ent.vz * dt;
        const floorY = (ent.h || 40) * 0.5;
        if (ent.y < floorY) {
          ent.y = floorY;
          ent.vy = 0;
        }
        ent.x = Math.max(-360, Math.min(360, ent.x));
        ent.z = Math.max(-360, Math.min(360, ent.z));
      } else if (ent.physics?.body_type === 'dynamic') {
        ent.x += (ent.vx || 0) * dt;
        ent.z += (ent.vz || 0) * dt;
        const bounce = Math.min(1, Math.max(0.1, Number(ent.physics?.restitution ?? 0.65)));
        if (Math.abs(ent.x) > 360) {
          ent.x = Math.sign(ent.x) * 360;
          ent.vx = -(ent.vx || 0) * bounce;
        }
        if (Math.abs(ent.z) > 360) {
          ent.z = Math.sign(ent.z) * 360;
          ent.vz = -(ent.vz || 0) * bounce;
        }
      }
    }

    const player = this.scene.entities.find((e) => e.role === 'player');
    if (player) {
      for (const other of this.scene.entities) {
        if (other === player || !other.visible || other._collected) continue;
        const dist = Math.hypot(player.x - other.x, player.z - other.z);
        if (dist < (player.w + other.w) * 0.45) {
          if (other.role === 'collectible') {
            other._collected = true;
            this.score += 100;
            this.sound.playPreset('coin');
            this.particles.emit(other.vfx_preset || 'magic_04', other.x, other.y, other.z, 55);
          } else if (other.role === 'goal') {
            this.score += 250;
            this.winBanner = 'WARP GATE REACHED!';
            this.winBannerTimer = 2.6;
            this.sound.playPreset('portal');
            this.particles.emit(other.vfx_preset || 'magic_07', other.x, other.y, other.z, 88);
            player.x = player._spawnX || 0;
            player.z = player._spawnZ || 140;
          }
        }
      }
    }
  }

  stepPhysics2D(dt) {
    const genre = this.scene.genre || 'platformer';
    const gravity = this.scene.gravity ?? (genre === 'topdown' ? 0 : 780);
    const entities = this.scene.entities;
    const solids = entities.filter(
      (e) =>
        e.visible &&
        !e._collected &&
        (e.role === 'platform' ||
          (e.role === 'prop' &&
            !e.physics?.sensor &&
            (e.physics?.body_type === 'fixed' || e.physics?.body_type === 'static')))
    );

    // Update kinematic patrols first
    for (const ent of entities) {
      if (!ent.visible || ent._collected) continue;
      if (ent.patrol) {
        const axis = ent.patrol.axis || 'x';
        const spd = ent.patrol.speed || 90;
        const prev = ent[axis];
        ent[axis] += (ent._dir || 1) * spd * dt;
        if (ent[axis] > ent.patrol.max) {
          ent[axis] = ent.patrol.max;
          ent._dir = -1;
        } else if (ent[axis] < ent.patrol.min) {
          ent[axis] = ent.patrol.min;
          ent._dir = 1;
        }
        ent._delta = ent[axis] - prev;
      }
    }

    // Player controls
    const player = entities.find((e) => e.role === 'player' && e.visible);
    if (player) {
      const moveX = (this.keys.has('d') || this.keys.has('arrowright') ? 1 : 0) -
        (this.keys.has('a') || this.keys.has('arrowleft') ? 1 : 0);
      const moveY = (this.keys.has('s') || this.keys.has('arrowdown') ? 1 : 0) -
        (this.keys.has('w') || this.keys.has('arrowup') ? 1 : 0);

      if (genre === 'topdown') {
        const len = Math.hypot(moveX, moveY) || 1;
        player.vx = (moveX / len) * 235;
        player.vy = (moveY / len) * 235;
        if (player.rig && player.rig.preset !== 'none') {
          player.rig.clip = Math.abs(moveX) + Math.abs(moveY) > 0 ? 'run' : 'idle';
        }
      } else {
        if (moveX !== 0) {
          player.vx = moveX * 235;
        } else if (genre !== 'physics') {
          player.vx *= 0.78;
        }
        if ((this.keys.has('w') || this.keys.has('arrowup')) && (player._grounded || this.coyoteTimer > 0)) {
          this.triggerPrimaryAction();
        }
        if (player.rig && player.rig.preset !== 'none') {
          if (!player._grounded) player.rig.clip = 'jump';
          else if (Math.abs(player.vx) > 25) player.rig.clip = 'run';
          else player.rig.clip = 'idle';
        }
      }
    }

    // Integrate dynamic bodies & resolve AABB collisions
    for (const ent of entities) {
      if (!ent.visible || ent._collected) continue;
      if (ent.physics?.body_type !== 'dynamic') continue;

      const gScale = ent.physics?.gravity_scale ?? 1;
      ent.vy += gravity * gScale * dt;
      ent.x += ent.vx * dt;
      ent.y += ent.vy * dt;

      if (ent._grounded) {
        this.coyoteTimer = ent.role === 'player' ? 0.11 : this.coyoteTimer;
      }
      ent._grounded = false;

      // World boundaries (840 x 450)
      const hw = ent.w * 0.5;
      const hh = ent.h * 0.5;
      if (ent.x - hw < 12) {
        ent.x = 12 + hw;
        ent.vx = Math.abs(ent.vx) * (ent.physics.restitution || 0.2);
      }
      if (ent.x + hw > 828) {
        ent.x = 828 - hw;
        ent.vx = -Math.abs(ent.vx) * (ent.physics.restitution || 0.2);
      }
      if (ent.y - hh < 12) {
        ent.y = 12 + hh;
        ent.vy = Math.abs(ent.vy) * (ent.physics.restitution || 0.2);
      }
      if (ent.y + hh > 438) {
        ent.y = 438 - hh;
        ent.vy = -Math.abs(ent.vy) * (ent.physics.restitution || 0.1);
        if (Math.abs(ent.vy) < 40) ent.vy = 0;
        ent._grounded = true;
      }

      for (const solid of solids) {
        if (solid === ent) continue;
        const dx = ent.x - solid.x;
        const dy = ent.y - solid.y;
        const ox = hw + solid.w * 0.5 - Math.abs(dx);
        const oy = hh + solid.h * 0.5 - Math.abs(dy);
        if (ox > 0 && oy > 0) {
          const bounce = Math.max(ent.physics.restitution || 0, solid.physics?.restitution || 0);
          if (ox < oy) {
            ent.x += dx < 0 ? -ox : ox;
            ent.vx = -ent.vx * bounce;
          } else {
            if (dy < 0) {
              ent.y -= oy;
              if (ent.vy > 0) {
                ent.vy = bounce > 0.25 ? -ent.vy * bounce : 0;
                if (Math.abs(ent.vy) < 35) ent.vy = 0;
              }
              ent._grounded = true;
              if (solid.patrol && solid.patrol.axis === 'x' && solid._delta) {
                ent.x += solid._delta;
              }
            } else {
              ent.y += oy;
              if (ent.vy < 0) ent.vy = -ent.vy * bounce;
            }
          }
        }
      }
    }

    // Dynamic-to-dynamic gentle elastic separation in Physics Sandbox
    if (genre === 'physics') {
      const dyn = entities.filter((e) => e.visible && !e._collected && e.physics?.body_type === 'dynamic');
      for (let i = 0; i < dyn.length; i += 1) {
        for (let j = i + 1; j < dyn.length; j += 1) {
          const a = dyn[i];
          const b = dyn[j];
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const minDist = (a.w + b.w) * 0.48;
          const dist = Math.hypot(dx, dy) || 0.01;
          if (dist < minDist) {
            const nx = dx / dist;
            const ny = dy / dist;
            const overlap = (minDist - dist) * 0.5;
            a.x -= nx * overlap;
            a.y -= ny * overlap;
            b.x += nx * overlap;
            b.y += ny * overlap;
            const rvx = b.vx - a.vx;
            const rvy = b.vy - a.vy;
            const velAlongNormal = rvx * nx + rvy * ny;
            if (velAlongNormal < 0) {
              const e = Math.min(0.95, Math.max(a.physics.restitution || 0.5, b.physics.restitution || 0.5));
              const imp = -(1 + e) * velAlongNormal * 0.5;
              a.vx -= imp * nx;
              a.vy -= imp * ny;
              b.vx += imp * nx;
              b.vy += imp * ny;
              if (Math.abs(velAlongNormal) > 95) {
                this.particles.emit('physics_02', (a.x + b.x) * 0.5, (a.y + b.y) * 0.5, 0, 17);
              }
            }
          }
        }
      }
    }

    // Projectiles (Top-Down Arena)
    for (let i = this.projectiles.length - 1; i >= 0; i -= 1) {
      const p = this.projectiles[i];
      p.life -= dt;
      p.x += p.vx * dt;
      p.y += p.vy * dt;
      if (p.life <= 0 || p.x < 0 || p.x > 840 || p.y < 0 || p.y > 450) {
        this.projectiles.splice(i, 1);
        continue;
      }
      for (const ent of entities) {
        if (!ent.visible || ent._collected || ent.role !== 'enemy') continue;
        if (Math.hypot(p.x - ent.x, p.y - ent.y) < ent.w * 0.65) {
          this.score += 150;
          ent._collected = true;
          this.projectiles.splice(i, 1);
          this.sound.playPreset('explosion');
          this.particles.emit(ent.vfx_preset || 'combat_01', ent.x, ent.y, 0, 64);
          break;
        }
      }
    }

    // Player triggers (Collectibles, Enemies, Goal)
    if (player) {
      for (const other of entities) {
        if (other === player || !other.visible || other._collected) continue;
        const overlapX = Math.abs(player.x - other.x) < (player.w + other.w) * 0.48;
        const overlapY = Math.abs(player.y - other.y) < (player.h + other.h) * 0.48;
        if (!overlapX || !overlapY) continue;

        if (other.role === 'collectible') {
          other._collected = true;
          this.score += 100;
          this.sound.playPreset('coin');
          this.particles.emit(other.vfx_preset || 'retro_01', other.x, other.y, 0, 23);
        } else if (other.role === 'goal') {
          this.score += 500;
          this.winBanner = 'LEVEL COMPLETE!';
          this.winBannerTimer = 2.6;
          this.sound.playPreset('portal');
          this.particles.emit(other.vfx_preset || 'magic_07', other.x, other.y, 0, 88);
          player.x = player._spawnX || 110;
          player.y = player._spawnY || 310;
          player.vx = 0;
          player.vy = 0;
        } else if (other.role === 'enemy' || other.role === 'hazard') {
          this.sound.playPreset('hit');
          this.particles.emit('combat_03', player.x, player.y, 0, 51);
          player.x = player._spawnX || 110;
          player.y = player._spawnY || 310;
          player.vx = 0;
          player.vy = -120;
        }
      }
    }
  }

  // -------------------------------------------------------------------------
  // Rendering (2D and 3D)
  // -------------------------------------------------------------------------
  render() {
    this.resize();
    const ctx = this.ctx;
    ctx.clearRect(0, 0, this.viewW, this.viewH);

    if (this.mode === '3d') {
      this.render3D(ctx);
    } else {
      this.render2D(ctx);
    }

    if (this.winBanner) {
      ctx.save();
      ctx.fillStyle = 'rgba(7, 12, 22, 0.84)';
      ctx.strokeStyle = '#34d399';
      ctx.lineWidth = 2;
      const bw = 260;
      const bh = 46;
      const bx = (this.viewW - bw) * 0.5;
      const by = 48;
      ctx.fillRect(bx, by, bw, bh);
      ctx.strokeRect(bx, by, bw, bh);
      ctx.fillStyle = '#34d399';
      ctx.font = '700 16px system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(this.winBanner, this.viewW * 0.5, by + bh * 0.5);
      ctx.restore();
    }
  }

  render2D(ctx) {
    const bg = this.scene?.background || '#080e1a';
    const grad = ctx.createLinearGradient(0, 0, 0, this.viewH);
    grad.addColorStop(0, bg);
    grad.addColorStop(1, '#04070e');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, this.viewW, this.viewH);

    const { logicalW, logicalH, scale, offsetX, offsetY } = this.getStageTransform2D();
    ctx.save();
    ctx.translate(offsetX, offsetY);
    ctx.scale(scale, scale);

    // Stage frame
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.2)';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(0, 0, logicalW, logicalH);

    // Grid
    if (this.showGrid) {
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.08)';
      ctx.lineWidth = 1;
      for (let x = 40; x < logicalW; x += 40) {
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, logicalH);
        ctx.stroke();
      }
      for (let y = 40; y < logicalH; y += 40) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(logicalW, y);
        ctx.stroke();
      }
    }

    // Draw entities
    for (const ent of this.scene?.entities || []) {
      if (!ent.visible || ent._collected) continue;
      const isSelected = ent.id === this.selectedEntityId;

      if (ent.rig && ent.rig.preset && ent.rig.preset !== 'none') {
        drawRig2D(ctx, ent, this.elapsed, this.showRigs);
      } else {
        ctx.save();
        ctx.translate(ent.x, ent.y);
        if (ent.rot) ctx.rotate((ent.rot * Math.PI) / 180);
        ctx.fillStyle = ent.color || '#38bdf8';

        if (ent.shape === 'sphere') {
          const r = Math.min(ent.w, ent.h) * 0.5;
          ctx.beginPath();
          ctx.arc(0, 0, r, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = 'rgba(255,255,255,0.28)';
          ctx.beginPath();
          ctx.arc(-r * 0.28, -r * 0.28, r * 0.28, 0, Math.PI * 2);
          ctx.fill();
        } else if (ent.shape === 'pyramid') {
          ctx.beginPath();
          ctx.moveTo(0, -ent.h * 0.5);
          ctx.lineTo(ent.w * 0.5, ent.h * 0.5);
          ctx.lineTo(-ent.w * 0.5, ent.h * 0.5);
          ctx.closePath();
          ctx.fill();
        } else if (ent.shape === 'portal') {
          const pulse = 1 + Math.sin(this.elapsed * 5) * 0.08;
          ctx.strokeStyle = ent.color || '#34d399';
          ctx.lineWidth = 4;
          ctx.beginPath();
          ctx.ellipse(0, 0, ent.w * 0.45 * pulse, ent.h * 0.48 * pulse, 0, 0, Math.PI * 2);
          ctx.stroke();
          ctx.fillStyle = 'rgba(52, 211, 153, 0.22)';
          ctx.fill();
        } else {
          ctx.fillRect(-ent.w * 0.5, -ent.h * 0.5, ent.w, ent.h);
          ctx.fillStyle = 'rgba(255,255,255,0.14)';
          ctx.fillRect(-ent.w * 0.5, -ent.h * 0.5, ent.w, Math.min(6, ent.h * 0.25));
        }
        ctx.restore();
      }

      // Collider debug outline
      if (this.showColliders && ent.physics?.collider && ent.physics.collider !== 'none') {
        ctx.save();
        ctx.strokeStyle = ent.physics.sensor
          ? 'rgba(250, 204, 21, 0.65)'
          : 'rgba(52, 211, 153, 0.55)';
        ctx.setLineDash([4, 3]);
        ctx.lineWidth = 1.1;
        if (ent.physics.collider === 'circle' || ent.physics.collider === 'sphere') {
          ctx.beginPath();
          ctx.arc(ent.x, ent.y, Math.min(ent.w, ent.h) * 0.5, 0, Math.PI * 2);
          ctx.stroke();
        } else {
          ctx.strokeRect(ent.x - ent.w * 0.5, ent.y - ent.h * 0.5, ent.w, ent.h);
        }
        ctx.restore();
      }

      // Selection gizmo
      if (isSelected) {
        ctx.save();
        ctx.strokeStyle = '#38bdf8';
        ctx.lineWidth = 1.8;
        ctx.strokeRect(ent.x - ent.w * 0.5 - 4, ent.y - ent.h * 0.5 - 4, ent.w + 8, ent.h + 8);
        ctx.fillStyle = '#38bdf8';
        ctx.font = '600 10px ui-monospace, monospace';
        ctx.fillText(ent.name, ent.x - ent.w * 0.5 - 4, ent.y - ent.h * 0.5 - 8);
        ctx.restore();
      }
    }

    // Projectiles
    for (const p of this.projectiles) {
      ctx.fillStyle = '#38bdf8';
      ctx.beginPath();
      ctx.arc(p.x, p.y, 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#e0f2fe';
      ctx.beginPath();
      ctx.arc(p.x, p.y, 2, 0, Math.PI * 2);
      ctx.fill();
    }

    // PixelFX Particles
    this.particles.draw2D(ctx);

    ctx.restore();
  }

  project3D(wx, wy, wz) {
    const dx = wx - this.cam.targetX;
    const dy = wy - this.cam.targetY;
    const dz = wz - this.cam.targetZ;

    const cosY = Math.cos(this.cam.yaw);
    const sinY = Math.sin(this.cam.yaw);
    const rx = dx * cosY - dz * sinY;
    const rz1 = dx * sinY + dz * cosY;

    const cosP = Math.cos(this.cam.pitch);
    const sinP = Math.sin(this.cam.pitch);
    const ry = dy * cosP - rz1 * sinP;
    const rz = -dy * sinP - rz1 * cosP + this.cam.distance;

    if (rz < 18) return null;
    const focal = Math.min(this.viewW, this.viewH) * 0.94;
    return {
      x: this.viewW * 0.5 + (rx / rz) * focal,
      y: this.viewH * 0.54 - (ry / rz) * focal,
      depth: rz,
      scale: focal / rz,
    };
  }

  getCameraWorldPos3D() {
    const cosY = Math.cos(this.cam.yaw);
    const sinY = Math.sin(this.cam.yaw);
    const cosP = Math.cos(this.cam.pitch);
    const sinP = Math.sin(this.cam.pitch);
    return [
      this.cam.targetX + this.cam.distance * sinY * cosP,
      this.cam.targetY + this.cam.distance * sinP,
      this.cam.targetZ + this.cam.distance * cosY * cosP,
    ];
  }

  render3D(ctx) {
    const w = this.viewW;
    const h = this.viewH;
    const horizonY = Math.max(h * 0.14, Math.min(h * 0.62, h * (0.50 - Math.sin(this.cam.pitch) * 0.52)));
    const fogColor = [16, 24, 48];

    // 1. Dynamic Twilight-Cyberpunk Atmospheric Sky Dome
    const skyGrad = ctx.createLinearGradient(0, 0, 0, h);
    skyGrad.addColorStop(0, '#040814');
    skyGrad.addColorStop(Math.max(0.05, (horizonY / h) * 0.65), '#0d1935');
    skyGrad.addColorStop(Math.max(0.1, horizonY / h), '#26214d');
    skyGrad.addColorStop(Math.min(0.95, horizonY / h + 0.08), '#16213d');
    skyGrad.addColorStop(1, '#060a14');
    ctx.fillStyle = skyGrad;
    ctx.fillRect(0, 0, w, h);

    // Subtle procedural starfield above horizon
    ctx.save();
    for (let i = 0; i < 65; i += 1) {
      const sx = (((i * 197.3 - this.cam.yaw * 180) % w) + w) % w;
      const sy = ((i * 89.7) % Math.max(24, horizonY * 0.92));
      const tw = 0.35 + 0.55 * (0.5 + 0.5 * Math.sin(this.elapsed * 2.2 + i * 1.9));
      ctx.fillStyle = i % 5 === 0 ? `rgba(125,211,252,${tw.toFixed(2)})` : `rgba(226,232,240,${(tw * 0.7).toFixed(2)})`;
      const sz = i % 7 === 0 ? 2 : 1.2;
      ctx.fillRect(sx, sy, sz, sz);
    }

    // Horizon solar / cyber-nebula corona glow
    const sunX = w * 0.5 + Math.sin(-this.cam.yaw) * w * 0.28;
    const sunGlow = ctx.createRadialGradient(sunX, horizonY, 6, sunX, horizonY, Math.max(w, h) * 0.42);
    sunGlow.addColorStop(0, 'rgba(56, 189, 248, 0.34)');
    sunGlow.addColorStop(0.28, 'rgba(139, 92, 246, 0.22)');
    sunGlow.addColorStop(0.62, 'rgba(244, 63, 94, 0.08)');
    sunGlow.addColorStop(1, 'rgba(15, 23, 42, 0)');
    ctx.fillStyle = sunGlow;
    ctx.fillRect(0, 0, w, h);

    // Distant procedural canyon/megacity skyline silhouette along horizon
    ctx.beginPath();
    ctx.moveTo(0, horizonY + 26);
    const cols = 42;
    const yawShift = this.cam.yaw * 14;
    for (let i = 0; i <= cols; i += 1) {
      const px = (i / cols) * w;
      const idx = Math.floor(i + yawShift);
      const ridge = Math.abs(Math.sin(idx * 1.37)) * 34 + Math.abs(Math.cos(idx * 0.63)) * 22;
      const spire = idx % 5 === 0 ? 26 : 0;
      ctx.lineTo(px, horizonY + 4 - ridge - spire);
    }
    ctx.lineTo(w, horizonY + 26);
    ctx.closePath();
    ctx.fillStyle = 'rgba(11, 18, 36, 0.86)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.16)';
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.restore();

    // 2. Reflective Cyber Deck Floor & Dual-Tier Neon Perspective Grid
    const floorExtent = 340;
    const deckCorners = [
      this.project3D(-floorExtent, 0, -floorExtent),
      this.project3D(floorExtent, 0, -floorExtent),
      this.project3D(floorExtent, 0, floorExtent),
      this.project3D(-floorExtent, 0, floorExtent),
    ];
    if (deckCorners.every(Boolean)) {
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(deckCorners[0].x, deckCorners[0].y);
      for (let i = 1; i < 4; i += 1) ctx.lineTo(deckCorners[i].x, deckCorners[i].y);
      ctx.closePath();
      const deckGrad = ctx.createLinearGradient(0, horizonY, 0, h);
      deckGrad.addColorStop(0, 'rgba(15, 25, 48, 0.92)');
      deckGrad.addColorStop(0.55, 'rgba(9, 15, 30, 0.96)');
      deckGrad.addColorStop(1, 'rgba(5, 9, 20, 0.98)');
      ctx.fillStyle = deckGrad;
      ctx.fill();

      // Track racing corridor subtle reflective strip down the center (x = -90..90)
      const laneCorners = [
        this.project3D(-92, 0.4, -270),
        this.project3D(92, 0.4, -270),
        this.project3D(92, 0.4, 240),
        this.project3D(-92, 0.4, 240),
      ];
      if (laneCorners.every(Boolean)) {
        ctx.beginPath();
        ctx.moveTo(laneCorners[0].x, laneCorners[0].y);
        for (let i = 1; i < 4; i += 1) ctx.lineTo(laneCorners[i].x, laneCorners[i].y);
        ctx.closePath();
        const laneGrad = ctx.createLinearGradient(0, laneCorners[0].y, 0, laneCorners[2].y);
        laneGrad.addColorStop(0, 'rgba(34, 211, 238, 0.14)');
        laneGrad.addColorStop(0.5, 'rgba(30, 41, 69, 0.45)');
        laneGrad.addColorStop(1, 'rgba(56, 189, 248, 0.16)');
        ctx.fillStyle = laneGrad;
        ctx.fill();
        // Glowing trackside curb rails
        for (const rx of [-92, 92]) {
          const r1 = this.project3D(rx, 0.8, -270);
          const r2 = this.project3D(rx, 0.8, 240);
          if (r1 && r2) {
            ctx.strokeStyle = 'rgba(34, 211, 238, 0.55)';
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(r1.x, r1.y);
            ctx.lineTo(r2.x, r2.y);
            ctx.stroke();
          }
        }
      }
      ctx.restore();
    }

    if (this.showGrid) {
      ctx.save();
      for (let g = -320; g <= 320; g += 40) {
        const isAxis = g === 0;
        const isMajor = g % 80 === 0;
        ctx.strokeStyle = isAxis
          ? 'rgba(56, 189, 248, 0.42)'
          : isMajor
            ? 'rgba(99, 102, 241, 0.24)'
            : 'rgba(148, 163, 184, 0.10)';
        ctx.lineWidth = isAxis ? 1.6 : isMajor ? 1.15 : 0.8;

        const a1 = this.project3D(g, 0, -320);
        const a2 = this.project3D(g, 0, 320);
        if (a1 && a2) {
          ctx.beginPath();
          ctx.moveTo(a1.x, a1.y);
          ctx.lineTo(a2.x, a2.y);
          ctx.stroke();
        }
        const b1 = this.project3D(-320, 0, g);
        const b2 = this.project3D(320, 0, g);
        if (b1 && b2) {
          ctx.beginPath();
          ctx.moveTo(b1.x, b1.y);
          ctx.lineTo(b2.x, b2.y);
          ctx.stroke();
        }
      }
      ctx.restore();
    }

    this.projectedCenters3D.clear();
    const drawList = [];
    const haloList = [];
    const camPos = this.getCameraWorldPos3D();
    const keyDir = [0.46, 0.76, 0.45];
    const keyLen = Math.hypot(keyDir[0], keyDir[1], keyDir[2]);
    const lx = keyDir[0] / keyLen;
    const ly = keyDir[1] / keyLen;
    const lz = keyDir[2] / keyLen;

    for (const ent of this.scene?.entities || []) {
      if (!ent.visible || ent._collected) continue;
      const kind = resolveVisualKind(ent);
      const is3DScene = this.scene.genre === 'explorer_3d' || this.scene.genre === 'sandbox';
      const ex = is3DScene ? ent.x : (ent.x - 420) * 0.65;
      const minY = kind === 'booster' ? 2 : (ent.h || 32) * 0.5;
      const ey = is3DScene
        ? (ent.y === 0 ? minY : Math.max(2, ent.y))
        : Math.max(minY, (420 - ent.y) * 0.6);
      const ez = is3DScene ? ent.z : (ent.z || 0);

      // Gentle ambient motion even in edit preview for collectibles / drones
      const animRot = kind === 'crystal' ? (ent.rot || 0) + this.elapsed * 38 : (ent.rot || 0);
      const patrolOffset =
        this.state === 'edit' && ent.patrol
          ? Math.sin(this.elapsed * 0.9 + ex * 0.02) * Math.min(28, (ent.patrol.max - ent.patrol.min) * 0.18)
          : 0;
      const px = ex + (ent.patrol?.axis === 'x' ? patrolOffset : 0);
      const pz = ez + (ent.patrol?.axis === 'z' ? patrolOffset : 0);

      const centerProj = this.project3D(px, ey, pz);
      if (centerProj) {
        this.projectedCenters3D.set(ent.id, centerProj);
      }

      // Contact shadow + subtle reflective floor color bounce
      const shadowProj = this.project3D(px, 0.6, pz);
      if (shadowProj) {
        const srx = Math.max(8, (ent.w || 36) * 0.52 * shadowProj.scale);
        const sry = Math.max(4, (ent.d || ent.w || 36) * 0.28 * shadowProj.scale);
        drawList.push({
          depth: shadowProj.depth + 45,
          kind: 'shadow',
          x: shadowProj.x,
          y: shadowProj.y,
          rx: srx,
          ry: sry,
          glowColor: kind === 'portal' || kind === 'crystal' || kind === 'booster' || kind === 'vehicle' ? ent.color : null,
        });
      }

      const { parts, halos } = build3DParts(ent, this.elapsed);
      const rad = (animRot * Math.PI) / 180;
      const cR = Math.cos(rad);
      const sR = Math.sin(rad);
      const isSelected = ent.id === this.selectedEntityId;

      for (const hItem of halos) {
        const hx = px + hItem.x * cR - hItem.z * sR;
        const hy = ey + hItem.y;
        const hz = pz + hItem.x * sR + hItem.z * cR;
        const hp = this.project3D(hx, hy, hz);
        if (hp) {
          haloList.push({
            x: hp.x,
            y: hp.y,
            r: Math.max(6, hItem.r * hp.scale),
            color: hItem.color,
            alpha: hItem.alpha * Math.max(0.25, 1 - Math.max(0, hp.depth - 360) / 720),
            floorGlow: hItem.floorGlow,
          });
        }
      }

      for (const part of parts) {
        const pcx = px + part.center[0] * cR - part.center[2] * sR;
        const pcy = ey + part.center[1];
        const pcz = pz + part.center[0] * sR + part.center[2] * cR;

        const worldVerts = part.verts.map(([vx, vy, vz]) => [
          px + vx * cR - vz * sR,
          ey + vy,
          pz + vx * sR + vz * cR,
        ]);
        const baseRgb = hexToRgb(part.color || ent.color || '#38bdf8');
        const emissive = part.emissive || 0;
        const specStr = part.specular || (part.metal ? 0.85 : 0.35);
        const alpha = part.alpha ?? 1;

        for (const face of part.faces) {
          const pts3 = face.map((idx) => worldVerts[idx]);
          const projPts = pts3.map((p) => this.project3D(p[0], p[1], p[2]));
          if (projPts.some((p) => p === null)) continue;

          // Face center
          let fcx = 0;
          let fcy = 0;
          let fcz = 0;
          for (const p of pts3) {
            fcx += p[0];
            fcy += p[1];
            fcz += p[2];
          }
          fcx /= pts3.length;
          fcy /= pts3.length;
          fcz /= pts3.length;

          // Outward face normal guaranteed via part center test
          const u = [pts3[1][0] - pts3[0][0], pts3[1][1] - pts3[0][1], pts3[1][2] - pts3[0][2]];
          const v = [pts3[2][0] - pts3[0][0], pts3[2][1] - pts3[0][1], pts3[2][2] - pts3[0][2]];
          let nx = u[1] * v[2] - u[2] * v[1];
          let ny = u[2] * v[0] - u[0] * v[2];
          let nz = u[0] * v[1] - u[1] * v[0];
          const nLen = Math.hypot(nx, ny, nz) || 1;
          nx /= nLen;
          ny /= nLen;
          nz /= nLen;
          if (nx * (fcx - pcx) + ny * (fcy - pcy) + nz * (fcz - pcz) < 0) {
            nx = -nx;
            ny = -ny;
            nz = -nz;
          }

          // View vector & backface cull for opaque solid parts
          const vx = camPos[0] - fcx;
          const vy = camPos[1] - fcy;
          const vz = camPos[2] - fcz;
          const vLen = Math.hypot(vx, vy, vz) || 1;
          const vnx = vx / vLen;
          const vny = vy / vLen;
          const vnz = vz / vLen;
          const nDotV = nx * vnx + ny * vny + nz * vnz;
          if (alpha >= 0.99 && !part.doubleSided && nDotV < -0.05) continue;

          const avgDepth = projPts.reduce((acc, p) => acc + p.depth, 0) / projPts.length;
          const fogT = Math.max(0, Math.min(0.62, (avgDepth - 420) / 760));

          let litRgb;
          if (emissive >= 0.95) {
            litRgb = mixRgb(baseRgb, [255, 255, 255], 0.25);
          } else {
            const keyDot = Math.max(0, nx * lx + ny * ly + nz * lz);
            const hemi = 0.26 + Math.max(0, ny) * 0.24;
            const hx = lx + vnx;
            const hy = ly + vny;
            const hz = lz + vnz;
            const hLen = Math.hypot(hx, hy, hz) || 1;
            const nDotH = Math.max(0, (nx * hx + ny * hy + nz * hz) / hLen);
            const spec = Math.pow(nDotH, part.glass ? 24 : 12) * specStr;
            const rim = Math.pow(Math.max(0, 1 - Math.abs(nDotV)), 2.5) * (part.glass ? 0.55 : 0.22);
            const diff = Math.min(1.25, hemi + keyDot * 0.78 + emissive * 0.65);

            litRgb = [
              Math.min(255, Math.round(baseRgb[0] * diff + spec * 210 + rim * 56)),
              Math.min(255, Math.round(baseRgb[1] * diff + spec * 235 + rim * 189)),
              Math.min(255, Math.round(baseRgb[2] * diff + spec * 255 + rim * 248)),
            ];
          }

          const fogged = mixRgb(litRgb, fogColor, fogT * (1 - emissive * 0.65));
          drawList.push({
            depth: avgDepth,
            kind: 'face',
            pts: projPts,
            fill: rgbCss(fogged, alpha),
            stroke: isSelected
              ? 'rgba(125, 211, 252, 0.32)'
              : emissive >= 0.8
                ? rgbCss(mixRgb(baseRgb, [255, 255, 255], 0.4), 0.7)
                : 'rgba(15, 23, 42, 0.38)',
            lineWidth: isSelected ? 0.9 : 0.6,
          });
        }
      }
    }

    // Ambient holographic dust motes in 3D space
    for (let i = 0; i < 28; i += 1) {
      const mx = Math.sin(i * 4.7 + this.elapsed * 0.25) * 210;
      const my = ((i * 23 + this.elapsed * 14) % 155) + 8;
      const mz = Math.cos(i * 3.1 + this.elapsed * 0.2) * 220;
      const mp = this.project3D(mx, my, mz);
      if (mp) {
        drawList.push({
          depth: mp.depth,
          kind: 'particle',
          x: mp.x,
          y: mp.y,
          size: Math.max(1.5, 2.8 * mp.scale),
          color: i % 3 === 0 ? '#38bdf8' : i % 3 === 1 ? '#facc15' : '#a78bfa',
          alpha: 0.52,
        });
      }
    }

    // Active PixelFX 3D particles
    for (const p of this.particles.particles) {
      const proj = this.project3D(p.x, p.y, p.z);
      if (!proj) continue;
      drawList.push({
        depth: proj.depth,
        kind: 'particle',
        x: proj.x,
        y: proj.y,
        size: Math.max(2, p.size * proj.scale * 1.4),
        color: p.color,
        alpha: Math.max(0, 1 - p.age / p.life),
      });
    }

    // Painter's sort far-to-near
    drawList.sort((a, b) => b.depth - a.depth);

    for (const item of drawList) {
      if (item.kind === 'shadow') {
        ctx.save();
        if (item.glowColor) {
          const [gr, gg, gb] = hexToRgb(item.glowColor);
          const rg = ctx.createRadialGradient(item.x, item.y, 1, item.x, item.y, item.rx * 1.55);
          rg.addColorStop(0, `rgba(${gr},${gg},${gb},0.28)`);
          rg.addColorStop(0.55, 'rgba(0,0,0,0.42)');
          rg.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = rg;
          ctx.beginPath();
          ctx.ellipse(item.x, item.y, item.rx * 1.55, item.ry * 1.55, 0, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.fillStyle = 'rgba(0, 0, 0, 0.42)';
          ctx.beginPath();
          ctx.ellipse(item.x, item.y, item.rx, item.ry, 0, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      } else if (item.kind === 'face') {
        ctx.beginPath();
        ctx.moveTo(item.pts[0].x, item.pts[0].y);
        for (let i = 1; i < item.pts.length; i += 1) {
          ctx.lineTo(item.pts[i].x, item.pts[i].y);
        }
        ctx.closePath();
        ctx.fillStyle = item.fill;
        ctx.fill();
        ctx.strokeStyle = item.stroke;
        ctx.lineWidth = item.lineWidth;
        ctx.stroke();
      } else if (item.kind === 'particle') {
        ctx.save();
        ctx.globalAlpha = item.alpha;
        ctx.fillStyle = item.color;
        ctx.beginPath();
        ctx.arc(item.x, item.y, item.size * 0.65, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }

    // 3. Selective Additive Emissive Bloom Halos
    if (haloList.length > 0) {
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      for (const hl of haloList) {
        const [r, g, b] = hexToRgb(hl.color);
        const rad = Math.max(4, hl.r);
        const grad = ctx.createRadialGradient(hl.x, hl.y, 0, hl.x, hl.y, rad);
        grad.addColorStop(0, `rgba(${r},${g},${b},${Math.min(0.85, hl.alpha).toFixed(3)})`);
        grad.addColorStop(0.35, `rgba(${r},${g},${b},${(hl.alpha * 0.42).toFixed(3)})`);
        grad.addColorStop(1, `rgba(${r},${g},${b},0)`);
        ctx.fillStyle = grad;
        ctx.beginPath();
        if (hl.floorGlow) {
          ctx.ellipse(hl.x, hl.y, rad, rad * 0.42, 0, 0, Math.PI * 2);
        } else {
          ctx.arc(hl.x, hl.y, rad, 0, Math.PI * 2);
        }
        ctx.fill();
      }
      ctx.restore();
    }

    // 4. Subtle Cinematic Edge Vignette
    ctx.save();
    const vig = ctx.createRadialGradient(w * 0.5, h * 0.5, Math.min(w, h) * 0.32, w * 0.5, h * 0.5, Math.max(w, h) * 0.72);
    vig.addColorStop(0, 'rgba(0,0,0,0)');
    vig.addColorStop(1, 'rgba(3,6,14,0.45)');
    ctx.fillStyle = vig;
    ctx.fillRect(0, 0, w, h);
    ctx.restore();

    // Selected Entity XYZ Gizmo
    if (this.showRigs && this.selectedEntityId) {
      const ent = this.getSelectedEntity();
      if (ent) {
        const is3DScene = this.scene.genre === 'explorer_3d' || this.scene.genre === 'sandbox';
        const kind = resolveVisualKind(ent);
        const ex = is3DScene ? ent.x : (ent.x - 420) * 0.65;
        const minY = kind === 'booster' ? 2 : (ent.h || 32) * 0.5;
        const ey = is3DScene ? (ent.y === 0 ? minY : Math.max(2, ent.y)) : Math.max(minY, (420 - ent.y) * 0.6);
        const ez = is3DScene ? ent.z : (ent.z || 0);
        const origin = this.project3D(ex, ey, ez);
        const axX = this.project3D(ex + 56, ey, ez);
        const axY = this.project3D(ex, ey + 56, ez);
        const axZ = this.project3D(ex, ey, ez + 56);
        if (origin) {
          drawGizmoAxis(ctx, origin, axX, '#f87171', 'X');
          drawGizmoAxis(ctx, origin, axY, '#34d399', 'Y');
          drawGizmoAxis(ctx, origin, axZ, '#38bdf8', 'Z');
        }
      }
    }
  }
}

function drawGizmoAxis(ctx, o, tip, color, label) {
  if (!tip) return;
  ctx.save();
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = 2.2;
  ctx.beginPath();
  ctx.moveTo(o.x, o.y);
  ctx.lineTo(tip.x, tip.y);
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(tip.x, tip.y, 3.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.font = '700 10px ui-monospace, monospace';
  ctx.fillText(label, tip.x + 5, tip.y + 3);
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Offline Zero-CDN Self-Contained HTML5 Export Generator
// ---------------------------------------------------------------------------
export function buildStandaloneHtml5(project) {
  const safeJson = JSON.stringify(project || createStarterProject('platformer_2d'))
    .replace(/</g, '\\u003c')
    .replace(/>/g, '\\u003e');
  const title = String(project?.name || 'Rocko Game Export').replace(/[<>&"]/g, '');

  return [
    '<!DOCTYPE html>',
    '<html lang="en">',
    '<head>',
    '<meta charset="UTF-8">',
    '<meta name="viewport" content="width=device-width,initial-scale=1">',
    `<title>${title}</title>`,
    '<style>html,body{margin:0;height:100%;background:#070a11;color:#e6eefb;font-family:system-ui,sans-serif;display:grid;place-items:center}canvas{border:1px solid #24324a;border-radius:8px;max-width:96vw;max-height:84vh;background:#080e1a}.hud{position:fixed;top:12px;left:12px;font:600 12px monospace;background:rgba(10,15,25,.8);padding:6px 10px;border-radius:6px;border:1px solid #24324a}</style>',
    '</head>',
    '<body>',
    `<div class="hud" id="hud">${title} | WASD/Arrows: Move | Space: Jump</div>`,
    '<canvas id="c" width="840" height="450"></canvas>',
    '<script>',
    `const PROJECT = ${safeJson};`,
    'const canvas = document.getElementById("c");',
    'const ctx = canvas.getContext("2d");',
    'const scene = (PROJECT.scenes && PROJECT.scenes[0]) || { entities: [], gravity: 760 };',
    'const entities = (scene.entities || []).map(e => Object.assign({}, e));',
    'const keys = new Set();',
    'let score = 0;',
    'window.addEventListener("keydown", e => keys.add(e.key.toLowerCase()));',
    'window.addEventListener("keyup", e => keys.delete(e.key.toLowerCase()));',
    'function loop() {',
    '  const dt = 1 / 60;',
    '  const player = entities.find(e => e.role === "player");',
    '  const solids = entities.filter(e => e.role === "platform" || (e.role === "prop" && e.physics && (e.physics.body_type === "fixed" || e.physics.body_type === "static")));',
    '  if (player) {',
    '    const mx = (keys.has("d")||keys.has("arrowright")?1:0)-(keys.has("a")||keys.has("arrowleft")?1:0);',
    '    player.vx = mx * 230;',
    '    if ((keys.has(" ")||keys.has("w")||keys.has("arrowup")) && player._g) { player.vy = -410; player._g = false; }',
    '    player.vy = (player.vy || 0) + (scene.gravity || 760) * dt;',
    '    player.x += player.vx * dt; player.y += player.vy * dt; player._g = false;',
    '    for (const s of solids) {',
    '      const ox = (player.w + s.w)*0.5 - Math.abs(player.x - s.x);',
    '      const oy = (player.h + s.h)*0.5 - Math.abs(player.y - s.y);',
    '      if (ox > 0 && oy > 0 && oy <= ox && player.y < s.y) { player.y -= oy; player.vy = 0; player._g = true; }',
    '    }',
    '    for (const c of entities) {',
    '      if (!c._done && c.role === "collectible" && Math.hypot(player.x-c.x, player.y-c.y) < 30) { c._done = true; score += 100; document.getElementById("hud").textContent = PROJECT.name + " | Score: " + score; }',
    '    }',
    '  }',
    '  ctx.fillStyle = scene.background || "#080e1a"; ctx.fillRect(0, 0, 840, 450);',
    '  for (const e of entities) {',
    '    if (e._done || e.visible === false) continue;',
    '    ctx.fillStyle = e.color || "#38bdf8";',
    '    ctx.fillRect(e.x - e.w*0.5, e.y - e.h*0.5, e.w, e.h);',
    '  }',
    '  requestAnimationFrame(loop);',
    '}',
    'requestAnimationFrame(loop);',
    '</script>',
    '</body>',
    '</html>',
  ].join('\n');
}
