import sys
from pathlib import Path

import numpy as np
import UnityPy
from PIL import Image, ImageDraw
from scipy import ndimage

HERE = Path(__file__).resolve().parent
RANDOM_SEED = 11
COLD_WHITE = {"r": 0.68, "g": 0.87, "b": 1.0}
SHEET_PIXELS = 1024
TILES = 8
FRAME_PIXELS = SHEET_PIXELS // TILES
UNCOMPRESSED_RGBA = 4

NOISE_SCALE = 26
NOISE_STRENGTH = 0.12
PUFF_FADE = 3.0

VEIL_TILES = 2
VEIL_PIXELS = SHEET_PIXELS // VEIL_TILES
VEIL_SOLID_SHARE = 0.55
VEIL_NOISE_SCALE = 34
VEIL_NOISE_STRENGTH = 0.22
GRAIN = 0.1

CRYSTAL_ROWS = 5
CRYSTAL_SIDES = 6
OVERSAMPLING = 4
CRYSTAL_OUTLINE = 6
LIGHT_DIRECTION = np.array([-0.45, 0.65, 0.61])
SHADOW_ICE = np.array([70, 150, 215])
BRIGHT_ICE = np.array([240, 252, 255])
SNOWFLAKE_ARMS = 6
SNOWFLAKE_REACH = 0.42
HALO_BLUR = 4.8
HALO_STRENGTH = 1.5

CIRCLE_SHAPE = 10
RANDOM_ARC = 0
FACE_CAMERA = 0
LIE_FLAT = 2
LARGEST_SCREEN_SHARE = 10.0
CONSTANT = 0
BETWEEN_CONSTANTS = 3
WHOLE_SHEET = 0
SINGLE_ROW = 1
WORLD_SPACE = 1
LOCAL_SPACE = 0
GRADIENT_END = 65535
PARTICLE_LIMIT = 1000

EFFECTS = {
    "fog": {
        "archive": "CAB-52696d65617263466f6753706972697443",
        "sheet": "veils",
        "facing": LIE_FLAT,
        "space": LOCAL_SPACE,
        "rate": 0.6,
        "life": (7.0, 9.0),
        "size": (3.0, 3.3),
        "speed": (0.0, 0.0),
        "gravity": 0.0,
        "drag": 0.0,
        "radius": 0.05,
        "thickness": 1.0,
        "jitter": 0.14,
        "opacity": 0.036,
        "glow": 0.8,
        "fade_in": 0.4,
        "fade_out": 0.6,
        "prewarm": True,
    },
    "mist": {
        "archive": "CAB-52696d656172634d69737453706972697436",
        "sheet": "puffs",
        "facing": FACE_CAMERA,
        "space": WORLD_SPACE,
        "rate": 0.0,
        "life": (0.5, 0.95),
        "size": (0.45, 0.8),
        "speed": (0.7, 1.0),
        "gravity": -0.02,
        "drag": 2.2,
        "radius": 0.6,
        "thickness": 0.5,
        "jitter": 0.04,
        "opacity": 0.06,
        "glow": 0.8,
        "fade_in": 0.08,
        "fade_out": 0.3,
        "prewarm": False,
    },
    "shards": {
        "archive": "CAB-52696d65617263536861726473706972697436",
        "sheet": "crystals",
        "facing": FACE_CAMERA,
        "space": WORLD_SPACE,
        "rate": 0.0,
        "life": (0.55, 1.05),
        "size": (0.1, 0.27),
        "speed": (0.35, 1.0),
        "gravity": 0.12,
        "drag": 1.6,
        "radius": 0.85,
        "thickness": 0.35,
        "jitter": 0.06,
        "opacity": 1.0,
        "glow": 0.6,
        "fade_in": 0.02,
        "fade_out": 0.65,
        "prewarm": False,
    },
}


def white_with_alpha(alpha):
    pixels = np.full((*alpha.shape, 4), 255, dtype=np.uint8)
    pixels[..., 3] = (np.clip(alpha, 0, 1) * 255).round()
    return pixels


def grain(random, shape):
    return random.uniform(-GRAIN, GRAIN, shape)


def puff_frames(random):
    shape = (TILES * TILES, FRAME_PIXELS, FRAME_PIXELS)
    noise = ndimage.gaussian_filter(random.standard_normal(shape), (4, NOISE_SCALE, NOISE_SCALE), mode="wrap")
    axis = np.linspace(-1, 1, FRAME_PIXELS)
    distance = np.hypot(*np.meshgrid(axis, axis))
    falloff = np.clip(1 - distance**2, 0, 1) ** PUFF_FADE
    return white_with_alpha(falloff * (1 + NOISE_STRENGTH * noise / noise.std()) + grain(random, shape) * (falloff > 0))


