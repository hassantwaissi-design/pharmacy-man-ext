"""
VANGUARD - an original armoured super-hero (AAA-style segmented armour): procedural Blender model + rig + animations.

Run:   python3 build_vanguard.py            (needs `pip install bpy`)
   or: blender -b -P build_vanguard.py

Outputs (next to this script, or in $OUT_DIR):
   vanguard.blend   - model, armature, 7 actions (Idle, Run, Jump, Shoot, Hit, Victory, Slide)
   vanguard.glb     - same, ready for game engines / web viewers

Conventions
   Character faces -Y, Z is up.  ".L" = character's left (+X), ".R" = character's right (-X).
   The pulse gauntlet is on the right arm.
   Pose angles are in degrees about WORLD axes (relative to the parent bone's frame):
     X-: swing limbs forward      X+: lean spine / nod head forward
   Legs are posed with a small two-bone IK solver so feet really stay on the floor.
"""
import bpy, bmesh, math, os
from math import radians as rad
from mathutils import Vector, Euler, Matrix

OUT = os.environ.get("OUT_DIR", os.path.dirname(os.path.abspath(__file__)))

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 24

# ----------------------------------------------------------------------------
# Materials (PBR)
# ----------------------------------------------------------------------------
def pbr(name, col, rough, metal, coat=0.0, em=0.0, bump=None, wear=False):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*col, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if coat:
        b.inputs["Coat Weight"].default_value = coat
        b.inputs["Coat Roughness"].default_value = 0.06
    if em:
        b.inputs["Emission Color"].default_value = (*col, 1)
        b.inputs["Emission Strength"].default_value = em
    if bump:   # procedural micro detail (hex weave for the under-suit, fine noise for metal)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        tex = nt.nodes.new("ShaderNodeTexVoronoi" if bump == "hex" else "ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = 160 if bump == "hex" else 400
        bn = nt.nodes.new("ShaderNodeBump")
        bn.inputs["Strength"].default_value = 0.35 if bump == "hex" else 0.08
        nt.links.new(tc.outputs["Object"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Distance" if bump == "hex" else "Fac"], bn.inputs["Height"])
        nt.links.new(bn.outputs["Normal"], b.inputs["Normal"])
    if wear:   # chipped paint on convex edges + scuffed roughness (Cycles)
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.52, 0.58
        mixc = nt.nodes.new("ShaderNodeMix"); mixc.data_type = "RGBA"
        mixc.inputs[6].default_value = (*col, 1)
        mixc.inputs[7].default_value = (0.55, 0.56, 0.58, 1)
        nt.links.new(geo.outputs["Pointiness"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], mixc.inputs["Factor"])
        nt.links.new(mixc.outputs[2], b.inputs["Base Color"])
        tc2 = nt.nodes.new("ShaderNodeTexCoord")
        nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 35
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = rough * 0.7, rough * 1.6
        nt.links.new(tc2.outputs["Object"], nz.inputs["Vector"])
        nt.links.new(nz.outputs["Fac"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], b.inputs["Roughness"])
    return m


MAT = {
    "graphite": pbr("V_Graphite", (0.012, 0.013, 0.016), 0.22, 0.9, coat=1.0, bump="noise", wear=True),
    "titanium": pbr("V_Titanium", (0.300, 0.310, 0.330), 0.30, 1.0, bump="noise", wear=True),
    "accent":   pbr("V_Accent",   (0.780, 0.230, 0.050), 0.28, 0.8, coat=0.6, wear=True),
    "vent":     pbr("V_Vent",     (1.000, 0.420, 0.060), 0.30, 0.0, em=10.0),
    "suit":     pbr("V_Suit",     (0.010, 0.011, 0.014), 0.55, 0.0, bump="hex"),
    "glow":     pbr("V_Glow",     (0.050, 0.750, 1.000), 0.30, 0.0, em=14.0),
    "visor":    pbr("V_Visor",    (0.150, 0.750, 1.000), 0.05, 0.0, coat=1.0, em=7.0),
}

# ----------------------------------------------------------------------------
# Armature
# ----------------------------------------------------------------------------
BONE_SPECS = [  # name, parent, head, tail   (left side defined with +X, mirrored for .R)
    ("root", None, (0, 0, 0), (0, 0, 0.20)),
    ("hips", "root", (0, 0, 0.95), (0, 0, 1.08)),
    ("spine", "hips", (0, 0, 1.08), (0, 0, 1.45)),
    ("neck", "spine", (0, 0, 1.45), (0, 0, 1.56)),
    ("head", "neck", (0, 0, 1.56), (0, 0, 1.95)),
]
SIDED = [
    ("upper_arm", "spine", (0.34, 0, 1.40), (0.34, 0, 1.12)),
    ("forearm", "upper_arm", (0.34, 0, 1.12), (0.34, 0, 0.82)),
    ("thigh", "hips", (0.11, 0, 0.95), (0.11, 0, 0.49)),
    ("shin", "thigh", (0.11, 0, 0.49), (0.11, 0, 0.09)),
    ("foot", "shin", (0.11, 0, 0.09), (0.11, -0.26, 0.05)),
]
for base, parent, h, t in SIDED:
    for suf, s in ((".L", 1), (".R", -1)):
        BONE_SPECS.append((base + suf, (parent + suf) if parent in {x[0] for x in SIDED} else parent,
                           (h[0] * s, h[1], h[2]), (t[0] * s, t[1], t[2])))
BONES = [b[0] for b in BONE_SPECS]

arm_data = bpy.data.armatures.new("VanguardRig")
arm_data.display_type = "OCTAHEDRAL"
arm = bpy.data.objects.new("VanguardRig", arm_data)
arm.show_in_front = True
scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
eb = arm_data.edit_bones
for name, parent, h, t in BONE_SPECS:
    e = eb.new(name)
    e.head, e.tail = Vector(h), Vector(t)
    if parent:
        e.parent = eb[parent]
        e.use_connect = False
bpy.ops.object.mode_set(mode="OBJECT")

# ----------------------------------------------------------------------------
# Geometry: everything is a "loft" - a smooth surface swept along an axis with a
# profile table (radius x/y + centre offset per station, super-ellipse section).
# Armour = partial lofts lifted off the body (gaps between plates = panel lines),
# given real thickness (Solidify), crisp edges (Bevel) and smoothing (Subsurf).
# ----------------------------------------------------------------------------
X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))
BONE_SEG = {n: (Vector(h), Vector(t)) for n, _, h, t in BONE_SPECS}


