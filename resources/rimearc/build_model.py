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
ARC_DEGREES = 244
FIRST_TIP_DEGREES = 180 + (360 - ARC_DEGREES) / 2
STATION_DEGREES = 8
STATION_SHIFT = 0.35
SMALLEST_WIDTH = 1e-6
RANDOM_SEED = 7

BLADE_OUTER_EDGE = [
    (0, 0.86), (16, 0.985), (22, 0.95), (33, 1), (38, 0.94), (48, 0.965), (64, 0.99), (82, 0.96), (88, 0.88),
    (91, 0.985), (106, 0.955), (110, 1), (131, 0.99), (136, 0.86), (144, 0.75), (156, 0.74), (165, 0.81), (173, 0.9),
    (181, 0.975), (188, 0.93), (192, 0.985), (208, 0.955), (213, 0.93), (217, 0.97), (228, 0.99), (244, 0.86),
]
BLADE_INNER_EDGE = [
    (0, 0.86), (16, 0.7), (23, 0.72), (38, 0.62), (50, 0.595), (57, 0.54), (78, 0.49), (94, 0.435), (101, 0.45),
    (116, 0.41), (131, 0.425), (152, 0.44), (158, 0.48), (176, 0.52), (186, 0.585), (192, 0.575), (206, 0.665),
    (214, 0.66), (227, 0.715), (244, 0.86),
]
HOOK_OUTER_EDGE = [(137, 0.97), (146, 0.995), (154, 0.96), (157, 1), (168, 0.985), (172, 0.93), (185, 0.88)]
HOOK_INNER_EDGE = [(137, 0.97), (145, 0.875), (150, 0.88), (157, 0.79), (166, 0.72), (176, 0.73), (185, 0.88)]

BEVEL_WIDTH = 0.095
LARGEST_BEVEL_SHARE = 0.34
BEVEL_HEIGHT_SHARE = 0.6
RIDGE_POSITION = 0.6
RIDGE_ROW = 3
SMALLEST_FACE_AREA = 1e-9
HEIGHT_VARIATION = 0.1
FACET_SHIFT = 0.38
HITBOX_HALF_THICKNESS = 0.09

SPINE_PIXELS = [(132, 735), (150, 620), (190, 510), (255, 400), (340, 320), (450, 265), (580, 250), (690, 262), (805, 275)]
SPINE_SAMPLES = 2000
BLADE_ART_POSITIONS = (1, 0)
HOOK_ART_POSITIONS = (0.36, 0.17)
BLADE_ACROSS_PIXELS = (-46, 46)
HOOK_ACROSS_PIXELS = (-134, -76)
TEXTURE_SIZE = 1024
BLADE_TEXTURE_SHARE = 0.75
BLADE = Shard(BLADE_OUTER_EDGE, BLADE_INNER_EDGE, 0.08, 0.08, 0.28, 1 - BLADE_TEXTURE_SHARE, 1)
HOOK = Shard(HOOK_OUTER_EDGE, HOOK_INNER_EDGE, 0.068, 0.15, 0.25, 0, 1 - BLADE_TEXTURE_SHARE)
TEXTURE_CONTRAST = 1.35
TEXTURE_SATURATION = 1.25
EDGE_FROST_SHARE = 0.07
TEXTURE_ACROSS = [0, 0.25, 0.42, 0.6, 0.8, 1]
CREASE_FROST_SHARE = 0.012
CREASE_FROST_STRENGTH = 0.6
EDGE_FROST_COLOR = (238, 250, 255)
EDGE_FROST_STRENGTH = 0.85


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


def across_rows(widths):
    bevel = bevel_shares(widths)
    ridge = np.full_like(widths, RIDGE_POSITION)
    return np.stack([0 * widths, bevel, (bevel + ridge) / 2, ridge, (1 + ridge) / 2, 0 * widths + 1])


def height_rows(ridge_heights, inner_share):
    gentle_middle = (1 + BEVEL_HEIGHT_SHARE) / 2
    shares = [0, BEVEL_HEIGHT_SHARE, gentle_middle, 1, (1 + inner_share) / 2, inner_share]
    return np.outer(shares, ridge_heights)


def roughen(rows, random):
    rough = rows.copy()
    gaps = np.diff(rows, axis=0)
    for row in (2, 4):
        rough[row] += gaps[row] * random.uniform(-FACET_SHIFT, FACET_SHIFT, rows.shape[1])
    return rough


