from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance
from scipy import ndimage
from scipy.interpolate import splev, splprep
from scipy.spatial import ConvexHull, Delaunay, cKDTree

HERE = Path(__file__).resolve().parent
ART = HERE.parents[1] / "solo_item" / "icon.png"
OPAQUE_ALPHA = 250
SPIN_DIAMETER = 1.72
HALF_THICKNESS = 0.075
HITBOX_HALF_THICKNESS = 0.09
TAPER_POWER = 1.3
FULL_THICKNESS_DEPTH = 42
SPINE_TAPER_POWER = 0.6
TIP_THICKNESS_SHARE = 0.35
RIDGE_SEARCH_PIXELS = 25
RIDGE_TOLERANCE = 0.95
RIDGE_SPACING_PIXELS = 14
EDGE_FROST_PIXELS = 9
EDGE_FROST_COLOR = (238, 250, 255)
EDGE_FROST_STRENGTH = 0.85
SPINE_PIXELS = [(132, 735), (150, 620), (190, 510), (255, 400), (340, 320), (450, 265), (580, 250), (690, 262), (805, 275)]
SPINE_SAMPLES = 2000
BEND_DEGREES = 200
CRESCENT_HALF_WIDTH_PIXELS = 100
TIP_HALF_WIDTH_PIXELS = 8
WIDEST_STRETCH = 2.2
WIDTH_WINDOW = 0.06
WIDTH_SMOOTHING = 0.04
CIRCLE_ITERATIONS = 5000
OUTLINE_TOLERANCE_PIXELS = 2.5
OUTLINE_STEP_PIXELS = 22
FACET_SPACING_PIXELS = 34
FACET_CLEARANCE_PIXELS = 14
HEIGHT_VARIATION = 0.06
TEXTURE_SIZE = 1024
TEXTURE_CONTRAST = 1.35
TEXTURE_SATURATION = 1.25
RANDOM_SEED = 7
CANDIDATE_POINTS = 6000
NEIGHBORS_CLOCKWISE = [(0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1)]


def blade_mask(art):
    labels, _ = ndimage.label(np.asarray(art)[:, :, 3] >= OPAQUE_ALPHA)
    largest = np.argmax(np.bincount(labels.ravel())[1:]) + 1
    return ndimage.binary_fill_holes(labels == largest)


def next_boundary_pixel(mask, pixel, heading):
    for turn in range(len(NEIGHBORS_CLOCKWISE)):
        direction = (heading + 6 + turn) % len(NEIGHBORS_CLOCKWISE)
        step = NEIGHBORS_CLOCKWISE[direction]
        candidate = (pixel[0] + step[0], pixel[1] + step[1])
        if mask[candidate]:
            return candidate, direction
    raise ValueError("isolated pixel")


def trace_outline(mask):
    padded = np.pad(mask, 1)
    start = tuple(np.argwhere(padded)[0])
    pixel, heading = next_boundary_pixel(padded, start, 0)
    outline = [start]
    while pixel != start:
        outline.append(pixel)
        pixel, heading = next_boundary_pixel(padded, pixel, heading)
    return np.array(outline, dtype=float)[:, ::-1] - 1


def simplify(points, tolerance):
    chord = points[-1] - points[0]
    offsets = points - points[0]
    distances = np.abs(chord[0] * offsets[:, 1] - chord[1] * offsets[:, 0]) / max(np.hypot(*chord), 1e-9)
    farthest = int(np.argmax(distances))
    if distances[farthest] <= tolerance:
        return points[[0, -1]]
    left = simplify(points[: farthest + 1], tolerance)
    return np.vstack([left[:-1], simplify(points[farthest:], tolerance)])


def simplify_loop(outline):
    opposite = int(np.argmax(np.hypot(*(outline - outline[0]).T)))
    first_half = simplify(outline[: opposite + 1], OUTLINE_TOLERANCE_PIXELS)
    second_half = simplify(np.vstack([outline[opposite:], outline[:1]]), OUTLINE_TOLERANCE_PIXELS)
    return np.vstack([first_half[:-1], second_half[:-1]])


def subdivide(corners):
    points = []
    for start, end in zip(corners, np.roll(corners, -1, axis=0)):
        pieces = max(1, round(np.hypot(*(end - start)) / OUTLINE_STEP_PIXELS))
        points.extend(start + (end - start) * piece / pieces for piece in range(pieces))
    return np.array(points)


