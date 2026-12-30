from collections import namedtuple
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance
from scipy import ndimage
from scipy.interpolate import splev, splprep
from scipy.spatial import ConvexHull, cKDTree

Shard = namedtuple("Shard", "outer_edge inner_edge half_thickness end_share inner_share texture_bottom texture_top")

HERE = Path(__file__).resolve().parent
ART = HERE.parents[1] / "solo_item" / "icon.png"
OPAQUE_ALPHA = 250
SPIN_RADIUS = 0.86
ARC_DEGREES = 236
FIRST_TIP_DEGREES = 180 + (360 - ARC_DEGREES) / 2
STATION_DEGREES = 5
STATION_SHIFT = 0.35
SMALLEST_WIDTH = 1e-6
RANDOM_SEED = 7

BLADE_OUTER_EDGE = [
    (0, 0.86), (15, 0.945), (30, 0.995), (60, 0.985), (65, 0.94), (73, 0.93), (79, 1), (100, 0.985), (119, 1),
    (128, 0.83), (138, 0.7), (150, 0.68), (166, 0.8), (177, 0.89), (182, 0.915), (194, 0.945), (207, 0.985),
    (222, 0.94), (236, 0.86),
]
BLADE_INNER_EDGE = [
    (0, 0.86), (22, 0.715), (48, 0.65), (77, 0.54), (97, 0.48), (122, 0.43), (129, 0.43), (146, 0.45), (164, 0.51),
    (194, 0.68), (205, 0.705), (216, 0.75), (226, 0.79), (236, 0.86),
]
HOOK_OUTER_EDGE = [(131, 0.94), (139, 0.985), (141, 1), (153, 1), (167, 0.995), (176, 0.98), (180, 0.72)]
HOOK_INNER_EDGE = [(131, 0.94), (145, 0.83), (149, 0.84), (156, 0.77), (166, 0.68), (180, 0.72)]

BEVEL_WIDTH = 0.095
LARGEST_BEVEL_SHARE = 0.34
BEVEL_HEIGHT_SHARE = 0.78
HOLLOW_GRIND_SHARE = 0.3
RIDGE_POSITION = 0.6
BEVEL_ROW = 2
RIDGE_ROW = 5
BEVEL_RELIEF = 0.32
RIDGE_RELIEF = 0.07
HEIGHT_RELIEF = 0.09
SMALLEST_FACE_AREA = 1e-9
HITBOX_HALF_THICKNESS = 0.09

SPINE_PIXELS = [(132, 735), (150, 620), (190, 510), (255, 400), (340, 320), (450, 265), (580, 250), (690, 262), (805, 275)]
SPINE_SAMPLES = 2000
BLADE_ART_POSITIONS = (1, 0)
HOOK_ART_POSITIONS = (0.36, 0.17)
BLADE_ACROSS_PIXELS = (-46, 46)
HOOK_ACROSS_PIXELS = (-134, -76)
TEXTURE_SIZE = 1024
BLADE_TEXTURE_SHARE = 0.75
BLADE_TEXTURE_ROWS = int(TEXTURE_SIZE * BLADE_TEXTURE_SHARE)
BLADE = Shard(BLADE_OUTER_EDGE, BLADE_INNER_EDGE, 0.08, 0.08, 0.28, 1 - BLADE_TEXTURE_SHARE, 1)
HOOK = Shard(HOOK_OUTER_EDGE, HOOK_INNER_EDGE, 0.068, 0.15, 0.4, 0, 1 - BLADE_TEXTURE_SHARE)
JOINT_ALONG = (0.35, 0.6)
JOINT_ACROSS = (0.2, 0.33)
CLEAR_ICE_ROWS = (250, 650)
CLEAR_ICE_COLUMNS = (330, 630)
TEXTURE_CONTRAST = 1.35
TEXTURE_SATURATION = 1.25
EDGE_FROST_SHARE = 0.085
POLISHED_SHARE = 0.3
POLISHED_RELIEF = 0.15
HOOK_RELIEF = 0.5
TEXTURE_ACROSS = [0, 0.125, 0.25, 0.37, 0.48, 0.6, 0.73, 0.87, 1]
EDGE_FROST_COLOR = (238, 250, 255)
EDGE_FROST_STRENGTH = 0.85
RELIEF_LARGEST_BLUR = 60
FACET_RELIEF_BLUR = 12
SURFACE_RELIEF_BLUR = 3
RELIEF_LIMIT = 1.5
SURFACE_RELIEF_DEPTH = 0.0035
TYPICAL_BLADE_WIDTH = 0.4
TEXEL_ALONG = 2 * SPIN_RADIUS * np.pi * ARC_DEGREES / 360 / TEXTURE_SIZE
TEXEL_ACROSS = TYPICAL_BLADE_WIDTH / BLADE_TEXTURE_ROWS


