"""
VANGUARD - an original armoured super-hero: procedural Blender model + rig + animations.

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
# Materials
# ----------------------------------------------------------------------------
MAT_DEFS = [
    # name,        linear rgb,              rough, metal, emission strength
    ("V_Orange", (0.800, 0.150, 0.015), 0.30, 0.2, 0),
    ("V_Steel",  (0.090, 0.100, 0.120), 0.30, 0.9, 0),
    ("V_Suit",   (0.012, 0.016, 0.030), 0.45, 0.0, 0),
    ("V_Skin",   (0.620, 0.380, 0.250), 0.55, 0.0, 0),
    ("V_Glow",   (0.050, 0.800, 0.900), 0.30, 0.0, 6.0),
    ("V_Trim",   (0.420, 0.430, 0.450), 0.30, 0.8, 0),
]
MATS = []
for name, col, rough, metal, em in MAT_DEFS:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*col, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if em:
        b.inputs["Emission Color"].default_value = (*col, 1)
        b.inputs["Emission Strength"].default_value = em
    MATS.append(m)
MI = {n.split("_")[1].lower(): i for i, (n, *_) in enumerate(MAT_DEFS)}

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
# Geometry helpers (bmesh primitives, merged per bone -> one skinned mesh per bone)
# ----------------------------------------------------------------------------
BONE_BM = {n: bmesh.new() for n in BONES}


def _finish(bm, mat_idx, loc, rot, bevel):
    if bevel:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=3, profile=0.5, affect="EDGES")
    for v in bm.verts:
        v.co = rot @ v.co + loc
    for f in bm.faces:
        f.smooth = True
        f.material_index = mat_idx
    for e in bm.edges:
        if e.is_manifold:
            e.smooth = e.calc_face_angle(0.0) < rad(45)


def _merge(bone, tmp):
    me = bpy.data.meshes.new("tmp")
    tmp.to_mesh(me)
    tmp.free()
    BONE_BM[bone].from_mesh(me)
    bpy.data.meshes.remove(me)


def shape(bone, kind, loc, size, mat, bevel=0.0, rot=(0, 0, 0)):
    """kind: sphere | box.  size = per-axis radius/half-extent."""
    bm = bmesh.new()
    if kind == "sphere":
        bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=20, radius=1.0)
    else:
        bmesh.ops.create_cube(bm, size=2.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    _finish(bm, MI[mat], Vector(loc), Euler(rot).to_matrix(), bevel)
    _merge(bone, bm)


def limb(bone, p1, p2, r1, r2, mat, seg=40):
    """Cylinder / tapered cylinder from p1 (radius r1) to p2 (radius r2). seg=8 gives an octagonal prism."""
    p1, p2 = Vector(p1), Vector(p2)
    d = p2 - p1
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg,
                          radius1=r1, radius2=r2, depth=d.length)
    rot = Vector((0, 0, 1)).rotation_difference(d.normalized()).to_matrix()
    _finish(bm, MI[mat], (p1 + p2) / 2, rot, 0)
    _merge(bone, bm)


# ----------------------------------------------------------------------------
# The character: VANGUARD - tall armoured hero (charcoal / orange / cyan glow)
# ----------------------------------------------------------------------------
# ---- head: strong jaw, cowl-helmet with visor slit
shape("head", "sphere", (0, -0.005, 1.70), (0.105, 0.12, 0.14), "skin")
shape("head", "box", (0, -0.035, 1.625), (0.088, 0.09, 0.065), "skin", bevel=0.035)          # jaw / chin
shape("head", "box", (0, -0.115, 1.675), (0.014, 0.018, 0.03), "skin", bevel=0.008)          # nose
shape("head", "sphere", (0, 0.012, 1.775), (0.128, 0.14, 0.125), "steel")                    # helmet shell
shape("head", "box", (0, -0.105, 1.755), (0.10, 0.032, 0.042), "suit", bevel=0.016)          # visor band
shape("head", "box", (0, -0.134, 1.757), (0.085, 0.008, 0.012), "glow", bevel=0.004)         # eye slit
shape("head", "box", (0, 0.03, 1.905), (0.014, 0.13, 0.04), "orange", bevel=0.012)           # fin
for s in (1, -1):
    shape("head", "box", (s * 0.128, 0.0, 1.72), (0.02, 0.055, 0.065), "orange", bevel=0.012)  # cheek guards
    shape("head", "box", (s * 0.075, -0.1, 1.64), (0.012, 0.02, 0.045), "steel", bevel=0.006)
limb("neck", (0, 0, 1.44), (0, 0, 1.62), 0.062, 0.058, "skin")

# ---- torso: V-taper (wide chest, narrow waist) + belt + hip armour
shape("spine", "box", (0, 0, 1.31), (0.285, 0.15, 0.165), "suit", bevel=0.075)               # chest
shape("spine", "box", (0, 0, 1.13), (0.185, 0.115, 0.085), "suit", bevel=0.04)               # waist
for s in (1, -1):
    shape("spine", "box", (s * 0.125, -0.115, 1.335), (0.125, 0.04, 0.10), "steel", bevel=0.03)   # pec plates
    shape("spine", "sphere", (s * 0.18, 0.0, 1.455), (0.10, 0.09, 0.05), "suit")                  # traps
    shape("spine", "box", (s * 0.075, -0.115, 1.17), (0.05, 0.02, 0.035), "steel", bevel=0.01)    # ab plates
shape("spine", "sphere", (0, -0.155, 1.315), (0.065, 0.02, 0.065), "orange")
shape("spine", "sphere", (0, -0.168, 1.315), (0.04, 0.014, 0.04), "glow")                         # chest core
shape("hips", "box", (0, 0, 1.04), (0.20, 0.125, 0.036), "orange", bevel=0.016)                   # belt
shape("hips", "box", (0, -0.125, 1.04), (0.05, 0.014, 0.03), "trim", bevel=0.008)                 # buckle
shape("hips", "box", (0, 0, 0.945), (0.19, 0.12, 0.085), "suit", bevel=0.045)

# ---- arms
for suf, s in ((".L", 1), (".R", -1)):
    x = s * 0.34
    ua, fa = "upper_arm" + suf, "forearm" + suf
    shape(ua, "sphere", (x, 0, 1.43), (0.125, 0.12, 0.10), "orange")                          # pauldron
    shape(ua, "sphere", (x, 0, 1.38), (0.115, 0.11, 0.07), "steel")
    shape(ua, "sphere", (x, -0.01, 1.27), (0.092, 0.09, 0.13), "suit")                        # biceps/triceps
    limb(ua, (x, 0, 1.30), (x, 0, 1.12), 0.082, 0.07, "suit")
    shape(fa, "sphere", (x, 0, 1.12), (0.07, 0.07, 0.07), "steel")                            # elbow
    shape(fa, "sphere", (x, -0.005, 1.03), (0.082, 0.08, 0.10), "suit")                       # forearm bulk
    if suf == ".L":
        limb(fa, (x, 0, 1.10), (x, 0, 0.86), 0.075, 0.058, "suit")
        limb(fa, (x, 0, 1.04), (x, 0, 0.88), 0.090, 0.072, "steel")                          # bracer
        limb(fa, (x, 0, 0.99), (x, 0, 0.97), 0.094, 0.094, "orange")
        shape(fa, "box", (x, -0.01, 0.80), (0.052, 0.068, 0.07), "suit", bevel=0.028)          # fist
        shape(fa, "box", (x, -0.07, 0.83), (0.04, 0.02, 0.03), "suit", bevel=0.01)             # thumb
    else:   # pulse gauntlet (octagonal)
        limb(fa, (x, 0, 1.10), (x, 0, 0.78), 0.095, 0.112, "steel", seg=8)
        for z, m in ((1.03, "orange"), (0.93, "glow"), (0.84, "orange")):
            limb(fa, (x, 0, z + 0.014), (x, 0, z - 0.014), 0.118, 0.118, m, seg=8)
        limb(fa, (x, 0, 0.80), (x, 0, 0.72), 0.070, 0.070, "suit", seg=8)
        limb(fa, (x, 0, 0.725), (x, 0, 0.717), 0.045, 0.045, "glow", seg=8)

# ---- legs
for suf, s in ((".L", 1), (".R", -1)):
    x = s * 0.11
    th, sh, ft = "thigh" + suf, "shin" + suf, "foot" + suf
    limb(th, (x, 0, 0.95), (x, 0, 0.51), 0.108, 0.078, "suit")
    shape(th, "sphere", (x + s * 0.01, -0.02, 0.79), (0.108, 0.105, 0.19), "suit")            # quads
    shape(th, "box", (x, -0.095, 0.80), (0.062, 0.02, 0.15), "steel", bevel=0.02)            # thigh plate
    shape(sh, "sphere", (x, 0, 0.49), (0.082, 0.082, 0.082), "steel")                         # knee
    shape(sh, "sphere", (x, -0.065, 0.49), (0.068, 0.04, 0.072), "orange")                    # knee pad
    shape(sh, "sphere", (x, 0.015, 0.34), (0.078, 0.085, 0.14), "suit")                       # calf
    limb(sh, (x, 0, 0.47), (x, 0, 0.12), 0.07, 0.058, "suit")
    limb(sh, (x, 0, 0.44), (x, 0, 0.18), 0.082, 0.068, "steel")                               # greave
    limb(sh, (x, 0, 0.40), (x, 0, 0.385), 0.087, 0.087, "orange")
    shape(ft, "box", (x, -0.075, 0.07), (0.068, 0.15, 0.058), "steel", bevel=0.032)           # boot
    shape(ft, "box", (x, -0.07, 0.015), (0.072, 0.155, 0.018), "suit", bevel=0.01)            # sole
    limb(ft, (x, 0, 0.165), (x, 0, 0.13), 0.078, 0.078, "orange")                             # boot cuff

# ---- build skinned mesh objects (rigid skin: 1 vertex group per bone)
for bone, bm in BONE_BM.items():
    if not bm.verts:
        bm.free()
        continue
    me = bpy.data.meshes.new("VG_" + bone)
    bm.to_mesh(me)
    bm.free()
    for m in MATS:
        me.materials.append(m)
    ob = bpy.data.objects.new("VG_" + bone, me)
    scene.collection.objects.link(ob)
    vg = ob.vertex_groups.new(name=bone)
    vg.add(list(range(len(me.vertices))), 1.0, "REPLACE")
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    ob.parent = arm

# Pulse shot (own little animation, used in the Shoot clip)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.09, location=(0, -0.6, 1.37))
shot = bpy.context.active_object
shot.name = "VG_PulseShot"
shot.data.materials.append(MATS[MI["glow"]])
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