def sample(field, points):
    return ndimage.map_coordinates(field, points.T[::-1], order=1, mode="nearest")


def scatter(allowed, spacing, random):
    candidates = random.permutation(np.argwhere(allowed)[:, ::-1])[:CANDIDATE_POINTS].astype(float)
    chosen = np.empty((0, 2))
    for candidate in candidates:
        if not len(chosen) or np.hypot(*(chosen - candidate).T).min() > spacing:
            chosen = np.vstack([chosen, candidate])
    return chosen


def is_ridge(depth):
    crest = depth >= RIDGE_TOLERANCE * ndimage.maximum_filter(depth, RIDGE_SEARCH_PIXELS)
    return crest & (depth > 2)


def surface_points(depth, random):
    ridge = is_ridge(depth)
    to_ridge = ndimage.distance_transform_edt(~ridge)
    slopes = (depth > FACET_CLEARANCE_PIXELS) & (to_ridge > FACET_CLEARANCE_PIXELS)
    return np.vstack([scatter(ridge, RIDGE_SPACING_PIXELS, random), scatter(slopes, FACET_SPACING_PIXELS, random)])


def triangulate(points, mask):
    triangles = Delaunay(points).simplices
    centers = points[triangles].mean(axis=1)
    inside = sample(mask.astype(float), centers) > 0.5
    return triangles[inside]


def middle_share(points):
    _, nearest = cKDTree(sampled_spine()).query(points)
    return np.sin(np.pi * nearest / (SPINE_SAMPLES - 1))


def ridge_heights(ridge_depths, points):
    along = TIP_THICKNESS_SHARE + (1 - TIP_THICKNESS_SHARE) * middle_share(points) ** SPINE_TAPER_POWER
    return HALF_THICKNESS * along * np.minimum(1, ridge_depths / FULL_THICKNESS_DEPTH)


def blade_heights(depth, points, outline_count, random):
    ridge = np.argwhere(is_ridge(depth))
    _, nearest = cKDTree(ridge[:, ::-1]).query(points)
    ridge_depths = depth[tuple(ridge[nearest].T)]
    taper = np.minimum(1, sample(depth, points) / ridge_depths) ** TAPER_POWER
    heights = ridge_heights(ridge_depths, points) * taper
    heights *= random.uniform(1 - HEIGHT_VARIATION, 1 + HEIGHT_VARIATION, len(points))
    heights[:outline_count] = 0
    return heights


def arc_lengths(line):
    return np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])


def sampled_spine():
    curve, _ = splprep(np.array(SPINE_PIXELS, dtype=float).T, s=0)
    return np.column_stack(splev(np.linspace(0, 1, SPINE_SAMPLES), curve))


def left_normals(headings):
    return np.column_stack([-np.sin(headings), np.cos(headings)])


def headings_along(line):
    return np.unwrap(np.arctan2(*np.gradient(line, axis=0).T[::-1]))


def crescent_spine(lengths, original_headings):
    fraction = lengths / lengths[-1]
    turn = np.radians(BEND_DEGREES) * np.sign(original_headings[-1] - original_headings[0])
    headings = turn * fraction
    steps = np.gradient(lengths)[:, None] * np.column_stack([np.cos(headings), np.sin(headings)])
    return np.cumsum(steps, axis=0), headings


def outline_half_widths(positions, across):
    window = int(WIDTH_WINDOW * SPINE_SAMPLES)
    reach = np.zeros(SPINE_SAMPLES)
    np.maximum.at(reach, positions, across)
    widest = ndimage.maximum_filter1d(reach, 2 * window + 1, mode="nearest")
    return ndimage.gaussian_filter1d(widest, WIDTH_SMOOTHING * SPINE_SAMPLES, mode="nearest")


def crescent_half_widths():
    middle = np.sin(np.linspace(0, np.pi, SPINE_SAMPLES))
    return TIP_HALF_WIDTH_PIXELS + (CRESCENT_HALF_WIDTH_PIXELS - TIP_HALF_WIDTH_PIXELS) * middle