def veil_frames(random):
    shape = (VEIL_TILES * VEIL_TILES, VEIL_PIXELS, VEIL_PIXELS)
    noise = ndimage.gaussian_filter(random.standard_normal(shape), (0, VEIL_NOISE_SCALE, VEIL_NOISE_SCALE), mode="wrap")
    axis = np.linspace(-1, 1, VEIL_PIXELS)
    distance = np.hypot(*np.meshgrid(axis, axis))
    rim = np.clip((1 - distance) / (1 - VEIL_SOLID_SHARE), 0, 1)
    clouds = 0.75 + VEIL_NOISE_STRENGTH * noise / noise.std()
    return white_with_alpha(rim**2 * (3 - 2 * rim) * clouds + grain(random, shape) * (rim > 0))


def crystal_corners(random):
    angles = np.arange(CRYSTAL_SIDES) * 2 * np.pi / CRYSTAL_SIDES
    widths = random.uniform(0.12, 0.24, CRYSTAL_SIDES)
    waist = np.stack([widths * np.cos(angles), random.uniform(-0.12, 0.2, CRYSTAL_SIDES), widths * np.sin(angles)], 1)
    return np.vstack([waist, [[0.03, 0.46, 0]], [[-0.02, -0.46, 0]]])


def crystal_faces():
    top, bottom = CRYSTAL_SIDES, CRYSTAL_SIDES + 1
    sides = [(side, (side + 1) % CRYSTAL_SIDES) for side in range(CRYSTAL_SIDES)]
    return [(near, far, top) for near, far in sides] + [(far, near, bottom) for near, far in sides]


def tumble(angle):
    cosine, sine = np.cos(angle), np.sin(angle)
    return np.array([[cosine, 0, sine], [0, 1, 0], [-sine, 0, cosine]])


def draw_face(canvas, corners):
    normal = np.cross(corners[1] - corners[0], corners[2] - corners[0])
    normal = normal / np.linalg.norm(normal)
    if normal[2] < 0:
        normal = -normal
    light = np.clip(normal @ LIGHT_DIRECTION, 0, 1)
    color = tuple((SHADOW_ICE + (BRIGHT_ICE - SHADOW_ICE) * light).astype(int)) + (235,)
    points = [((x + 0.5) * canvas.im.size[0], (0.5 - y) * canvas.im.size[1]) for x, y, _ in corners]
    canvas.polygon(points, fill=color)
    canvas.line([*points, points[0]], fill=(255, 255, 255, 255), width=CRYSTAL_OUTLINE)


def crystal_frame(corners, angle):
    side = FRAME_PIXELS * OVERSAMPLING
    image = Image.new("RGBA", (side, side), (*BRIGHT_ICE.tolist(), 0))
    canvas = ImageDraw.Draw(image)
    turned = corners @ tumble(angle).T
    for face in sorted(crystal_faces(), key=lambda face: turned[list(face), 2].mean()):
        draw_face(canvas, turned[list(face)])
    return np.asarray(image.resize((FRAME_PIXELS, FRAME_PIXELS), Image.LANCZOS))


def snowflake_lines(reach):
    for arm in range(SNOWFLAKE_ARMS):
        direction = np.exp(2j * np.pi * arm / SNOWFLAKE_ARMS)
        yield 0, direction * reach
        for share in (0.45, 0.7):
            for side in (-1, 1):
                start = direction * reach * share
                yield start, start + direction * np.exp(1j * side * np.pi / 3) * reach * 0.28


def snowflake_frame(squash):
    side = FRAME_PIXELS * OVERSAMPLING
    image = Image.new("L", (side, side), 0)
    canvas = ImageDraw.Draw(image)
    for start, end in snowflake_lines(SNOWFLAKE_REACH):
        points = [((point.real * squash + 0.5) * side, (point.imag + 0.5) * side) for point in map(complex, (start, end))]
        canvas.line(points, fill=255, width=4 * OVERSAMPLING)
    sharp = np.asarray(image.resize((FRAME_PIXELS, FRAME_PIXELS), Image.LANCZOS)) / 255
    halo = ndimage.gaussian_filter(sharp, HALO_BLUR) * HALO_STRENGTH
    return white_with_alpha(np.maximum(sharp, halo))


def crystal_frames(random):
    turns = np.arange(TILES) * np.pi / TILES
    rows = []
    for _ in range(CRYSTAL_ROWS):
        corners = crystal_corners(random)
        rows += [crystal_frame(corners, turn * 2) for turn in turns]
    for _ in range(TILES - CRYSTAL_ROWS):
        rows += [snowflake_frame(max(0.25, abs(np.cos(turn)))) for turn in turns]
    return np.stack(rows)


SHEETS = {"veils": veil_frames, "puffs": puff_frames, "crystals": crystal_frames}


def tiles_of(sheet):
    return VEIL_TILES if sheet == "veils" else TILES


def sheet_image(name):
    frames = SHEETS[name](np.random.default_rng(RANDOM_SEED))
    tiles, pixels = tiles_of(name), frames.shape[1]
    grid = frames.reshape(tiles, tiles, pixels, pixels, 4).swapaxes(1, 2)
    return Image.fromarray(grid.reshape(SHEET_PIXELS, SHEET_PIXELS, 4), "RGBA")


def set_constant(curve, value):
    curve["minMaxState"], curve["scalar"] = CONSTANT, value


