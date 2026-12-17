"""Спортивный питбайк 125 см³ для Blender 4.0+. Внимание: очищает текущую сцену.

Размеры в чертежах ниже заданы в миллиметрах, в Blender — в метрах.
+X направлен вперёд, +Y влево от водителя, +Z вверх.
"""

from itertools import pairwise
from math import atan2, cos, pi, sin, sqrt, tau

import bmesh
import bpy
from mathutils import Matrix, Vector

MM = 0.001
FRONT = Vector((565, 0, 306))
REAR = Vector((-555, 0, 265))
PIVOT = Vector((-99, 0, 352))
X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))
MATS = {}


def reset_scene():
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    scene = bpy.context.scene
    # Не очищаем весь файл через read_factory_settings — сохраняем текст скрипта.
    objects = list(scene.objects)
    for child in list(scene.collection.children):
        scene.collection.children.unlink(child)
    for obj in list(scene.collection.objects):
        scene.collection.objects.unlink(obj)
    for obj in objects:
        if not obj.users_scene:
            bpy.data.objects.remove(obj, do_unlink=True)
    previous = bpy.data.collections.get("Pitbike")
    if previous:
        if not previous.objects and not previous.children:
            bpy.data.collections.remove(previous)
        else:
            previous.name = "Pitbike (previous)"
    for group in (bpy.data.meshes, bpy.data.materials):
        for item in list(group):
            if item.users == 0 and item.name.startswith("PB / "):
                group.remove(item)
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene.unit_settings.length_unit = "METERS"
    scene.collection.children.link(bpy.data.collections.new("Pitbike"))


def build_materials():
    # Цвет в sRGB, металличность, шероховатость.
    palette = {
        "frame": ("202631", 0.79, 0.53),
        "rubber": ("202126", 0.72, 0.79),
        "grip": ("11131a", 0.02, 0.67),
        "vinyl": ("202538", 0.0, 0.68),
        "rib": ("353b4d", 0.0, 0.61),
        "chrome": ("e1e6ef", 0.94, 0.17),
        "alloy": ("a4adbb", 0.82, 0.33),
        "steel": ("606b7c", 0.86, 0.36),
        "case": ("595755", 0.71, 0.4),
        "gold": ("e3a343", 0.76, 0.25),
        "bronze": ("aa7642", 0.74, 0.36),
        "orange": ("ff4a09", 0.06, 0.23),
        "white": ("f1f5ff", 0.03, 0.24),
        "navy": ("101b36", 0.12, 0.29),
        "red": ("f52612", 0.2, 0.28),
        "black": ("080a10", 0.0, 0.91),
    }
    MATS.clear()
    for key, (hex_color, metal, rough) in palette.items():
        mat = bpy.data.materials.new("PB / " + key)
        mat.use_nodes = True
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
        rgb = [v / 255 for v in bytes.fromhex(hex_color)]
        rgba = tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb) + (1.0,)
        mat.diffuse_color, mat.metallic, mat.roughness = rgba, metal, rough
        shader.inputs["Base Color"].default_value = rgba
        shader.inputs["Metallic"].default_value = metal
        shader.inputs["Roughness"].default_value = rough
        if key == "vinyl":
            tex = nodes.new("ShaderNodeTexCoord")
            noise = nodes.new("ShaderNodeTexNoise")
            bump = nodes.new("ShaderNodeBump")
            tex.location, noise.location, bump.location = (-1050, 0), (-840, 0), (-530, 0)
            noise.inputs["Scale"].default_value = 680
            noise.inputs["Detail"].default_value = 2
            bump.inputs["Strength"].default_value = 0.38
            bump.inputs["Distance"].default_value = 0.00045
            links.new(tex.outputs["Object"], noise.inputs["Vector"])
            links.new(noise.outputs["Fac"], bump.inputs["Height"])
            links.new(bump.outputs["Normal"], shader.inputs["Normal"])
        MATS[key] = mat


# ---------- Инструменты моделирования ----------


def link(name, data, origin):
    obj = bpy.data.objects.new(name, data)
    bpy.data.collections["Pitbike"].objects.link(obj)
    obj.location = Vector(origin) * MM
    return obj


def mesh(name, verts, faces, mat, *, origin=None, bevel=0, smooth=False, sub=0):
    """Преобразование в метры выполняется один раз, до модификаторов."""
    bm = bmesh.new()
    points = [Vector(v) for v in verts]
    center = Vector(origin) if origin is not None else sum(points, Vector()) / len(points)
    vs = [bm.verts.new((v - center) * MM) for v in points]
    for f in faces:
        bm.faces.new([vs[i] for i in f]).smooth = smooth
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    data = bpy.data.meshes.new("PB / " + name)
    bm.to_mesh(data)
    bm.free()
    data.update()
    obj = link(name, data, center)
    data.materials.append(MATS[mat])
    if bevel:
        edge = obj.modifiers.new("Edge radius", "BEVEL")
        edge.width, edge.segments = bevel * MM, 3
        edge.limit_method, edge.angle_limit = "ANGLE", 0.45
        edge.harden_normals = True
        obj.modifiers.new("Face normals", "WEIGHTED_NORMAL")
    if sub:
        mod = obj.modifiers.new("Surface", "SUBSURF")
        mod.levels = mod.render_levels = sub
    return obj


def loft(name, sections, mat, loop=False, **options):
    """Соединяет равновеликие контуры четырёхугольниками."""
    n, m = len(sections[0]), len(sections)
    faces = []
    for i in range(m if loop else m - 1):
        a, b = n * i, n * ((i + 1) % m)
        for j in range(n):
            k = (j + 1) % n
            faces.append((a + j, a + k, b + k, b + j))
    if not loop:
        faces.extend([tuple(reversed(range(n))), tuple(range((m - 1) * n, m * n))])
    return mesh(name, [v for ring in sections for v in ring], faces, mat, **options)