def sample(table, k):
    rows = [tuple(r) + (0.0,) * (5 - len(r)) for r in table]
    if rows[0][0] > rows[-1][0]:
        rows = rows[::-1]
    keys = [r[0] for r in rows]
    if k <= keys[0]:
        return rows[0][1:]
    if k >= keys[-1]:
        return rows[-1][1:]
    i = max(j for j in range(len(keys) - 1) if keys[j] <= k)
    u = (k - keys[i]) / (keys[i + 1] - keys[i])
    p0, p1, p2, p3 = (rows[max(i - 1, 0)][1:], rows[i][1:], rows[i + 1][1:], rows[min(i + 2, len(rows) - 1)][1:])
    return tuple(0.5 * (2 * b + (-a + c) * u + (2 * a - 5 * b + 4 * c - d) * u * u + (-a + 3 * b - 3 * c + d) * u ** 3)
                 for a, b, c, d in zip(p0, p1, p2, p3))


def vert(x=0.0, y=0.0):
    return lambda k: Vector((x, y, k))


def _se(v, n):
    return math.copysign(abs(v) ** (2.0 / n), v)


def _seg_dist(p, a, b):
    ab = b - a
    t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return (p - (a + ab * t)).length


def _weights(ob, verts, bones, blend):
    groups = {b: ob.vertex_groups.new(name=b) for b in bones}
    if not blend:
        groups[bones[0]].add(list(range(len(verts))), 1.0, "REPLACE")
        return
    for i, p in enumerate(verts):
        ws = sorted(((1.0 / (_seg_dist(p, *BONE_SEG[b]) + 0.01) ** 6, b) for b in bones), reverse=True)[:2]
        tot = sum(w for w, _ in ws)
        for w, b in ws:
            groups[b].add([i], w / tot, "REPLACE")


def _object(name, verts, faces, mat, bones, blend, thick, subsurf=1):
    bm = bmesh.new()
    bv = [bm.verts.new(v) for v in verts]
    for f in faces:
        try:
            bm.faces.new([bv[i] for i in f])
        except ValueError:
            pass
    bm.normal_update()
    # make normals point away from the shape's centre
    c = sum(verts, Vector()) / len(verts)
    score = sum((f.calc_center_median() - c).dot(f.normal) for f in bm.faces)
    if score < 0:
        bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(MAT[mat])
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    ob.parent = arm
    _weights(ob, verts, bones, blend)
    if thick:
        s = ob.modifiers.new("Solidify", "SOLIDIFY")
        s.thickness, s.offset, s.use_even_offset = thick, -1.0, True
        bv_ = ob.modifiers.new("Bevel", "BEVEL")
        bv_.width, bv_.segments, bv_.limit_method, bv_.angle_limit = 0.0022, 2, "ANGLE", rad(35)
        bv_.harden_normals = False
    if subsurf:
        ss = ob.modifiers.new("Subsurf", "SUBSURF")
        ss.levels, ss.render_levels = subsurf, subsurf
    a = ob.modifiers.new("Armature", "ARMATURE")
    a.object = arm
    return ob


def loft(name, bone, table, k0, k1, axis=vert(), th=None, off=0.0, n=2.6, mat="graphite",
         thick=0.0, blend=None, U=X, V=Y, mirror=False, nk=None, subsurf=1):
    """bone: rigid bone name, or None with blend=[bones] for smooth skin weights.
    th: (a, b) degrees for a partial shell (-90 = front, 0 = outer/+X side), None = closed tube."""
    nk = nk or max(6, int(abs(k1 - k0) / 0.011) + 1)
    closed = th is None
    if closed:
        nth = 56
        angs = [-math.pi + 2 * math.pi * j / nth for j in range(nth)]
    else:
        a, b = rad(th[0]), rad(th[1])
        nth = max(5, int(64 * (b - a) / (2 * math.pi)) + 1)
        angs = [a + (b - a) * j / (nth - 1) for j in range(nth)]
    verts = []
    for i in range(nk):
        k = k0 + (k1 - k0) * i / (nk - 1)
        rx, ry, cx, cy = sample(table, k)
        rx, ry = max(rx + off, 0.0005), max(ry + off, 0.0005)
        C = axis(k)
        for t in angs:
            verts.append(C + (cx + rx * _se(math.cos(t), n)) * U + (cy + ry * _se(math.sin(t), n)) * V)
    m = len(angs)
    faces = []
    for i in range(nk - 1):
        for j in range(m if closed else m - 1):
            j2 = (j + 1) % m
            faces.append((i * m + j, i * m + j2, (i + 1) * m + j2, (i + 1) * m + j))
    out = []
    for side in ((".L", 1), (".R", -1)) if mirror else (("", 1),):
        suf, s = side
        vs = [Vector((v.x * s, v.y, v.z)) for v in verts]
        if blend:
            bones = [b + suf if b.endswith("_") else b for b in blend]
            bones = [b.rstrip("_") + suf if b.endswith("_") else b for b in blend]
        else:
            bones = [bone + suf if bone.endswith("_") else bone]
        bones = [b.replace("_" + suf, suf) for b in bones]
        out.append(_object("VG_" + name + suf, vs, faces, mat, bones, bool(blend), thick, subsurf))
    return out


