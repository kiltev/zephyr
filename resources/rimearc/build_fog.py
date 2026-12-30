import sys
from pathlib import Path

import numpy as np
import UnityPy
from PIL import Image
from scipy import ndimage

HERE = Path(__file__).resolve().parent
BUNDLE_NAME = "rimearc-fog"
ARCHIVE_NAME = "CAB-52696d65617263466f6753706972697436"
TILES = 8
FRAME_PIXELS = 128
PUFF_RADIUS = 0.92
PUFF_SOFTNESS = 1.4
NOISE_SCALES = ((18, 1.0), (9, 0.3))
NOISE_FLOOR = 0.3
FLAKES_PER_PUFF = 3
FLAKE_BLUR = 0.8
FLAKE_STRENGTH = 6.0
FLAKE_DRIFT_PIXELS = 30
RANDOM_SEED = 11
SNOW_WHITE = (0.95, 0.985, 1.0)
ICE_WHITE = (0.80, 0.92, 1.0)
FOG_OPACITY = 0.12
GLOW = 0.55
PARTICLE_SIZE = (0.6, 0.85)
PARTICLES_PER_SECOND = 22.0
PARTICLE_SECONDS = 3.0
SPREAD_SPEED = 0.05
RISE_SPEED = (-0.04, 0.03)
CLOUD_RADIUS = 0.62
CLOUD_THICKNESS = 0.06
CIRCLE_SHAPE = 10
LOOPING_ARC = 1
GOLDEN_TURN = 0.381966
FACE_CAMERA = 0
UNCOMPRESSED_RGBA = 4


def looping_noise(shape, scale, random):
    noise = ndimage.gaussian_filter(random.standard_normal(shape), (scale / 2, scale, scale), mode="wrap")
    return noise / noise.std()


def cloud_frames(random):
    shape = (TILES * TILES, FRAME_PIXELS, FRAME_PIXELS)
    noise = sum(weight * looping_noise(shape, scale, random) for scale, weight in NOISE_SCALES)
    return np.clip(NOISE_FLOOR + 0.5 + 0.25 * noise, 0, 1)


def round_falloff():
    axis = np.linspace(-1, 1, FRAME_PIXELS)
    distance = np.hypot(*np.meshgrid(axis, axis)) / PUFF_RADIUS
    return np.clip(1 - distance**2, 0, 1) ** PUFF_SOFTNESS


def flake_frames(random):
    frames = np.zeros((TILES * TILES, FRAME_PIXELS, FRAME_PIXELS))
    starts = random.uniform(FRAME_PIXELS * 0.15, FRAME_PIXELS * 0.75, (FLAKES_PER_PUFF, 2))
    drifts = random.uniform(-FLAKE_DRIFT_PIXELS / 2, FLAKE_DRIFT_PIXELS, (FLAKES_PER_PUFF, 2))
    for index, frame in enumerate(frames):
        rows, columns = (starts + drifts * index / len(frames)).round().astype(int).clip(0, FRAME_PIXELS - 1).T
        frame[rows, columns] = 1
    return ndimage.gaussian_filter(frames, (0, FLAKE_BLUR, FLAKE_BLUR)) * FLAKE_STRENGTH


def fog_sheet():
    random = np.random.default_rng(RANDOM_SEED)
    alpha = np.clip(cloud_frames(random) + flake_frames(random), 0, 1.6) / 1.6 * round_falloff()
    rows = alpha.reshape(TILES, TILES, FRAME_PIXELS, FRAME_PIXELS).swapaxes(1, 2)
    sheet = rows.reshape(TILES * FRAME_PIXELS, TILES * FRAME_PIXELS)
    pixels = np.full((*sheet.shape, 4), 255, dtype=np.uint8)
    pixels[:, :, 3] = (sheet * 255).astype(np.uint8)
    return Image.fromarray(pixels)


def set_between(curve, low, high):
    curve["minScalar"], curve["scalar"] = low, high


def recolor(gradient):
    for key, color in (("key0", ICE_WHITE), ("key1", SNOW_WHITE)):
        gradient[key].update(zip("rgb", color))


def fill_circle(shape):
    shape["type"] = CIRCLE_SHAPE
    shape["m_Scale"] = {"x": 1.0, "y": 1.0, "z": 1.0}
    shape["radius"]["value"] = CLOUD_RADIUS
    shape["radiusThickness"] = 1.0
    shape["randomPositionAmount"] = CLOUD_THICKNESS
    shape["arc"]["mode"] = LOOPING_ARC
    shape["arc"]["speed"]["scalar"] = GOLDEN_TURN * PARTICLES_PER_SECOND


def snow_fog(particles):
    initial, velocity = particles["InitialModule"], particles["VelocityModule"]
    set_between(initial["startSize"], *PARTICLE_SIZE)
    initial["startLifetime"]["scalar"] = PARTICLE_SECONDS
    initial["startColor"]["maxColor"]["a"] = FOG_OPACITY
    particles["EmissionModule"]["rateOverTime"]["scalar"] = PARTICLES_PER_SECOND
    set_between(velocity["x"], -SPREAD_SPEED, SPREAD_SPEED)
    set_between(velocity["y"], -SPREAD_SPEED, SPREAD_SPEED)
    set_between(velocity["z"], *RISE_SPEED)
    fill_circle(particles["ShapeModule"])
    recolor(particles["ColorModule"]["gradient"]["maxGradient"])
    particles["prewarm"] = True


def face_camera(renderer):
    renderer["m_RenderMode"] = FACE_CAMERA


def whiten(material):
    colors = [
        (name, {**color, "r": GLOW, "g": GLOW, "b": GLOW} if name == "_EmissionColor" else color)
        for name, color in material["m_SavedProperties"]["m_Colors"]
    ]
    material["m_SavedProperties"]["m_Colors"] = colors


def rename_bundle(bundle):
    bundle["m_Name"] = bundle["m_AssetBundleName"] = BUNDLE_NAME


def disable(collider):
    collider["m_Enabled"] = False


TREE_EDITS = {
    "ParticleSystem": snow_fog,
    "ParticleSystemRenderer": face_camera,
    "Material": whiten,
    "AssetBundle": rename_bundle,
    "BoxCollider": disable,
    "MeshCollider": disable,
}


def edit_object(asset):
    if asset.type.name == "Texture2D":
        texture = asset.read()
        texture.m_Name = BUNDLE_NAME
        texture.set_image(fog_sheet(), target_format=UNCOMPRESSED_RGBA, mipmap_count=1)
        texture.save()
    elif asset.type.name in TREE_EDITS:
        tree = asset.read_typetree()
        TREE_EDITS[asset.type.name](tree)
        asset.save_typetree(tree)


def keep_renamed_archive(bundle):
    original = next(name for name in bundle.files if not name.endswith(".resS"))
    archive = bundle.files[original]
    archive.name = ARCHIVE_NAME
    bundle.files.clear()
    bundle.files[ARCHIVE_NAME] = archive


def build(template_path):
    environment = UnityPy.load(str(template_path))
    for asset in environment.objects:
        edit_object(asset)
    keep_renamed_archive(environment.file)
    environment.file.mark_changed()
    (HERE / "fog.unity3d").write_bytes(environment.file.save(packer="lz4"))


if __name__ == "__main__":
    build(sys.argv[1])