def circle(center, u, v, radius, count):
    return [center + radius * (u * cos(tau * i / count) + v * sin(tau * i / count)) for i in range(count)]


def cylinder(name, start, end, r, mat, bevel=0, n=24, r2=None, origin=None):
    a, b = Vector(start), Vector(end)
    axis = (b - a).normalized()
    u = axis.orthogonal().normalized()
    v = axis.cross(u)
    rings = [circle(a, u, v, r, n), circle(b, u, v, r if r2 is None else r2, n)]
    obj = loft(name, rings, mat, bevel=bevel, origin=origin)
    if n >= 12:
        for poly in obj.data.polygons:
            poly.use_smooth = len(poly.vertices) == 4
    return obj


def axle(name, c, y1, y2, r, mat, bevel=0, n=32):
    return cylinder(name, Vector(c) + Y * y1, Vector(c) + Y * y2, r, mat, bevel, n)


def sleeve(name, a, b, r, inner, mat, bevel=0, n=48):
    a, b = Vector(a), Vector(b)
    axis = (b - a).normalized()
    u = axis.orthogonal().normalized()
    v = axis.cross(u)
    sections = [circle(p, u, v, radius, n) for p, radius in ((a, r), (b, r), (b, inner), (a, inner))]
    obj = loft(name, sections, mat, loop=True, bevel=bevel)
    for face in obj.data.polygons:
        face.use_smooth = abs(face.normal.dot(axis)) < 0.1
    return obj


def strip(name, profile, offset, mat, bevel=0, origin=None):
    path = [Vector(p) for p in profile]
    return loft(name, [path, [p + Vector(offset) for p in path]], mat, bevel=bevel, origin=origin)


def panel(name, xz, y, depth, mat, bevel=0):
    return strip(name, [(x, y, z) for x, z in xz], Y * depth, mat, bevel)


def rounded_path(path, radius):
    points = [Vector(p) for p in path]
    result = [points[0]]
    for a, b, c in zip(points, points[1:], points[2:]):
        d = min(radius, (a - b).length * 0.45, (c - b).length * 0.45)
        u, v = b + (a - b).normalized() * d, b + (c - b).normalized() * d
        for i in range(7):
            t = i / 6
            result.append(u * (1 - t) ** 2 + b * (2 * t * (1 - t)) + v * t * t)
    return result + [points[-1]]


def tube(name, path, radius, mat, bend=0, n=12):
    """Переносим поперечное сечение вдоль осевой линии без скручивания."""
    points = rounded_path(path, bend) if bend else [Vector(p) for p in path]
    last = (points[1] - points[0]).normalized()
    u = last.orthogonal().normalized()
    sections = []
    for i, p in enumerate(points):
        tangent = (points[min(i + 1, len(points) - 1)] - points[max(i - 1, 0)]).normalized()
        u = last.rotation_difference(tangent) @ u
        sections.append(circle(p, u, tangent.cross(u), radius, n))
        last = tangent
    return loft(name, sections, mat, smooth=True)


def radial(obj, center, count):
    """Объект и его Empty имеют общее начало в оси ступицы."""
    pivot = link(obj.name + " / step", None, center)
    pivot.rotation_euler.y = tau / count
    pivot.empty_display_size = 0.006
    pivot.hide_render = True
    pivot.hide_set(True)
    mod = obj.modifiers.new("Radial repeat", "ARRAY")
    mod.count = count
    mod.use_relative_offset = mod.use_constant_offset = False
    mod.use_object_offset, mod.offset_object = True, pivot


def orbit(center, r, angle, y=0):
    return Vector(center) + Vector((r * sin(angle), y, r * cos(angle)))


def bolt(c, side, radius=5):
    axle("Hex bolt", c, 0, side * radius * 0.75, radius, "chrome", 0.4, 6)
    axle("Socket", c, side * radius * 0.74, side * radius * 0.78, radius * 0.47, "frame", 0, 6)


# ---------- Колёса, тормоза и привод ----------


def tread(label, c, radius, width, count):
    # Один составной ряд Array: центральная шашка и две пары наклонных грунтозацепов.
    verts, faces = [], []
    for row in (0, -1, 1, -2, 2):
        j = abs(row)
        s = 1 if row > 0 else -1
        length = (13, 11, 12)[j]
        half = width * (0.27, 0.188, 0.166)[j]
        tilt = Matrix.Rotation(-s * (0, 0.28, 0.72)[j], 3, "X")
        twist = Matrix.Rotation(s * (0, 0.29, -0.17)[j], 3, "Z")
        step = Matrix.Rotation((0, 0.49, 0.04)[j] * tau / count, 3, "Y")
        base = Vector((0, width * s * (0, 0.49, 0.84)[j], radius - (0, 4, 15)[j]))
        k = len(verts)
        for h, taper in ((-6, 1.12), (13, 0.91)):
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = Vector((a * length * taper, b * half * taper, h))
                verts.append(c + step @ (base + tilt @ twist @ p))
        for face in ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            faces.append(tuple(k + i for i in face))
    radial(mesh(label + " / tread", verts, faces, "rubber", origin=c, bevel=1.65), c, count)


