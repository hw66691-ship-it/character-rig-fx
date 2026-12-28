"""Sculpt a small fox duelist and write a neutral, unrigged Blender scene.

Run with Blender, e.g.
    blender -b --factory-startup --python-exit-code 1 \
        --python scripts/sculpt_ember.py -- --out build

The mesh and rig plan share the same landmarks, in metres. Forward is -Y.
Small fittings are joined by *binding*, not by colour. A mesh may have one
or several material slots, but its whole palette lives in a single exportable
vertex colour layer. No fonts, images, importers or background files are used.
"""
import argparse
import json
import math
import sys
from functools import lru_cache
from math import cos, sin, pi, tau
from pathlib import Path

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree


X, Y, Z = (Vector(v) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
V = Vector
ORIGIN = V((0, 0, 0))

# Both sides share dimensions. +X is the character's left.
SIDES = ((1, ".L"), (-1, ".R"))
GRIP = V((-.586, -.080, .619))
GUARD = V((-.662, -.195, .649))
POINT = V((-1.148, -.931, .815))

TAIL = [
    (0, .118, .682), (.052, .237, .636), (.153, .329, .542),
    (.243, .391, .431), (.298, .383, .309), (.307, .332, .193),
]
SCARF = [
    (0, .130, 1.024), (0, .156, .941),
    (0, .163, .841), (0, .186, .745),
]


def landmarks():
    """Parent-first joint plan. These are guides, never Blender armatures."""
    bones, ends = [], {}

    def bone(name, parent, head, tail, radius=None):
        data = dict(name=name, parent=parent, head=list(head), tail=list(tail))
        if radius is None:
            data["deform"] = False
        else:
            data["radius"] = radius
        assert name not in ends and (not parent or parent in ends)
        ends[name] = tail
        bones.append(data)

    def extend(name, parent, tail, radius):
        bone(name, parent, ends[parent], tail, radius)

    bone("root", None, (0, 0, 0), (0, 0, .15))
    bone("pelvis", "root", (0, 0, .625), (0, 0, .734), .128)
    extend("spine", "pelvis", (0, 0, .869), .117)
    extend("chest", "spine", (0, 0, 1.012), .151)
    extend("neck", "chest", (0, -.012, 1.106), .077)
    extend("head", "neck", (0, -.012, 1.437), .185)
    # Use the puffy knee and cuff radius at the actual bend. Measuring only
    # the narrow ankle or wrist concentrates the stretch into a single loop.
    for s, side in SIDES:
        bone("thigh" + side, "pelvis", (.103*s, 0, .643),
             (.127*s, -.036, .373), .102)
        extend("shin" + side, "thigh" + side, (.148*s, 0, .116), .097)
        extend("foot" + side, "shin" + side, (.165*s, -.167, .063), .066)
        bone("clavicle" + side, "chest", (.037*s, 0, .994),
             (.194*s, 0, .991), .061)
        extend("upper_arm" + side, "clavicle" + side,
               (.372*s, -.018, .817), .064)
        extend("forearm" + side, "upper_arm" + side,
               (.539*s, -.065, .665), .062)
        extend("hand" + side, "forearm" + side, (.617*s, -.090, .591), .054)
        bone("ear" + side, "head", (.136*s, .019, 1.296),
             (.210*s, .044, 1.587), .051)
    for i, (a, b) in enumerate(zip(TAIL, TAIL[1:])):
        bone(f"tail.{i + 1:02}", f"tail.{i:02}" if i else "pelvis",
             a, b, [.064, .099, .126, .113, .076][i])
    for i, (a, b) in enumerate(zip(SCARF, SCARF[1:])):
        bone(f"scarf.{i + 1:02}", f"scarf.{i:02}" if i else "chest",
             a, b, .041)
    for name, anchor in (("blade_base", GUARD), ("blade_tip", POINT)):
        bone(name, "hand.R", anchor, anchor + .052*Z)
    return bones


# Material handling -----------------------------------------------------------
# Values are sRGB swatches. The Blender attribute stores them as normalized
# bytes and the shading node makes the sRGB to linear conversion for us.
@lru_cache(None)
def rgb(colour):
    if isinstance(colour, tuple):
        return colour
    return tuple(int(colour[i:i + 2], 16)/255 for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(i + (j - i)*t for i, j in zip(rgb(a), rgb(b)))


def shade(colour, factor):
    return tuple(min(1., max(0., v*factor)) for v in rgb(colour))


def pigment(name, roughness, metallic=0., emission=0.):
    mat = bpy.data.materials.new(name)
    if not mat.node_tree:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    attr = mat.node_tree.nodes.new("ShaderNodeVertexColor")
    attr.layer_name = "Palette"
    attr.location = (-455, 280)
    mat.node_tree.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    if emission:
        bsdf.inputs["Emission Strength"].default_value = emission
        # glTF has no emissive vertex colour channel. A literal warm
        # emissive tint avoids a white offset over the entire exported blade.
        bsdf.inputs["Emission Color"].default_value = (1., .127, .008, 1.)
    return mat


def materials():
    global FUR, SILK, HIDE, GOLD, EYE, FIRE
    FUR = pigment("01 • Fur", .81)
    SILK = pigment("02 • Woven silk", .78)
    HIDE = pigment("03 • Lacquered hide", .51)
    GOLD = pigment("04 • Brushed metal", .31, .57)
    EYE = pigment("05 • Glass", .24, .015)
    FIRE = pigment("06 • Hot enamel", .285, .29, .19)


class Part:
    """A small mesh assembler. Each result is a named, skinnable part."""
    bindings = {}
    collections = {}

    def __init__(self, name, group, *bones):
        self.name = name
        self.group = group
        self.bones = list(bones)
        self.verts, self.paint, self.faces, self.slots = [], [], [], []
        self.mats = []

    def vert(self, pos, colour):
        self.verts.append(tuple(pos))
        self.paint.append(rgb(colour))
        return len(self.verts) - 1

    def face(self, corners, material):
        if material not in self.mats:
            self.mats.append(material)
        self.faces.append(tuple(corners))
        self.slots.append(self.mats.index(material))

    def wrap(self, rings, mat):
        """Join cyclic cross-sections. Poles use one vertex, never tiny fans
        of coincident points. The two poles may also be filled flat."""
        for a, b in zip(rings, rings[1:]):
            count = max(len(a), len(b))
            for i in range(count):
                j = (i + 1) % count
                if len(a) == 1:
                    self.face((a[0], b[j], b[i]), mat)
                elif len(b) == 1:
                    self.face((a[i], a[j], b[0]), mat)
                else:
                    self.face((a[i], a[j], b[j], b[i]), mat)
        if len(rings[0]) > 1:
            self.face(reversed(rings[0]), mat)
        if len(rings[-1]) > 1:
            self.face(rings[-1], mat)

    def finish(self):
        assert self.bones and self.faces
        mesh = bpy.data.meshes.new(self.name)
        mesh.from_pydata(self.verts, [], self.faces)
        for mat in self.mats:
            mesh.materials.append(mat)
        mesh.polygons.foreach_set("material_index", self.slots)
        palette = mesh.color_attributes.new("Palette", "BYTE_COLOR", "POINT")
        for attr, col in zip(palette.data, self.paint):
            attr.color_srgb = (*col, 1.)
        mesh.color_attributes.active_color = palette
        # Mirrored ears, cuffs and boots use the same templates. Recalculate
        # winding per closed island after mirroring, before generating normals.
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        for face in bm.faces:
            face.smooth = len(face.verts) <= 4
        assert all(edge.is_manifold for edge in bm.edges), self.name
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
        if self.group not in Part.collections:
            group = bpy.data.collections.new(self.group)
            bpy.context.scene.collection.children.link(group)
            Part.collections[self.group] = group
        obj = bpy.data.objects.new(self.name, mesh)
        Part.collections[self.group].objects.link(obj)
        Part.bindings[obj.name] = self.bones
        return obj


# Surface tools --------------------------------------------------------------
def unit(vector):
    v = V(vector)
    if v.length_squared < 1e-12:
        raise ValueError("Zero-length modelling axis")
    return v.normalized()


def spow(x, power):
    return math.copysign(abs(x)**power, x)


def satin(a, b, count=2):
    """Bezier-like edge loop density. The end is included exactly once."""
    return [a + (b-a)*i/count for i in range(count + 1)]


def resolve(tint, *args):
    return tint(*args) if callable(tint) else tint


def lathe(part, sections, tint, mat, n=16, power=1, warp=None):
    """A stack of horizontal support rings, from sole to heel or hem to neck.
    Each row contains (x, y, z, half_width, half_depth). A warp can pull each
    individual sample toward an anatomical or decorative landmark."""
    rings = []
    for i, row in enumerate(sections):
        x, y, z, w, h = row
        ring = []
        for j in range(1 if not w and not h else n):
            a = tau*j/n
            u, v = spow(cos(a), power), spow(sin(a), power)
            p = V((x + u*w, y + v*h, z))
            if warp:
                p = warp(p, i, a)
            ring.append(part.vert(p, resolve(tint, i, a)))
        rings.append(ring)
    part.wrap(rings, mat)


def along(part, rows, tint, mat, n=12, ref=Y, power=1, warp=None, twist=0.):
    """Sweep elliptical profiles along a spine. Transport the previous frame
    instead of resetting it at each segment. Adjacent sections keep the same
    vertex order when a tail curls or a blade travels through a vertical arc.
    Rows are (centre, radius on reference axis, radius on cross axis).
    """
    pts = [V(row[0]) for row in rows]
    rings = []
    u = ref
    for i, (p, w, h) in enumerate(rows):
        t = unit(pts[min(len(pts)-1, i+1)]-pts[max(0, i-1)])
        u = u - t.dot(u)*t
        if u.length < 1e-5:
            u = t.cross(X if abs(t.x) < .8 else Z)
        u.normalize()
        v = t.cross(u)
        phi = resolve(twist, i)
        axis = u*cos(phi) + v*sin(phi)
        side = v*cos(phi) - u*sin(phi)
        ring = []
        for j in range(1 if not w and not h else n):
            a = tau*j/n
            q = pts[i] + w*spow(cos(a), power)*axis + h*spow(sin(a), power)*side
            if warp:
                q = warp(q, i, a)
            ring.append(part.vert(q, resolve(tint, i, a)))
        rings.append(ring)
    part.wrap(rings, mat)


def cord(part, points, width, col, mat, n=7, ref=Z):
    radii = width if isinstance(width, (list, tuple)) else [width]*len(points)
    along(part, [(V(pt), r, r) for pt, r in zip(points, radii)], col, mat, n, ref)


def bead(part, pos, r, col, mat, n=10, ref=Y):
    """Small pearls, cabochons and rivet heads only."""
    a, b, c = (r, r, r) if isinstance(r, (int, float)) else r
    rows = [(V(pos)+c*ref*sin(t), a*cos(t), b*cos(t))
            for t in satin(-pi/2, pi/2, max(4, n//2))]
    rows[0] = (rows[0][0], 0, 0)
    rows[-1] = (rows[-1][0], 0, 0)
    along(part, rows, col, mat, n, X)


def relief(part, border, center, normal, depth, colour, mat, *, rim=None, steps=None):
    """Convex illustrated face plates, raised embroidery and embossed inlays.
    Coordinates are world positions, so a rim can follow a curved surface."""
    normal = unit(normal)
    center = V(center)
    rings = []
    if steps is None:
        steps = [(.84, -.21), (1., .05), (.97, .41), (.76, .76), (0, 1)]
    for i, (scale, lift) in enumerate(steps):
        ring = []
        row = border if scale else [center]
        for j, pt in enumerate(row):
            p = center.lerp(V(pt), scale) + normal*depth*lift
            tint = rim if rim and i in (0, 1) else colour
            ring.append(part.vert(p, resolve(tint, i, j)))
        rings.append(ring)
    part.wrap(rings, mat)


def band(part, p, q, start, end, r, col, mat, height=1., ref=Y, n=16, power=.89):
    """Rolled metal edge or stitched cuff around a limb."""
    u = end - start
    rows = []
    for t, factor in ((0, .945), (.16, 1), (.80, 1), (1, .946)):
        w = r*factor
        rows.append((p.lerp(q, start+t*u), w, w*height))
    along(part, rows, col, mat, n, ref, power)


def disc(part, center, normal, radius, depth, col, mat, n=16):
    t = unit(normal)
    rows = [(V(center)+depth*offset*t, radius*r, radius*r)
            for offset, r in ((-.44, .92), (-.20, 1.), (.46, 1.), (.70, .91))]
    along(part, rows, col, mat, n, Z)


def bezier(points, n=15):
    """Cubic Bezier curve for piping, stitching and calligraphic shapes."""
    a, b, c, d = map(V, points)
    return [(1-u)**3*a + 3*u*(1-u)**2*b + 3*u*u*(1-u)*c + u**3*d
            for u in satin(0, 1, n)]


def curl(part, points, w, col, mat, n=6, sections=10, root=.18, end=.06):
    pts = bezier(points, sections)
    thickness = [w*(sin(pi*t)**.68 + root*(1-t) + end*t)
                 for t in satin(0., 1., sections)]
    cord(part, pts, thickness, col, mat, n)


def lock(part, control, width, depth, col, mat, ref=Y, n=10, count=7):
    """Flattened, pointed locks. Radius falls rapidly near the bent tip."""
    pts = bezier(control, count)
    rows = []
    for i, p in enumerate(pts):
        t = i/count
        size = (.63+.52*sin(pi*t**.67))*(1-t*t)**.8*min(1., t*7.)
        rows.append((p, depth*size, width*size))
    def dye(i, a):
        v = i/count
        tone = resolve(col, v)
        return shade(tone, .88 + .12*v - .068*cos(a) + .024*sin(6*a+2.7*v))
    along(part, rows, dye, mat, n, ref, power=.91)


# Character palette ---------------------------------------------------------
RUSSET = "9d321e"
RED = "c34a2a"
AUBURN = "71221b"
SHADOW = "501a1c"
COAL = "211721"
CREAM = "ffe4bb"
VANILLA = "ffedcf"
AMBER = "efa746"
SUN = "ffd67b"
BRONZE = "a8552c"
JADE = "2b636a"
AQUA = "3f8283"
DEEP = "163741"
INDIGO = "30314d"
NIGHT = "191b31"
THREAD = "424560"
BARK = "432c32"
BROWN = "653c35"
PLUM = "271c2a"


def strand(s, coords):
    """Mirror a list of (horizontal, depth, height) landmarks."""
    return [(s*x, y, z) for x, y, z in coords]


# Forehead, eye sockets and muzzle -----------------------------------------
# z, width, front/back radius, centre y. The extra rows at the eyes avoid
# intersecting the sloped lids when the camera looks up past the muzzle.
SKULL = [
    (1.051, .024, .042, -.098), (1.064, .077, .104, -.053),
    (1.089, .117, .135, -.031), (1.113, .153, .154, -.021),
    (1.128, .168, .163, -.018), (1.142, .174, .166, -.013),
    (1.160, .174, .168, -.008), (1.190, .173, .168, -.006),
    (1.219, .169, .164, -.001), (1.248, .162, .159, .008),
    (1.283, .153, .149, .016), (1.310, .141, .132, .022),
    (1.342, .118, .103, .026), (1.371, .066, .064, .024),
    (1.382, .013, .014, .023),
]


def face():
    skull = Part("Vulpine profile", "01  Head", "head")

    # The nose bridge, lip and chin are part of the same loft. Pull the
    # central vertices forward to form a distinct muzzle in profile without
    # a seam where it enters the cheeks. The border of the blaze curves up
    # under each eye. Concentrate the loops where the smile will sit.
    thrust = (.029, .041, .058, .053, .046, .034, .014, .004)
    def cheek(p, i, a):
        x = abs(p.x)
        if a > pi and i < len(thrust):
            p.y -= thrust[i]*math.exp(-(x/.077)**2)*(-sin(a))**.55
            if 3 <= i <= 6:
                ridge = .012*math.exp(-((x-.115)/.045)**2)
                p.z += (ridge-.009*math.exp(-(x/.035)**2))*(1-.28*abs(i-4))
        return p

    colours = ["daa477", "f7cf9e", CREAM, VANILLA, CREAM,
               "cc5630", "ba3e22", "ad381e", RED, RED,
               "a93c26", "9d311b", AUBURN, SHADOW, SHADOW]
    lathe(skull, [(0, y, z, w, h) for z, w, h, y in SKULL],
          lambda i, a: shade(colours[i], .91-.09*sin(a)), FUR, 52, .96, cheek)
    # Two fan-shaped layers on each cheek frame the white blaze.
    for s, side in SIDES:
        for points, width, depth, tint in [
            ([(.099, .01, 1.221), (.159, -.015, 1.185),
              (.170, -.012, 1.157), (.210, -.008, 1.179)], .035, .056, RED),
            ([(.084, -.023, 1.144), (.143, -.053, 1.150),
              (.171, -.066, 1.114), (.217, -.067, 1.131)], .032, .067, VANILLA),
            ([(.113, -.025, 1.125), (.161, -.033, 1.126),
              (.167, -.064, 1.111), (.180, -.071, 1.082)], .024, .055, CREAM),
            ([(.105, .010, 1.111), (.115, .033, 1.108),
              (.124, .040, 1.083), (.130, .032, 1.072)], .021, .046, "efbf91"),
        ]:
            lock(skull, strand(s, points), width, depth, tint, FUR)
    skull.finish()
    # Project detail onto the finished surface. A stack of independent flat
    # eye shapes would separate in profile, especially at the outer corner.
    skin = BVHTree.FromPolygons(skull.verts, skull.faces)

    def surface(x, z, offset=0.):
        q = skin.ray_cast(V((x, -1, z)), Y)[0]
        if q is None:
            raise ValueError(f"Face detail missed the skin at {(x, z)}")
        return q - Y*offset

    nose = Part("Nose and smile", "01  Head", "head")
    rows = [
        (0, -.222, 1.111, .003, .004), (0, -.226, 1.116, .008, .007),
        (0, -.229, 1.125, .018, .010), (0, -.228, 1.131, .020, .012),
        (0, -.225, 1.136, .017, .009), (0, -.224, 1.138, .010, .006),
    ]
    rows = [(x, y+.005, z, w, h) for x, y, z, w, h in rows]
    lathe(nose, rows, lambda i, _: mix("190f17", "453036", i/6), HIDE, 14, .77)
    for s, _ in SIDES:
        curve = bezier([(0, 0, 1.094), (.011*s, 0, 1.088),
                        (.033*s, 0, 1.087), (.055*s, 0, 1.109)], 15)
        line = [surface(q.x, q.z, .00062) for q in curve]
        cord(nose, line, [.00126*(1.0-.86*(i/15)**6) for i in range(16)],
             "562d28", FUR, ref=Z)
    cord(nose, [surface(0, z, .00033) for z in (1.114, 1.109, 1.102, 1.094)],
         [.00096, .0007, .00065, .00084], BARK, FUR, ref=X)
    nose.finish()

    for s, side in SIDES:
        eye = Part("Amberlight eye" + side, "01  Head", "head")

        def patch(xz, centre, offset, col, rim=None, mat=EYE):
            layers = []
            for i, (r, lip) in enumerate([(.91, -.0025), (1., 0),
                                          (.93, .00055), (.57, .00084), (0, .001)]):
                ring = []
                for j, (x, z) in enumerate(xz if r else [centre]):
                    x = centre[0] + (x-centre[0])*r
                    z = centre[1] + (z-centre[1])*r
                    v = surface(s*x, z, offset*.42 + lip + (.00065 if offset < .006 else 0))
                    shade = rim if rim and i < 2 else resolve(col, i, j)
                    ring.append(eye.vert(v, shade))
                layers.append(ring)
            eye.wrap(layers, mat)

        # Deep lash line, flared corners and angled upper lids.
        patch([(.031, 1.155), (.028, 1.181), (.035, 1.199),
               (.051, 1.214), (.079, 1.229), (.104, 1.231), (.123, 1.233),
               (.113, 1.214), (.108, 1.190), (.098, 1.170),
               (.081, 1.157), (.061, 1.153), (.044, 1.153)],
              (.067, 1.189), .005, COAL, mat=FUR)
        curl(eye, [surface(s*x, z, .00268) for x, z in (
            (.089, 1.224), (.108, 1.228), (.117, 1.221), (.127, 1.238))],
            .00445, COAL, FUR)
        patch([(.033, 1.157), (.032, 1.177), (.038, 1.193),
               (.055, 1.207), (.076, 1.217), (.094, 1.219),
               (.104, 1.215), (.103, 1.192), (.093, 1.174),
               (.081, 1.163), (.061, 1.156), (.046, 1.155)],
              (.067, 1.188), .0095, "ffefd8", rim="d09675")

        def oval(cx, cz, rx, rz, top):
            return [(cx+rx*cos(a), min(cz+rz*sin(a), top+.54*rx*cos(a)))
                    for a in (tau*j/22 for j in range(22))]

        patch(oval(.060, 1.190, .0240, .0336, 1.208), (.060, 1.184),
              .0130, "103037")
        iris = oval(.060, 1.191, .0219, .0322, 1.207)

        def turquoise(row, j):
            q = iris[j][1] if row < 4 else 1.188
            return mix("073448", "4af7ee", max(0, min(1., (1.208-q)/.047)))
        patch(iris, (.060, 1.185), .0154, turquoise)
        patch(oval(.057, 1.193, .0130, .0224, 1.206), (.057, 1.188),
              .0181, "0b1723")
        for dx, dz, size in ((.052, 1.199, .00386), (.070, 1.175, .00173)):
            bead(eye, surface(s*dx, dz, .0085), size, "fffdf8", EYE)
        # Brows are real tapered volumes following the forehead.
        xz = [(.031, 1.224, .003), (.035, 1.224, .0095), (.049, 1.235, .0108),
              (.077, 1.255, .012), (.094, 1.262, .0105),
              (.107, 1.257, .0075), (.119, 1.245, 0)]
        along(eye, [(surface(s*x, z, .002), r*.63, r*.88) for x, z, r in xz],
              "2c1920", FUR, 9, Y, .77)
        eye.finish()


def ears():
    for s, side in SIDES:
        ear = Part("Tufted ear" + side, "01  Head", "ear" + side)
        # Curved, asymmetric spade with a recessed centre and a dark tip.
        rings = [
            (.126, .020, 1.215, .026, .031),
            (.139, .017, 1.241, .053, .052),
            (.150, .014, 1.275, .071, .061),
            (.157, .012, 1.332, .083, .063),
            (.163, .015, 1.396, .081, .059),
            (.172, .023, 1.452, .066, .049),
            (.192, .032, 1.519, .042, .036),
            (.208, .041, 1.566, .019, .020),
            (.217, .044, 1.604, 0, 0),
        ]
        def cup(q, i, a):
            t = max(0, -sin(a))
            q.y += .026*t**5*sin(pi*i/8)
            q.y += s*.12*(q.x-s*rings[i][0])
            if i == 6:
                q.z += .009*cos(7*a)
            return q

        def pelage(i, a):
            inner = sin(a) < -.62 and 1 < i < 6
            tip = i >= 6 or i == 5 and abs(cos(a)) > .905
            if tip:
                return mix(COAL, "3d2724", .36)
            return ("bd5639" if inner else "6f211d" if sin(a) < -.30 else RUSSET) if i in (3, 4, 5) else AUBURN
        lathe(ear, [(s*x, y, z, w, h) for x, y, z, w, h in rings],
              pelage, FUR, 24, .90, cup)

        for i, tip in enumerate([(.180, -.023, 1.514), (.217, -.032, 1.452),
                                 (.223, -.042, 1.363), (.195, -.049, 1.308)]):
            root = (.113, -.013, 1.267 + .008*i)
            a = (.120, -.080, 1.325+.003*i)
            b = (.167, -.055, tip[2]-.019)
            lock(ear, strand(s, [root, a, b, tip]), .028 if i < 2 else .022,
                 .025, lambda t: mix("edb57f", VANILLA, min(1, 1.57*t)), FUR)
        ear.finish()


def mane():
    hair = Part("Swept flame fringe", "01  Head", "head")

    def fore(curve, width, depth, hue=RED):
        lock(hair, curve, width, depth,
             lambda t: mix(AUBURN, hue, .39+.56*sin(pi*t**.91)),
             FUR, count=11, n=12)

    # The asymmetrical parting is a landmark. Keep the terminal locks clear
    # of both pupils, and leave a small opening between the two crown wisps.
    fore([(.048, -.093, 1.328), (-.018, -.124, 1.394),
          (-.072, -.130, 1.332), (-.122, -.120, 1.360)], .022, .032)
    fore([(.058, -.097, 1.338), (.027, -.087, 1.408),
          (-.039, -.102, 1.402), (-.022, -.046, 1.460)], .028, .039)
    fore([(.062, -.093, 1.327), (.086, -.104, 1.372),
          (.064, -.095, 1.389), (.041, -.088, 1.416)], .019, .026)
    fore([(.052, -.102, 1.327), (.089, -.127, 1.273),
          (.142, -.096, 1.283), (.171, -.090, 1.292)], .022, .029)
    fore([(.046, -.099, 1.329), (-.031, -.124, 1.361),
          (-.117, -.132, 1.334), (-.151, -.119, 1.296)], .036, .038)
    fore([(.048, -.133, 1.327), (-.058, -.178, 1.367),
          (-.126, -.163, 1.212), (-.212, -.103, 1.227)], .050, .046)
    fore([(.069, -.134, 1.326), (.008, -.186, 1.349),
          (-.038, -.219, 1.282), (-.004, -.205, 1.222)], .033, .034)
    fore([(.061, -.144, 1.333), (.084, -.192, 1.313),
          (.035, -.184, 1.281), (.034, -.180, 1.266)], .016, .020)
    hair.finish()

    # Interleaved nape tufts wrap all the way around the back. Each has a
    # separate tapered tip so the head remains recognisable from behind.
    nape = Part("Layered nape", "01  Head", "head")
    lock(nape, [(-.034, .011, 1.302), (.008, .052, 1.406),
                (.018, .125, 1.442), (.058, .158, 1.459)],
         .054, .038, lambda t: mix(AUBURN, RED, .72*t), FUR)
    for s, side in SIDES:
        for rows, w, thickness, tone in [
            ([(.096, .015, 1.309), (.164, .008, 1.239),
              (.152, -.025, 1.199), (.209, -.011, 1.202)], .042, .043, RUSSET),
            ([(.052, .106, 1.301), (.158, .159, 1.271),
              (.143, .128, 1.166), (.207, .098, 1.165)], .064, .052, "ab3522"),
            ([(.050, .110, 1.333), (.143, .150, 1.279),
              (.164, .141, 1.213), (.214, .088, 1.218)], .046, .047, RED),
            ([(.026, .135, 1.258), (.099, .176, 1.224),
              (.142, .135, 1.171), (.119, .120, 1.080)], .066, .056, "963322"),
            ([(.019, .114, 1.216), (.044, .153, 1.155),
              (.081, .123, 1.103), (.042, .088, 1.039)], .078, .056, RUSSET),
        ]:
            lock(nape, strand(s, rows), w, thickness,
                 lambda t: mix(AUBURN, tone, sin(t*pi)**.65), FUR)
    lock(nape, [(-.027, .110, 1.336), (.031, .165, 1.288),
                (.104, .197, 1.205), (.051, .215, 1.142)],
         .068, .046, lambda t: mix(RUSSET, RED, .61*sin(t*pi)), FUR, count=10)
    nape.finish()


# Folded surfaces -----------------------------------------------------------
def cloth(part, columns, rows, position, colour, inward, mat):
    """Double a rectangular grid, then weld its two layers around the edge.
    The thickness at each point is a short vector into the garment. Piping
    can reuse position(u, 1) exactly along the bottom edge.
    """
    grids = []
    for k in (0, 1):
        grid = []
        for i in range(rows+1):
            v = i/rows
            strip = []
            for j in range(columns+1):
                u = j/columns
                front = V(position(u, v))
                offset = V(resolve(inward, u, v))
                col = shade(resolve(colour, u, v), .68 if k else 1)
                strip.append(part.vert(front + k*offset, col))
            grid.append(strip)
            if i:
                for j in range(columns):
                    part.face((grid[i-1][j], grid[i-1][j+1],
                               strip[j+1], strip[j]), mat)
        grids.append(grid)
    a, b = grids
    for i in (0, rows):
        for j in range(columns):
            part.face((a[i][j], b[i][j], b[i][j+1], a[i][j+1]), mat)
    for j in (0, columns):
        for i in range(rows):
            part.face((a[i][j], b[i][j], b[i+1][j], a[i+1][j]), mat)


def torso():
    group = "02  Costume"
    neck = Part("Throat", group, "neck", "head")
    lathe(neck, [
        (0, 0, .955, .084, .083), (0, 0, .999, .078, .077),
        (0, -.010, 1.059, .069, .073), (0, -.010, 1.099, .081, .092),
        (0, -.010, 1.127, .102, .101)],
        lambda i, a: mix(RUSSET, CREAM, max(0., -sin(a))**3), FUR)
    neck.finish()

    jacket = Part("Indigo jacket", group, "pelvis", "spine", "chest")
    rows = [
        (.691, .151, .099), (.749, .137, .097), (.765, .135, .097),
        (.780, .145, .100), (.791, .143, .098), (.804, .134, .094),
        (.823, .144, .097), (.863, .155, .104), (.904, .167, .112),
        (.948, .175, .108), (.977, .196, .093), (1.002, .180, .082),
        (1.018, .130, .078), (1.027, .081, .068)]
    def surface(i, a):
        z, w, h = rows[i]
        gather = .004*sin(3*a+1.5) if 2 < i < 7 else 0
        return V((w*cos(a), h*sin(a), z + gather))
    lathe(jacket, [(0, 0, z, w, h) for z, w, h in rows],
          lambda i, a: mix(NIGHT, THREAD, .54 - .23*cos(2*a) + .098*sin(6*a)),
          SILK, 28, warp=lambda p, i, a: surface(i, a))

    # The front wraps right over left. Project each lapel onto the actual
    # pleated jacket instead of guessing its depth from the outer contour.
    shell = BVHTree.FromPolygons(jacket.verts, jacket.faces)
    def lapel(s, u, v):
        x = s*(.105-.196*v) + (.044*u-.022)
        z = .994 - .236*v
        p, *_ = shell.ray_cast((x, -.24, z), Y)
        return p - Y*(.003 + .002*s + .003*sin(pi*u))
    for s, side in SIDES:
        extent = .435 if s < 0 else 1
        def position(u, v):
            return lapel(s, u, v*extent)
        cloth(jacket, 4, 15, position, lambda u, v: mix(NIGHT, INDIGO, sin(pi*u)),
              Y*.008, SILK)
        hem = [position(.17 if s == 1 else .83, v) - .001*Y for v in satin(0, 1, 15)]
        along(jacket, [(p, .0023, .0048) for p in hem],
              lambda i, a: mix(BRONZE, SUN, abs(sin(a))), GOLD, 8)
    jacket.finish()

    # Two opposed wrapping panels create an opening over each thigh. A high
    # curved slit in the rear leaves room for the root of the tail.
    for s, side in SIDES:
        skirt = Part("Split coat" + side, group, "pelvis", "thigh" + side)
        def profile(u, v):
            a = -.18 + u*(pi + .277)
            zhem = .529 + .166*max(0., (1-u*2.5))**1.55 + .132*u**4.5
            if s < 0:
                zhem = .529 + .186*max(0., (1-u*2.0))**1.6 + .132*u**4.5 + .028*(1-u)*min(1., 7*u)
            z = .742*(1-v) + zhem*v
            t = max(0., (.742-z)/.213)
            w = .144 + .094*t**.81 + (.008*v if s < 0 else 0.)
            h = .103 + .049*sin(.595*pi*t) + (.011*v if s < 0 else 0.)
            ripple = .004*v*v*cos(a*8+s*.7)
            return V((s*(w+ripple)*sin(a), -(h+ripple)*cos(a) - t*.010, z))
        def shade_coat(u, v):
            return mix(NIGHT, THREAD, .62-.17*v+.13*sin(8*pi*u+v))
        def inward(u, v):
            p = profile(u, v)
            return -.009*unit((p.x, p.y, 0.))
        cloth(skirt, 28, 6, profile, shade_coat, inward, SILK)
        edge = [profile(u, 1)+inward(u, 1)*.20 for u in satin(0, 1, 28)]
        along(skirt, [(pos, .0083, .0046) for pos in edge],
              lambda i, a: mix(BRONZE, SUN, .64+.31*cos(a)), GOLD, 8, Z, .68)
        skirt.finish()

    belt = Part("Three strand belt", group, "pelvis")
    for z, half, w, h, colour in (
        (.746, .038, .154, .113, PLUM), (.746, .013, .159, .116, BROWN),
        (.765, .006, .160, .119, BARK), (.726, .006, .160, .119, BARK)):
        lathe(belt, [(0, 0, z+v*half, w*f, h*f) for v, f in
                     ((-1, .96), (-.81, 1.), (.81, 1.), (1, .96))],
              colour, HIDE, 26, .90)
    for s, _ in SIDES:
        q = V((s*.125, -.079, .746))
        along(belt, [(q+v*Z, .011*r, .015*r) for v, r in
                     ((-.032, .8), (-.027, 1), (.026, 1), (.033, .8))],
              BROWN, HIDE, 10, unit((s*.78, -.73, 0)), .62)
        bead(belt, q + V((s*.005, -.008, 0)), .0054, AMBER, GOLD, 8)
    center = V((0, -.126, .746))
    disc(belt, center+.007*Y, -Y, .029, .020, BRONZE, GOLD, 16)
    star = [center + (X*cos(i*pi/8)+Z*sin(i*pi/8))*r
            for i, r in enumerate((.057, .032, .051, .032)*4)]
    relief(belt, star, center, -Y, .012, SUN, GOLD, rim=BRONZE)
    disc(belt, center-.009*Y, -Y, .031, .009, AMBER, GOLD, 20)
    disc(belt, center-.016*Y, -Y, .025, .005, BROWN, GOLD, 18)
    bead(belt, center - .018*Y, (.022, .022, .009), "ffb445", GOLD, 16)
    belt.finish()


# Baggy trouser folds, ankle spats and leather boots ------------------------
def legs():
    for s, side in SIDES:
        group = "03  Leg" + side
        pants = Part("Spiral pleats" + side, group, "pelvis", "thigh" + side, "shin" + side)
        # z, stride, depth, width, thickness, pinch in metres, pleat angle
        pants_rings = [
            (.168, .144, -.005, .030, .034, .000, 0.),
            (.192, .144, -.005, .036, .041, .000, 0.),
            (.218, .143, -.008, .044, .052, .002, 0.),
            (.236, .141, -.009, .049, .055, .005, .03),
            (.248, .141, -.013, .062, .064, .008, .06),
            (.274, .142, -.014, .084, .077, .010, .16),
            (.315, .141, -.017, .101, .091, .010, .31),
            (.342, .137, -.020, .104, .095, .009, .48),
            (.378, .130, -.024, .101, .094, .009, .65),
            (.413, .123, -.024, .095, .090, .008, .79),
            (.479, .117, -.018, .089, .084, .009, .97),
            (.542, .110, -.008, .083, .081, .008, 1.03),
            (.608, .096,  .000, .089, .082, .004, 1.09),
            (.660, .084,  .000, .087, .085, .001, 1.1),
            (.695, .079,  .000, .073, .074, .000, 1.1)]
        # Extra support between knee stations keeps a smooth silhouette when
        # bent. The midpoint of a uniform cubic interpolant uses four rows.
        guides = pants_rings
        pants_rings = []
        for j, row in enumerate(guides):
            pants_rings.append(row)
            if 2 < j < 11:
                neighbors = zip(*guides[j-1:j+3])
                pants_rings.append(tuple((9*(b+c)-a-d)/16 for a,b,c,d in neighbors))
        def fold(i, a):
            # Gradual twist, with three broad folds and three narrower valleys.
            b = a + pi*.38 - pants_rings[i][6]
            return 1.05*cos(3*b) - .41*cos(6*b-.35) + .32*sin(4*b+.23)
        def shape(p, i, a):
            z, x, y, w, h, pinch, angle = pants_rings[i]
            back = max(0., sin(a))**1.6
            bend = math.exp(-((z-.305)/.073)**2)
            f = fold(i, a)*pinch*(1.-.75*back)
            return V((s*(x+(w+f)*cos(a)), y+(h+f-.009*back*bend)*sin(a), z+f*.65))
        lathe(pants, [(s*x, y, z, w, h) for z, x, y, w, h, _, _ in pants_rings],
              lambda i, a: mix(NIGHT, THREAD, .48 + .30*fold(i, a)),
              SILK, 26, warp=shape)
        pants.finish()

        ankle = V((s*.148, 0, 0))
        def boot_pt(x, y, z):
            return ankle + V((s*(x-.158*y), y+.158*x, z))

        boot = Part("Boot and sole" + side, group, "foot" + side)
        def boot_rings(rows):
            return [(0, y, z, width, depth)
                    for z, y, width, depth in rows]
        def turn(p, i, a):
            return boot_pt(*p)
        # Separate front sole and heel give the silhouette a small arch.
        for y, depth, w in ((-.107, .089, .067), (.016, .046, .055)):
            lathe(boot, boot_rings([(.000, y, w*.95, depth*.965),
                                    (.005, y, w, depth), (.019, y, w, depth),
                                    (.026, y, w*.963, depth*.965)]),
                  PLUM, HIDE, 20, power=.68, warp=turn)
        shoe_rows = [(.017, -.065, .061, .122), (.022, -.065, .067, .127),
                     (.039, -.067, .066, .125), (.053, -.060, .062, .119),
                     (.067, -.052, .059, .106), (.074, -.034, .055, .088),
                     (.093, -.012, .040, .054), (.098, -.004, .032, .040),
                     (.101, -.003, .024, .029)]
        lathe(boot, boot_rings(shoe_rows),
              lambda i, a: mix(PLUM, BARK, .60-.26*sin(a)), HIDE, 22, .78, turn)
        cord(boot, [boot_pt(0, y-h, z) for z, y, _, h in shoe_rows[1:6]],
             .00152, PLUM, HIDE, 5)
        cuff = Part("Spat and copper trim" + side, group, "shin" + side, "foot" + side)
        spats = [(.045, -.013, .056, .069), (.053, -.010, .058, .070),
                 (.069, -.008, .055, .067), (.096, -.006, .047, .061),
                 (.124, -.005, .041, .056), (.150, -.004, .043, .054),
                 (.173, -.004, .046, .055), (.188, -.004, .049, .057),
                 (.192, -.004, .047, .056)]
        def arch(a):
            # Trace the lower copper piping on the actual superellipse of the
            # shoe. The vamp slopes up toward the toe, so a flat loop clips.
            z = .047+.041*max(0., -sin(a))**2.1
            j = next(j for j, row in enumerate(shoe_rows) if row[0] >= z)
            p, q = shoe_rows[j-1], shoe_rows[j]
            u = (z-p[0])/(q[0]-p[0])
            _, y, w, h = (v + u*(t-v) for v, t in zip(p, q))
            lo, hi = 0., .134
            for _ in range(14):
                d = (lo+hi)/2
                if abs(d*cos(a)/w)**(2/.78) + abs((d*sin(a)-y)/h)**(2/.78) < 1.:
                    lo = d
                else:
                    hi = d
            return boot_pt((hi+.002)*cos(a), (hi+.002)*sin(a), z)

        def spat_shape(p, i, a):
            z, y, w, h = spats[i]
            z -= .005*max(0., -sin(a))*max(0., i-6)
            if i < 2:
                rim = arch(a)
                if not i:
                    rim = rim.lerp(boot_pt(0, 0, .033), .108)
                return rim
            if i == 2:
                return arch(a).lerp(spat_shape(None, 3, a), .55)
            return boot_pt(w*cos(a), y+h*sin(a), z)
        def leather(i, a):
            return mix(PLUM, BARK, .46+.32*cos(2*a))
        # The vamp and back of the heel rotate with the foot. The flexible
        # upper gusset overlaps it at ankle height.
        lathe(boot, boot_rings(spats[:4]), leather, HIDE, 22, warp=spat_shape)
        gusset = [(.067, -.005, .030, .035), (.082, -.005, .043, .053),
                  (.097, -.005, .046, .060)] + spats[4:]
        lathe(cuff, boot_rings(gusset), leather, HIDE, 22, warp=turn)
        collar = Part("Copper collar" + side, group, "shin" + side)
        for j, piece in ((1, boot), (7, collar)):
            # The lower rail must pivot with the toe, the upper with the shin.
            edge = [spat_shape(None, j, a) for a in satin(0, tau, 22)]
            along(piece, [(p, .0067, .0044) for p in edge],
                  lambda i, a: mix(BRONZE, "ffac67", .5+.49*cos(a)),
                  GOLD, 7, Z, .78)
        edge = [spat_shape(None, j, -pi/2)-Y*.002 for j in (1, 2, 3)]
        cord(boot, edge, [.006, .005, .004], "cc753c", GOLD, 7)
        upper = [spat_shape(None, j, -pi/2)-Y*.002 for j in (3, 4, 5, 6, 7)]
        cord(cuff, upper, [.005, .004, .0045, .005, .007],
             "cc753c", GOLD, 7)
        # Support beneath the rigid collar hides the ankle seam in deep bends.
        lathe(collar, boot_rings([(.167, -.004, .041, .050),
                                  (.178, -.004, .047, .056),
                                  (.187, -.004, .048, .056),
                                  (.191, -.004, .045, .051)]), BARK, HIDE, 18,
              warp=turn)
        collar.finish()
        boot.finish()
        cuff.finish()


# Arms and hands -----------------------------------------------------------
def arms():
    for s, side in SIDES:
        group = "04  Arm" + side
        upper, lower = "upper_arm" + side, "forearm" + side
        shoulder = V((s*.194, 0, .991))
        elbow = V((s*.372, -.018, .817))
        wrist = V((s*.539, -.065, .665))
        arm = Part("Fox arm" + side, group, upper, lower)
        profile = [
            (-.16, .029), (-.11, .048), (0, .064), (.23, .064),
            (.49, .058), (.73, .052), (.87, .050), (.955, .052),
            (1.0, .053), (1.065, .054), (1.16, .052), (1.23, .047), (1.29, .028),
            (1.53, .027), (1.85, .026), (1.945, .029), (2.04, .024)]
        def place(t):
            return shoulder.lerp(elbow, t) if t < 1 else elbow.lerp(wrist, t-1)
        def colour(i, a):
            light = max(0., -s*sin(a+.18*s))
            patch = max(0., min(1., (profile[i][0]-.69)*4))
            red = mix(RUSSET, RED, .6-.24*cos(a))
            return mix(red, CREAM, min(1., light**1.7*patch*1.22))
        along(arm, [(place(t), w, w*1.09) for t, w in profile],
              colour, FUR, 16)
        arm.finish()

        cap = Part("Jade pauldron" + side, group, upper)
        along(cap, [(place(t), r, r) for t, r in
                    ((-.245, .018), (-.193, .045), (-.087, .068),
                     (.076, .072), (.239, .070))], BARK, HIDE, 16)
        # Lift the forward and rear edges and let the outward tips flare.
        pauldron = [(-.243, .022), (-.194, .055), (-.104, .073), (-.04, .082),
                    (.10, .085), (.20, .082), (.26, .080), (.29, .083)]
        t = unit(elbow-shoulder)
        def flare(q, i, a):
            spin = s*sin(a)
            lift = .029*(max(0., spin)**3) - .013*max(0., -spin)
            return q + t*lift*min(1., i/5)
        along(cap, [(place(v), r, r*1.11) for v, r in pauldron],
              lambda i, a: mix(DEEP, JADE, .26+.42*s*sin(a)-.29*cos(a)),
              HIDE, 22, warp=flare)
        crown = [(place(v), r, r*1.105) for v, r in
                 ((.212, .081), (.235, .086), (.294, .087), (.316, .080))]
        along(cap, crown, lambda i, a: (BRONZE, SUN, AMBER, BRONZE)[i],
              GOLD, 22, warp=lambda p, i, a: flare(p, 6, a))
        # A small clasp rivet catches the rim light in profile.
        stud = place(.095)-.083*Y
        disc(cap, stud, -Y, .011, .004, AMBER, GOLD, 10)
        bead(cap, stud-.003*Y, .0055, "ffcc64", GOLD, 8)
        cap.finish()

        vambrace = Part("Inlaid bracer" + side, group, lower)
        along(vambrace, [(place(1+t), r, r*1.05) for t, r in
                         ((.245, .056), (.309, .061), (.373, .056),
                          (.521, .050), (.762, .043), (.922, .041),
                          (.966, .040))],
              lambda i, a: mix(PLUM, BROWN, .41-.19*cos(a)), HIDE, 18)
        band(vambrace, elbow, wrist, .223, .305, .065, AMBER, GOLD, 1.05, n=20)
        band(vambrace, elbow, wrist, .305, .344, .060, BARK, HIDE, 1.05, n=20)
        band(vambrace, elbow, wrist, .865, .936, .048, AMBER, GOLD, 1.06, n=20)
        axis = unit(wrist-elbow)
        touch = unit(Y-axis.dot(Y)*axis)
        out = s*axis.cross(touch)
        def guard(u, v):
            a = (u-.5)*(3.86-.36*v)
            t = .322 + .571*v + .089*(1-v)*(abs(2*u-1)**1.6)
            r = .042 + .021*(1-v)**1.36
            return elbow.lerp(wrist, t) + r*(1.07*out*cos(a)+touch*sin(a))
        def inward(u, v):
            a = (u-.5)*(3.86-.36*v)
            return -.008*(out*cos(a)+touch*sin(a))
        cloth(vambrace, 12, 6, guard, lambda u, v: mix(DEEP, JADE, .22+.60*sin(pi*u)),
              inward, HIDE)
        cord(vambrace, [guard(u, 0) for u in satin(0, 1, 12)], .004, SUN, GOLD)
        vambrace.finish()

        glove = Part("Gauntlet" + side, group, "hand" + side)
        if s == 1:
            open_glove(glove, wrist, axis, out, touch)
        else:
            sword_glove(glove, wrist)
        glove.finish()


def digit(part, points, radius):
    samples = bezier(points, 8)
    size = (1.01, 1., .97, .94, .95, .90, .83, .57, 0)
    along(part, [(p, radius*f, radius*f*.94) for p, f in zip(samples, size)],
          lambda i, a: mix(BARK, "884734", .42+.27*sin(a)+.055*sin(i)),
          HIDE, 9, Y, .84)


def open_glove(part, wrist, axis, out, touch):
    """Relaxed left hand. Three separated fingers curl inward at the tips."""
    def local(t, y=0, z=0):
        return wrist+axis*t+touch*y+out*z
    rows = [(local(t, 0, h), d, w) for t, h, d, w in
            ((-.027, 0, .037, .037), (0, 0, .040, .039),
             (.041, 0, .050, .039), (.073, -.006, .053, .037),
             (.084, -.009, .048, .032))]
    along(part, rows, BARK, HIDE, 16, touch, .79)
    for i in range(-1, 2):
        a = i*.033
        reach = .169-.014*abs(i)
        digit(part, [local(.062, a, -.002), local(.109, a*1.1),
                     local(reach, a*1.14, -.024), local(reach, a*.95, -.046)], .019)
    digit(part, [local(.023, -.023, -.005), local(.054, -.042, -.032),
                 local(.054, -.059, -.055), local(.092, -.058, -.069)], .022)


def sword_glove(part, wrist):
    """Wrap fingers *around* the weapon axis. Palm thickness and horizontal
    offsets are specified in handle space, so changing blade length is safe."""
    shaft = unit(GUARD-GRIP)
    cross = unit(Z-shaft.dot(Z)*shaft)
    side = shaft.cross(cross)
    def local(t, u, v):
        return GRIP+shaft*t+side*u+cross*v
    along(part, [(wrist + V((.019, .005, .017)), .036, .035),
                 (wrist + V((.009, .002, .008)), .043, .041), (wrist, .045, .043),
                 (local(0, -.017, .014), .057, .046),
                 (local(0, -.026, -.017), .054, .037),
                 (local(0, -.021, -.033), .049, .028),
                 (local(0, -.020, -.041), .040, .019),
                 (local(0, -.019, -.046), .029, .010)],
          BARK, HIDE, 14, shaft, .74)
    for i in range(-1, 2):
        a = i*.034
        digit(part, [local(a, -.015, -.031), local(a, .039, -.059),
                     local(a-.003, .054, -.006), local(a-.005, .021, .013)], .020)
    digit(part, [local(.021, -.031, .026), local(.066, -.022, .036),
                 local(.062, .034, .029), local(.015, .043, -.005)], .022)


# Tail and wind scarf ------------------------------------------------------
def tail():
    brush = Part("One swept brush", "05  Tail",
                 *(f"tail.{i:02}" for i in range(1, len(TAIL))))
    path = [
        ((0., .077, .678), .043), (TAIL[0], .053),
        ((.016, .169, .670), .068), (TAIL[1], .088),
        ((.098, .288, .593), .105), (TAIL[2], .115),
        ((.184, .360, .504), .119), ((.214, .375, .473), .122),
        ((.219, .377, .468), .122), (TAIL[3], .121),
        ((.275, .393, .371), .116), (TAIL[4], .092),
        ((.313, .364, .268), .064), ((.315, .348, .220), .029),
        (TAIL[5], 0)]
    def flame(p, i, a):
        # Break the cream tip into flame shapes by pulling the two colour
        # transition rings along the guide. The tail stays one closed mesh.
        ripple = .020*sin(7*a+.48) - .011*cos(3*a)
        blend = min(1., max(0., 1.33-abs(i-7.5)*.58))
        return p + V((.52, .23, -.84))*ripple*blend
    def dye(i, a):
        if i < 8:
            return mix(AUBURN, RED, min(1., .12*i+.14*cos(a)))
        return mix("d89265", CREAM, .72+.24*sin(i*.52+a))
    along(brush, [(V(p), r, r*1.03) for p, r in path], dye, FUR, 26,
          X, .96, flame)
    # Controlled flyaways at each change in curvature make a clean silhouette.
    feathers = [
        ([(.031, .245, .647), (.061, .306, .709), (.133, .377, .647),
          (.166, .411, .649)], .035, .027, RUSSET),
        ([(.11, .288, .601), (.208, .325, .649), (.278, .382, .593),
          (.336, .371, .527)], .039, .040, RED),
        ([(.104, .373, .561), (.147, .451, .594), (.205, .496, .541),
          (.217, .504, .475)], .045, .041, RUSSET),
        ([(.238, .439, .403), (.296, .510, .375), (.304, .499, .281),
          (.328, .451, .243)], .046, .037, CREAM),
        ([(.323, .364, .443), (.410, .364, .432), (.408, .365, .297),
          (.408, .333, .277)], .039, .032, VANILLA),
        ([(.187, .359, .405), (.131, .355, .351), (.178, .341, .296),
          (.207, .329, .261)], .036, .029, CREAM)]
    for pts, width, depth, colour in feathers:
        lock(brush, pts, width, depth, colour, FUR, Y, count=8)
    brush.finish()


def scarf():
    group = "02  Costume"
    collar = Part("Twisted scarf", group, "chest", "neck")
    for tier in (0, 1):
        z = .996 + tier*.042
        wraps = [(-.033, .085), (-.026, .126), (-.015, .147), (.005, .150),
                 (.022, .142), (.035, .121), (.038, .087), (.029, .063)]
        def fold(p, i, a):
            v = max(0., -sin(a))
            p.z += .014*cos(2*a+(.70 if tier == 1 else -.75)) - .024*v**6
            p.z += .017*max(0., sin(a))
            p.y -= .021*v
            return p
        def dye(i, a):
            return mix(DEEP, AQUA, .18 + .49*sin(.47*i) - .13*cos(3*a+.2*tier))
        lathe(collar, [(0, 0, z+dz, r*(1.-.062*tier), r*.91) for dz, r in wraps],
              dye, SILK, 32, .95, fold)
    collar.finish()

    silk = Part("Twin scarf ends", group, "scarf.01", "scarf.02", "scarf.03")
    for s, _ in SIDES:
        def position(u, v):
            x = s*(.026+.039*v + (u-.5)*(.050+.040*v))
            y = .121 + .055*sin(v*2.3)+.022*v*v - .006*cos(2*pi*u+v*2.2)
            z = 1.035 - .272*v + .056*v**4*abs(2*u-1) - s*.009*v
            return V((x, y, z))
        cloth(silk, 8, 10, position, lambda u, v: mix(DEEP, JADE,
              .68-.26*cos(2*pi*u+v*2.2)), -Y*.011, SILK)
        cloth(silk, 8, 2, lambda u, v: position(u, .948+.052*v) + Y*.002,
              lambda u, v: mix(AMBER, SUN, 1.-v), -Y*.004, GOLD)
        cord(silk, [position(u, 1)-Y*.003 for u in satin(0, 1, 8)],
             .0049, AMBER, GOLD, 6)
    silk.finish()


# Curved single-edge sword --------------------------------------------------
# Each row is the fraction along the line between markers, the distance of
# the blunt spine, the sharpened edge and the ridge thickness in metres. The
# middle third stays within 20 mm of the action's collision markers.
TEMPER = [
    (.000, -.055, .039, .017), (.034, -.052, .030, .017),
    (.092, -.057, .016, .016), (.174, -.063, .005, .016),
    (.247, -.065, .002, .015), (.312, -.074, .003, .015),
    (.354, -.080, .006, .015), (.379, -.090, .008, .014),
    (.385, -.111, .009, .014), (.397, -.124, .011, .014),
    (.439, -.125, .012, .014), (.469, -.117, .014, .014),
    (.526, -.098, .016, .014), (.535, -.093, .016, .014),
    (.539, -.071, .016, .013), (.553, -.055, .017, .012),
    (.579, -.048, .018, .012), (.613, -.049, .021, .012),
    (.637, -.061, .024, .012), (.647, -.077, .025, .012),
    (.649, -.106, .025, .012), (.666, -.100, .027, .012),
    (.715, -.070, .032, .012), (.769, -.055, .036, .011),
    (.821, -.041, .037, .009), (.863, -.032, .034, .008),
    (.911, -.023, .028, .006), (.953, -.015, .019, .004),
    (.983, -.007, .008, .002), (1., 0., 0., 0.)]


def sword():
    group = "06  Weapon"
    axis = unit(POINT-GUARD)
    up = unit(Z-axis.dot(Z)*axis)
    side = axis.cross(up)
    hilt = Part("Braided hilt and guard", group, "hand.R")
    shaft = unit(GUARD-GRIP)
    butt = GRIP-.127*shaft
    along(hilt, [(butt.lerp(GUARD, t), r, .94*r) for t, r in
                 ((0, .024), (.12, .027), (.47, .026), (.78, .026), (1, .030))],
          NIGHT, HIDE, 12, up, .80)
    # Real lacing; the turns can be inspected from either side of the hand.
    for s, _ in SIDES:
        spiral = []
        for t in satin(.04, .98, 56):
            a = s*t*4.6*pi
            spiral.append(butt.lerp(GUARD, t)+.026*(up*cos(a)+side*sin(a)))
        cord(hilt, spiral, .002, "354875", SILK, 5)
    band(hilt, butt, GUARD, .011, .064, .028, SUN, GOLD, ref=up, n=12)
    band(hilt, butt, GUARD, .814, .966, .030, AMBER, GOLD, ref=up, n=12)
    along(hilt, [(butt+shaft*v, r, r) for v, r in
                 ((-.075, 0.), (-.018, .043), (-.012, .043), (.006, .028))],
          lambda i, a: mix(BRONZE, SUN, .52+.34*sin(a)), GOLD, 8, up)
    for s, _ in SIDES:
        curve = [
            (GUARD + up*(s*v) + axis*(s*d), w, h) for v, d, w, h in (
                (.0, .0, .037, .023), (.046, .004, .035, .021),
                (.065, .010, .028, .020), (.077, .020, .020, .017),
                (.083, .031, .013, .013), (.083, .045, .007, .007),
                (.080, .056, 0., 0.))]
        along(hilt, curve, lambda i, a: mix(BRONZE, SUN, .59-.29*cos(2*a)),
              GOLD, 12, side, .73)
        jewel = GUARD + side*(s*.027)
        border = [jewel+.054*up, jewel+.059*axis, jewel-.054*up, jewel-.049*axis]
        relief(hilt, border, jewel, s*side, .018, SUN, GOLD, rim=BRONZE)
        bead(hilt, jewel+.018*s*side, (.012, .012, .007), "ed6033", FIRE, 10, side*s)
    hilt.finish()

    blade = Part("Flame temper", group, "hand.R")
    rings = []
    # A split bevel keeps the spine warm bronze and the thin edge incandescent.
    section = [
        (0., 0., "ffad38"), (.015, .63, "de6721"), (.045, .73, "8b271c"),
        (.28, .91, "a63717"), (.496, .99, "df5b2e"), (.51, 1., "ffba51"),
        (.522, .98, "ffdb75"), (.535, .94, "f56c21"), (.68, .76, "ff7826"),
        (.84, .46, "ffae35"), (.961, .15, "ffe081"), (1., 0., "fff3bd")]
    for t, low, high, width in TEMPER:
        origin = GUARD.lerp(POINT, t)
        if not width:
            rings.append([blade.vert(POINT, "fff7be")])
            continue
        ring = []
        for s, rows in ((1, section), (-1, section[-2:0:-1])):
            for u, ridge, tone in rows:
                v = low + (high-low)*u
                pos = origin + up*v + side*(s*width*ridge)
                ring.append(blade.vert(pos, mix(tone, "ffda5e", .32*t**3)))
        rings.append(ring)
    blade.wrap(rings, FIRE)
    blade.finish()


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Build directory")
    destination = parser.parse_args(argv).out.expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("ember.rig.json", "ember-static.blend"):
        path = destination/name
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"Choose a fresh output directory: {path}")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    Part.collections.clear()
    Part.bindings.clear()
    materials()
    for builder in (face, ears, mane, torso, legs, arms, tail, scarf, sword):
        builder()

    bones = landmarks()
    available = {bone["name"] for bone in bones if bone.get("deform", True)}
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    assert {obj.name for obj in meshes} == set(Part.bindings)
    for name, links in Part.bindings.items():
        assert set(links).issubset(available), name
    plan = {"schema": "rig-plan/1", "name": "Ember", "bones": bones,
            "bindings": Part.bindings}
    (destination/"ember.rig.json").write_text(json.dumps(
        plan, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")

    # Give the unlit modelling scene a colour preview on first open.
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                view = area.spaces.active
                view.shading.color_type = "VERTEX"
                view.region_3d.view_location = (-.105, 0., .80)
                view.region_3d.view_distance = 2.9
                view.region_3d.view_perspective = "ORTHO"
                view.region_3d.view_rotation = V((.26, 1., -.085)).to_track_quat("-Z", "Y")
    bpy.context.preferences.filepaths.save_version = 0
    result = bpy.ops.wm.save_as_mainfile(
        filepath=str(destination/"ember-static.blend"), compress=True)
    if "FINISHED" not in result:
        raise OSError("Could not write the Blender scene")
    count = sum(len(obj.data.vertices) for obj in meshes)
    print(f"Ember • {len(meshes)} meshes • {count} vertices • {len(bones)} joints")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
