"""Game document operations, deterministic effects and headless checks."""

import ast
import base64
import io
import json
import math
import random
import re
import struct
import wave

from .storage import StudioError, digest, invalid

TEMPLATES = [
    {"id": "phaser_2d", "name": "2D Platformer", "mode": "2d", "gameplay": "platformer"},
    {"id": "threejs_3d", "name": "3D Explorer", "mode": "3d", "gameplay": "explorer"},
    {"id": "playcanvas_3d", "name": "Physics Sandbox", "mode": "3d", "gameplay": "sandbox"},
    {"id": "godot_bridge", "name": "Top-Down Arena", "mode": "2d", "gameplay": "top_down"},
    {"id": "rocko_3d", "name": "Rocko 3D (Native WebGL2 PBR)", "mode": "3d", "gameplay": "explorer"},
]
LEGACY_TEMPLATE_ALIASES = {
    "raysynapse_3d": "rocko_3d",
    "gelatin_3d": "rocko_3d",
}


def resolve_template_id(template_id):
    if template_id in LEGACY_TEMPLATE_ALIASES:
        return LEGACY_TEMPLATE_ALIASES[template_id], template_id
    return template_id, None


def migrate_project_copy(project):
    """Return a copy of project with legacy template IDs cleanly aliased to rocko_3d."""
    tpl = project.get("template")
    if tpl in LEGACY_TEMPLATE_ALIASES:
        updated = dict(project)
        updated["template"] = LEGACY_TEMPLATE_ALIASES[tpl]
        updated["migrated_from"] = tpl
        return updated
    return project
SCRIPT_BYTES = 8_192
ASSET_FORMATS = {
    ".glb": ("mesh", "model/gltf-binary"),
    ".obj": ("mesh", "text/plain"),
    ".wav": ("audio", "audio/wav"),
    ".mid": ("audio", "audio/midi"),
    ".midi": ("audio", "audio/midi"),
    ".png": ("sprite", "image/png"),
    ".jpg": ("sprite", "image/jpeg"),
    ".jpeg": ("sprite", "image/jpeg"),
}
LICENSE_MARKERS = {"UNKNOWN", "UNLICENSED", "NONE", "NOASSERTION"}
NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}\Z")
SCRIPT_PATH = re.compile(r"(?:[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}/){0,3}[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}\Z")
PROTECTED_IDS = {"__proto__", "constructor", "prototype"}
WORLD_LIMIT = 10_000


def identifier(value, field):
    if not isinstance(value, str) or not NAME.fullmatch(value) or value in PROTECTED_IDS:
        raise invalid(f"{field} must be a short identifier.")
    return value