def surf(table, k, th, off, axis=vert(), n=2.6, U=X, V=Y):
    rx, ry, cx, cy = sample(table, k)
    t = rad(th)
    return axis(k) + (cx + (rx + off) * _se(math.cos(t), n)) * U + (cy + (ry + off) * _se(math.sin(t), n)) * V


def sym(name, bone, table, k0, k1, **kw):
    """Left-side piece mirrored to the right. Use 'bone_' (trailing underscore) for sided bones."""
    return loft(name, bone, table, k0, k1, mirror=True, **kw)


def box(name, bone, loc, size, mat, bevel=0.006, mirror=False):
    for suf, s in ((".L", 1), (".R", -1)) if mirror else (("", 1),):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=2.0)
        for v in bm.verts:
            v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=3, profile=0.5, affect="EDGES")
        for v in bm.verts:
            v.co += Vector((loc[0] * s, loc[1], loc[2]))
        verts = [v.co.copy() for v in bm.verts]
        faces = [[v.index for v in f.verts] for f in bm.faces]
        bm.free()
        b = bone[:-1] + suf if bone.endswith("_") else bone
        _object("VG_" + name + suf, verts, faces, mat, [b], False, 0, subsurf=0)


def rivet(name, bone, table, k, th, off, r=0.0075, mat="titanium", mirror=False, **kw):
    p = surf(table, k, th, off, **kw)
    box(name, bone, (p.x, p.y, p.z), (r, r, r * 0.8), mat, bevel=r * 0.75, mirror=mirror)


def disc(name, bone, x0, x1, y, z, r, mat="titanium"):
    """Mirrored round cap facing sideways (+X on the left)."""
    sym(name, bone, [(x0, r, r), (x1, r, r), (x1 + 0.004, r * 0.6, r * 0.6), (x1 + 0.007, 0.002, 0.002)],
        x0, x1 + 0.007, axis=lambda k: Vector((k, y, z)), U=Y, V=Z, n=2.0, mat=mat)
    sym(name + "_ring", bone, [(x1 - 0.002, r * 0.72, r * 0.72), (x1 + 0.003, r * 0.72, r * 0.72)],
        x1 - 0.002, x1 + 0.003, axis=lambda k: Vector((k, y, z)), U=Y, V=Z, n=2.0, mat="graphite")


# ----------------------------------------------------------------------------
# Profiles (stations keyed by world Z; rows = (z, rx, ry, cx, cy))
# ----------------------------------------------------------------------------
TORSO = [(0.88, .140, .100), (0.95, .160, .115), (1.03, .158, .112), (1.10, .135, .100), (1.18, .165, .115),
         (1.27, .212, .132, 0, -.008), (1.35, .240, .145, 0, -.014), (1.42, .228, .128), (1.48, .160, .100, 0, .005),
         (1.52, .080, .070, 0, .005)]
NECK = [(1.42, .066, .066), (1.52, .060, .060), (1.63, .056, .058)]
HEAD = [(1.553, .055, .068, 0, -.008), (1.60, .085, .108, 0, -.022), (1.66, .104, .124, 0, -.014),
        (1.72, .112, .132), (1.79, .110, .132, 0, .008), (1.86, .095, .118, 0, .012), (1.91, .070, .080, 0, .010),
        (1.945, .010, .012, 0, .010)]
ARM = [(1.49, .050, .050), (1.46, .075, .072), (1.40, .085, .080), (1.30, .078, .073, 0, -.006),
       (1.22, .068, .064, 0, -.004), (1.13, .052, .050), (1.05, .060, .056, 0, .004), (0.95, .052, .048),
       (0.86, .037, .034)]
PAULDRON = [(1.525, .010, .010, .012), (1.50, .080, .075, .012), (1.455, .112, .104, .014), (1.39, .114, .104, .012),
            (1.35, .104, .096, .008)]
HAND = [(0.85, .028, .036), (0.82, .032, .048), (0.78, .036, .056, 0, -.004), (0.745, .036, .054, 0, -.004),
        (0.72, .028, .042), (0.703, .008, .012)]
LEG = [(1.00, .090, .095), (0.97, .100, .105), (0.88, .110, .108, 0, -.008), (0.75, .097, .094, 0, -.004),
       (0.62, .080, .080), (0.52, .066, .068), (0.45, .066, .070, 0, .004), (0.36, .068, .078, 0, .012),
       (0.25, .055, .060, 0, .006), (0.15, .045, .048), (0.10, .043, .045)]
BOOT = [(0.078, .020, .020, 0, .070), (0.06, .046, .052, 0, .072), (0.03, .056, .066, 0, .074),
        (-0.04, .057, .056, 0, .060), (-0.12, .053, .041, 0, .046), (-0.19, .046, .031, 0, .036),
        (-0.215, .012, .010, 0, .030)]
A, LG = vert(0.34), vert(0.11)

# ---- under-suit (smooth skinned) -------------------------------------------
loft("suit_torso", None, TORSO, 0.88, 1.52, mat="suit", blend=["hips", "spine", "neck"])
loft("suit_neck", None, NECK, 1.42, 1.63, mat="suit", n=2.0, blend=["spine", "neck", "head"])
loft("head_core", "head", HEAD, 1.553, 1.945, mat="suit", n=2.7, off=-0.004)
sym("suit_arm", None, ARM, 1.49, 0.85, axis=A, n=2.2, mat="suit", blend=["spine", "upper_arm_", "forearm_"])
sym("suit_leg", None, LEG, 1.00, 0.10, axis=LG, n=2.2, mat="suit", blend=["hips", "thigh_", "shin_", "foot_"])