def brake(label, c, side, r):
    # Каждый сектор тормозного кольца содержит сквозное отверстие.
    center = c + Y * (side * 50)
    verts, faces = [], []
    count, width = 24, 20
    for i in range(count):
        theta = tau * i / count
        k = len(verts)
        for y in (-2, 2):
            for j in range(16):
                a = tau * j / 16
                u, v = sin(a), cos(a)
                scale = max(abs(u), abs(v))
                verts.append(
                    orbit(center, r - width / 2 + v / scale * width / 2, theta + pi / count * u / scale, y)
                )
            for j in range(16):
                a = tau * j / 16
                verts.append(
                    orbit(center, r - width / 2 + 3.4 * cos(a), theta + 3.4 * sin(a) / (r - width / 2), y)
                )
        for j in range(16):
            a, b = k + j, k + (j + 1) % 16
            faces.extend(
                [(a, b, b + 16, a + 16), (a + 32, b + 32, b + 48, a + 48), (a + 16, b + 16, b + 48, a + 48)]
            )
            if j in (14, 15, 0, 1, 6, 7, 8, 9):
                faces.append((a, b, b + 32, a + 32))
    rotor = mesh(label + " / drilled rotor", verts, faces, "alloy", origin=center)
    weld = rotor.modifiers.new("Joined sectors", "WELD")
    weld.merge_threshold = 0.00001
    sleeve("Rotor carrier", center - Y * 2, center + Y * 2, 42, 24, "steel", 1)
    for i in range(6):
        a = i * tau / 6
        arm = [
            orbit(center, rad, a + da, -1.9)
            for rad, da in ((34, -0.3), (r - 18, 0.05), (r - 18, 0.21), (34, 0.1))
        ]
        strip("Rotor arm", arm, Y * 3.8, "steel", 0.7)
        bolt(orbit(center, 33, a, side * 2), side, 4.5)
    angle = -0.83 if side == 1 else 0.55
    p = orbit(center, r - 9, angle)
    outline = [
        orbit(center, rad, angle + da, -16)
        for rad, da in ((r - 28, -0.22), (r - 9, -0.35), (r + 10, -0.27), (r + 12, 0.26), (r - 23, 0.29))
    ]
    strip(label + " / caliper", outline, Y * 32, "frame", 5)
    for da in (-0.135, 0.135):
        q = orbit(center, r - 8, angle + da)
        axle("Piston", q, 14 * side, 20 * side, 12, "bronze", 2)
        bolt(q + Y * (20 * side), side, 4)
    end = c + (Vector((-22, 78, 71)) if side == 1 else Vector((95, -91, 19)))
    cylinder("Caliper bracket", p, end, 12, "steel", 2)


def build_wheels():
    for label, c, inches, width, count, side in (
        ("Front", FRONT, 17, 40, 40, 1),
        ("Rear", REAR, 14, 50, 36, -1),
    ):
        rim = inches * 25.4 / 2
        outer = c.z - 13
        profile = [
            (rim - 4, -0.52),
            (rim + 10, -0.84),
            (rim + 34, -1),
            (outer - 21, -0.98),
            (outer - 6, -0.64),
            (outer, -0.23),
        ]
        profile += [(r, -w) for r, w in reversed(profile)]
        rings = [[orbit(c, r, i * tau / 80, width * w) for r, w in profile] for i in range(80)]
        loft(label + " / tyre", rings, "rubber", loop=True, smooth=True, sub=1)
        tread(label, c, outer, width, count)
        half = width * 0.64
        sleeve(label + " / rim", c - Y * half, c + Y * half, rim + 4, rim - 13, "frame", 2, 80)
        axle(label + " / hub", c, -52, 52, 26, "alloy", 3)
        axle(label + " / spindle", c, -106, 106, 10, "steel", 1)
        for s in (-1, 1):
            for radius, y, thick, mat in (
                (rim + 4, half, 4, "alloy"),
                (rim - 3, half, 2.5, "orange"),
                (rim + 31, width * 0.973, 1.8, "grip"),
                (rim + 25, width * 0.949, 1, "grip"),
            ):
                p = c + Y * y * s
                sleeve("Bead", p - Y * 1.6, p + Y * 1.6, radius, radius - thick, mat, 0.45, 80)
            axle("Hub flange", c, 30 * s, 37 * s, 43, "steel", 2)
            axle("Spacer", c, 42 * s, 76 * s, 16, "alloy", 1)
            bolt(c + Y * (106 * s), s, 12)
            for direction in (-1, 1):
                a = ((s + 1) / 2 + direction + 1) * tau / 36
                start = orbit(c, 39, a + direction * 0.75, s * 34)
                end = orbit(c, rim - 11, a, s * 8)
                for name, point, r, mat in (
                    ("Spoke", start, 1.65, "chrome"),
                    ("Nipple", end.lerp(start, 0.075), 3.2, "gold"),
                ):
                    obj = cylinder(label + " / " + name, point, end, r, mat, n=8, origin=c)
                    radial(obj, c, 9)
        brake(label, c, side, 105 if side == 1 else 94)