def label(value, field, maximum=120):
    if (
        not isinstance(value, str) or not value.strip() or len(value) > maximum
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise invalid(f"{field} must be nonempty text of at most {maximum} characters.")
    return value.strip()


def revision_check(actual, expected):
    if type(expected) is not int or expected < 0:
        raise invalid("expected_revision must be a nonnegative integer.")
    if actual != expected:
        raise StudioError(409, "revision_conflict", "Revision changed.", current_revision=actual)


def make_entity(entity_id, name, position, color, kind="prop"):
    return {
        "id": entity_id, "name": name, "position": position,
        "velocity": [0, 0, 0], "size": [32, 32, 32], "color": color, "kind": kind,
    }


def new_project(project_id, name, template_id, root, mode=None):
    canonical_template, migrated_from = resolve_template_id(template_id)
    template = next((item for item in TEMPLATES if item["id"] == canonical_template), None)
    if template is None:
        raise invalid("Unknown engine template.")
    mode = mode or template["mode"]
    if mode not in {"2d", "3d"} or (canonical_template != "godot_bridge" and mode != template["mode"]):
        raise invalid("Mode does not match the engine template.")
    gameplay = "explorer" if mode == "3d" and canonical_template == "godot_bridge" else template["gameplay"]
    entities = [
        make_entity("player", "Player", [100, 300, 0], "#5eead4", "player"),
        make_entity("goal", "Goal", [660, 320, 0], "#fbbf24", "goal"),
    ]
    if gameplay == "platformer":
        ground = make_entity("ground", "Ground", [400, 417, 0], "#475569")
        ground.update(size=[800, 42, 32], physics={"body_type": "fixed", "collider": {"shape": "box"}})
        entities.append(ground)
        for index, (x, y) in enumerate([(250, 355), (420, 305), (555, 365)], 1):
            ledge = make_entity(f"ledge-{index}", "Ledge", [x, y, 0], "#64748b")
            ledge.update(size=[100, 18, 32], physics=ground["physics"])
            entities.append(ledge)
    elif gameplay in {"explorer", "sandbox"}:
        entities[0].update(
            name="Valkyrie Hyper-Racer", position=[0, 16, 155], size=[52, 26, 82],
            color="#38bdf8", shape="vehicle",
        )
        entities[1].update(
            name="Warp Core Portal", position=[0, 72, -210], size=[132, 142, 30],
            color="#34d399", shape="portal",
        )
        showcase_props = [
            ("gate-start", "Circuit Start Gantry", [0, 58, 88], [176, 116, 24], "#22d3ee", "prop", "gate"),
            ("gate-mid", "Apex Plasma Arch", [0, 62, -48], [186, 124, 24], "#a855f7", "prop", "gate"),
            ("booster-1", "Boost Pad Alpha", [0, 3, 36], [46, 6, 62], "#06b6d4", "prop", "booster"),
            ("booster-2", "Boost Pad Beta", [46, 3, -98], [44, 6, 62], "#f59e0b", "prop", "booster"),
            ("pylon-fl", "Canyon Pylon NW", [-146, 64, 132], [40, 128, 40], "#0ea5e9", "prop", "pillar"),
            ("pylon-fr", "Canyon Pylon NE", [146, 64, 132], [40, 128, 40], "#0ea5e9", "prop", "pillar"),
            ("pylon-ml", "Relay Spire W", [-168, 78, -8], [46, 156, 46], "#6366f1", "prop", "pillar"),
            ("pylon-mr", "Relay Spire E", [168, 78, -8], [46, 156, 46], "#6366f1", "prop", "pillar"),
            ("citadel-l", "Citadel Monolith W", [-235, 105, -180], [82, 210, 82], "#1e293b", "prop", "box"),
            ("citadel-r", "Citadel Monolith E", [235, 105, -180], [82, 210, 82], "#1e293b", "prop", "box"),
            ("crystal-1", "Aether Crystal Alpha", [68, 38, 66], [36, 58, 36], "#facc15", "collectible", "pyramid"),
            ("crystal-2", "Aether Crystal Beta", [-74, 42, -24], [36, 58, 36], "#22d3ee", "collectible", "pyramid"),
            ("drone-1", "Sentinel Drone A", [56, 52, 18], [38, 34, 38], "#fb7185", "enemy", "sphere"),
            ("drone-2", "Sentinel Drone B", [-58, 58, -94], [38, 34, 38], "#f97316", "enemy", "sphere"),
        ]
        for index, (eid, ename, pos, sz, col, kind, shape) in enumerate(showcase_props):
            ent = make_entity(eid, ename, pos, col, kind)
            ent.update(size=sz, shape=shape)
            if gameplay == "sandbox" and index >= 10:
                ent.update(
                    velocity=[(index - 11) * 18, 0, 12 - (index - 10) * 7],
                    physics={"body_type": "dynamic", "collider": {"shape": "box"}, "restitution": 0.65},
                )
            entities.append(ent)
    doc = {
        "id": project_id, "project_id": project_id, "name": name, "root": str(root) if root else None,
        "template": canonical_template, "mode": mode, "gameplay": gameplay, "license": "MIT", "revision": 1,
        "active_scene": "main", "scenes": [
            {"id": "main", "name": "Main", "width": 800, "height": 450, "entities": entities},
        ],
        "scripts": [], "assets": [],
    }
    if migrated_from:
        doc["migrated_from"] = migrated_from
    return doc


def find_record(records, record_id):
    return next((item for item in records if item["id"] == record_id), None)


def number(value, minimum=-WORLD_LIMIT, maximum=WORLD_LIMIT):
    return type(value) in (float, int) and minimum <= value <= maximum


def vector(value, *, minimum=-WORLD_LIMIT, maximum=WORLD_LIMIT):
    if isinstance(value, dict):
        if not {"x", "y"} <= value.keys() or value.keys() - {"x", "y", "z"}:
            return False
        value = list(value.values())
    return isinstance(value, list) and len(value) in (2, 3) and all(
        number(item, minimum, maximum) for item in value
    )


def xyz(value):
    if isinstance(value, dict):
        return [value.get(axis, 0) for axis in ("x", "y", "z")]
    return [*value, *([0] * (3 - len(value)))]


def collider_valid(collider):
    if not isinstance(collider, dict):
        return False
    shape = collider.get("shape", collider.get("type", "box"))
    if shape not in ("box", "cuboid", "circle", "ball", "sphere", "capsule", "cylinder"):
        return False
    for key in ("radius", "height", "half_height"):
        if key in collider and not number(collider[key], 0.001):
            return False
    return all(key not in collider or vector(collider[key], minimum=0.001) for key in ("size", "half_extents"))


def physics_valid(physics):
    if not isinstance(physics, dict):
        return False
    if physics.get("body_type", physics.get("type", "dynamic")) not in (
        "dynamic", "fixed", "static", "kinematic", "kinematic_position_based", "kinematic_velocity_based",
    ):
        return False
    for field, limits in {
        "mass": (0.001, 10_000),
        "restitution": (0, 1),
        "friction": (0, 10),
        "gravity_scale": (-100, 100),
    }.items():
        if field in physics and not number(physics[field], *limits):
            return False
    if "sensor" in physics and type(physics["sensor"]) is not bool:
        return False
    return "collider" not in physics or collider_valid(physics["collider"])


def patrol_valid(patrol):
    if not isinstance(patrol, dict):
        return False
    if patrol.keys() - {"axis", "min", "max", "speed"}:
        return False
    if "axis" in patrol and patrol["axis"] not in ("x", "y", "z"):
        return False
    for field in ("min", "max"):
        if field in patrol and not number(patrol[field]):
            return False
    if "speed" in patrol and not number(patrol["speed"], 0, WORLD_LIMIT):
        return False
    return True


def rig_valid(rig):
    if not isinstance(rig, dict) or not isinstance(bones := rig.get("bones"), list) or not 1 <= len(bones) <= 64:
        return False
    if "preset" in rig and (not isinstance(rig["preset"], str) or len(rig["preset"]) > 64):
        return False
    if "clip" in rig and (not isinstance(rig["clip"], str) or len(rig["clip"]) > 64):
        return False
    if "speed" in rig and not number(rig["speed"], 0.01, 100):
        return False
    parents = {}
    for bone in bones:
        if not isinstance(bone, dict):
            return False
        try:
            bone_id = identifier(bone.get("id", bone.get("name")), "Bone ID")
            parent = bone.get("parent", bone.get("parent_id"))
            if parent is not None:
                identifier(parent, "Bone parent")
        except StudioError:
            return False
        if bone_id in parents or ("position" in bone and not vector(bone["position"])):
            return False
        parents[bone_id] = parent
    for bone_id in parents:
        seen = set()
        while bone_id is not None:
            if bone_id in seen or bone_id not in parents:
                return False
            seen.add(bone_id)
            bone_id = parents[bone_id]
    tracks = rig.get("tracks", [])
    return isinstance(tracks, list) and len(tracks) <= 64 and all(
        isinstance(track, dict) and isinstance(track.get("bone_id", track.get("bone")), str)
        and track.get("bone_id", track.get("bone")) in parents
        and isinstance(track.get("keyframes", []), list)
        and all(
            isinstance(key, dict) and number(key.get("time", key.get("t")), 0, 3600)
            for key in track.get("keyframes", [])
        )
        for track in tracks
    )


def validate_scene(scene):
    for key in ("width", "height"):
        if not number(scene.get(key), 1, WORLD_LIMIT):
            raise invalid(f"Scene {key} must be a positive, bounded number.")


def validate_entity(entity):
    for key in ("position", "velocity", "size"):
        if key in entity and not vector(entity[key], minimum=0.001 if key == "size" else -WORLD_LIMIT):
            raise invalid(f"Entity {key} must be a bounded 2D or 3D vector.")
    if "rotation" in entity and not number(entity["rotation"], -36_000, 36_000):
        raise invalid("Entity rotation must be a bounded number.")
    if "visible" in entity and type(entity["visible"]) is not bool:
        raise invalid("Entity visible must be a boolean.")
    if "shape" in entity and (not isinstance(entity["shape"], str) or len(entity["shape"]) > 64):
        raise invalid("Entity shape must be a short string.")
    if "vfx_preset" in entity and (not isinstance(entity["vfx_preset"], str) or len(entity["vfx_preset"]) > 80):
        raise invalid("Entity vfx_preset must be a short string.")
    if "patrol" in entity and not patrol_valid(entity["patrol"]):
        raise invalid("Invalid patrol specification.")
    if "physics" in entity and not physics_valid(entity["physics"]):
        raise invalid("Invalid physics body or collider.")
    if "collider" in entity and not collider_valid(entity["collider"]):
        raise invalid("Invalid collider.")
    if "rig" in entity and not rig_valid(entity["rig"]):
        raise invalid("Invalid 2D rig. Check bone IDs, parent links and track keyframes.")
    if "color" in entity and (
        not isinstance(entity["color"], str) or not re.fullmatch(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?", entity["color"])
    ):
        raise invalid("Entity color must be a three- or six-digit hex color.")


def edit_record(records, record_id, operation, changes, defaults, validator):
    current = find_record(records, record_id)
    if operation == "add" and current is not None:
        raise StudioError(409, "already_exists", "Scene or entity already exists.")
    if operation in {"update", "delete"} and current is None:
        raise StudioError(404, "not_found", "Scene or entity does not exist.")
    if operation == "delete":
        records.remove(current)
        return
    record = {**(current or defaults), **changes, "id": record_id}
    record["name"] = label(record.get("name", record_id), "Name")
    validator(record)
    if current is None:
        records.append(record)
    else:
        current.update(record)


def scene_edit(project, arguments):
    raw_operation = arguments.get("operation", arguments.get("op", arguments.get("action", "upsert")))
    target = arguments.get("target")
    operation = raw_operation
    for verb in ("add", "update", "delete", "upsert", "remove"):
        if raw_operation.startswith(verb + "_"):
            operation, target = verb, raw_operation[len(verb) + 1:]
            break
    operation = "delete" if operation == "remove" else operation
    if target is None:
        default_target = "entity" if "entity_id" in arguments else "scene"
        target = next(
            (key for key in ("rig", "physics", "collider", "entity", "scene") if key in arguments),
            default_target,
        )
    if target not in {"scene", "entity", "physics", "collider", "rig"} or operation not in {"add", "update", "delete", "upsert"}:
        raise invalid("Use add, update, delete or upsert on a scene, entity, collider, physics body, or rig.")
    changes = arguments.get(target, arguments.get("patch", arguments.get("data", {})))
    scene_data = arguments.get("scene", {})
    scene_id = identifier(arguments.get("scene_id", scene_data.get("id", project["active_scene"])), "Scene ID")
    scenes = project["scenes"]
    if target == "scene":
        if "entities" in changes:
            raise invalid("Use an entity operation to edit the scene hierarchy.")
        if operation == "delete" and len(scenes) == 1:
            raise invalid("The last scene cannot be deleted.")
        edit_record(scenes, scene_id, operation, changes, {"width": 800, "height": 450, "entities": []}, validate_scene)
        if operation == "delete" and project["active_scene"] == scene_id:
            project["active_scene"] = scenes[0]["id"]
        return
    scene = find_record(scenes, scene_id)
    if scene is None:
        raise StudioError(404, "not_found", "Scene does not exist.")
    entity_data = arguments.get("entity", changes if target == "entity" else {})
    entity_id = identifier(arguments.get("entity_id", entity_data.get("id")), "Entity ID")
    if target == "entity":
        normalized_changes = dict(changes)
        if operation != "delete":
            has_script = "script" in normalized_changes
            has_script_id = "script_id" in normalized_changes
            if has_script and has_script_id and normalized_changes["script"] != normalized_changes["script_id"]:
                raise invalid("Provide matching script and script_id values, or only one.")
            if has_script and not has_script_id:
                normalized_changes["script_id"] = normalized_changes["script"]
            elif has_script_id and not has_script:
                existing_ent = find_record(scene["entities"], entity_id)
                if existing_ent is not None and "script" in existing_ent:
                    normalized_changes["script"] = normalized_changes["script_id"]
        edit_record(scene["entities"], entity_id, operation, normalized_changes, {"position": [0, 0, 0]}, validate_entity)
        return
    entity = find_record(scene["entities"], entity_id)
    if entity is None:
        raise StudioError(404, "not_found", "Entity does not exist.")
    if operation == "add" and target in entity:
        raise StudioError(409, "already_exists", "Entity component already exists.")
    if operation in {"update", "delete"} and target not in entity:
        raise StudioError(404, "not_found", "Entity component does not exist.")
    if operation == "delete":
        del entity[target]
    else:
        entity[target] = {**entity.get(target, {}), **changes}
        validate_entity(entity)


JS_TOKEN = re.compile(
    r"""\s+|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|[\w$]+|=>|."""
)


def js_structure_valid(source):
    """Check lexical delimiters and common incomplete edits without executing code."""
    stack = []
    previous = ""
    for match in JS_TOKEN.finditer(source):
        token = match.group()
        if token.isspace() or token.startswith(("//", "/*")):
            continue
        if token in ("'", '"', "`") or (token == "/" and source[match.end():].startswith("*")):
            return False
        if previous in ("const", "let", "var") and not (
            token in ("[", "{") or re.fullmatch(r"[^\W\d][\w$]*|\$[\w$]*", token)
        ):
            return False
        if previous in ("=", "=>") and token in (";", "}", ")", ","):
            return False
        if token in ("(", "[", "{"):
            stack.append({"(": ")", "[": "]", "{": "}"}[token])
        elif token in (")", "]", "}") and (not stack or stack.pop() != token):
            return False
        previous = token
    return not stack and previous not in {"=", "=>", "const", "let", "var", "."}


def script_issue(script):
    source, language = script["content"], script["language"]
    try:
        if language == "python":
            ast.parse(source)
        elif language == "javascript":
            if not js_structure_valid(source):
                return "JavaScript has an incomplete statement or mismatched delimiter."
        else:
            behavior = json.loads(source)
            if not isinstance(behavior, dict) or behavior.keys() - {"velocity", "spin"}:
                return "Behavior JSON accepts only velocity and spin."
            if "velocity" in behavior and not vector(behavior["velocity"], minimum=-500, maximum=500):
                return "Behavior velocity must be a bounded vector."
            if "spin" in behavior and not number(behavior["spin"], -20, 20):
                return "Behavior spin must be a bounded number."
    except (ValueError, SyntaxError, RecursionError):
        return "Script source has a syntax error."
    return None


def write_script(project, arguments):
    path = arguments.get("path", arguments.get("script_id", arguments.get("name")))
    if path is None or not SCRIPT_PATH.fullmatch(path):
        raise invalid("Script path must contain only relative identifier components.")
    source = arguments.get("content", arguments.get("source", arguments.get("code")))
    if source is None:
        raise invalid("Script content is required.")
    encoded = source.encode("utf-8")
    if len(encoded) > SCRIPT_BYTES:
        raise StudioError(413, "script_size_limit", "Script must be at most 8192 UTF-8 bytes.")
    language = arguments.get("language", {"py": "python", "json": "json"}.get(path.rsplit(".", 1)[-1], "javascript"))
    language = {"js": "javascript", "py": "python"}.get(language, language)
    if language not in {"javascript", "python", "json"}:
        raise invalid("Supported script languages are javascript, python and json.")
    current = find_record(project["scripts"], path)
    expected = arguments.get("expected_sha256")
    if expected not in (None, "") and not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise invalid("expected_sha256 must be a lowercase SHA-256 digest.")
    actual = current["sha256"] if current else None
    if (current and expected != actual) or (current is None and expected not in (None, "", digest(b""))):
        raise StudioError(409, "sha256_conflict", "Script content changed.", current_sha256=actual)
    script = {"id": path, "path": path, "name": path.rsplit("/", 1)[-1], "language": language,
              "content": source, "sha256": digest(encoded), "size_bytes": len(encoded)}
    if current is None:
        project["scripts"].append(script)
    else:
        current.update(script)
    return script


FX_FAMILIES = ("spark", "smoke", "trail", "burst", "dust", "confetti", "glow", "fire")
SFX_FAMILIES = ("coin", "jump", "hit", "laser", "explosion", "powerup", "blip", "select")


def synth_fx(arguments):
    seed = arguments.get("seed", 0)
    if not -(2**31) <= seed < 2**31:
        raise invalid("Seed must be a signed 32-bit integer.")
    preset = arguments.get("preset", arguments.get("preset_id", "spark"))
    if isinstance(preset, int) and not 0 <= preset < 244:
        raise invalid("Particle preset index must be between 0 and 243.")
    if isinstance(preset, str):
        label(preset, "Preset", 48)
    rng = random.Random(f"{seed}:{preset}")
    index = preset if isinstance(preset, int) else int(digest(preset.encode())[:8], 16) % 244
    family = preset if preset in FX_FAMILIES else FX_FAMILIES[index % len(FX_FAMILIES)]
    mode = arguments.get("kind", arguments.get("mode", "both"))
    mode = {"particle": "vfx", "vfx": "vfx", "pixelfx": "vfx", "sfx": "sfx", "sound": "sfx", "wav": "sfx", "both": "both"}.get(mode)
    if mode is None:
        raise invalid("Use vfx, sfx or both for the effect kind.")
    result = {"seed": seed, "preset": preset, "preset_count": 244}
    if mode in {"both", "vfx"}:
        result["vfx"] = {
            "family": family, "index": index, "count": rng.randint(12, 60), "speed": rng.randint(20, 210),
            "lifetime": round(rng.uniform(0.15, 1.2), 3), "size": rng.randint(1, 7),
            "gravity": rng.randint(-40, 160), "spread": round(rng.uniform(0.5, math.tau), 3),
            "colors": [f"#{rng.randrange(0x1000000):06x}" for _ in range(3)],
        }
    if mode in {"both", "sfx"}:
        sfx = arguments.get("sfx_preset", preset if preset in SFX_FAMILIES else "blip")
        if sfx not in SFX_FAMILIES:
            raise invalid("Unknown retro SFX preset.")
        rate = arguments.get("sample_rate", 16000)
        duration = arguments.get("duration", arguments.get("duration_seconds", 0.24))
        if not 8000 <= rate <= 44100 or not number(duration, 0.01, 1):
            raise invalid("SFX requires a sample rate of 8000–44100 Hz and a duration of 0.01–1 seconds.")
        count = round(rate * duration)
        if count > 9400:
            raise StudioError(413, "audio_size_limit", "Shorten the effect or lower its sample rate.")
        start, slide, shape = {
            "coin": (880, 1300, "square"), "jump": (235, 760, "square"),
            "hit": (140, -200, "noise"), "laser": (820, -920, "saw"),
            "explosion": (85, -220, "noise"), "powerup": (240, 1400, "saw"),
            "blip": (430, -240, "sine"), "select": (610, 620, "sine"),
        }[sfx]
        pcm = bytearray()
        phase = 0.0
        noise = random.Random(f"sfx:{seed}:{sfx}")
        for frame in range(count):
            time = frame / rate
            phase = (phase + max(25, start + slide * time) / rate) % 1
            if shape == "sine":
                sample = math.sin(math.tau * phase)
            elif shape == "noise":
                sample = noise.uniform(-1, 1)
            elif shape == "square":
                sample = 1 if phase < 0.5 else -1
            else:
                sample = 2 * phase - 1
            envelope = min(1, time / 0.005) * max(0, 1 - frame / count) ** 1.8
            pcm.extend(struct.pack("<h", round(15000 * envelope * sample)))
        with io.BytesIO() as buffer:
            with wave.open(buffer, "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                wav.writeframes(pcm)
            payload = buffer.getvalue()
        result["sfx"] = {"preset": sfx, "waveform": shape, "frequency": start, "slide": slide, "sample_rate": rate,
                         "duration": count / rate, "size_bytes": len(payload), "sha256": digest(payload),
                         "wav_base64": base64.b64encode(payload).decode("ascii")}
    return result


def simulation_state(project, frames):
    if not frames:
        return []
    behaviors = {
        script["id"]: json.loads(script["content"]) for script in project["scripts"]
        if script["language"] == "json" and script_issue(script) is None
    }
    spatial = project["mode"] == "3d"
    platformer = project["gameplay"] == "platformer"
    state = []
    for scene in project["scenes"]:
        # Each tuple is the horizontal extent and top of a fixed platform.
        platforms = []
        moving = []
        for entity in scene["entities"]:
            try:
                validate_entity(entity)
            except StudioError:
                continue
            position = xyz(entity.get("position", [0, 0]))
            size = xyz(entity.get("size", [32, 32, 32]))
            physics = entity.get("physics", {})
            body = physics.get("body_type", physics.get("type"))
            result = [scene["id"], entity["id"], *position]
            state.append(result)
            if body in ("fixed", "static"):
                x, y, _ = position
                platforms.append((x - size[0] / 2, x + size[0] / 2, y - size[1] / 2))
            else:
                script_id = entity.get("script_id") or entity.get("script")
                behavior = behaviors.get(script_id, {}) if isinstance(script_id, str) else {}
                velocity = xyz(behavior.get("velocity", entity.get("velocity", [0, 0])))
                gravity = platformer and (body == "dynamic" or entity.get("kind") == "player")
                moving.append((result, position, size, velocity, physics, body, gravity))
        for result, position, size, velocity, physics, body, gravity in moving:
            for _ in range(frames):
                old_bottom = position[1] + size[1] / 2
                if gravity:
                    velocity[1] += 880 / 60
                for axis in range(3):
                    position[axis] += velocity[axis] / 60
                if spatial:
                    for axis in (0, 2):
                        if abs(position[axis]) > 380 and body == "dynamic":
                            velocity[axis] *= -physics.get("restitution", 0.7)
                        position[axis] = min(380, max(-380, position[axis]))
                else:
                    if gravity and velocity[1] >= 0:
                        left, right = position[0] - size[0] / 2, position[0] + size[0] / 2
                        floor = min(
                            (top for start, end, top in platforms
                             if left < end and right > start and old_bottom <= top + 0.01),
                            default=scene["height"],
                        )
                        if position[1] + size[1] / 2 >= floor:
                            position[1] = floor - size[1] / 2
                            velocity[1] = 0
                    for axis, bound in enumerate((scene["width"], scene["height"])):
                        position[axis] = min(bound, max(0, position[axis]))
            result[2:] = [round(value, 4) for value in position]
    return state


def inspect_project(project, frames=0):
    issues = []
    counts = {"scenes": 0, "entities": 0, "colliders": 0, "scripts": 0}
    asset_ids = {asset["id"] for asset in project["assets"]}
    script_ids = {script["id"] for script in project["scripts"]}
    for scene in project["scenes"]:
        counts["scenes"] += 1
        for entity in scene["entities"]:
            counts["entities"] += 1
            counts["colliders"] += int("collider" in entity or "collider" in entity.get("physics", {}))
            where = {"scene_id": scene["id"], "entity_id": entity["id"]}
            try:
                validate_entity(entity)
            except StudioError as error:
                issues.append({"check": "entity_spec", "message": str(error), **where})
                continue
            position = xyz(entity.get("position", [0, 0]))
            bounds = [scene["width"], scene["height"]]
            inside = (all(0 <= value <= bound for value, bound in zip(position, bounds))
                      if project["mode"] == "2d" else all(abs(value) <= WORLD_LIMIT for value in position))
            if not inside:
                issues.append({"check": "bounds", "message": "Entity starts outside scene bounds.", **where})
            asset_ref = entity.get("asset_id")
            if asset_ref is not None and (not isinstance(asset_ref, str) or asset_ref not in asset_ids):
                issues.append({"check": "missing_reference", "message": "Entity references an unavailable asset_id.", **where})
            script_ref = entity.get("script_id") if "script_id" in entity else entity.get("script")
            if script_ref is not None and (not isinstance(script_ref, str) or script_ref not in script_ids):
                issues.append({"check": "missing_reference", "message": "Entity references an unavailable script_id.", **where})
    for script in project["scripts"]:
        counts["scripts"] += 1
        if issue := script_issue(script):
            issues.append({"check": "script_syntax", "message": issue, "script_id": script["id"]})
    if not find_record(project["scenes"], project["active_scene"]):
        issues.append({"check": "scene", "message": "The active scene is missing."})
    stats = simulation_state(project, frames)
    failed_checks = {issue["check"] for issue in issues}
    checks = {key: key not in failed_checks for key in (
        "scene", "bounds", "entity_spec", "missing_reference", "script_syntax",
    )}
    return {
        "passed": not issues, "checks": checks, "counts": counts, "issues": issues[:40], "issue_count": len(issues),
        "simulation": {"frames": frames, "step_hz": 60, "state_sha256": digest(json.dumps(stats).encode()),
                       "entities": stats[:12]},
    }
