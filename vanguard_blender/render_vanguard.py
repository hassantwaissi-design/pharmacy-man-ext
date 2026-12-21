"""Render turnaround + pose sheets + GIFs from vanguard.blend.   python3 render_megaman.py [quick]"""
import bpy, os, sys, math
from math import radians as rad
from mathutils import Vector
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("OUT_DIR", HERE)
TMP = os.path.join(OUT, "_frames")
os.makedirs(TMP, exist_ok=True)
QUICK = "quick" in sys.argv

bpy.ops.wm.open_mainfile(filepath=os.path.join(OUT, "vanguard.blend"))
scene = bpy.context.scene
arm = bpy.data.objects["VanguardRig"]
arm.hide_render = True
shot = bpy.data.objects["VG_PulseShot"]

# ---- studio -----------------------------------------------------------------
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 32 if QUICK else 96
scene.cycles.use_denoising = True
scene.view_settings.view_transform = "AgX"
for look in ("AgX - Medium High Contrast", "Medium High Contrast"):
    try:
        scene.view_settings.look = look
        break
    except Exception:
        pass
scene.render.image_settings.file_format = "PNG"

world = bpy.data.worlds.new("W")
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs[0].default_value = (0.030, 0.033, 0.040, 1)
bg.inputs[1].default_value = 1.0
scene.world = world

bpy.ops.mesh.primitive_circle_add(radius=6, fill_type="NGON", location=(0, 0, -0.07))
floor = bpy.context.active_object
fm = bpy.data.materials.new("Floor")
fm.use_nodes = True
fb = fm.node_tree.nodes["Principled BSDF"]
fb.inputs["Base Color"].default_value = (0.018, 0.020, 0.024, 1)
fb.inputs["Roughness"].default_value = 0.5
floor.data.materials.append(fm)


def area(loc, energy, size, color=(1, 1, 1)):
    bpy.ops.object.light_add(type="AREA", location=loc)
    l = bpy.context.active_object
    l.data.energy, l.data.size, l.data.color = energy, size, color
    c = l.constraints.new("TRACK_TO")
    c.target = target
    c.track_axis, c.up_axis = "TRACK_NEGATIVE_Z", "UP_Y"
    return l


bpy.ops.object.empty_add(location=(0, 0, 0.95))
target = bpy.context.active_object
area((-3.0, -4.0, 4.2), 900, 3.5, (1.0, 0.96, 0.90))     # key
area((3.5, -3.5, 1.4), 120, 4.0, (0.75, 0.85, 1.0))      # fill
area((-3.0, 3.5, 2.6), 1300, 1.2, (0.35, 0.75, 1.0))     # cyan rim
area((3.2, 3.0, 2.4), 1000, 1.2, (1.0, 0.55, 0.25))      # warm rim
area((0, 0.5, 5.5), 250, 2.0, (0.9, 0.95, 1.0))          # top
bpy.ops.object.light_add(type="POINT", location=(0, 3.0, 1.6))
bpy.context.active_object.data.energy = 220
bpy.context.active_object.data.color = (0.35, 0.55, 0.9)   # backdrop glow
# dark curved backdrop
bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, 0))
bd = bpy.context.active_object
bd.scale = (14, 1, 1)
bpy.ops.object.transform_apply(scale=True)
bd.location = (0, 4.0, 0)
bd.data.materials.append(fm)

# display base (plinth) with a glowing rim
pm = bpy.data.materials.new("Plinth"); pm.use_nodes = True
pb_ = pm.node_tree.nodes["Principled BSDF"]
pb_.inputs["Base Color"].default_value = (0.02, 0.022, 0.026, 1)
pb_.inputs["Metallic"].default_value = 0.8
pb_.inputs["Roughness"].default_value = 0.35
gm = bpy.data.materials.new("PlinthGlow"); gm.use_nodes = True
gb_ = gm.node_tree.nodes["Principled BSDF"]
gb_.inputs["Emission Color"].default_value = (0.05, 0.75, 1.0, 1)
gb_.inputs["Emission Strength"].default_value = 8
bpy.ops.mesh.primitive_cylinder_add(radius=0.62, depth=0.07, vertices=96, location=(0, 0, -0.035))
pl = bpy.context.active_object; pl.data.materials.append(pm)
bev = pl.modifiers.new("b", "BEVEL"); bev.width, bev.segments = 0.008, 3
bpy.ops.object.shade_smooth()
bpy.ops.mesh.primitive_torus_add(major_radius=0.56, minor_radius=0.004, location=(0, 0, 0.001))
bpy.context.active_object.data.materials.append(gm)

bpy.ops.object.camera_add()
cam = bpy.context.active_object
cam.data.lens = 85
scene.camera = cam
tc = cam.constraints.new("TRACK_TO")
tc.target = target
tc.track_axis, tc.up_axis = "TRACK_NEGATIVE_Z", "UP_Y"


def set_cam(az_deg, dist=7.4, h=1.1, z_target=0.95):
    """az 0 = front (camera at -Y looking +Y); 90 = camera at -X (character's right side)."""
    a = rad(az_deg)
    dist *= 1.3; z_target *= 1.1; h *= 1.2
    cam.location = (-dist * math.sin(a), -dist * math.cos(a), h)
    target.location = (0, 0, z_target)


def pose_action(name):
    act = bpy.data.actions[name]
    arm.animation_data.action = act
    try:
        arm.animation_data.action_slot = act.slots[0]
    except Exception:
        pass


def rest_pose():
    arm.animation_data.action = None
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    bpy.context.view_layer.update()


