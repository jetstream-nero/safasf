"""Aster 09 — original sci-fi katana and mechanical scabbard, Blender 4.0+.

Run with blender -b --factory-startup --python-exit-code 1 -P murasama.py
Optional: append -- /path/to/output /path/to/copy
The generator replaces the scene. The Murasama filenames are delivery names.
Dimensions below in mm. Blender axes: +Y along blade, +X cutting edge, +Z face.
"""

import shutil
import sys
from array import array
from math import cos, pi, sin, tau
from pathlib import Path

import bmesh
import bpy

# sRGB base, roughness, metalness, sRGB emission
PALETTE = {
    "void": ("0a0e17", 0.62, 0.18, "000000"),
    "wrap": ("1c202b", 0.79, 0.04, "000000"),
    "silk": ("333746", 0.62, 0.09, "000000"),
    "shell": ("202636", 0.39, 0.66, "000000"),
    "blue": ("344055", 0.31, 0.82, "000000"),
    "rim": ("657489", 0.28, 0.85, "000000"),
    "steel": ("aab8ca", 0.24, 0.91, "000000"),
    "ivory": ("d6dbe0", 0.33, 0.64, "000000"),
    "oxblood": ("65051c", 0.39, 0.56, "000000"),
    "red": ("cf0c29", 0.27, 0.61, "350005"),
    "scarlet": ("ff162d", 0.22, 0.78, "9e0312"),
    "plasma": ("ff2039", 0.22, 0.25, "ff0521"),
    "core": ("ff9581", 0.21, 0.45, "ff4032"),
    "gold": ("c78a48", 0.28, 0.81, "000000"),
    "face": ("4a556e", 0.27, 0.86, "000000"),
    "ridge": ("891627", 0.32, 0.76, "000000"),
}
TILES = list(PALETTE)
OFFSET = 0.15
BLADE_START = 200
BLADE_LENGTH = 1050
GRIP_HALF = 144


def atlas(path, key, pixels_per_tile=64):
    """4 x 4 constant swatches, generous UV padding for mipmapping."""
    size = 4 * pixels_per_tile
    img = bpy.data.images.new(key, width=size, height=size, alpha=False)
    if key in ("Metalness", "Roughness", "ORM"):
        img.colorspace_settings.name = "Non-Color"
    pixels = array("f")
    for row in range(4):
        line = array("f")
        for col in range(4):
            color, rough, metal, glow = PALETTE[TILES[4 * row + col]]
            if key in ("Color", "Emission"):
                rgb = [v / 255 for v in bytes.fromhex(color if key == "Color" else glow)]
            elif key == "ORM":
                rgb = [1, rough, metal]
            else:
                rgb = [metal if key == "Metalness" else rough] * 3
            line.extend((rgb + [1]) * pixels_per_tile)
        pixels.extend(line * pixels_per_tile)
    img.pixels.foreach_set(pixels)
    img.file_format = "PNG"
    img.filepath_raw = str(path / f"Aster_{key}.png")
    img.save()
    return img


def finish_material(folder):
    mat = bpy.data.materials.new("Aster • enamel and steel")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    wire = mat.node_tree.links.new
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    shader.location = (120, 330)
    for key, y in (("Color", 420), ("ORM", 60), ("Emission", -300)):
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = atlas(folder, key)
        tex.location = (-620, y)
        if key == "ORM":
            split = nodes.new("ShaderNodeSeparateColor")
            split.location = (-275, 40)
            wire(tex.outputs["Color"], split.inputs[0])
            wire(split.outputs[1], shader.inputs["Roughness"])
            wire(split.outputs[2], shader.inputs["Metallic"])
        else:
            socket = "Base Color" if key == "Color" else "Emission Color"
            wire(tex.outputs["Color"], shader.inputs[socket])
    shader.inputs["Emission Strength"].default_value = 1.8
    for key in ("Metalness", "Roughness"):
        bpy.data.images.remove(atlas(folder, key))
    return mat