P = dict(thick=0.010)
# ---- helmet -------------------------------------------------------------------
loft("helm_crown", "head", HEAD, 1.787, 1.945, n=2.7, off=0.010, **P)
loft("helm_face", "head", HEAD, 1.575, 1.716, th=(-150, -30), n=2.7, off=0.012, **P)
loft("helm_visor", "head", HEAD, 1.716, 1.784, th=(-158, -22), n=2.7, off=0.013, mat="visor", thick=0.006)
loft("helm_back", "head", HEAD, 1.57, 1.782, th=(32, 148), n=2.7, off=0.010, **P)
sym("helm_cheek", "head", HEAD, 1.585, 1.78, th=(-24, 26), n=2.7, off=0.011, mat="titanium", thick=0.010)
loft("helm_chin", "head", HEAD, 1.56, 1.60, th=(-120, -60), n=2.7, off=0.022, mat="titanium", thick=0.010)
box("helm_crest", "head", (0, 0.0, 1.925), (0.018, 0.12, 0.024), "graphite", bevel=0.008)
box("helm_crest_tip", "head", (0, -0.112, 1.885), (0.014, 0.014, 0.03), "titanium", bevel=0.005)
disc("helm_ear", "head", 0.112, 0.138, 0.005, 1.70, 0.05)
for i in range(4):
    box(f"helm_cheekvent{i}", "head", (0.088, -0.098 + i * 0.004, 1.645 - i * 0.012), (0.022, 0.005, 0.0035),
        "titanium", bevel=0.0015, mirror=True)
box("helm_chinvent", "head", (0, -0.128, 1.592), (0.03, 0.008, 0.012), "titanium", bevel=0.004)
for i in range(3):
    box(f"helm_chinslat{i}", "head", (0, -0.137, 1.584 + i * 0.008), (0.022, 0.003, 0.0018), "graphite", bevel=0.001)

# ---- torso armour -------------------------------------------------------------
loft("gorget", "spine", TORSO, 1.445, 1.505, off=0.012, mat="titanium", thick=0.010)
for i, z in enumerate((1.512, 1.532)):
    loft(f"neck_rib{i}", "neck", NECK, z, z + 0.010, n=2.0, off=0.007, mat="titanium", thick=0.004)
for i in range(3):
    p = surf(TORSO, 1.418 - i * 0.013, -64, 0.022)
    box(f"chest_vent{i}", "spine", (p.x, p.y, p.z), (0.028, 0.004, 0.0032), "titanium", bevel=0.0014, mirror=True)
for i, (z, th) in enumerate(((1.30, -16), (1.42, -18), (1.33, -80))):
    rivet(f"chest_rivet{i}", "spine", TORSO, z, th, 0.026, r=0.006, mirror=True)
sym("chest", "spine", TORSO, 1.25, 1.438, th=(-86, -8), off=0.018, **P)
loft("chest_seam", "spine", TORSO, 1.26, 1.42, th=(-94, -86), off=0.008, mat="glow", thick=0.004)
loft("chest_under", "spine", TORSO, 1.234, 1.243, th=(-150, -30), off=0.010, mat="glow", thick=0.004)
loft("back", "spine", TORSO, 1.20, 1.44, th=(16, 164), off=0.017, **P)
loft("spine_ridge", "spine", TORSO, 1.18, 1.43, th=(84, 96), off=0.026, mat="titanium", thick=0.010)
sym("side_rib", "spine", TORSO, 1.17, 1.34, th=(-4, 12), off=0.012, mat="titanium", thick=0.008)
for i, (z0, z1) in enumerate(((1.168, 1.226), (1.103, 1.158), (1.038, 1.092))):
    sym(f"abs{i}", "spine" if i < 2 else "hips", TORSO, z0, z1, th=(-87, -34), off=0.012, **P)
loft("belt", "hips", TORSO, 0.986, 1.030, off=0.014, mat="titanium", thick=0.010)
box("buckle", "hips", (0, -0.131, 1.008), (0.028, 0.006, 0.014), "glow", bevel=0.004)
loft("codpiece", "hips", TORSO, 0.90, 0.978, th=(-122, -58), off=0.012, **P)
loft("seat", "hips", TORSO, 0.90, 0.98, th=(32, 148), off=0.012, **P)
sym("tasset", "hips", TORSO, 0.865, 0.98, th=(-38, 38), off=0.030, mat="graphite", thick=0.010)

# ---- arms -----------------------------------------------------------------------
sym("pauldron", "upper_arm_", PAULDRON, 1.525, 1.36, axis=A, th=(-150, 150), n=2.3, **P)
sym("pauldron_lame", "upper_arm_", PAULDRON, 1.352, 1.322, axis=A, th=(-140, 140), off=-0.004, n=2.3,
    mat="accent", thick=0.008)
rivet("pauldron_bolt", "upper_arm_", PAULDRON, 1.41, 0, 0.012, r=0.011, axis=A, n=2.3, mirror=True)
sym("bicep", "upper_arm_", ARM, 1.252, 1.150, axis=A, th=(-160, -24), off=0.012, n=2.2, **P)
sym("tricep", "upper_arm_", ARM, 1.26, 1.15, axis=A, th=(22, 158), off=0.012, n=2.2, **P)
sym("elbow", "forearm_", ARM, 1.165, 1.075, axis=A, th=(38, 142), off=0.022, n=2.2, mat="titanium", thick=0.010)
sym("vambrace_out", "forearm_", ARM, 1.07, 0.875, axis=A, th=(-82, 82), off=0.030, n=2.4, **P)
sym("vambrace_in", "forearm_", ARM, 1.07, 0.875, axis=A, th=(98, 262), off=0.030, n=2.4, **P)
sym("vambrace_seam", "forearm_", ARM, 1.05, 0.89, axis=A, th=(-94, -86), off=0.022, mat="glow", thick=0.004)
sym("wrist_cuff", "forearm_", ARM, 0.875, 0.845, axis=A, off=0.034, mat="titanium", thick=0.008)
sym("hand", "forearm_", HAND, 0.85, 0.703, axis=vert(0.34, -0.005), n=3.5)
sym("knuckles", "forearm_", HAND, 0.79, 0.735, axis=vert(0.34, -0.005), th=(-62, 62), off=0.006, n=3.5,
    mat="titanium", thick=0.006)