def build_drive():
    # Общие внешние касательные двух звёздочек и две дуги охвата.
    rear, front = REAR + Y * 64, Vector((-56, 64, 441))
    axle("Output shaft", front, -64, 7, 15, "steel", 1)
    cylinder("Gearbox", (-28, 0, 394), front - Y * 64, 38, "case", 3)
    rear_r, front_r = 84, 30
    for c, radius, teeth in ((rear, rear_r, 42), (front, front_r, 15)):
        sleeve("Sprocket", c - Y * 3, c + Y * 3, radius - 2, radius * 0.77, "bronze", 0.8)
        for i in range(6):
            a = tau * i / 6
            cylinder("Drive web", c, orbit(c, radius * 0.8, a), 6, "steel", 1, 8)
            if c == rear:
                bolt(orbit(c, 31, a, 6), 1)
        axle("Drive boss", c, -21, 5, min(37, radius * 0.65), "steel", 2)
        tooth = [
            orbit(c, r, a / radius, -2.7)
            for a, r in ((-5, radius - 4), (-2, radius + 4), (2, radius + 4), (5, radius - 4))
        ]
        radial(strip("Teeth", tooth, Y * 5.4, "bronze", 0.5, c), c, teeth)

    delta = front - rear
    alpha = atan2(delta.z, delta.x)
    diff = rear_r - front_r
    spread = atan2(diff, sqrt(delta.length_squared - diff**2))
    top, bottom = spread - alpha, pi - spread - alpha
    path = []
    for c, r, a, b in ((front, front_r, top, bottom), (rear, rear_r, bottom, top + tau)):
        for i in range(41):
            path.append(orbit(c, r, a + (b - a) * i / 40))
    path.append(path[0])
    lengths = [(q - p).length for p, q in pairwise(path)]
    total = sum(lengths)
    count = 2 * round(total / (2 * 12.6))
    pins, j, distance = [], 0, 0
    for i in range(count):
        d = total * i / count
        while d > distance + lengths[j]:
            distance += lengths[j]
            j += 1
        pins.append(path[j].lerp(path[j + 1], (d - distance) / lengths[j]))
    # Объединяем повторяющиеся детали цепи в две сетки.
    for plates in (False, True):
        verts, faces = [], []
        for i, p in enumerate(pins):
            q = pins[(i + 1) % count]
            u = (q - p).normalized()
            v = u.cross(Y)
            if plates:
                profile = [
                    p + u * x + v * z for x, z in ((-4, 0), (-2, 4), (14, 4), (17, 0), (14, -4), (-2, -4))
                ]
                w = 5 if i % 2 else 6.5
                spans = [(w, w + 1.5), (-w, -w - 1.5)]
            else:
                profile = circle(p, u, v, 3.2, 8)
                spans = [(-8.6, 8.6)]
            for lo, hi in spans:
                k, n = len(verts), len(profile)
                verts.extend(a + Y * y for y in (lo, hi) for a in profile)
                faces.extend([tuple(range(k, k + n)), tuple(range(k + n, k + 2 * n))])
                for l in range(n):
                    a, b = k + l, k + (l + 1) % n
                    faces.append((a, b, b + n, a + n))
        mesh("Chain plates" if plates else "Rollers", verts, faces, "gold" if plates else "steel", bevel=0.38)


# ---------- Ходовая часть ----------


def fork(z, y=0):
    return Vector((565 - 0.435 * (z - 306), y, z))


def build_fork():
    for s in (-1, 1):
        y = s * 82
        axle("Axle lug", FRONT, y - 15, y + 15, 23, "alloy", 3)
        for title, a, b, r, mat in (
            ("Dropout", 305, 356, 20, "alloy"),
            ("Slider", 345, 598, 17, "chrome"),
            ("Wiper", 566, 580, 25, "grip"),
            ("Inverted outer", 577, 868, 23, "gold"),
            ("Seal", 578, 603, 25, "gold"),
            ("Cap", 865, 874, 22, "steel"),
            ("Adjuster", 872, 878, 10, "red"),
        ):
            cylinder(title, fork(a, y), fork(b, y), r, mat, 1.3, 32)
        # Защитный щиток охватывает нижнее перо спереди.
        sections = []
        for z, r in ((329, 22), (360, 28), (515, 27), (549, 23)):
            d = fork(z, y)
            angles = [-1.47 + i * 2.94 / 12 for i in range(13)]
            sections.append(
                [
                    d + Vector((rad * cos(a), rad * sin(a), 0))
                    for rad, seq in ((r, angles), (r - 4, reversed(angles)))
                    for a in seq
                ]
            )
        loft("Slider guard", sections, "white", bevel=1.1)
        for z in (373, 392):
            bolt(fork(z, y + s * 25), s, 4)
    for z in (717, 838):
        p = fork(z)
        outline = [
            (13, -86),
            (18, -64),
            (4, -37),
            (4, 37),
            (18, 64),
            (13, 86),
            (-20, 89),
            (-59, 18),
            (-59, -18),
            (-20, -89),
        ]
        strip("Triple clamp", [p + Vector((x, y, -11)) for x, y in outline], Z * 22, "steel", 4)
        for s in (-1, 1):
            cylinder("Fork clamp", fork(z - 13, 82 * s), fork(z + 13, 82 * s), 29, "steel", 2)
            bolt(fork(z, 110 * s), s)
    cylinder("Steering head", fork(709) - 41 * X, fork(851) - 41 * X, 34, "frame", 3)
    cylinder("Steering nut", fork(848) - 41 * X, fork(865) - 41 * X, 20, "chrome", 1, 6)
    tube(
        "Front brake hose",
        [
            (484, 64, 378),
            (530, 126, 433),
            (420, 121, 622),
            (370, 126, 734),
            (348, 134, 927),
            (324, 115, 1050),
            (273, -127, 1057),
            (289, -238, 1017),
        ],
        3.6,
        "grip",
        57,
    )