def edge_radii(edge, degrees):
    corner_degrees, corner_radii = np.array(edge, dtype=float).T
    corner_angles = np.radians(corner_degrees)
    corners = np.stack([np.cos(corner_angles), np.sin(corner_angles)]) * corner_radii
    segment = np.clip(np.searchsorted(corner_degrees, degrees, side="right") - 1, 0, len(edge) - 2)
    start, chord = corners[:, segment], np.diff(corners, axis=1)[:, segment]
    direction = np.stack([np.cos(np.radians(degrees)), np.sin(np.radians(degrees))])
    crossing = (start[0] * chord[1] - start[1] * chord[0]) / (direction[0] * chord[1] - direction[1] * chord[0])
    return crossing * SPIN_RADIUS


def stations(outer_edge, inner_edge, random):
    corners = [degrees for degrees, _ in outer_edge + inner_edge]
    regular = np.arange(min(corners), max(corners), STATION_DEGREES)
    regular = regular + random.uniform(-STATION_SHIFT, STATION_SHIFT, len(regular)) * STATION_DEGREES
    far_from_corners = [degrees for degrees in regular if np.abs(degrees - np.array(corners)).min() > STATION_DEGREES / 3]
    return np.unique(corners + far_from_corners).astype(float)


def bevel_shares(widths):
    return np.minimum(LARGEST_BEVEL_SHARE, BEVEL_WIDTH / np.maximum(widths, SMALLEST_WIDTH))


def across_rows(widths, relief):
    bevel = bevel_shares(widths) * (1 + BEVEL_RELIEF * relief[BEVEL_ROW])
    ridge = RIDGE_POSITION + RIDGE_RELIEF * relief[RIDGE_ROW]
    blade = [0 * widths, bevel / 2] + list(np.linspace(bevel, ridge, 4))
    return np.stack(blade + list(np.linspace(ridge, 0 * widths + 1, 4))[1:])


def height_rows(ridge_heights, inner_share, relief):
    shares = [0, HOLLOW_GRIND_SHARE, *np.linspace(BEVEL_HEIGHT_SHARE, 1, 4), *np.linspace(1, inner_share, 4)[1:]]
    return np.outer(shares, ridge_heights) * (1 + HEIGHT_RELIEF * relief)


def footprint(degrees, radii):
    angles = np.radians(FIRST_TIP_DEGREES + degrees)
    return np.stack([-radii * np.cos(angles), radii * np.sin(angles)], axis=-1)


def grid_triangles(row_count, column_count, random):
    triangles = []
    for row in range(row_count - 1):
        for column in range(column_count - 1):
            near, far = row * column_count + column, (row + 1) * column_count + column
            if random.random() < 0.5:
                triangles += [(near, near + 1, far), (near + 1, far + 1, far)]
            else:
                triangles += [(near, near + 1, far + 1), (near, far + 1, far)]
    return np.array(triangles)


def rim(row_count, column_count):
    grid = np.arange(row_count * column_count).reshape(row_count, column_count)
    return np.concatenate([grid[0], grid[1:, -1], grid[-1, -2::-1], grid[-2::-1, 0]])


def wall_corners(border):
    start, end = border[:-1], border[1:]
    return np.concatenate([np.stack([start, end, end], axis=1), np.stack([start, end, start], axis=1)])


def wall_faces(upper, lower, border):
    start, end = border[:-1], border[1:]
    first = np.stack([upper[start], upper[end], lower[end]], axis=1)
    return np.concatenate([first, np.stack([upper[start], lower[end], lower[start]], axis=1)])


def surface(ground, heights, side):
    return np.dstack([ground[..., 0], side * heights, ground[..., 1]]).reshape(-1, 3)


def ridge_heights(shard, along):
    middle = np.sqrt(np.sin(np.pi * np.clip(along, 0, 1)))
    return shard.half_thickness * (shard.end_share + (1 - shard.end_share) * middle)


def texture_rows(shard, across, level_across):
    texture_across = [np.interp(column, level, TEXTURE_ACROSS) for column, level in zip(across.T, level_across.T)]
    return shard.texture_top - np.transpose(texture_across) * (shard.texture_top - shard.texture_bottom)


def relief_at(relief, along, rows):
    pixels = [(1 - rows) * (TEXTURE_SIZE - 1), along * (TEXTURE_SIZE - 1)]
    return ndimage.map_coordinates(relief, pixels, order=1, mode="nearest")