class Model:
    """Collect independently chamfered components into one triangulated mesh."""

    def __init__(self):
        self.vertices, self.faces, self.tiles = [], [], []

    def part(self, coords, faces, material, chamfer=0):
        bm = bmesh.new()
        verts = [bm.verts.new(p) for p in coords]
        for i, face in enumerate(faces):
            f = bm.faces.new([verts[j] for j in face])
            f.material_index = TILES.index(material if isinstance(material, str) else material[i])
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        if chamfer:
            edges = [e for e in bm.edges if e.calc_face_angle(0) > 0.52]
            bmesh.ops.bevel(bm, geom=edges, offset=chamfer, segments=1, affect="EDGES", clamp_overlap=True)
        bmesh.ops.triangulate(bm, faces=list(bm.faces), quad_method="BEAUTY")
        bm.verts.index_update()
        start = len(self.vertices)
        self.vertices.extend(tuple(v.co * 0.001) for v in bm.verts)
        for f in bm.faces:
            self.faces.append(tuple(start + v.index for v in f.verts))
            self.tiles.append(f.material_index)
        bm.free()

    def loft(self, rings, mat, bevel=0, loop=False):
        n = len(rings[0])
        last = n * (len(rings) - 1)
        faces, colors = [], []
        for i in range(len(rings) if loop else len(rings) - 1):
            a, b = i * n, (i + 1) * n % (last + n)
            for j in range(n):
                k = (j + 1) % n
                faces.append((a + j, a + k, b + k, b + j))
                colors.append(mat if isinstance(mat, str) else mat[j])
        if not loop:
            faces += [tuple(range(n)), tuple(range(last, last + n))]
            colors += [colors[0], colors[0]]
        self.part([p for ring in rings for p in ring], faces, colors, bevel)

    def plate(self, xy, z, top, mat, bevel=0):
        self.loft([[(x, y, h) for x, y in xy] for h in (z, top)], mat, bevel)

    def window(self, outer, inner, z, top, mat, bevel=0):
        assert len(outer) == len(inner)
        rings = [
            [(x, y, h) for x, y in poly] for poly, h in ((outer, z), (outer, top), (inner, top), (inner, z))
        ]
        self.loft(rings, mat, bevel, loop=True)

    def disc(self, x, y, z, top, r, mat, sides=12, bevel=0):
        self.plate(ellipse(x, y, r, r, sides), z, top, mat, bevel)

    def bolt(self, x, y, z, side, r=3):
        self.disc(x, y, z - side, z + side * 0.6, r, "rim", 8)
        self.disc(x, y, z + side * 0.55, z + side * 0.72, r * 0.52, "void", 6)

    def make_object(self, name, mat):
        data = bpy.data.meshes.new(name)
        data.from_pydata(self.vertices, [], self.faces)
        data.update()
        if data.validate():
            raise ValueError(f"{name}: damaged mesh")
        # Each triangle gets a non-degenerate UV footprint inside its own swatch.
        uv = data.uv_layers.new(name="UVMap")
        for poly, tile in zip(data.polygons, self.tiles, strict=True):
            for idx, (u, v) in zip(
                poly.loop_indices, ((0.24, 0.24), (0.76, 0.24), (0.5, 0.76)), strict=True
            ):
                uv.data[idx].uv = ((tile % 4 + u) / 4, (tile // 4 + v) / 4)
        data.materials.append(mat)
        obj = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(obj)
        print(name, len(data.polygons), "tris")
        return obj


def ellipse(x, y, rx, ry, n):
    return [(x + rx * cos(i * tau / n), y + ry * sin(i * tau / n)) for i in range(n)]


def oval(y, w, h, n=20):
    return [(w * cos(i * tau / n), y, h * sin(i * tau / n)) for i in range(n)]


def cut(y, w, h, c=3, x=0):
    return [
        (x + a, y, b)
        for a, b in (
            (-w + c, h),
            (w - c, h),
            (w, h - c),
            (w, -h + c),
            (w - c, -h),
            (-w + c, -h),
            (-w, -h + c),
            (-w, h - c),
        )
    ]


def band(m, y0, y1, w, h, mat, bev=0.65):
    m.loft([cut(y, w, h) for y in (y0, y1)], mat, bev)


def spine(t):
    return -47 * t * t


def blade(m):
    # The hollow-ground channel, shinogi ridge, hot bevel and edge are strips
    # of one continuous cross-section. The tip converges to a single vertex.
    sections = []
    steps = [i / 64 for i in range(60)] + [0.932, 0.94, 0.948, 0.956, 0.964, 0.972, 0.98, 0.988, 0.995]
    for t in steps:
        u = max(0, (t - 0.932) / 0.068)
        y = BLADE_START + BLADE_LENGTH * t
        width = 21 - 4 * t
        left = spine(t) - width
        span = width * 2 * (1 - u**1.65)
        depth = (4.8 - 1.6 * t) * (1 - u**3)
        groove = min(1, t * 48, (1 - t) * 14)
        hamon = 0.58 + 0.022 * sin(112 * t) + 0.013 * sin(257 * t)
        profile = [
            (0, 0.72),
            (0.055, 0.97),
            (0.14, 1),
            (0.175, 1 - 0.38 * groove),
            (0.255, 1 - 0.38 * groove),
            (0.29, 1),
            (0.42, 1.08),
            (0.455, 1.04),
            (hamon, 0.81),
            (0.69, 0.66),
            (0.88, 0.29),
            (0.972, 0.09),
            (1, 0.015),
        ]
        front = [(left + span * p, y, depth * z) for p, z in profile]
        sections.append(front + [(x, y, -z) for x, y, z in reversed(front)])
    stripes = [
        "rim",
        "blue",
        "shell",
        "void",
        "rim",
        "blue",
        "steel",
        "face",
        "ridge",
        "red",
        "scarlet",
        "core",
    ]
    colors = stripes + ["plasma"] + stripes[::-1] + ["blue"]
    n = len(colors)
    verts = [v for ring in sections for v in ring]
    tip = len(verts)
    verts.append((spine(1) - 17, BLADE_START + BLADE_LENGTH, 0))
    faces = [tuple(range(n))]
    mats = ["blue"]
    for i in range(len(sections)):
        for j, c in enumerate(colors):
            a, b = i * n + j, i * n + (j + 1) % n
            faces.append((a, b, b + n, a + n) if i < len(sections) - 1 else (a, b, tip))
            mats.append(c)
    m.part(verts, faces, mats)
    # Segmented light conductor recessed into the fuller.
    for s in (-1, 1):
        for start, end in ((0.035, 0.16), (0.171, 0.194), (0.204, 0.216), (0.24, 0.56), (0.575, 0.83)):
            rings = []
            for j in range(7):
                t = start + (end - start) * j / 6
                x = spine(t) - 0.57 * (21 - 4 * t)
                y = BLADE_START + BLADE_LENGTH * t
                z = s * (4.8 - 1.6 * t) * 0.62
                rings.append(
                    [
                        (x + a, y, z + s * b)
                        for a, b in ((-0.52, -0.25), (0.52, -0.25), (0.52, 0.19), (-0.52, 0.19))
                    ]
                )
            m.loft(rings, "plasma")


def grip(m):
    def size(t):
        return 15.8 + 1.9 * cos(pi * (t - 0.5)) + 0.65 * cos(4 * pi * t)

    m.loft(
        [oval((2 * t - 1) * GRIP_HALF, size(t), size(t) * 0.77, 24) for t in [i / 16 for i in range(17)]],
        "oxblood",
    )
    # Two opposed helical tapes. Alternating lift at each crossing makes
    # the binding read as over/under from the broad sides.
    for sign in (-1, 1):
        rings = []
        for i in range(161):
            t = i / 160
            angle = sign * (tau * 10 * t) + pi * 0.5
            w = size(t)
            lift = 1.28 + sign * 0.98 * cos(20 * pi * t)
            ring = []
            for dy, d in ((-9, -1.6), (9, -1.6), (9, 0.2), (7, 0.99), (0, 1.45), (-7, 0.99), (-9, 0.2)):
                ring.append(
                    ((w + lift + d) * cos(angle), -137 + 274 * t + dy, (w * 0.77 + lift + d) * sin(angle))
                )
            rings.append(ring)
        m.loft(rings, ["wrap", "wrap", "silk", "wrap", "wrap", "silk", "wrap"])
    for s in (-1, 1):
        for i in range(10):
            y = (i - 4.5) * 274 / 10
            m.plate(
                [(-2.2, y), (0, y + 3), (2.2, y), (0, y - 3)],
                s * 11,
                s * (size((y + 144) / 288) * 0.77 + 0.52),
                "gold" if i in (0, 4, 5, 9) else "ridge",
            )
    for sign in (-1, 1):
        for y0, y1, w, h, mat in (
            (134, 138, 20.5, 17, "rim"),
            (138, 142, 21, 17.4, "red"),
            (142, 153, 22, 18, "blue"),
        ):
            m.loft([oval(sign * y, w, h, 16) for y in (y0, y1)], mat, 0.7)
    m.loft([cut(-151, 21, 16, 6), cut(-161, 21, 16, 6), cut(-172, 16, 11, 5)], "shell", 1.3)
    m.window(ellipse(0, -178, 14, 14, 16), ellipse(0, -178, 8.6, 8.6, 16), -5, 5, "rim", 0.8)
    for s in (-1, 1):
        m.plate([(-13, -152), (-6, -164), (6, -164), (13, -152)], s * 11, s * 16.6, "rim", 0.6)
        m.bolt(0, -157, s * 16.6, s, 4)


def guard(m):
    # Opposed, swept open fins with a luminous interrupted orbit.
    band(m, 150, 178, 32, 17, "blue", 1.6)
    band(m, 154, 158, 34, 18, "shell")
    for side in (-1, 1):

        def wing(points, side=side):
            return [(side * x, 164 + side * y) for x, y in points]

        outer = wing([(23, -11), (53, -10), (84, 9), (75, 21), (48, 7), (23, 11)])
        inner = wing([(35, -5), (52, -4), (73, 9), (71, 12), (50, 1), (35, 4)])
        m.window(outer, inner, -10, 10, "blue", 1.35)
        for s in (-1, 1):
            m.plate(
                wing([(30, -10), (52, -9), (72, 3), (51, -4.8), (30, -5.7)]), s * 9, s * 10.4, "rim", 0.3
            )
            m.plate(
                wing([(41, -8.6), (52, -8), (63, -1.2), (51, -6), (41, -6.8)]),
                s * 10.1,
                s * 10.74,
                "plasma",
            )
            m.bolt(78 * side, 164 + side * 11, s * 10, s, 2.4)
    for s in (-1, 1):
        m.plate(
            [(-32, 156), (-22, 150), (19, 150), (32, 161), (28, 175), (16, 181), (-16, 181), (-32, 171)],
            s * 14,
            s * 19.4,
            "shell",
            1.1,
        )
        for r, z, mat in ((14, 20, "rim"), (12.5, 21, "void"), (10, 22, "red"), (8, 23, "blue")):
            m.disc(0, 165, s * (z - 1.8), s * z, r, mat, 16, 0.45)
        for j in range(3):
            a = tau * j / 3
            pts = [
                (x * cos(a) - y * sin(a), 165 + x * sin(a) + y * cos(a))
                for x, y in ((-1, -1), (1, 0), (2, 6), (-1, 4))
            ]
            m.plate(pts, s * 22.9, s * 23.35, "plasma")
        for x in (-23, 23):
            m.bolt(x, 164, s * 19.4, s, 3.8)
    m.loft([cut(176, 25, 11), cut(186, 25, 11), cut(204, 22.4, 7.2)], "rim", 0.65)
    band(m, 178, 182, 26, 12, "gold")
    band(m, 183, 186, 25.6, 11.4, "void")
    band(m, 198, 200, 23.5, 9, "red", 0.38)


def build_sword():
    m = Model()
    blade(m)
    grip(m)
    guard(m)
    return m


def curve(y):
    return spine((y - BLADE_START) / BLADE_LENGTH)


def width(y):
    return 32 - 5 * (y - BLADE_START) / BLADE_LENGTH


def casing(m):
    # Side facets and shallow central recess; the inner return closes the mouth.
    def profile(y):
        x, w = curve(y), width(y)
        side = [
            (-w + 7, 15),
            (-10, 15),
            (-8, 13.4),
            (8, 13.4),
            (10, 15),
            (w - 7, 15),
            (w - 2, 12),
            (w, 7),
            (w, -7),
            (w - 2, -12),
        ]
        return [(x + u, y, v) for u, v in side] + [(x - u, y, -v) for u, v in side]

    mats = ["shell", "blue", "void", "blue", "shell", "blue", "rim", "shell", "ridge", "blue"] * 2
    ys = [184 + i * (1260 - 184) / 28 for i in range(29)]
    outer = [profile(y) for y in ys]
    inner = []
    for y in reversed(ys):
        x, w = curve(y), width(y)
        inner.append([(x + (a - x) * (w - 5) / w, y, b * 0.74) for a, _, b in profile(y)])
    # Give the four surfaces different finishes, including a dark lining.
    rings = outer + inner
    faces, colors = [], []
    for i in range(len(rings)):
        a, b = i * 20, ((i + 1) % len(rings)) * 20
        for j in range(20):
            k = (j + 1) % 20
            faces.append((a + j, a + k, b + k, b + j))
            colors.append(
                mats[j] if i < len(ys) - 1 else "rim" if i in (len(ys) - 1, len(rings) - 1) else "void"
            )
    m.part([v for ring in rings for v in ring], faces, colors)

    for y, h, add, depth, mat in (
        (185, 11, 3, 18, "rim"),
        (197, 4, 3, 17, "red"),
        (204, 8, 2, 17, "shell"),
    ):
        m.loft(
            [
                cut(y + d, width(y) + w, z, 5, curve(y + d))
                for d, w, z in ((0, add, depth), (h, add, depth), (h, -4, 11), (0, -4, 11))
            ],
            mat,
            0.55,
            True,
        )
    m.loft(
        [cut(y, w, h, 6, curve(y)) for y, w, h in ((1259, 29, 17), (1276, 23, 14), (1284, 14, 9))],
        "blue",
        1.3,
    )
    for y in (1232, 1241, 1256):
        m.loft(
            [
                cut(v, w, z, 6, curve(v))
                for v, w, z in ((y, 29.8, 17.4), (y + 4, 29.8, 17.4), (y + 4, 25, 12), (y, 25, 12))
            ],
            "red" if y == 1241 else "rim",
            loop=True,
        )


def rail(m, x0, x1, start, end, z, depth, mat, steps):
    rings = []
    for i in range(steps + 1):
        y = start + (end - start) * i / steps
        rings.append(
            [(curve(y) + a, y, b) for a, b in ((x0, z), (x1, z), (x1, z + depth), (x0, z + depth))]
        )
    m.loft(rings, mat)


def inlays(m):
    for s in (-1, 1):
        rail(m, -6, 6, 340, 1237, 13 * s, 1.3 * s, "shell", 30)
        rail(m, -2.5, 2.5, 340, 1236, 14 * s, 0.55 * s, "oxblood", 30)
        rail(m, -15.5, -12, 339, 1235, 14.7 * s, 0.72 * s, "ridge", 30)
        for start, end in ((367, 470), (485, 498), (513, 525), (545, 830), (851, 1146), (1165, 1212)):
            rail(m, -1, 1, start, end, s * 14.25, s * 0.55, "red", max(1, int((end - start) / 26)))
        for y in (402, 630, 872, 1094):
            # Skewed armour saddles with an open central channel.
            for k in (-1, 1):

                def piece(points, y=y, k=k):
                    return [(curve(y + b) + k * a, y + b) for a, b in points]

                w = width(y) - 3
                pts = piece([(4, -26), (w, -13), (w, 35), (w - 7, 28), (4, 1)])
                m.plate(pts, s * 12, s * 18, "blue", 0.95)
                m.plate(
                    piece([(6, -20), (w - 2, -10), (w - 2, -5), (6, -14)]), s * 17.8, s * 18.45, "scarlet"
                )
                m.bolt(curve(y) + k * (w - 6), y + 7, s * 18, s, 3.4)
            for i in range(3):
                v = y + 42 + 10 * i
                m.plate(
                    [
                        (curve(v) - 5, v),
                        (curve(v) + 5, v + 6),
                        (curve(v) + 5, v + 10),
                        (curve(v) - 5, v + 4),
                    ],
                    s * 14,
                    s * 15,
                    "plasma" if i == 0 else "rim",
                )
        for i in range(5):
            y = 1178 + 9 * i
            m.plate(
                [
                    (curve(y) - 16, y),
                    (curve(y) - 11, y + 2),
                    (curve(y) - 11, y + 6),
                    (curve(y) - 16, y + 4),
                ],
                s * 14.75,
                s * 16,
                "steel",
            )
    for y in (368, 606, 845, 1070, 1218):
        for d, h, add, mat in ((0, 12, 2.3, "shell"), (12, 4, 2.5, "rim"), (18, 3, 2.05, "ridge")):
            m.loft(
                [
                    cut(v, width(v) + a, z, 6, curve(v))
                    for v, a, z in (
                        (y + d, add, 17),
                        (y + d + h, add, 17),
                        (y + d + h, -2, 12),
                        (y + d, -2, 12),
                    )
                ],
                mat,
                loop=True,
            )


def latch(m):
    # Decorative ejector housing and open trigger bow, with a split radial dial.
    bow = [(24, 216), (17, 145), (32, 97), (55, 68), (85, 75), (99, 113), (84, 197), (61, 227)]
    inside = [(37, 199), (32, 149), (44, 104), (60, 86), (75, 90), (83, 117), (71, 187), (56, 209)]
    m.window(bow, inside, -10, 10, "blue", 1.7)
    m.plate(
        [(43, 202), (51, 179), (52, 152), (62, 124), (71, 115), (65, 140), (64, 165), (69, 189), (57, 206)],
        -5,
        5,
        "rim",
        1.4,
    )
    m.plate(
        [(27, 237), (27, 179), (40, 160), (63, 182), (73, 222), (62, 274), (38, 314), (24, 316)],
        -18,
        18,
        "shell",
        2,
    )
    m.plate([(-26, 219), (-47, 211), (-55, 238), (-50, 317), (-29, 374), (-22, 370)], -15, 15, "shell", 1.4)
    for s in (-1, 1):

        def cover(points, low, high, mat, bevel=0, s=s):
            m.plate(points, s * low, s * high, mat, bevel)

        cover([(26, 210), (50, 169), (67, 214), (58, 257), (39, 294), (19, 288)], 17, 20, "blue", 1)
        cover([(32, 214), (43, 199), (58, 214), (52, 232), (39, 273), (33, 274)], 19.6, 20.6, "shell", 0.3)
        for i in range(3):
            y = 211 + 9 * i
            cover(
                [(36, y), (55 - 2 * i, y + 4), (53 - 2 * i, y + 8), (36, y + 4)],
                20.3,
                21.2,
                "plasma" if i == 0 else "rim",
                0.3,
            )
        cover([(77, 82), (84, 89), (96, 115), (82, 184), (74, 192), (86, 119)], 9, 11, "rim", 0.55)
        cover([(89, 115), (93, 114), (81, 172), (78, 176)], 10.6, 11.4, "red")
        cover([(53, 77), (69, 80), (63, 84), (48, 87)], 9, 11, "gold")
        cover([(-49, 236), (-43, 218), (-25, 238), (-25, 355), (-44, 310)], 14, 17, "blue", 1)
        for i in range(6):
            y = 247 + 10 * i
            cover(
                [(-48, y), (-34, y + 5), (-34, y + 10), (-48, y + 5)],
                16.5,
                17.7,
                "red" if i == 0 else "void",
                0.4,
            )
        cover([(-31, 211), (12, 211), (36, 230), (35, 304), (15, 363), (-27, 321)], 12, 20, "shell", 1.4)
        cover([(-27, 217), (8, 217), (28, 233), (28, 309), (16, 341), (-23, 313)], 19, 21.5, "blue", 1)
        cover([(-22, 222), (-14, 222), (-12, 311), (-18, 306)], 21, 22.2, "red", 0.32)
        cover([(-9, 224), (4, 224), (21, 239), (21, 312), (11, 325), (-8, 307)], 21, 22.2, "void", 0.55)
        for i in range(4):
            y = 283 + i * 8
            cover(
                [(-5, y), (14, y + 6), (14, y + 10), (-5, y + 4)], 22, 22.6, "plasma" if i < 2 else "ridge"
            )
        for x, y, r in (
            (45, 190, 4),
            (53, 244, 4),
            (-22, 230, 3),
            (-14, 308, 3),
            (79, 95, 3),
            (79, 179, 3),
            (-40, 310, 3),
            (41, 107, 3.4),
        ):
            m.bolt(
                x, y, s * (21.6 if x == -22 or x == -14 else 17 if x < 0 else 20 if y > 180 else 10), s, r
            )
        for r, z, mat in (
            (24, 23, "rim"),
            (21, 24, "shell"),
            (17, 25, "red"),
            (14, 26, "void"),
            (11, 27, "blue"),
            (7, 28, "gold"),
        ):
            m.disc(8, 254, s * (z - 2), s * z, r, mat, 16, 0.5)
        for i in range(12):
            a = tau * i / 12
            cover(
                [
                    (8 + r * cos(a + da), 254 + r * sin(a + da))
                    for r, da in ((16, -0.02), (20, 0.04), (20, 0.21), (16, 0.14))
                ],
                23.8,
                25.4,
                "plasma" if i % 4 == 0 else "rim",
            )
        m.bolt(8, 254, s * 28, s, 4.6)


def build_sheath():
    m = Model()
    casing(m)
    inlays(m)
    latch(m)
    return m


def verify(obj):
    data = obj.data
    if not (8000 <= len(data.polygons) <= 15000 and all(len(p.vertices) == 3 for p in data.polygons)):
        raise ValueError(f"{obj.name}: invalid triangle count")
    bm = bmesh.new()
    bm.from_mesh(data)
    if any(not e.is_manifold for e in bm.edges) or any(f.calc_area() < 1e-11 for f in bm.faces):
        raise ValueError(f"{obj.name}: invalid topology")
    bm.free()
    if tuple(obj.scale) != (1, 1, 1) or tuple(obj.rotation_euler) != (0, 0, 0):
        raise ValueError("Non-identity transforms")


def export_fbx(obj, path):
    # One MeshPart per FBX. Translation is exclusively a scene layout choice.
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    position = obj.location.copy()
    obj.location = (0, 0, 0)
    bpy.context.view_layer.update()
    try:
        result = bpy.ops.export_scene.fbx(
            filepath=str(path),
            use_selection=True,
            object_types={"MESH"},
            apply_unit_scale=True,
            apply_scale_options="FBX_SCALE_UNITS",
            axis_forward="-Z",
            axis_up="Y",
            bake_space_transform=True,
            bake_anim=False,
            path_mode="COPY",
            embed_textures=True,
            use_triangles=True,
            mesh_smooth_type="OFF",
        )
        if "FINISHED" not in result:
            raise RuntimeError(f"FBX export failed for {obj.name}")
    finally:
        obj.location = position
        bpy.context.view_layer.update()


def generate(root):
    root.mkdir(exist_ok=True, parents=True)
    maps = root / "Aster_Textures"
    maps.mkdir(exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1
    mat = finish_material(maps)
    sword = build_sword().make_object("Aster_Sword", mat)
    sheath = build_sheath().make_object("Aster_Sheath", mat)
    sheath.location.x = OFFSET
    for obj in (sword, sheath):
        verify(obj)
        export_fbx(obj, root / (obj.name.replace("Aster", "Murasama") + ".fbx"))
    bpy.ops.object.select_all(action="SELECT")
    bpy.context.view_layer.objects.active = sword
    result = bpy.ops.export_scene.gltf(
        filepath=str(root / "Murasama.glb"),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
    )
    if "FINISHED" not in result:
        raise RuntimeError("GLB export failed")
    color = next(
        node for node in mat.node_tree.nodes if node.type == "TEX_IMAGE" and node.image.name == "Color"
    )
    mat.node_tree.nodes.active = color
    bpy.ops.file.pack_all()
    bpy.ops.object.select_all(action="DESELECT")
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.overlay.show_overlays = False
                space.shading.light = "FLAT"
                space.shading.color_type = "TEXTURE"
                space.region_3d.view_distance = 1.86
                space.region_3d.view_location = (0.064, 0.54, 0)
                space.region_3d.view_perspective = "ORTHO"
                space.region_3d.view_rotation = (0.70710678, 0, 0, 0.70710678)
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(root / "Murasama.blend")):
        raise RuntimeError("Blend save failed")


def main():
    source = Path(__file__).resolve()
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    root = Path(args[0]).resolve() if args else source.parent
    generate(root)
    if len(args) > 1:
        dest = Path(args[1]).resolve()
    elif Path("/workspace/shared/downloads").is_dir():
        dest = Path("/workspace/shared/downloads/Murasama")
    else:
        return
    if dest != root:
        dest.mkdir(exist_ok=True, parents=True)
        for name in ("Murasama_Sword.fbx", "Murasama_Sheath.fbx", "Murasama.glb", "Murasama.blend"):
            shutil.copy2(root / name, dest / name)
        shutil.copy2(source, dest / source.name)
        for tex in (root / "Aster_Textures").glob("Aster_*.png"):
            (dest / tex.parent.name).mkdir(exist_ok=True)
            shutil.copy2(tex, dest / tex.parent.name / tex.name)


if __name__ == "__main__":
    main()