def build_shock():
    a, b = Vector((-253, 0, 352)), Vector((-136, 0, 681))
    axis = (b - a).normalized()
    normal = axis.cross(Y)
    for p in (a, b):
        axle("Shock eye", p, -36, 36, 21, "steel", 2)
        for s in (-1, 1):
            bolt(p + Y * 36 * s, s, 10)
    cylinder("Damper shaft", a, b, 13, "chrome", 1)
    cylinder("Damper body", a.lerp(b, 0.35), b.lerp(a, 0.06), 24, "alloy", 3)
    for t in (0.132, 0.825, 0.858):
        p = a.lerp(b, t)
        cylinder("Preload collar", p - axis * 5, p + axis * 5, 43, "gold", 1.4)
    path = []
    for i in range(241):
        t = i / 240
        angle = tau * 9 * t
        path.append(a.lerp(b, 0.158 + 0.642 * t) + 35 * (cos(angle) * Y + sin(angle) * normal))
    tube("Monoshock spring", path, 6.5, "red")
    axle("Shock crossmember", b, -86, 86, 15, "frame", 1)
    axle("Linkage bridge", a, -96, 96, 14, "steel", 2)


def build_frame():
    for s in (-1, 1):
        head, mid = (310, 36 * s, 758), (9, 91 * s, 632)
        pivot, back = (-99, 90 * s, 352), (-136, 84 * s, 680)
        for name, path, r in (
            ("Backbone", [head, (125, 66 * s, 712), back], 16),
            ("Down tube", [head, mid, pivot], 14),
            ("Cradle", [mid, (134, 96 * s, 348), (99, 89 * s, 265), (-65, 75 * s, 257), pivot], 11),
            ("Brace", [pivot, (-167, 91 * s, 514), back], 14),
            ("Gusset tube", [mid, (-167, 91 * s, 514)], 11),
            ("Seat rail", [back, (-321, 77 * s, 729), (-586, 46 * s, 837)], 12),
            ("Subframe", [(-167, 91 * s, 514), (-357, 72 * s, 683), (-522, 53 * s, 812)], 10),
        ):
            tube(name, path, r, "frame", 38, 16)
        panel(
            "Pivot plate",
            [(-174, 494), (-79, 438), (-62, 351), (-99, 313), (-139, 345)],
            80 * s,
            12 * s,
            "frame",
            5,
        )
        panel(
            "Swingarm",
            [
                (-579, 275),
                (-540, 290),
                (-216, 371),
                (-98, 386),
                (-79, 351),
                (-121, 319),
                (-552, 245),
                (-579, 250),
            ],
            85 * s,
            22 * s,
            "alloy",
            5,
        )
        panel(
            "Swingarm recess",
            [(-488, 291), (-217, 356), (-146, 359), (-173, 336)],
            107 * s,
            1 * s,
            "steel",
            0.4,
        )
        panel(
            "Axle block", [(-579, 280), (-527, 285), (-520, 258), (-575, 247)], 107 * s, 5 * s, "steel", 1.8
        )
        bolt(REAR + Y * 112 * s, s, 13)
        bolt(PIVOT + Y * 110 * s, s, 14)
        # Складные подножки с зубчатой опорой.
        axle("Footrest mount", (-79, 0, 287), 70 * s, 135 * s, 15, "steel", 2)
        for x in (-102, -56):
            axle("Footrest rail", (x, 0, 285), 119 * s, 209 * s, 7, "steel", 1, 8)
            for i in range(7):
                p = Vector((x, (125 + i * 13) * s, 289))
                cylinder("Footrest tooth", p, p + Z * 8, 4, "alloy", 0.5, 5, 2)
        for y in (123, 205):
            cylinder("Footrest end", (-102, y * s, 285), (-56, y * s, 285), 7, "steel", 1)
    axle("Swingarm bearing", PIVOT, -110, 110, 28, "steel", 3)
    axle("Frame bridge", (7, 0, 632), -79, 79, 13, "frame", 1)
    build_shock()
    build_fork()
    build_drive()


# ---------- Двигатель ----------


def build_exhaust():
    tube(
        "Header",
        [
            (221, -19, 416),
            (238, -24, 376),
            (266, -67, 343),
            (227, -127, 305),
            (120, -144, 305),
            (24, -149, 455),
            (-173, -136, 544),
            (-287, -128, 643),
            (-390, -128, 701),
        ],
        17,
        "chrome",
        53,
        24,
    )
    cylinder("Exhaust flange", (221, -19, 413), (227, -21, 398), 25, "bronze", 2)
    a, b = Vector((-368, -128, 687)), Vector((-643, -121, 811))
    axis = (b - a).normalized()
    cylinder("Silencer inlet", a, a + axis * 55, 19, "steel", 2, 32, 49)
    cylinder("Silencer can", a + axis * 49, b, 49, "alloy", 3, 48)
    for t in (0.20, 0.84, 0.97):
        p = a.lerp(b, t)
        cylinder("Silencer strap", p - axis * 5, p + axis * 5, 51, "steel", 1.5, 40)
    for t in (0.20, 0.97):
        p = a.lerp(b, t)
        for i in range(10):
            d = cos(tau * i / 10) * Y + sin(tau * i / 10) * axis.cross(Y)
            cylinder("Rivet", p + d * 49, p + d * 53, 2.8, "chrome", 0.6, 8)
    sleeve("End cap", b, b + axis * 14, 46, 22, "frame", 2.5)
    sleeve("Outlet", b + axis * 6, b + axis * 38, 23, 19, "chrome", 1)
    cylinder("Bore", b + axis * 13, b + axis * 14, 19, "black")
    cylinder("Silencer mount", (-536, -51, 815), (-536, -125, 787), 10, "steel", 1)