def render(path, w, h, frame=None):
    scene.render.resolution_x, scene.render.resolution_y = w, h
    scene.render.filepath = path
    if frame is not None:
        scene.frame_set(frame)
    bpy.ops.render.render(write_still=True)
    return path


def label(img, text, size=22):
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except Exception:
        f = ImageFont.load_default()
    d.rectangle([0, 0, img.width, size + 14], fill=(20, 30, 60))
    d.text((10, 6), text, fill=(255, 255, 255), font=f)
    return img


def sheet(paths, cols, title=None, cell_labels=None):
    ims = [Image.open(p).convert("RGB") for p in paths]
    w, h = ims[0].size
    rows = (len(ims) + cols - 1) // cols
    top = 46 if title else 0
    S = Image.new("RGB", (w * cols, h * rows + top), (20, 30, 60))
    if title:
        d = ImageDraw.Draw(S)
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 26)
        d.text((14, 8), title, fill=(255, 255, 255), font=f)
    for i, im in enumerate(ims):
        if cell_labels:
            label(im, cell_labels[i], 18)
        S.paste(im, ((i % cols) * w, top + (i // cols) * h))
    return S


# ---- 0. hero shot ------------------------------------------------------------------
pose_action("Idle")
shot.hide_render = True
set_cam(22, dist=3.3, h=1.05, z_target=0.93)
cam.data.lens = 55
render(f"{OUT}/vanguard_hero.png", 1000, 1300, 1)
pose_action("Idle")
pose_action("Victory")
set_cam(-30, dist=3.8, h=0.9, z_target=1.15)
render(f"{OUT}/vanguard_hero2.png", 1000, 1300, 60)
cam.data.lens = 85
print("hero done")
if "hero" in sys.argv:
    sys.exit(0)

# ---- 1. turnaround (rest pose) ---------------------------------------------------
rest_pose()
W, H = (360, 560)
paths, labels = [], []
for name, az in (("Front", 0), ("3/4 Front", 40), ("Side", 90), ("Back", 180)):
    set_cam(az, dist=8.0, h=1.0)
    p = render(f"{TMP}/turn_{az}.png", W, H)
    paths.append(p); labels.append(name)
sheet(paths, 4, "VANGUARD - turnaround (rest pose)", labels).save(f"{OUT}/vanguard_turnaround.png")
print("turnaround done")

# ---- 2. action sheets --------------------------------------------------------------
CLIPS = {  # name: (frames to show, camera az, dist, target z)
    "Idle":    ([1, 13, 25, 37], 25, 7.6, 0.95),
    "Run":     ([1, 4, 7, 10, 13, 16, 19, 22], 90, 8.4, 0.95),
    "Jump":    ([1, 6, 11, 19, 27, 33], 90, 9.6, 1.15),
    "Shoot":   ([1, 6, 9, 11, 18, 34], 70, 9.0, 0.95),
    "Hit":     ([1, 4, 8, 14], 90, 7.8, 0.95),
    "Victory": ([1, 9, 15, 23, 32, 42], 20, 9.6, 1.1),
    "Slide":   ([1, 4, 10, 16], 90, 7.8, 0.8),
}
shot.hide_render = True
poses_made = []
for clip, (frames, az, dist, tz) in CLIPS.items():
    pose_action(clip)
    shot.hide_render = clip != "Shoot"
    if clip == "Shoot":
        shot.animation_data.action = bpy.data.actions["Shoot_Pulse"]
    set_cam(az, dist=dist, h=1.1, z_target=tz)
    paths = []
    for f in frames:
        paths.append(render(f"{TMP}/{clip}_{f:03d}.png", 360, 420, f))
    cols = min(len(paths), 4 if len(paths) != 6 else 3)
    img = sheet(paths, cols, f"VANGUARD - {clip}", [f"frame {f}" for f in frames])
    out = f"{OUT}/vanguard_anim_{clip.lower()}.png"
    img.save(out)
    poses_made.append(out)
    print(clip, "done")

# ---- 3. combined overview -------------------------------------------------------------
ims = [Image.open(p) for p in [f"{OUT}/vanguard_turnaround.png"] + poses_made]
Wd = max(i.width for i in ims)
tot = sum(i.height for i in ims)
big = Image.new("RGB", (Wd, tot), (20, 30, 60))
y = 0
for i in ims:
    big.paste(i, (0, y)); y += i.height
big.save(f"{OUT}/vanguard_overview.png")

# ---- 4. GIFs ---------------------------------------------------------------------------
def gif(clip, frames, az, dist, tz, name, dur=60, size=(300, 360)):
    pose_action(clip)
    shot.hide_render = clip != "Shoot"
    if clip == "Shoot":
        shot.animation_data.action = bpy.data.actions["Shoot_Pulse"]
    set_cam(az, dist=dist, h=1.1, z_target=tz)
    ims = []
    for f in frames:
        p = render(f"{TMP}/g_{clip}_{f:03d}.png", *size, f)
        ims.append(Image.open(p).convert("P", palette=Image.ADAPTIVE, colors=128))
    ims[0].save(f"{OUT}/{name}", save_all=True, append_images=ims[1:], duration=dur, loop=0, optimize=True)

if not QUICK:
    gif("Run", list(range(1, 25)), 90, 8.4, 0.95, "vanguard_run.gif", 45)
    gif("Jump", list(range(1, 41, 2)), 90, 9.6, 1.15, "vanguard_jump.gif", 80)
    gif("Shoot", list(range(1, 35)), 70, 9.0, 0.95, "vanguard_shoot.gif", 60)
    gif("Idle", list(range(1, 49, 2)), 25, 7.6, 0.95, "vanguard_idle.gif", 70)
print("ALL DONE")