for i, fy in enumerate((-0.036, -0.012, 0.012, 0.034)):
    L = 0.072 - abs(fy) * 0.45
    sym(f"hand_finger{i}", "forearm_", [(0.73, .0105, .0105), (0.70, .010, .010), (0.68, .0095, .0095),
                                         (0.73 - L, .0075, .0075), (0.724 - L, .002, .002)],
        0.73, 0.724 - L, axis=(lambda fy_: (lambda k: Vector((0.34 - (0.73 - k) ** 2 * 3.0, fy_ - 0.005, k))))(fy),
        n=2.0, mat="graphite")
    for j, z in enumerate((0.70, 0.73 - L * 0.75)):
        rivet(f"hand_knuckle{i}_{j}", "forearm.L", [(z, .0105, .0105)], z, 0, 0.0,
              r=0.0045, axis=vert(0.34 - (0.73 - z) ** 2 * 3.0, fy - 0.005), n=2.0, mirror=False)
sym("thumb", "forearm_", [(0.835, .015, .015), (0.79, .017, .017), (0.765, .013, .013), (0.752, .003, .003)],
    0.835, 0.752, axis=vert(0.328, -0.05), n=2.0)
# right arm: heavy pulse cannon (replaces the right gauntlet and hand)
CANNON = [(1.10, .075, .075), (1.06, .105, .100), (0.98, .128, .122), (0.88, .132, .126), (0.78, .122, .118),
          (0.73, .105, .100), (0.715, .092, .088)]
CA = vert(-0.34)
loft("cannon", "forearm.R", CANNON, 1.10, 0.715, axis=CA, n=2.4)
loft("cannon_ring_a", "forearm.R", CANNON, 0.995, 0.965, axis=CA, n=2.4, off=0.010, mat="accent", thick=0.010)
loft("cannon_ring_b", "forearm.R", CANNON, 0.80, 0.735, axis=CA, n=2.4, off=0.018, mat="accent", thick=0.016)
loft("cannon_seam", "forearm.R", CANNON, 1.05, 0.83, axis=CA, th=(-96, -86), n=2.4, off=0.002, mat="glow", thick=0.003)
loft("cannon_seam_b", "forearm.R", CANNON, 1.05, 0.83, axis=CA, th=(84, 94), n=2.4, off=0.002, mat="glow", thick=0.003)
loft("cannon_muzzle", "forearm.R", [(0.74, .078, .078), (0.70, .078, .078)], 0.74, 0.70, axis=CA, n=2.0, mat="suit")
loft("cannon_core", "forearm.R", [(0.712, .068, .068), (0.704, .068, .068), (0.700, .004, .004)],
     0.712, 0.700, axis=CA, n=2.0, mat="glow")
for i in range(6):
    box(f"cannon_grill{i}", "forearm.R", (-0.34, -0.138, 0.945 - i * 0.017), (0.034, 0.004, 0.0035), "titanium", bevel=0.0015)
for z in (0.935, 0.905, 0.875):
    box(f"cannon_vent_{int(z*1000)}", "forearm.R", (-0.34 - 0.126, 0.0, z), (0.006, 0.032, 0.009), "vent", bevel=0.003)

# ---- legs -------------------------------------------------------------------------
sym("thigh_front", "thigh_", LEG, 0.90, 0.60, axis=LG, th=(-152, -32), off=0.014, n=2.2, **P)
sym("thigh_out", "thigh_", LEG, 0.92, 0.66, axis=LG, th=(-22, 42), off=0.013, n=2.2, mat="titanium", thick=0.010)
sym("thigh_back", "thigh_", LEG, 0.88, 0.62, axis=LG, th=(56, 160), off=0.013, n=2.2, **P)
sym("knee", "shin_", LEG, 0.565, 0.44, axis=LG, th=(-142, -38), off=0.024, n=2.2, mat="titanium", thick=0.010)
GREAVE = [(0.45, .086, .090), (0.36, .097, .102, 0, .006), (0.26, .110, .114), (0.17, .128, .134, 0, -.010),
          (0.115, .134, .142, 0, -.020)]
BOOT = [(0.095, .020, .020, 0, .080), (0.075, .062, .066, 0, .078), (0.03, .074, .080, 0, .082),
        (-0.05, .076, .068, 0, .070), (-0.14, .070, .050, 0, .052), (-0.21, .060, .038, 0, .040),
        (-0.24, .015, .012, 0, .035)]
sym("greave_front", "shin_", GREAVE, 0.44, 0.115, axis=LG, th=(-154, -26), n=2.5, **P)
sym("greave_out", "shin_", GREAVE, 0.42, 0.115, axis=LG, th=(-19, 24), n=2.5, mat="titanium", thick=0.010)
sym("greave_in", "shin_", GREAVE, 0.42, 0.115, axis=LG, th=(161, 199), n=2.5, mat="titanium", thick=0.010)
sym("greave_back", "shin_", GREAVE, 0.44, 0.115, axis=LG, th=(31, 154), n=2.5, **P)
sym("greave_glow_a", "shin_", GREAVE, 0.40, 0.13, axis=LG, th=(-24.5, -20.5), n=2.5, off=-0.005, mat="glow", thick=0.004)
sym("greave_glow_b", "shin_", GREAVE, 0.40, 0.13, axis=LG, th=(-159.5, -155.5), n=2.5, off=-0.005, mat="glow", thick=0.004)
box("greave_vent", "shin_", (0.11, -0.104, 0.33), (0.022, 0.006, 0.034), "vent", bevel=0.004, mirror=True)
sym("boot", "foot_", BOOT, 0.095, -0.24, axis=lambda k: Vector((0.11, k, 0.0)), U=X, V=Z, n=3.4)
sym("boot_toe", "foot_", BOOT, -0.075, -0.235, axis=lambda k: Vector((0.11, k, 0.0)), U=X, V=Z,
    th=(20, 160), off=0.007, n=3.4, mat="titanium", thick=0.007)