def relief_across(shard, relief, along, widths):
    level_across = across_rows(widths, np.zeros_like(along))
    level_relief = relief_at(relief, along, texture_rows(shard, level_across, level_across))
    across = across_rows(widths, level_relief)
    return across, texture_rows(shard, across, level_across)


def surface_grid(shard, relief, random):
    degrees = stations(shard.outer_edge, shard.inner_edge, random)
    outer, inner = edge_radii(shard.outer_edge, degrees), edge_radii(shard.inner_edge, degrees)
    along = np.tile((degrees - degrees[0]) / np.ptp(degrees), (len(TEXTURE_ACROSS), 1))
    across, rows = relief_across(shard, relief, along, outer - inner)
    ground = footprint(degrees, outer - across * (outer - inner))
    heights = height_rows(ridge_heights(shard, along[0]), shard.inner_share, relief_at(relief, along, rows))
    return ground, heights, np.stack([along, rows], axis=-1)


def inside_points(faces, ridge, wall_count):
    centers = faces.mean(axis=1)
    inside = centers * [1, 0, 1]
    _, nearest = cKDTree(ridge).query(centers[-wall_count:])
    inside[-wall_count:] = ridge[nearest]
    return inside


def shard_mesh(shard, relief, random):
    ground, heights, texture = surface_grid(shard, relief, random)
    upper, lower = (surface(ground, heights, side) for side in (1, -1))
    triangles, border = grid_triangles(*heights.shape, random), rim(*heights.shape)
    walls = wall_faces(upper, lower, border)
    faces = np.concatenate([upper[triangles], lower[triangles], walls])
    corners = np.concatenate([triangles, triangles, wall_corners(border)])
    ridge = np.insert(ground[RIDGE_ROW], 1, 0, axis=1)
    return faces, texture.reshape(-1, 2)[corners], inside_points(faces, ridge, len(walls))


def face_outward(corners, center):
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    is_inverted = np.einsum("ij,ij->i", normals, corners.mean(axis=1) - center) < 0
    order = np.where(is_inverted[:, None], [0, 2, 1], [0, 1, 2])
    normals[is_inverted] *= -1
    return order, normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)


def flat_shaded_obj(faces, texture_coordinates, center):
    order, normals = face_outward(faces, center)
    lines = []
    for index, corners in enumerate(faces):
        lines += ["v %.5f %.5f %.5f" % tuple(corners[corner]) for corner in order[index]]
        lines += ["vt %.5f %.5f" % tuple(texture_coordinates[index][corner]) for corner in order[index]]
        lines.append("vn %.5f %.5f %.5f" % tuple(normals[index]))
        first = index * 3 + 1
        lines.append("f " + " ".join(f"{first + corner}/{first + corner}/{index + 1}" for corner in range(3)))
    return "\n".join(lines) + "\n"


def blade_obj(shards, relief, random):
    faces, texture, inside = (np.concatenate(parts) for parts in zip(*(shard_mesh(shard, relief, random) for shard in shards)))
    area = np.linalg.norm(np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0]), axis=1)
    is_visible = area > SMALLEST_FACE_AREA
    return flat_shaded_obj(faces[is_visible], texture[is_visible], inside[is_visible])


def hitbox_obj(shard):
    degrees = np.arange(ARC_DEGREES + 1.0)
    outline = np.concatenate([footprint(degrees, edge_radii(edge, degrees)) for edge in shard[:2]])
    corners = outline[ConvexHull(outline).vertices]
    slab = np.vstack([np.insert(corners, 1, height, axis=1) for height in (-HITBOX_HALF_THICKNESS, HITBOX_HALF_THICKNESS)])
    faces = slab[ConvexHull(slab).simplices]
    return flat_shaded_obj(faces, np.zeros((len(faces), 3, 2)), slab.mean(axis=0))


def blade_mask(art):
    labels, _ = ndimage.label(np.asarray(art)[:, :, 3] >= OPAQUE_ALPHA)
    largest = np.argmax(np.bincount(labels.ravel())[1:]) + 1
    return ndimage.binary_fill_holes(labels == largest)


def arc_lengths(line):
    return np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])


def sampled_spine():
    curve, _ = splprep(np.array(SPINE_PIXELS, dtype=float).T, s=0)
    return np.column_stack(splev(np.linspace(0, 1, SPINE_SAMPLES), curve))


def left_normals(headings):
    return np.column_stack([-np.sin(headings), np.cos(headings)])


def headings_along(line):
    return np.unwrap(np.arctan2(*np.gradient(line, axis=0).T[::-1]))


def art_positions(along, across, first_position, last_position, across_pixels):
    spine = sampled_spine()
    position = first_position + (last_position - first_position) * along
    samples = np.clip(position * (SPINE_SAMPLES - 1), 0, SPINE_SAMPLES - 1).astype(int)
    outer, inner = across_pixels
    distance = outer + (inner - outer) * across
    return spine[samples] + left_normals(headings_along(spine))[samples] * distance[..., None]