def build_engine():
    panel(
        "Crankcase",
        [
            (-89, 321),
            (-78, 388),
            (-21, 397),
            (-16, 474),
            (-3, 491),
            (93, 467),
            (124, 366),
            (78, 273),
            (-38, 270),
        ],
        -76,
        152,
        "case",
        17,
    )
    for s in (-1, 1):
        center = Vector((28 if s < 0 else 59, 0, 368))
        axle("Case gasket", center, 72 * s, 84 * s, 96, "frame", 3, 48)
        axle("Crank cover", center, 81 * s, 110 * s, 93, "case", 7, 48)
        axle("Inspection cover", center, 105 * s, 120 * s, 70, "steel", 5, 48)
        p = center + Y * 120 * s
        sleeve("Machined lip", p - Y * 2, p + Y * 2, 60, 57, "alloy", 0.7)
        axle("Timing plug", center, 118 * s, 124 * s, 22, "case", 1.5, 12)
        bolt(center + Y * 124 * s, s, 9)
        for i in range(9):
            pt = orbit(center, 84, i * tau / 9 + 0.18, 106 * s)
            axle("Cover boss", pt, -6 * s, 5 * s, 9, "case", 1.5)
            bolt(pt + Y * 5 * s, s)
    axis = Vector((1, 0, 0.39)).normalized()
    up = axis.cross(Y)
    root = Vector((71, 0, 414))

    def at(d):
        return root + axis * d

    cylinder("Barrel", root, at(125), 55, "steel", 3)
    cylinder("Head", at(116), at(193), 62, "case", 6, 12)
    for i in range(13):
        d = 29 + i * 11
        w, h = (72, 68) if i < 8 else (81, 74)
        section = [
            at(d) + Y * y + up * z
            for y, z in (
                (-w + 13, h),
                (w - 13, h),
                (w, h - 14),
                (w, -h + 14),
                (w - 13, -h),
                (-w + 13, -h),
                (-w, -h + 14),
                (-w, h - 14),
            )
        ]
        strip("Cooling fin", section, axis * 4, "alloy", 1.4)
    for s in (-1, 1):
        axle("Cam cover", at(157), s * 68, s * 86, 38, "steel", 3)
        axle("Cam cap", at(157), s * 84, s * 89, 29, "alloy", 2)
        bolt(at(157) + Y * 89 * s, s, 8)
        cylinder("Valve cap", at(177) + up * 51 * s, at(177) + up * 69 * s, 20, "chrome", 1, 8)
    cylinder("Head cover", at(183), at(201), 53, "alloy", 3, 8)
    for y in (-31, 31):
        for z in (-27, 27):
            p = at(199) + Y * y + up * z
            cylinder("Head nut", p, p + axis * 10, 7, "steel", 0.7, 6)
    tube("Ignition lead", [(226, 65, 498), (256, 78, 548), (195, 65, 620), (47, 46, 621)], 4.5, "grip", 35)
    cylinder("Plug boot", (219, 53, 486), (240, 72, 525), 10, "grip", 2)
    tube("Inlet manifold", [(183, 0, 515), (169, 0, 574), (99, 0, 569)], 21, "alloy", 27, 24)
    carb = Vector((77, 0, 571))
    cylinder("Venturi", carb - X * 41, carb + X * 39, 27, "alloy", 2)
    cylinder("Carburettor", carb - Z * 47, carb + Z * 45, 28, "case", 2)
    cylinder("Float bowl", carb - Z * 55, carb - Z * 23, 32, "alloy", 5, 12)
    cylinder("Throttle cap", carb + Z * 40, carb + Z * 53, 26, "frame", 2, 12)
    axle("Mixture screw", carb, -24, -39, 7, "gold", 1, 6)
    cylinder("Intake boot", carb - X * 69, carb - X * 30, 31, "grip", 2)
    cylinder("Air filter", (-92, 0, 569), (15, 0, 570), 52, "red", 5, 32, 36)
    for i in range(9):
        x = -90 + i * 12
        cylinder("Filter pleat", (x, 0, 569), (x + 4, 0, 569), 53 - 1.8 * i, "frame", 0.9)
    tube("Fuel line", [(77, 23, 572), (112, 44, 595), (122, 28, 687)], 4, "bronze", 19)
    tube(
        "Throttle cable",
        [(77, 0, 616), (106, 5, 673), (286, 26, 748), (340, 84, 942), (300, -113, 971), (279, -228, 1010)],
        3,
        "grip",
        48,
    )
    axle("Starter spindle", (-57, 0, 405), -92, -190, 17, "alloy", 2)
    tube(
        "Kickstarter",
        [(-57, -184, 405), (-78, -189, 465), (-142, -180, 555), (-142, -234, 555)],
        10,
        "chrome",
        18,
    )
    axle("Kick pedal", (-142, 0, 555), -185, -235, 13, "grip", 2)
    tube("Shift lever", [(-45, 98, 329), (18, 129, 296), (102, 128, 311), (102, 180, 311)], 8, "alloy", 15)
    axle("Shift rubber", (102, 0, 311), 134, 182, 11, "grip", 1)
    tube(
        "Rear brake pedal",
        [(-79, -124, 289), (-22, -137, 248), (119, -134, 261), (134, -176, 269)],
        7,
        "steel",
        13,
    )
    strip(
        "Skid plate",
        [
            (-84, -70, 247),
            (111, -70, 247),
            (164, -70, 304),
            (158, -70, 310),
            (107, -70, 255),
            (-84, -70, 255),
        ],
        Y * 140,
        "alloy",
        2,
    )
    build_exhaust()


# ---------- Пластик, графика и органы управления ----------


def shell(name, stations, mat, sub=2):
    """Сечения кузова вдоль X: координата, полуширина, низ, верх."""
    sections = []
    for x, w, low, high in stations:
        sections.append(
            [
                (x, w * y, low + (high - low) * z)
                for y, z in (
                    (-0.81, 0),
                    (0.81, 0),
                    (1, 0.11),
                    (1, 0.68),
                    (0.93, 0.91),
                    (0.62, 0.98),
                    (0, 1.02),
                    (-0.62, 0.98),
                    (-0.93, 0.91),
                    (-1, 0.68),
                    (-1, 0.11),
                )
            ]
        )
    return loft(name, sections, mat, smooth=True, sub=sub)