sym("boot_band", "foot_", BOOT, 0.06, -0.06, axis=lambda k: Vector((0.11, k, 0.0)), U=X, V=Z,
    th=(-35, 35), off=0.006, n=3.4, mat="accent", thick=0.006)
disc("knee_disc", "shin_", 0.186, 0.206, 0.0, 0.49, 0.034)
disc("greave_disc", "shin_", 0.240, 0.256, 0.0, 0.15, 0.036)
box("sole_trim", "foot_", (0.11, -0.075, 0.031), (0.077, 0.171, 0.006), "accent", bevel=0.003, mirror=True)
box("sole", "foot_", (0.11, -0.075, 0.012), (0.074, 0.168, 0.012), "suit", bevel=0.006, mirror=True)

for ob in list(bpy.data.objects):
    if ob.name.endswith(".R") and ob.name.startswith(("VG_hand", "VG_thumb", "VG_knuckles", "VG_vambrace", "VG_wrist_cuff")):
        bpy.data.objects.remove(ob)

# ---- stylised proportions: big helmet, chunky shoulders / gauntlets / boots
def restyle(prefixes, scale, pivot):
    for ob in [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith(prefixes)]:
        side = -1 if ob.name.endswith(".R") else 1
        pv = Vector((pivot[0] * side, pivot[1], pivot[2]))
        for v in ob.data.vertices:
            d = v.co - pv
            v.co = pv + Vector((d.x * scale[0], d.y * scale[1], d.z * scale[2]))


restyle(("VG_helm", "VG_head_core"), (1.24, 1.20, 1.18), (0, 0, 1.585))
restyle(("VG_pauldron",), (1.22, 1.18, 1.15), (0.34, 0, 1.42))
restyle(("VG_vambrace", "VG_wrist_cuff", "VG_hand", "VG_thumb", "VG_knuckles"), (1.22, 1.22, 1.0), (0.34, 0, 0.9))
restyle(("VG_cannon",), (1.12, 1.12, 1.0), (-0.34, 0, 0.9))
restyle(("VG_greave",), (1.2, 1.2, 1.0), (0.11, 0, 0.3))
restyle(("VG_boot", "VG_sole"), (1.15, 1.12, 1.15), (0.11, -0.07, 0.0))

# Pulse shot (own little animation, used in the Shoot clip)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.09, location=(0, -0.6, 1.37))
shot = bpy.context.active_object
shot.name = "VG_PulseShot"
shot.data.materials.append(MAT["glow"])
bpy.ops.object.shade_smooth()
shot.scale = (0, 0, 0)

# ----------------------------------------------------------------------------
# Posing helpers
# ----------------------------------------------------------------------------
pose_bones = arm.pose.bones
REST = {n: arm_data.bones[n].matrix_local.to_3x3() for n in BONES}
for pb in pose_bones:
    pb.rotation_mode = "QUATERNION"

# real rig lengths; pose data is authored in "design units" (x S) so the old clips still fit
L1, L2, HIP_Z, AK = 0.46, 0.40, 0.95, 0.09
ANKLE_Z = 0.14   # design ankle height used in pose data
S = 1.3


def solve_leg(hip_f, hip_z, f, z):
    """2-bone IK in the sagittal plane. Returns (thigh_fwd_angle, shin_fwd_angle) in rad."""
    tf, th = f - hip_f, z - hip_z
    D = min(max(math.hypot(tf, th), abs(L1 - L2) + 1e-3), L1 + L2 - 1e-4)
    phi = math.atan2(tf, -th)
    ca = (L1 * L1 + D * D - L2 * L2) / (2 * L1 * D)
    th1 = phi + math.acos(max(-1, min(1, ca)))          # knee points forward
    tf2, th2_ = D * math.sin(phi), -D * math.cos(phi)
    kf, kh = L1 * math.sin(th1), -L1 * math.cos(th1)
    th2 = math.atan2(tf2 - kf, -(th2_ - kh))
    return th1, th2


def world_quat(bone, deg):
    W = Euler([rad(a) for a in deg], "XYZ").to_matrix()
    R = REST[bone]
    return (R.inverted() @ W @ R).to_quaternion()


def P(root=(0, 0, 0), L=None, R=None, **rot):
    """A pose. rot kwargs use '_' for '.': upper_arm_R=(x,y,z) degrees.
    L / R = (forward_offset, ankle_height, toe_down_degrees)"""
    r = {k.replace("_L", ".L").replace("_R", ".R"): v for k, v in rot.items()}
    return dict(root=root, rot=r, L=L or (0, ANKLE_Z, 0), R=R or (0, ANKLE_Z, 0))


def mix(a, b, t):
    return a + (b - a) * t


def bone_rotations(p):
    rots = {n: tuple(p["rot"].get(n, (0, 0, 0))) for n in BONES}
    hip_f, hip_z = -p["root"][1] * S, HIP_Z + p["root"][2] * S
    for suf, key in ((".L", "L"), (".R", "R")):
        f, z, pitch = p[key]
        f, z = f * S, AK + (z - ANKLE_Z) * S
        th1, th2 = solve_leg(hip_f, hip_z, f, z)
        ex = rots["thigh" + suf]; rots["thigh" + suf] = (ex[0] - math.degrees(th1), ex[1], ex[2])
        ex = rots["shin" + suf]; rots["shin" + suf] = (ex[0] + math.degrees(th1 - th2), ex[1], ex[2])
        ex = rots["foot" + suf]; rots["foot" + suf] = (ex[0] + pitch + math.degrees(th2), ex[1], ex[2])
    return rots