def stretch_to_crescent(positions, across, outline_count):
    stretched = across.copy()
    for side in (-1, 1):
        outline_reach = np.maximum(0, side * across[:outline_count])
        current = outline_half_widths(positions[:outline_count], outline_reach)
        stretch = np.minimum(WIDEST_STRETCH, crescent_half_widths() / np.maximum(current, 1))
        on_side = side * across > 0
        stretched[on_side] *= stretch[positions[on_side]]
    return stretched


def bend_into_crescent(points, outline_count):
    spine = sampled_spine()
    headings = headings_along(spine)
    bent_spine, bent_headings = crescent_spine(arc_lengths(spine), headings)
    _, nearest = cKDTree(spine).query(points)
    offsets = points - spine[nearest]
    across = np.einsum("ij,ij->i", offsets, left_normals(headings)[nearest])
    across = stretch_to_crescent(nearest, across, outline_count)
    along = np.einsum("ij,ij->i", offsets, left_normals(headings - np.pi / 2)[nearest])
    sideways = left_normals(bent_headings)[nearest] * across[:, None]
    return bent_spine[nearest] + sideways + left_normals(bent_headings - np.pi / 2)[nearest] * along[:, None]


def enclosing_circle(points):
    center = points.mean(axis=0)
    for iteration in range(1, CIRCLE_ITERATIONS):
        farthest = points[np.argmax(np.hypot(*(points - center).T))]
        center = center + (farthest - center) / (iteration + 1)
    return center, np.hypot(*(points - center).T).max()


def to_model_space(points):
    center, radius = enclosing_circle(points)
    return (points - center) * [1, -1] * SPIN_DIAMETER / (2 * radius)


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


def blade_obj(points, triangles, heights, footprint, image_size):
    texture = np.column_stack([points[:, 0] / image_size[0], 1 - points[:, 1] / image_size[1]])
    sides = []
    for side, side_heights in zip((1, -1), heights):
        vertices = np.column_stack([footprint[:, 0], side * side_heights, footprint[:, 1]])
        sides.append(vertices[triangles])
    faces = np.vstack(sides)
    above_or_below = faces.mean(axis=1) * [1, 0, 1]
    return flat_shaded_obj(faces, np.vstack([texture[triangles]] * 2), above_or_below)


def hitbox_obj(footprint):
    corners = footprint[ConvexHull(footprint).vertices]
    slab = np.vstack([np.insert(corners, 1, height, axis=1) for height in (-HITBOX_HALF_THICKNESS, HITBOX_HALF_THICKNESS)])
    faces = slab[ConvexHull(slab).simplices]
    return flat_shaded_obj(faces, np.zeros((len(faces), 3, 2)), slab.mean(axis=0))


def frost_edges(colors, depth):
    frost = np.exp(-depth / EDGE_FROST_PIXELS)[:, :, None] * EDGE_FROST_STRENGTH
    return Image.fromarray((np.asarray(colors) * (1 - frost) + np.array(EDGE_FROST_COLOR) * frost).astype(np.uint8))


def ice_texture(art, mask, depth):
    nearest = ndimage.distance_transform_edt(~mask, return_distances=False, return_indices=True)
    colors = Image.fromarray(np.asarray(art)[:, :, :3][tuple(nearest)])
    vivid = ImageEnhance.Color(ImageEnhance.Contrast(colors).enhance(TEXTURE_CONTRAST)).enhance(TEXTURE_SATURATION)
    return frost_edges(vivid, depth).resize((TEXTURE_SIZE, TEXTURE_SIZE), Image.LANCZOS)


def build():
    random = np.random.default_rng(RANDOM_SEED)
    art = Image.open(ART).convert("RGBA")
    mask = blade_mask(art)
    depth = ndimage.distance_transform_edt(mask)
    outline = subdivide(simplify_loop(trace_outline(mask)))
    points = np.vstack([outline, surface_points(depth, random)])
    heights = [blade_heights(depth, points, len(outline), random) for _ in range(2)]
    footprint = to_model_space(bend_into_crescent(points, len(outline)))
    (HERE / "model.obj").write_text(blade_obj(points, triangulate(points, mask), heights, footprint, art.size))
    (HERE / "hitbox.obj").write_text(hitbox_obj(footprint))
    ice_texture(art, mask, depth).save(HERE / "texture.png", optimize=True)


if __name__ == "__main__":
    build()