def race_number(project, extrusion, mat):
    # Наклонный номер 27, без внешнего шрифта и текстур.
    digits = [
        [
            (0, 1),
            (0.44, 1),
            (0.44, 0.49),
            (0.13, 0.33),
            (0.13, 0.18),
            (0.44, 0.18),
            (0.44, 0),
            (0, 0),
            (0, 0.44),
            (0.31, 0.60),
            (0.31, 0.82),
            (0, 0.82),
        ],
        [(0.51, 1), (0.97, 1), (0.97, 0.82), (0.72, 0), (0.56, 0), (0.82, 0.81), (0.51, 0.81)],
    ]
    for glyph in digits:
        strip("Race number", [project(x + 0.13 * z - 0.55, z - 0.5) for x, z in glyph], extrusion, mat, 0.32)


def side_graphics(s):
    def graphic(name, points, y, depth, mat, bevel=0.45):
        return panel(name, points, y * s, depth * s, mat, bevel)

    graphic(
        "Rear number board",
        [(-553, 838), (-297, 769), (-104, 741), (-168, 616), (-279, 636), (-435, 742)],
        87,
        15,
        "white",
        5,
    )
    graphic("Rear slash", [(-534, 828), (-251, 739), (-323, 735), (-411, 759)], 102, 1.5, "navy")
    graphic("Rear flash", [(-505, 803), (-351, 749), (-398, 755)], 102, 1.7, "orange")
    graphic("Lower slash", [(-311, 667), (-252, 643), (-172, 632), (-163, 649)], 102, 1.7, "orange")
    race_number(
        lambda u, v: (-220 - s * 119 * u + 12 * v, s * 103, 693 + 77 * v + 14 * s * u), Y * s * 1.6, "navy"
    )
    graphic(
        "Tank scoop",
        [(-134, 740), (33, 799), (181, 819), (296, 776), (243, 674), (142, 566), (137, 654), (-22, 632)],
        98,
        17,
        "orange",
        6,
    )
    graphic(
        "Shroud inset",
        [(-119, 741), (106, 787), (263, 779), (151, 719), (195, 725), (69, 666), (-21, 645)],
        115,
        1.8,
        "navy",
    )
    graphic("Ice stripe", [(-119, 743), (99, 793), (269, 779), (76, 765)], 116.2, 1.9, "white")
    graphic(
        "Bolt graphic",
        [(-53, 699), (189, 757), (87, 708), (136, 717), (15, 666), (65, 708)],
        116.2,
        2,
        "white",
    )
    graphic("Accent", [(158, 663), (264, 751), (236, 688), (157, 600)], 115, 1.7, "white")
    for x, z in ((-141, 718), (-374, 749), (11, 750), (216, 756)):
        bolt((x, s * (104 if x < 0 else 119), z), s, 5)
    for i in range(3):
        x, z = 161 + 18 * i, 660 + 16 * i
        graphic(
            "Air slot", [(x, z), (x + 12, z + 10), (x + 20, z + 35), (x + 9, z + 26)], 116.3, 1.9, "frame"
        )


def build_bodywork():
    shell(
        "Fuel tank",
        [
            (-100, 46, 699, 748),
            (-85, 63, 661, 774),
            (59, 100, 647, 806),
            (141, 96, 676, 852),
            (209, 77, 711, 850),
            (254, 53, 753, 807),
            (257, 45, 767, 796),
        ],
        "navy",
    )
    cap = Vector((174, 0, 842))
    cylinder("Filler neck", cap - Z * 10, cap + Z * 14, 41, "alloy", 2)
    cylinder("Fuel cap", cap + Z * 10, cap + Z * 33, 38, "grip", 3, 12)
    cylinder("Breather", cap + Z * 32, cap + Z * 48, 7, "gold", 1)
    tube("Vent hose", [(174, 0, 884), (175, 0, 913), (217, 0, 925), (282, 0, 859)], 4, "grip", 21)
    shell(
        "Tail",
        [
            (-759, 26, 917, 930),
            (-749, 48, 910, 934),
            (-595, 75, 823, 883),
            (-406, 91, 743, 817),
            (-225, 82, 706, 774),
            (-179, 64, 714, 756),
        ],
        "orange",
    )
    shell(
        "Seat base",
        [
            (-623, 52, 837, 863),
            (-568, 76, 807, 851),
            (-254, 93, 715, 762),
            (-63, 89, 705, 748),
            (67, 75, 727, 778),
            (127, 56, 781, 813),
        ],
        "navy",
    )
    shell(
        "Gripper seat",
        [
            (-617, 53, 855, 875),
            (-589, 70, 837, 885),
            (-508, 80, 802, 863),
            (-299, 88, 737, 808),
            (-143, 84, 717, 791),
            (-24, 74, 733, 798),
            (68, 61, 761, 830),
            (121, 49, 792, 850),
            (132, 39, 817, 848),
        ],
        "vinyl",
    )
    for x, z, slope, w in (
        (-459, 851, -0.276, 74),
        (-408, 838, -0.273, 76),
        (-357, 826, -0.244, 78),
        (-306, 815, -0.20, 78),
        (-255, 806, -0.141, 77),
        (-204, 800, -0.09, 76),
    ):
        section = []
        for f in (-1, -0.9, -0.68, 0, 0.68, 0.9, 1):
            section.append(
                [
                    (x + dx, w * f, z + dz + slope * dx - 9 * f**6 + 3 * f**2)
                    for dx, dz in ((-8, -10), (8, -10), (8, 5), (-8, 5))
                ]
            )
        loft("Seat traction rib", section, "rib", smooth=True, sub=2)
    for s in (-1, 1):
        side_graphics(s)
    shell(
        "Front fender",
        [
            (224, 41, 588, 601),
            (237, 57, 589, 609),
            (331, 54, 639, 669),
            (421, 51, 682, 706),
            (519, 60, 690, 720),
            (704, 67, 683, 707),
            (816, 67, 667, 687),
            (851, 46, 652, 671),
            (859, 34, 655, 665),
        ],
        "orange",
    )
    cylinder("Fender mount", (401, 0, 682), (399, 0, 714), 30, "frame", 2)

    def plate(u, v, offset=0):
        return Vector((420 - 0.315 * v + offset, u, 817 + v))

    for name, offset, depth, mat, outline in (
        (
            "Front mask",
            0,
            15,
            "white",
            [(-112, 105), (112, 105), (100, -57), (65, -103), (-65, -103), (-100, -57)],
        ),
        (
            "Mask graphic",
            15,
            2,
            "navy",
            [(-101, 90), (101, 90), (88, -48), (56, -84), (-56, -84), (-88, -48)],
        ),
        ("Mask stripe", 17, 1.5, "orange", [(-98, 88), (98, 88), (95, 67), (-98, 77)]),
    ):
        strip(name, [plate(u, v, offset) for u, v in outline], X * depth, mat, min(5, depth * 0.34))
    race_number(lambda u, v: plate(138 * u, 118 * v - 4, 17), X * 2, "white")
    for s in (-1, 1):
        p = plate(s * 78, 79)
        cylinder("Mask bracket", fork(p.z - 33, 82 * s), p + X * 19, 7, "steel", 1)
        cylinder("Mask screw", p + X * 17, p + X * 23, 6, "chrome", 1, 6)