def set_between(curve, limits):
    curve["minMaxState"] = BETWEEN_CONSTANTS
    curve["minScalar"], curve["scalar"] = limits


def fade(gradient, effect):
    for key, alpha in (("key0", 0.0), ("key1", 1.0), ("key2", 1.0), ("key3", 0.0)):
        gradient[key].update(r=1.0, g=1.0, b=1.0, a=alpha)
    gradient["atime1"] = round(effect["fade_in"] * GRADIENT_END)
    gradient["atime2"] = round(effect["fade_out"] * GRADIENT_END)


def emit_from_circle(shape, effect):
    shape["type"] = CIRCLE_SHAPE
    shape["m_Scale"] = {"x": 1.0, "y": 1.0, "z": 1.0}
    shape["radius"]["value"] = effect["radius"]
    shape["radiusThickness"] = effect["thickness"]
    shape["randomPositionAmount"] = effect["jitter"]
    shape["arc"]["mode"] = RANDOM_ARC


def start_particles(initial, effect):
    set_between(initial["startLifetime"], effect["life"])
    set_between(initial["startSize"], effect["size"])
    set_between(initial["startSpeed"], effect["speed"])
    set_constant(initial["gravityModifier"], effect["gravity"])
    initial["startColor"]["maxColor"].update(COLD_WHITE, a=effect["opacity"])
    initial["maxNumParticles"] = PARTICLE_LIMIT


def move_particles(particles, effect):
    velocity, drag = particles["VelocityModule"], particles["ClampVelocityModule"]
    for axis in "xyz":
        set_constant(velocity[axis], 0.0)
    drag["enabled"] = effect["drag"] > 0
    drag["dampen"] = 0.0
    drag["multiplyDragByParticleSize"] = drag["multiplyDragByParticleVelocity"] = False
    set_constant(drag["drag"], effect["drag"])


def pick_frames(flipbook, sheet):
    flipbook["tilesX"] = flipbook["tilesY"] = tiles_of(sheet)
    flipbook["animationType"] = SINGLE_ROW if sheet == "crystals" else WHOLE_SHEET


def edit_particles(particles, effect):
    start_particles(particles["InitialModule"], effect)
    emit_from_circle(particles["ShapeModule"], effect)
    move_particles(particles, effect)
    fade(particles["ColorModule"]["gradient"]["maxGradient"], effect)
    pick_frames(particles["UVModule"], effect["sheet"])
    particles["EmissionModule"]["rateOverTime"]["scalar"] = effect["rate"]
    particles["moveWithTransform"] = effect["space"]
    particles["simulationSpeed"] = 1.0
    particles["SizeModule"]["enabled"] = effect["sheet"] == "puffs"
    particles["lengthInSec"] = effect["life"][1]
    particles["prewarm"] = effect["prewarm"]


def face(renderer, effect):
    renderer["m_RenderMode"] = effect["facing"]
    renderer["m_MaxParticleSize"] = LARGEST_SCREEN_SHARE


def glow(material, effect):
    for name, color in material["m_SavedProperties"]["m_Colors"]:
        if name == "_EmissionColor":
            color.update(r=effect["glow"], g=effect["glow"], b=effect["glow"])


def rename_emitter(game_object, effect):
    if game_object["m_Name"] == "1Hex-PoisonTrap":
        game_object["m_Name"] = effect["name"]


def rename_bundle(bundle, effect):
    bundle["m_Name"] = bundle["m_AssetBundleName"] = effect["name"]


def disable(collider, effect):
    collider["m_Enabled"] = False


TREE_EDITS = {
    "ParticleSystem": edit_particles,
    "ParticleSystemRenderer": face,
    "Material": glow,
    "GameObject": rename_emitter,
    "AssetBundle": rename_bundle,
    "BoxCollider": disable,
    "MeshCollider": disable,
}


def edit_texture(asset, effect):
    texture = asset.read()
    texture.m_Name = effect["name"]
    texture.set_image(sheet_image(effect["sheet"]), target_format=UNCOMPRESSED_RGBA, mipmap_count=1)
    texture.save()


def edit_object(asset, effect):
    if asset.type.name == "Texture2D":
        edit_texture(asset, effect)
    elif asset.type.name in TREE_EDITS:
        tree = asset.read_typetree()
        TREE_EDITS[asset.type.name](tree, effect)
        asset.save_typetree(tree)


def keep_renamed_archive(bundle, archive_name):
    original = next(name for name in bundle.files if not name.endswith(".resS"))
    archive = bundle.files[original]
    archive.name = archive_name
    bundle.files.clear()
    bundle.files[archive_name] = archive


def build(template_path, name):
    effect = {**EFFECTS[name], "name": f"rimearc-{name}"}
    environment = UnityPy.load(str(template_path))
    for asset in environment.objects:
        edit_object(asset, effect)
    keep_renamed_archive(environment.file, effect["archive"])
    environment.file.mark_changed()
    (HERE / f"{name}.unity3d").write_bytes(environment.file.save(packer="lzma"))


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