def texture_strip(art_colors, rows, *placement):
    across, along = np.meshgrid(np.linspace(0, 1, rows), np.linspace(0, 1, TEXTURE_SIZE), indexing="ij")
    pixels = art_positions(along, across, *placement)
    coordinates = [pixels[..., 1], pixels[..., 0]]
    return np.dstack([ndimage.map_coordinates(art_colors[..., band], coordinates, order=1, mode="nearest") for band in range(3)])


def relief_of(colors, smallest_blur):
    brightness = colors.mean(axis=2)
    detail = ndimage.gaussian_filter(brightness, smallest_blur) - ndimage.gaussian_filter(brightness, RELIEF_LARGEST_BLUR)
    return np.clip(detail / detail.std(), -RELIEF_LIMIT, RELIEF_LIMIT)


def frosted(colors, relief):
    across = np.broadcast_to(np.linspace(0, 1, len(colors))[:, None], relief.shape)
    depth = EDGE_FROST_SHARE * (0.5 + np.clip(relief, 0, 1))
    frost = (np.exp(-across / depth) * EDGE_FROST_STRENGTH)[..., None]
    return colors * (1 - frost) + np.array(EDGE_FROST_COLOR) * frost


def vivid_art():
    art = Image.open(ART).convert("RGBA")
    nearest = ndimage.distance_transform_edt(~blade_mask(art), return_distances=False, return_indices=True)
    colors = Image.fromarray(np.asarray(art)[:, :, :3][tuple(nearest)])
    vivid = ImageEnhance.Color(ImageEnhance.Contrast(colors).enhance(TEXTURE_CONTRAST)).enhance(TEXTURE_SATURATION)
    return np.asarray(vivid, dtype=float)


def joined_hook(hook, blade):
    rows, columns = hook.shape[:2]
    toward_root = np.interp(np.linspace(0, 1, columns), JOINT_ALONG, [0, 1])
    toward_body = np.interp(np.linspace(0, 1, rows), JOINT_ACROSS, [0, 1])
    share = np.outer(toward_body, toward_root)[..., None]
    clear_ice = blade[slice(*CLEAR_ICE_ROWS), slice(*CLEAR_ICE_COLUMNS)]
    stretch = (rows / clear_ice.shape[0], columns / clear_ice.shape[1], 1)
    return hook * (1 - share) + ndimage.zoom(clear_ice, stretch, order=1) * share


def ice_colors():
    colors = vivid_art()
    blade = texture_strip(colors, BLADE_TEXTURE_ROWS, *BLADE_ART_POSITIONS, BLADE_ACROSS_PIXELS)
    hook = texture_strip(colors, TEXTURE_SIZE - BLADE_TEXTURE_ROWS, *HOOK_ART_POSITIONS, HOOK_ACROSS_PIXELS)
    return np.concatenate([blade, joined_hook(hook, blade)])


def strips(image):
    return np.split(image, [BLADE_TEXTURE_ROWS])


def color_image(colors, relief):
    frosted_strips = [frosted(*strip) for strip in zip(strips(colors), strips(relief))]
    return Image.fromarray(np.concatenate(frosted_strips).clip(0, 255).astype(np.uint8))


def shard_relief(relief):
    across = np.concatenate([np.linspace(0, 1, len(strip)) for strip in strips(relief)])
    strength = np.interp(across, [0, POLISHED_SHARE], [POLISHED_RELIEF, 1])
    strength[BLADE_TEXTURE_ROWS:] *= HOOK_RELIEF
    return relief * strength[:, None]


def normal_image(relief):
    down, right = np.gradient(relief * SURFACE_RELIEF_DEPTH, TEXEL_ACROSS, TEXEL_ALONG)
    normals = np.dstack([-right, down, np.ones_like(relief)])
    normals /= np.linalg.norm(normals, axis=2, keepdims=True)
    return Image.fromarray(((normals + 1) / 2 * 255).round().astype(np.uint8))


def build():
    colors = ice_colors()
    relief = shard_relief(relief_of(colors, FACET_RELIEF_BLUR))
    (HERE / "model.obj").write_text(blade_obj([BLADE, HOOK], relief, np.random.default_rng(RANDOM_SEED)))
    (HERE / "hitbox.obj").write_text(hitbox_obj(BLADE))
    color_image(colors, relief).save(HERE / "texture.png", optimize=True)
    normal_image(shard_relief(relief_of(colors, SURFACE_RELIEF_BLUR))).save(HERE / "normal.png", optimize=True)


if __name__ == "__main__":
    build()