def build_controls():
    right = [(322, 0, 908), (322, 92, 908), (314, 175, 991), (304, 215, 1008), (257, 385, 1017)]
    bar = [(x, -y, z) for x, y, z in reversed(right[1:])] + right
    tube("Handlebar", bar, 11, "frame", 28, 20)
    axle("Crossbar", (315, 0, 980), -167, 167, 8, "alloy", 1)
    axle("Bar pad", (315, 0, 980), -119, 119, 26, "navy", 4)
    for s in (-1, 1):
        axle("Pad binding", (315, 0, 980), 98 * s, 107 * s, 26.6, "orange", 1)
        cylinder("Bar riser", (322, 46 * s, 846), (322, 46 * s, 917), 17, "steel", 2)
        axle("Bar clamp", (322, 0, 908), 31 * s, 61 * s, 19, "alloy", 2)
        bolt((322, 61 * s, 909), s, 6)
        start, end = Vector((304, 215 * s, 1008)), Vector((257, 385 * s, 1017))
        axis = (end - start).normalized()
        cylinder("Grip", start + axis * 49, end, 16, "grip", 2)
        cylinder("Grip flange", start + axis * 44, start + axis * 51, 26, "rubber", 1)
        for i in range(15):
            p = start + axis * (57 + i * 7.8)
            cylinder("Grip rib", p, p + axis * 3, 17, "rubber", 0.65, 16)
        cylinder("Bar end", end - axis * 3, end + axis * 5, 17, "orange", 1.6)
        cylinder("Lever perch", start + axis * 12, start + axis * 40, 20, "steel", 2)
        p = start + axis * 25
        cylinder("Lever pivot", p, p + X * 43, 12, "steel", 2)
        q = Vector((321, 371 * s, 1013))
        tube(
            "Clutch lever" if s > 0 else "Brake lever",
            [p + X * 36, p + X * 62 + Y * 27 * s, (344, 337 * s, 1015), q],
            6,
            "alloy",
            17,
        )
        cylinder("Lever tip", q - Y * 8, q + Y * 8, 9, "chrome", 5)
    tube(
        "Clutch cable",
        [(340, 234, 1009), (343, 107, 954), (307, -55, 770), (260, -84, 620), (14, -111, 432)],
        3,
        "grip",
        62,
    )


def main():
    reset_scene()
    build_materials()
    build_frame()
    build_wheels()
    build_engine()
    build_bodywork()
    build_controls()
    bpy.context.view_layer.update()
    # В режиме Solid показываем цвета материалов даже без студийного HDRI.
    if bpy.context.screen:
        for area in bpy.context.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.shading.color_type = "MATERIAL"
    print("Pitbike —", len(bpy.data.collections["Pitbike"].objects), "objects")


if __name__ == "__main__":
    main()

# ЗАПУСК (Blender 4.0+)
# Сохраните свою работу! Скрипт удаляет объекты текущей сцены.
# Откройте новый файл → Scripting → Text Editor → Open → pitbike.py → Run Script
# (Alt+P). В 3D View нажмите Home для обзора и Z → Material Preview для материалов.
# Для сохранения редактируемой модели используйте File → Save As (.blend).
#
# ЭКСПОРТ
# В Outliner щёлкните правой кнопкой по Pitbike → Select Objects.
# File → Export → glTF 2.0 → glTF Binary (.glb), Selected Objects, Apply Modifiers.
# Для FBX выберите File → Export → FBX (.fbx), Selected Objects, Object Types
# → Mesh, Geometry → Apply Modifiers. Подтвердите экспорт.
# Модификаторы надо вычислить при экспорте, иначе пропадут копии Array.
# Процедурный микрорельеф винила для сторонних программ запекают в normal map.