def footprint(degrees, radii):
    angles = np.radians(FIRST_TIP_DEGREES + degrees)
    return np.stack([radii * np.cos(angles), radii * np.sin(angles)], axis=-1)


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


def surface(ground, heights, side, random):
    rough_heights = heights * random.uniform(1 - HEIGHT_VARIATION, 1 + HEIGHT_VARIATION, heights.shape)
    return np.dstack([ground[..., 0], side * rough_heights, ground[..., 1]]).reshape(-1, 3)


def ridge_heights(shard, along):
    middle = np.sqrt(np.sin(np.pi * np.clip(along, 0, 1)))
    return shard.half_thickness * (shard.end_share + (1 - shard.end_share) * middle)


def surface_grid(shard, random):
    degrees = stations(shard.outer_edge, shard.inner_edge, random)
    outer, inner = edge_radii(shard.outer_edge, degrees), edge_radii(shard.inner_edge, degrees)
    across = roughen(across_rows(outer - inner), random)
    along = np.broadcast_to((degrees - degrees[0]) / np.ptp(degrees), across.shape)
    ground = footprint(degrees, outer - across * (outer - inner))
    return ground, along, across, height_rows(ridge_heights(shard, along[0]), shard.inner_share)


def inside_points(faces, ridge, wall_count):
    centers = faces.mean(axis=1)
    inside = centers * [1, 0, 1]
    _, nearest = cKDTree(ridge).query(centers[-wall_count:])
    inside[-wall_count:] = ridge[nearest]
    return inside


def shard_mesh(shard, random):
    ground, along, across, heights = surface_grid(shard, random)
    upper, lower = (surface(ground, heights, side, random) for side in (1, -1))
    triangles, border = grid_triangles(*across.shape, random), rim(*across.shape)
    walls = wall_faces(upper, lower, border)
    faces = np.concatenate([upper[triangles], lower[triangles], walls])
    rows = shard.texture_top - np.outer(TEXTURE_ACROSS, np.ones(across.shape[1])) * (shard.texture_top - shard.texture_bottom)
    texture = np.stack([along, rows], axis=-1).reshape(-1, 2)
    corners = np.concatenate([triangles, triangles, wall_corners(border)])
    ridge = np.insert(ground[RIDGE_ROW], 1, 0, axis=1)
    return faces, texture[corners], inside_points(faces, ridge, len(walls))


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


def blade_obj(shards, random):
    faces, texture, inside = (np.concatenate(parts) for parts in zip(*(shard_mesh(shard, random) for shard in shards)))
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
    colors = np.dstack([ndimage.map_coordinates(art_colors[..., band], coordinates, order=1, mode="nearest") for band in range(3)])
    edge = np.exp(-across / EDGE_FROST_SHARE) * EDGE_FROST_STRENGTH
    crease = np.exp(-np.abs(across - TEXTURE_ACROSS[1]) / CREASE_FROST_SHARE) * CREASE_FROST_STRENGTH
    frost = np.maximum(edge, crease)[..., None]
    return colors * (1 - frost) + np.array(EDGE_FROST_COLOR) * frost


def vivid_art():
    art = Image.open(ART).convert("RGBA")
    nearest = ndimage.distance_transform_edt(~blade_mask(art), return_distances=False, return_indices=True)
    colors = Image.fromarray(np.asarray(art)[:, :, :3][tuple(nearest)])
    vivid = ImageEnhance.Color(ImageEnhance.Contrast(colors).enhance(TEXTURE_CONTRAST)).enhance(TEXTURE_SATURATION)
    return np.asarray(vivid, dtype=float)


def ice_texture():
    colors = vivid_art()
    blade_rows = int(TEXTURE_SIZE * BLADE_TEXTURE_SHARE)
    blade = texture_strip(colors, blade_rows, *BLADE_ART_POSITIONS, BLADE_ACROSS_PIXELS)
    hook = texture_strip(colors, TEXTURE_SIZE - blade_rows, *HOOK_ART_POSITIONS, HOOK_ACROSS_PIXELS)
    return Image.fromarray(np.concatenate([blade, hook]).clip(0, 255).astype(np.uint8))


def build():
    random = np.random.default_rng(RANDOM_SEED)
    (HERE / "model.obj").write_text(blade_obj([BLADE, HOOK], random))
    (HERE / "hitbox.obj").write_text(hitbox_obj(BLADE))
    ice_texture().save(HERE / "texture.png", optimize=True)


if __name__ == "__main__":
    build()