class Clip:
    def __init__(self, name, cyclic=False):
        self.act = bpy.data.actions.new(name)
        self.act.use_fake_user = True
        arm.animation_data_create()
        arm.animation_data.action = self.act
        self.prev = {}
        self.cyclic = cyclic
        self.frames = []

    def key(self, frame, p):
        scene.frame_set(frame)
        rots = bone_rotations(p)
        for n in BONES:
            q = world_quat(n, rots[n])
            if n in self.prev:
                q.make_compatible(self.prev[n])
            self.prev[n] = q
            pb = pose_bones[n]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=frame, group=n)
        root = pose_bones["root"]
        root.location = REST["root"].inverted() @ (Vector(p["root"]) * S)
        root.keyframe_insert("location", frame=frame, group="root")
        self.frames.append(frame)

    def done(self):
        self.act.use_frame_range = True
        self.act.frame_start, self.act.frame_end = min(self.frames), max(self.frames)
        try:
            self.act.use_cyclic = self.cyclic
        except Exception:
            pass
        return self.act


# ----------------------------------------------------------------------------
# Clips
# ----------------------------------------------------------------------------
READY = dict(spine=(2, 0, 0), head=(-2, 0, 0),
             upper_arm_R=(-25, 6, 0), forearm_R=(-60, 0, 0),
             upper_arm_L=(5, -6, 0), forearm_L=(-12, 0, 0))


def ready(**over):
    d = dict(READY); d.update(over)
    return d


# 1) IDLE (breathing) -------------------------------------------------------
c = Clip("Idle", cyclic=True)
c.key(1, P(**ready()))
c.key(25, P(**ready(spine=(5, 0, 1.5), head=(-5, 0, -1), upper_arm_L=(7, -9, 0), upper_arm_R=(-28, 8, 0),
                    forearm_R=(-64, 0, 0))))
c.key(49, P(**ready()))
c.done()

# 2) RUN (24 frame loop) ----------------------------------------------------
def foot_run(phi):
    phi %= 1.0
    if phi < 0.4:                    # stance
        t = phi / 0.4
        return (0.22 - 0.44 * t, ANKLE_Z, mix(-8, 25, t * t * (3 - 2 * t)))
    s = (phi - 0.4) / 0.6            # swing
    e = s * s * (3 - 2 * s)
    return (-0.22 + 0.44 * e, ANKLE_Z + 0.32 * math.sin(math.pi * s), 30 - 40 * s)


def run_pose(phi):
    dz = -0.14 + 0.06 * (1 - math.cos(4 * math.pi * (phi - 0.2))) / 2
    a = math.cos(2 * math.pi * phi)
    b = math.sin(2 * math.pi * phi)
    return P(root=(0, 0, dz), L=foot_run(phi), R=foot_run(phi + 0.5),
             spine=(9, 0, 8 * a), hips=(0, 0, -5 * a), head=(-8, 0, -6 * a),
             upper_arm_R=(-45 * a, 6, 0), forearm_R=(-75 + 10 * b, 0, 0),
             upper_arm_L=(45 * a, -6, 0), forearm_L=(-80 - 10 * b, 0, 0))


c = Clip("Run", cyclic=True)
for i in range(0, 13):
    c.key(1 + 2 * i, run_pose(i / 12))
c.done()

# 3) JUMP -------------------------------------------------------------------
crouch = P(root=(0, 0.05, -0.17), spine=(18, 0, 0), head=(-14, 0, 0),
           upper_arm_L=(35, -8, 0), forearm_L=(-30, 0, 0), upper_arm_R=(35, 8, 0), forearm_R=(-30, 0, 0),
           L=(0.05, ANKLE_Z, 0), R=(0.05, ANKLE_Z, 0))
c = Clip("Jump")
c.key(1, P(**ready()))
c.key(6, crouch)
c.key(11, P(root=(0, 0, 0.14), spine=(-4, 0, 0), head=(-4, 0, 0),
            upper_arm_L=(-75, -30, 0), forearm_L=(-15, 0, 0), upper_arm_R=(-100, 20, 0), forearm_R=(-10, 0, 0),
            L=(0, 0.30, 35), R=(0, 0.30, 35)))
c.key(19, P(root=(0, 0, 0.55), spine=(6, 0, 0), head=(-6, 0, 0),
            upper_arm_L=(-60, -45, 0), forearm_L=(-25, 0, 0), upper_arm_R=(-85, 20, 0), forearm_R=(-8, 0, 0),
            L=(0.20, 0.95, 20), R=(0.02, 0.88, 20)))
c.key(27, P(root=(0, 0, 0.32), spine=(2, 0, 0), head=(-2, 0, 0),
            upper_arm_L=(-40, -55, 0), forearm_L=(-15, 0, 0), upper_arm_R=(-60, 40, 0), forearm_R=(-10, 0, 0),
            L=(0.10, 0.55, 15), R=(0.00, 0.50, 20)))
c.key(33, P(root=(0, 0.04, -0.15), spine=(16, 0, 0), head=(-12, 0, 0),
            upper_arm_L=(30, -10, 0), forearm_L=(-30, 0, 0), upper_arm_R=(30, 10, 0), forearm_R=(-30, 0, 0),
            L=(0.05, ANKLE_Z, 0), R=(0.05, ANKLE_Z, 0)))
c.key(40, P(**ready()))
c.done()

# 4) SHOOT ------------------------------------------------------------------
stance = dict(L=(0.12, ANKLE_Z, 0), R=(-0.12, ANKLE_Z, 0))
aim = dict(spine=(3, 0, -8), head=(-2, 0, 4), upper_arm_R=(-86, 3, 0), forearm_R=(-4, 0, 0),
           upper_arm_L=(15, -12, 0), forearm_L=(-25, 0, 0))
c = Clip("Shoot")
c.key(1, P(**ready()))
c.key(6, P(root=(0, 0, -0.03), **stance, **dict(aim, upper_arm_R=(-80, 3, 0))))
c.key(9, P(root=(0, 0, -0.03), **stance, **aim))
c.key(11, P(root=(0, 0.03, -0.03), **stance, **dict(aim, upper_arm_R=(-93, 3, 0), spine=(1, 0, -5))))   # recoil
c.key(16, P(root=(0, 0, -0.03), **stance, **aim))
c.key(26, P(root=(0, 0, -0.03), **stance, **aim))
c.key(34, P(**ready()))
c.done()

# 5) HIT (damage) -----------------------------------------------------------
c = Clip("Hit")
c.key(1, P(**ready()))
c.key(4, P(root=(0, 0.14, -0.03), L=(0.20, ANKLE_Z, -5), R=(-0.05, ANKLE_Z + 0.02, 10),
           spine=(-22, 0, 4), head=(-10, 0, 0), hips=(-6, 0, 0),
           upper_arm_L=(25, -50, 0), forearm_L=(-30, 0, 0), upper_arm_R=(20, 50, 0), forearm_R=(-30, 0, 0)))
c.key(8, P(root=(0, 0.18, -0.05), L=(0.22, ANKLE_Z, -8), R=(-0.02, ANKLE_Z + 0.04, 14),
           spine=(-28, 0, -3), head=(-14, 0, 0), hips=(-8, 0, 0),
           upper_arm_L=(30, -60, 0), forearm_L=(-20, 0, 0), upper_arm_R=(25, 60, 0), forearm_R=(-20, 0, 0)))
c.key(14, P(root=(0, 0.08, -0.02), spine=(-12, 0, 0), head=(-5, 0, 0),
            upper_arm_L=(10, -25, 0), forearm_L=(-20, 0, 0), upper_arm_R=(-5, 30, 0), forearm_R=(-40, 0, 0)))
c.key(20, P(**ready()))
c.done()

# 6) VICTORY ----------------------------------------------------------------
c = Clip("Victory")
c.key(1, P(**ready()))
c.key(9, crouch)
c.key(15, P(root=(0, 0, 0.14), spine=(-6, 0, 0), head=(-6, 0, 0),
            upper_arm_L=(-130, -15, 0), forearm_L=(-10, 0, 0), upper_arm_R=(-150, 12, 0), forearm_R=(-6, 0, 0),
            L=(0, 0.30, 35), R=(0, 0.30, 35)))
c.key(23, P(root=(0, 0, 0.50), spine=(-4, 0, 0), head=(-8, 0, 0),
            upper_arm_L=(-155, -20, 0), forearm_L=(-5, 0, 0), upper_arm_R=(-165, 15, 0), forearm_R=(-4, 0, 0),
            L=(0.10, 0.88, 15), R=(-0.05, 0.84, 20)))
c.key(32, P(root=(0, 0.02, -0.12), spine=(14, 0, 0), head=(-10, 0, 0),
            upper_arm_L=(-100, -25, 0), forearm_L=(-8, 0, 0), upper_arm_R=(-140, 12, 0), forearm_R=(-5, 0, 0),
            L=(0.05, ANKLE_Z, 0), R=(0.05, ANKLE_Z, 0)))
c.key(42, P(spine=(-3, 0, 0), head=(-6, 12, 0),
            upper_arm_L=(0, -20, 0), forearm_L=(-10, 0, 0), upper_arm_R=(-168, 12, 0), forearm_R=(-4, 0, 0)))
c.key(60, P(spine=(-3, 0, 0), head=(-6, 12, 0),
            upper_arm_L=(0, -20, 0), forearm_L=(-10, 0, 0), upper_arm_R=(-168, 12, 0), forearm_R=(-4, 0, 0)))
c.done()

# 7) SLIDE ------------------------------------------------------------------
slide = P(root=(0, 0.25, -0.43), spine=(-62, 0, 0), head=(38, 0, 0), hips=(-12, 0, 0),
          upper_arm_L=(75, -10, 0), forearm_L=(-15, 0, 0), upper_arm_R=(65, 12, 0), forearm_R=(-70, 0, 0),
          L=(0.40, 0.19, -10), R=(0.34, 0.15, -10))
c = Clip("Slide")
c.key(1, P(**ready()))
c.key(4, slide)
c.key(12, slide)
c.key(16, P(root=(0, 0.05, -0.12), spine=(14, 0, 0), head=(-8, 0, 0),
            upper_arm_L=(30, -8, 0), forearm_L=(-30, 0, 0), upper_arm_R=(-10, 8, 0), forearm_R=(-60, 0, 0),
            L=(0.05, ANKLE_Z, 0), R=(0.05, ANKLE_Z, 0)))
c.key(20, P(**ready()))
c.done()

for ob in list(bpy.data.objects):
    if ob.name.endswith(".R") and ob.name.startswith(("VG_hand", "VG_thumb", "VG_knuckles", "VG_vambrace", "VG_wrist_cuff")):
        bpy.data.objects.remove(ob)

# Pulse shot animation (matches frames of the Shoot clip)
shot.animation_data_create()
shot.animation_data.action = bpy.data.actions.new("Shoot_Pulse")
shot.animation_data.action.use_fake_user = True


def shot_key(frame, loc, scl):
    shot.location, shot.scale = loc, (scl,) * 3
    shot.keyframe_insert("location", frame=frame)
    shot.keyframe_insert("scale", frame=frame)


shot_key(1, (-0.34, -0.78, 1.37), 0)
shot_key(10, (-0.34, -0.78, 1.37), 0)
shot_key(11, (-0.34, -0.80, 1.37), 1.0)
shot_key(26, (-0.34, -3.8, 1.37), 1.0)
shot_key(27, (-0.34, -3.9, 1.37), 0)
shot_key(34, (-0.34, -3.9, 1.37), 0)

# leave the scene in a neat state
arm.animation_data.action = bpy.data.actions["Idle"]
scene.frame_start, scene.frame_end, scene.frame_current = 1, 49, 1
scene.frame_set(1)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "vanguard.blend"))
print("saved blend; actions:", [a.name for a in bpy.data.actions])

try:
    bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, "vanguard.glb"), export_format="GLB",
                              export_animations=True, export_animation_mode="ACTIONS",
                              export_skins=True, export_cameras=False, export_lights=False)
    print("exported glb")
except Exception as e:
    print("GLB export failed:", e)
