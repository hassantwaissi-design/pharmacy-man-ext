import bpy
import bmesh
import math
from mathutils import Vector, Matrix

# ==============================================================================
# 0. الإعدادات الرئيسية للفيزياء (اختر نمط الحركة من هنا)
# ==============================================================================
MODE = "COMBAT_RECOIL"   # الخيارات: "COMBAT_RECOIL" | "GRAVITY_DROP" | "WALK_CYCLE"
FPS = 30
GRAVITY = 9.81           # تسارع الجاذبية (م/ث²)
SUBSTEPS = 8             # خطوات التكامل الفيزيائي الفرعية داخل كل فريم لثبات الحسابات

# أبعاد الساقين المطابقة تماماً لسكربت بناء شخصيتك الأصلية
L_THIGH = 0.325
L_SHIN = 0.420
HIP_ROLL_DEG = 7.0       # زاوية الانفراج الجانبي للأرجل في الوضعية البطولية


# ==============================================================================
# 1. محرك النابض والمخمّد الفيزيائي (Mass-Spring-Damper Solver)
# ==============================================================================
class SpringDamper:
    """يحاكي حركة مفصل ذي كتلة ونابض ومخمّد: a = (k*(target-x) - c*v + F) / m"""
    def __init__(self, mass=1.0, stiffness=140.0, damping=14.0, value=0.0):
        self.m = float(mass)
        self.k = float(stiffness)
        self.c = float(damping)
        self.x = float(value)
        self.v = 0.0

    def impulse(self, j):
        """تطبيق دفع صدمي لحظي: Δv = J / m"""
        self.v += float(j) / self.m

    def step(self, target, dt, ext_force=0.0, substeps=SUBSTEPS):
        h = dt / float(substeps)
        for _ in range(substeps):
            force = self.k * (target - self.x) - self.c * self.v + ext_force
            a = force / self.m
            self.v += a * h
            self.x += self.v * h
        return self.x


# ==============================================================================
# 2. أدوات مساعدة للمشهد وحفظ وضعية الراحة (Rest Pose) دون تراكم أخطاء
# ==============================================================================
def clear_fx_collection():
    col = bpy.data.collections.get("Physics_FX")
    if col:
        for obj in list(col.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(col)


def get_fx_collection():
    col = bpy.data.collections.get("Physics_FX")
    if not col:
        col = bpy.data.collections.new("Physics_FX")
        bpy.context.scene.collection.children.link(col)
    return col


def capture_or_restore_rest(obj):
    if obj is None:
        return None
    if obj.animation_data:
        obj.animation_data_clear()
    try:
        if "phys_rest_loc" in obj and "phys_rest_rot" in obj:
            obj.location = Vector(obj["phys_rest_loc"])
            obj.rotation_euler = tuple(obj["phys_rest_rot"])
        else:
            obj["phys_rest_loc"] = [float(v) for v in obj.location]
            obj["phys_rest_rot"] = [float(v) for v in obj.rotation_euler]
    except Exception:
        pass
    return obj.location.copy(), Vector((obj.rotation_euler.x, obj.rotation_euler.y, obj.rotation_euler.z))


def key_loc_rot(obj, frame):
    if obj is None:
        return
    obj.keyframe_insert(data_path="location", frame=frame)
    obj.keyframe_insert(data_path="rotation_euler", frame=frame)


def key_emission(mat_name, strength, frame, clear_first=False):
    mat = bpy.data.materials.get(mat_name)
    if not mat or not mat.node_tree:
        return
    if clear_first and mat.node_tree.animation_data:
        mat.node_tree.animation_data_clear()
    # القيم في هذا الملف مكتوبة على أساس 16 / 13.5، فنقيسها على قوة الخامة الفعلية
    ref = 13.5 if "Amber" in mat_name else 16.0
    for node in mat.node_tree.nodes:
        if node.type == 'BSDF_PRINCIPLED':
            if "phys_base_glow" not in mat:
                mat["phys_base_glow"] = float(node.inputs["Emission Strength"].default_value)
            sock = node.inputs.get("Emission Strength")
            if sock is not None:
                sock.default_value = float(strength) * mat["phys_base_glow"] / ref
                sock.keyframe_insert(data_path="default_value", frame=frame)


def set_hidden(obj, hidden, frame):
    obj.hide_viewport = hidden
    obj.hide_render = hidden
    obj.keyframe_insert(data_path="hide_viewport", frame=frame)
    obj.keyframe_insert(data_path="hide_render", frame=frame)


def get_joint_map():
    names = [
        "Original_Hero_Root", "Pelvis_Joint", "Spine_Joint", "Chest_Joint", "Head_Joint",
        "Shoulder_R", "Elbow_R", "Shoulder_L", "Elbow_L", "Wrist_L",
        "Hip_L", "Knee_L", "Ankle_L", "Hip_R", "Knee_R", "Ankle_R",
        "Cannon_Core_Glow", "Main_Camera",
        "Finger_0_A", "Finger_1_A", "Finger_2_A", "Finger_3_A",
        "Finger_0_B", "Finger_1_B", "Finger_2_B", "Finger_3_B",
        "Thumb_L",
    ]
    joints = {n: bpy.data.objects.get(n) for n in names}
    required = [
        "Original_Hero_Root", "Pelvis_Joint", "Spine_Joint", "Chest_Joint", "Head_Joint",
        "Shoulder_R", "Elbow_R", "Shoulder_L", "Elbow_L",
        "Hip_L", "Knee_L", "Ankle_L", "Hip_R", "Knee_R", "Ankle_R",
    ]
    missing = [r for r in required if joints[r] is None]
    if missing:
        raise RuntimeError(f"يجب تشغيل سكربت بناء الشخصية أولاً! العقد المفقودة: {missing}")
    return joints


def leg_vertical_height(hip_x, knee_x, hip_y=0.0):
    return (L_THIGH * math.cos(hip_x) + L_SHIN * math.cos(hip_x + knee_x)) * math.cos(hip_y)


def leg_forward_offset(hip_x, knee_x):
    return L_THIGH * math.sin(hip_x) + L_SHIN * math.sin(hip_x + knee_x)


# ==============================================================================
# 3. إنشاء مؤثرات البلازما وموجة الصدمة (Pure bmesh - بدون أخطاء Context)
# ==============================================================================
def create_plasma_bolt(name, col, radius_xy=0.048, length_z=0.19):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1.0)
    bmesh.ops.scale(bm, vec=(radius_xy, radius_xy, length_z), verts=bm.verts)
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    mat = bpy.data.materials.get("Mat_Glow_IceCyan")
    if mat:
        obj.data.materials.append(mat)
    col.objects.link(obj)
    return obj


def create_point_light(name, col, color=(0.45, 0.90, 1.0), radius=0.08):
    ld = bpy.data.lights.new(name + "_Data", type='POINT')
    ld.color = color
    glow = bpy.data.materials.get("Mat_Glow_IceCyan")   # لون الضوء يتبع لون طاقة الشخصية
    if glow:
        ld.color = glow.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value[:3]
    ld.shadow_soft_size = radius
    ld.energy = 0.0
    lo = bpy.data.objects.new(name, ld)
    col.objects.link(lo)
    return lo


def create_shockwave_ring(name, col, major_r=0.35, minor_r=0.025):
    bm = bmesh.new()
    m_seg, n_seg = 64, 14
    ring_verts = []
    for i in range(m_seg):
        th = 2.0 * math.pi * i / m_seg
        ct, st = math.cos(th), math.sin(th)
        row = []
        for j in range(n_seg):
            ph = 2.0 * math.pi * j / n_seg
            cp, sp = math.cos(ph), math.sin(ph)
            r = major_r + minor_r * cp
            row.append(bm.verts.new((r * ct, r * st, minor_r * sp * 0.25)))
        ring_verts.append(row)
    for i in range(m_seg):
        ni = (i + 1) % m_seg
        for j in range(n_seg):
            nj = (j + 1) % n_seg
            bm.faces.new((ring_verts[i][j], ring_verts[ni][j], ring_verts[ni][nj], ring_verts[i][nj]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    mat = bpy.data.materials.get("Mat_Glow_IceCyan")
    if mat:
        obj.data.materials.append(mat)
    col.objects.link(obj)
    return obj


# ==============================================================================
# 4. النمط الأول: القتال والارتداد الفيزيائي مع إطلاق مقذوفات بلازما حقيقية
# ==============================================================================
def simulate_combat_recoil(joints, rest, fx_col):
    scene = bpy.context.scene
    start_f, end_f = 1, 150
    scene.frame_start = start_f
    scene.frame_end = end_f
    dt = 1.0 / FPS

    # جدول الطلقات: (رقم الفريم، سرعة المقذوف، معامل قوة الارتداد، شدة الوميض)
    shots = [
        (48, 8.8, 1.00, 140.0),   # طلقة أولى سريعة
        (92, 10.6, 1.38, 220.0),  # طلقة ثانية مشحونة أثقل
    ]

    # تجهيز نوابض المفاصل (Mass, Stiffness, Damping)
    sp = {
        "elbow_r_x":    SpringDamper(1.0, 165.0, 11.5),
        "shoulder_r_x": SpringDamper(2.0, 145.0, 16.0),
        "shoulder_r_y": SpringDamper(1.8, 130.0, 15.0),
        "chest_x":      SpringDamper(3.2, 185.0, 24.0),
        "chest_z":      SpringDamper(2.8, 155.0, 21.0),
        "spine_x":      SpringDamper(3.5, 200.0, 28.0),
        "pelvis_y":     SpringDamper(5.0, 215.0, 36.0),
        "head_x":       SpringDamper(0.9, 120.0, 10.5),
        "head_z":       SpringDamper(0.8, 110.0, 10.0),
        "shoulder_l_x": SpringDamper(1.6, 98.0, 10.0),
        "elbow_l_x":    SpringDamper(1.1, 88.0, 9.0),
        "crouch":       SpringDamper(4.5, 190.0, 30.0),
        "cam_x":        SpringDamper(1.0, 260.0, 16.0),
        "cam_z":        SpringDamper(1.0, 260.0, 16.0),
    }

    # ارتفاع وعمق الساقين الأساسي لتثبيت الأقدام على Z = 0
    hr0_l = rest["Hip_L"][1].x
    kr0_l = rest["Knee_L"][1].x
    hy0_l = rest["Hip_L"][1].y
    z_leg_rest = leg_vertical_height(hr0_l, kr0_l, hy0_l)
    y_leg_rest = leg_forward_offset(hr0_l, kr0_l)

    active_bolts = []
    bolt_specs = []
    for i, (sf, spd, pwr, flash_e) in enumerate(shots):
        b_obj = create_plasma_bolt(f"Plasma_Bolt_{i+1}", fx_col, radius_xy=0.045 * (0.9 + 0.25 * pwr), length_z=0.18 * pwr)
        b_lt = create_point_light(f"Plasma_Light_{i+1}", fx_col, radius=0.10)
        set_hidden(b_obj, True, start_f)
        b_lt.data.energy = 0.0
        b_lt.data.keyframe_insert("energy", frame=start_f)
        bolt_specs.append((sf, spd, pwr, flash_e, b_obj, b_lt))

    key_emission("Mat_Glow_IceCyan", 16.0, start_f, clear_first=True)
    key_emission("Mat_Glow_Amber", 13.5, start_f, clear_first=True)

    for f in range(start_f, end_f + 1):
        t = (f - start_f) * dt
        breath = math.sin(t * 2.1)

        # الأهداف الزاوية الأساسية حسب المرحلة (تنفس -> تجهز/شحن -> استقرار)
        t_el_r_x = 0.0
        t_sh_r_x = -0.02 * breath
        t_crouch = 0.018 * (0.5 - 0.5 * math.cos(t * 2.1))
        t_chest_x = -0.018 * breath
        t_head_z = 0.06 * math.sin(t * 0.9)
        glow_ice = 16.0 + 1.8 * breath
        glow_amb = 13.5 + 1.2 * breath
        jitter_x = 0.0

        # التحضير للطلقة الأولى (26 -> 47)
        if 26 <= f < 48:
            u = (f - 26) / 21.0
            s = u * u * (3.0 - 2.0 * u)
            t_sh_r_x = -0.14 * s       # رفع الكتف/المدفع للأمام
            t_el_r_x = -0.10 * s       # ضبط التسديد أفقياً نحو الهدف
            t_crouch = 0.14 * s        # انخفاض مركز الكتلة لثبات أعلى
            t_chest_x = 0.06 * s       # ميل خفيف للأمام قبل الصدمة
            t_head_z = -0.08 * s       # تثبيت الرأس على اتجاه المدفع
            glow_ice = 16.0 + 42.0 * (u ** 1.7)
            glow_amb = 13.5 + 14.0 * u
            jitter_x = 0.010 * (u ** 2) * math.sin(f * 3.7)

        # التحضير للطلقة الثانية المشحونة (66 -> 91)
        elif 66 <= f < 92:
            u = (f - 66) / 25.0
            s = u * u * (3.0 - 2.0 * u)
            t_sh_r_x = -0.16 * s
            t_el_r_x = -0.11 * s
            t_crouch = 0.18 * s
            t_chest_x = 0.075 * s
            t_head_z = -0.09 * s
            glow_ice = 18.0 + 62.0 * (u ** 1.8)
            glow_amb = 14.5 + 20.0 * u
            jitter_x = 0.015 * (u ** 2) * math.sin(f * 4.3)

        # استعادة الوضعية بعد الطلقة الثانية
        elif f >= 92:
            u = min(1.0, (f - 92) / 36.0)
            decay = (1.0 - u) ** 2
            glow_ice = 16.0 + 18.0 * decay
            glow_amb = 13.5 + 8.0 * decay

        # فحص إطلاق إحدى الطلقات وتطبيق دفع الارتداد الفيزيائي اللحظي
        shot_now = None
        for spec in bolt_specs:
            if f == spec[0]:
                shot_now = spec
                _, _, pwr, _, _, _ = spec
                # صدمات ارتداد معاكسة لاتجاه القذف (-Y)
                sp["elbow_r_x"].impulse(-3.4 * pwr)     # ارتداد فوهة المدفع للأعلى (+Z)
                sp["shoulder_r_x"].impulse(+4.2 * pwr)  # دفع الذراع اليمنى للخلف (+Y)
                sp["shoulder_r_y"].impulse(-1.4 * pwr)  # انحراف خفيف للخارج
                sp["chest_z"].impulse(-3.3 * pwr)       # التواء الجذع حول المحور Z
                sp["chest_x"].impulse(-3.5 * pwr)       # ميل الصدر للخلف
                sp["spine_x"].impulse(-2.2 * pwr)       # امتصاص في أسفل الظهر
                sp["pelvis_y"].impulse(+2.0 * pwr)      # إزاحة مركز الكتلة للخلف
                sp["crouch"].impulse(+3.1 * pwr)        # انضغاط الركبتين
                sp["head_x"].impulse(+1.4 * pwr)        # تأخر قصور الرأس للأمام ثم ارتداده
                sp["shoulder_l_x"].impulse(-2.5 * pwr)  # توازن الذراع اليسرى للأمام
                sp["elbow_l_x"].impulse(-1.6 * pwr)
                sp["cam_x"].impulse(0.65 * pwr * (1.0 if pwr < 1.2 else -1.0))
                sp["cam_z"].impulse(0.75 * pwr)
                glow_ice = 95.0 * pwr

        # تحديث جميع النوابض الفيزيائية
        v_el_r_x = sp["elbow_r_x"].step(t_el_r_x + jitter_x, dt)
        v_sh_r_x = sp["shoulder_r_x"].step(t_sh_r_x, dt)
        v_sh_r_y = sp["shoulder_r_y"].step(0.0, dt)
        v_ch_x   = sp["chest_x"].step(t_chest_x, dt)
        v_ch_z   = sp["chest_z"].step(0.0, dt)
        v_sp_x   = sp["spine_x"].step(0.0, dt)
        v_pel_y  = sp["pelvis_y"].step(0.0, dt)
        v_hd_x   = sp["head_x"].step(0.02 * breath, dt)
        v_hd_z   = sp["head_z"].step(t_head_z, dt)
        v_sh_l_x = sp["shoulder_l_x"].step(0.02 * breath, dt)
        v_el_l_x = sp["elbow_l_x"].step(0.0, dt)
        v_cr     = max(0.0, sp["crouch"].step(t_crouch, dt))
        v_cam_x  = sp["cam_x"].step(0.0, dt)
        v_cam_z  = sp["cam_z"].step(0.0, dt)

        # تطبيق حركة الأرجل مع تثبيت الأقدام على Z = 0
        for side_tag in ("L", "R"):
            hr_loc, hr_rot = rest[f"Hip_{side_tag}"]
            _, kn_rot = rest[f"Knee_{side_tag}"]
            _, an_rot = rest[f"Ankle_{side_tag}"]
            hx = hr_rot.x - v_cr
            kx = kn_rot.x + 2.0 * v_cr
            ax = an_rot.x - v_cr
            joints[f"Hip_{side_tag}"].rotation_euler = (hx, hr_rot.y, hr_rot.z)
            joints[f"Knee_{side_tag}"].rotation_euler = (kx, kn_rot.y, kn_rot.z)
            joints[f"Ankle_{side_tag}"].rotation_euler = (ax, an_rot.y, an_rot.z)

        hx_now = hr0_l - v_cr
        kx_now = kr0_l + 2.0 * v_cr
        dz = leg_vertical_height(hx_now, kx_now, hy0_l) - z_leg_rest
        dy_ik = leg_forward_offset(hx_now, kx_now) - y_leg_rest

        pel_loc, pel_rot = rest["Pelvis_Joint"]
        joints["Pelvis_Joint"].location = (pel_loc.x, pel_loc.y - dy_ik + v_pel_y, pel_loc.z + dz)
        joints["Pelvis_Joint"].rotation_euler = (pel_rot.x + v_sp_x * 0.2, pel_rot.y, pel_rot.z + v_ch_z * 0.25)

        # الجذع والصدر والرأس
        sp_loc, sp_rot = rest["Spine_Joint"]
        joints["Spine_Joint"].rotation_euler = (sp_rot.x + v_sp_x, sp_rot.y, sp_rot.z + v_ch_z * 0.35)

        ch_loc, ch_rot = rest["Chest_Joint"]
        joints["Chest_Joint"].rotation_euler = (ch_rot.x + v_ch_x, ch_rot.y, ch_rot.z + v_ch_z)

        hd_loc, hd_rot = rest["Head_Joint"]
        joints["Head_Joint"].rotation_euler = (hd_rot.x + v_hd_x, hd_rot.y, hd_rot.z + v_hd_z)

        # الذراع اليمنى (المدفع) والذراع اليسرى
        sr_loc, sr_rot = rest["Shoulder_R"]
        joints["Shoulder_R"].rotation_euler = (sr_rot.x + v_sh_r_x, sr_rot.y + v_sh_r_y, sr_rot.z)
        er_loc, er_rot = rest["Elbow_R"]
        joints["Elbow_R"].rotation_euler = (er_rot.x + v_el_r_x, er_rot.y, er_rot.z)

        sl_loc, sl_rot = rest["Shoulder_L"]
        joints["Shoulder_L"].rotation_euler = (sl_rot.x + v_sh_l_x, sl_rot.y, sl_rot.z)
        el_loc, el_rot = rest["Elbow_L"]
        joints["Elbow_L"].rotation_euler = (el_rot.x + v_el_l_x, el_rot.y, el_rot.z)

        # شد قبضة اليد اليسرى أثناء الشحن والارتداد
        grip = min(0.55, max(0.0, v_cr * 2.2))
        for idx in range(4):
            fa = joints.get(f"Finger_{idx}_A")
            if fa:
                _, far = rest[f"Finger_{idx}_A"]
                fa.rotation_euler = (far.x, far.y - grip, far.z)
                key_loc_rot(fa, f)

        # إدخال مفاتيح الحركة للمفاصل
        for jn in (
            "Pelvis_Joint", "Spine_Joint", "Chest_Joint", "Head_Joint",
            "Shoulder_R", "Elbow_R", "Shoulder_L", "Elbow_L",
            "Hip_L", "Knee_L", "Ankle_L", "Hip_R", "Knee_R", "Ankle_R",
        ):
            key_loc_rot(joints[jn], f)

        # اهتزاز خفيف للكاميرا لحظة الانفجار
        cam = joints.get("Main_Camera")
        if cam:
            c_loc, _ = rest["Main_Camera"]
            cam.location = (c_loc.x + v_cam_x * 0.045, c_loc.y, c_loc.z + v_cam_z * 0.045)
            cam.keyframe_insert("location", frame=f)

        # تحديث مصفوفات العالم لتوليد المقذوف من مركز الفوهة الدقيق
        if shot_now is not None:
            bpy.context.view_layer.update()
            sf, spd, pwr, flash_e, b_obj, b_lt = shot_now
            core = joints.get("Cannon_Core_Glow") or joints["Elbow_R"]
            muzzle_pos = core.matrix_world.translation.copy()
            muzzle_dir = (core.matrix_world.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
            active_bolts.append({
                "obj": b_obj,
                "light": b_lt,
                "pos": muzzle_pos + muzzle_dir * 0.08,
                "vel": muzzle_dir * spd,
                "age": 0.0,
                "flash_e": flash_e,
                "start_f": f,
            })

        # تكامل الحركة الباليستية لجميع مقذوفات البلازما النشطة
        for ab in active_bolts:
            b_obj = ab["obj"]
            b_lt = ab["light"]
            ab["age"] += dt
            if ab["age"] < 1.2:
                # جاذبية خفيفة + مقاومة هواء
                ab["vel"].z -= 1.6 * dt
                ab["vel"] *= max(0.0, 1.0 - 0.14 * dt)
                ab["pos"] += ab["vel"] * dt

                # ارتداد طاقي عن الأرض إن لامسها
                if ab["pos"].z < 0.045:
                    ab["pos"].z = 0.045
                    ab["vel"].z = abs(ab["vel"].z) * 0.45

                set_hidden(b_obj, False, f)
                b_obj.location = ab["pos"]
                if ab["vel"].length > 0.01:
                    b_obj.rotation_euler = ab["vel"].normalized().to_track_quat('Z', 'Y').to_euler()
                fade = max(0.01, 1.0 - (ab["age"] / 1.2) ** 2.5)
                b_obj.scale = (fade, fade, fade * 1.15)
                b_obj.keyframe_insert("location", frame=f)
                b_obj.keyframe_insert("rotation_euler", frame=f)
                b_obj.keyframe_insert("scale", frame=f)

                b_lt.location = ab["pos"]
                b_lt.data.energy = ab["flash_e"] * math.exp(-ab["age"] * 4.5)
                b_lt.keyframe_insert("location", frame=f)
                b_lt.data.keyframe_insert("energy", frame=f)
            else:
                set_hidden(b_obj, True, f)
                b_lt.data.energy = 0.0
                b_lt.data.keyframe_insert("energy", frame=f)

        key_emission("Mat_Glow_IceCyan", glow_ice, f)
        key_emission("Mat_Glow_Amber", glow_amb, f)


# ==============================================================================
# 5. النمط الثاني: السقوط الحر والهبوط الثقيل (Gravity Drop & Superhero Landing)
# ==============================================================================
def simulate_gravity_drop(joints, rest, fx_col):
    scene = bpy.context.scene
    start_f, end_f = 1, 120
    scene.frame_start = start_f
    scene.frame_end = end_f
    dt = 1.0 / FPS

    z_air = 2.40
    vz = 0.0
    landed = False
    land_frame = -1

    shock = create_shockwave_ring("Impact_Shockwave", fx_col)
    set_hidden(shock, True, start_f)

    sp = {
        "crouch":       SpringDamper(4.2, 130.0, 22.0),
        "chest_x":      SpringDamper(3.0, 140.0, 20.0),
        "spine_x":      SpringDamper(3.4, 160.0, 24.0),
        "head_x":       SpringDamper(0.9, 100.0, 9.0),
        "shoulder_r_x": SpringDamper(1.9, 115.0, 13.0),
        "shoulder_l_x": SpringDamper(1.6, 95.0, 11.0),
        "elbow_r_x":    SpringDamper(1.0, 140.0, 12.0),
        "cam_z":        SpringDamper(1.0, 220.0, 15.0),
    }

    hr0_l, kr0_l, hy0_l = rest["Hip_L"][1].x, rest["Knee_L"][1].x, rest["Hip_L"][1].y
    z_leg_rest = leg_vertical_height(hr0_l, kr0_l, hy0_l)
    y_leg_rest = leg_forward_offset(hr0_l, kr0_l)

    key_emission("Mat_Glow_IceCyan", 22.0, start_f, clear_first=True)
    root_loc0 = rest["Original_Hero_Root"][0]

    for f in range(start_f, end_f + 1):
        # حساب السقوط الحر ابتداءً من الفريم 6
        if not landed:
            if f >= 6:
                vz -= GRAVITY * dt
                z_air += vz * dt
                if z_air <= 0.0:
                    z_air = 0.0
                    landed = True
                    land_frame = f
                    imp = abs(vz)
                    sp["crouch"].impulse(1.35 * imp)
                    sp["chest_x"].impulse(0.85 * imp)
                    sp["spine_x"].impulse(0.65 * imp)
                    sp["head_x"].impulse(0.55 * imp)
                    sp["shoulder_r_x"].impulse(-0.50 * imp)
                    sp["shoulder_l_x"].impulse(-0.75 * imp)
                    sp["elbow_r_x"].impulse(-0.35 * imp)
                    sp["cam_z"].impulse(-0.60 * imp)

        t_cr = 0.0
        t_ch_x = 0.0
        t_sh_r = 0.0
        t_sh_l = 0.0
        t_hd = 0.0
        glow = 18.0
        if not landed:
            t_cr = -0.06           # امتداد الأرجل بالهواء
            t_sh_r = -0.45         # ارتفاع الذراعين من مقاومة الهواء
            t_sh_l = -0.55
            t_hd = 0.25            # النظر للأسفل نحو نقطة الهبوط
            glow = 28.0
        elif f - land_frame < 30:
            u = (f - land_frame) / 30.0
            s = math.sin(u * math.pi)
            t_cr = 0.42 * (1.0 - u)
            t_ch_x = 0.30 * (1.0 - u)
            glow = 85.0 * (1.0 - u) + 16.0 * u
            t_hd = -0.18 * s

        v_cr = max(-0.08, sp["crouch"].step(t_cr, dt))
        v_ch = sp["chest_x"].step(t_ch_x, dt)
        v_sp = sp["spine_x"].step(t_ch_x * 0.5, dt)
        v_hd = sp["head_x"].step(t_hd, dt)
        v_sr = sp["shoulder_r_x"].step(t_sh_r, dt)
        v_sl = sp["shoulder_l_x"].step(t_sh_l, dt)
        v_er = sp["elbow_r_x"].step(0.0, dt)
        v_cz = sp["cam_z"].step(0.0, dt)

        joints["Original_Hero_Root"].location = (root_loc0.x, root_loc0.y, root_loc0.z + z_air)
        joints["Original_Hero_Root"].keyframe_insert("location", frame=f)

        for tag in ("L", "R"):
            _, hr_rot = rest[f"Hip_{tag}"]
            _, kn_rot = rest[f"Knee_{tag}"]
            _, an_rot = rest[f"Ankle_{tag}"]
            joints[f"Hip_{tag}"].rotation_euler = (hr_rot.x - v_cr, hr_rot.y, hr_rot.z)
            joints[f"Knee_{tag}"].rotation_euler = (kn_rot.x + 2.0 * v_cr, kn_rot.y, kn_rot.z)
            joints[f"Ankle_{tag}"].rotation_euler = (an_rot.x - v_cr, an_rot.y, an_rot.z)

        dz = leg_vertical_height(hr0_l - v_cr, kr0_l + 2.0 * v_cr, hy0_l) - z_leg_rest
        dy_ik = leg_forward_offset(hr0_l - v_cr, kr0_l + 2.0 * v_cr) - y_leg_rest
        pel_loc = rest["Pelvis_Joint"][0]
        joints["Pelvis_Joint"].location = (pel_loc.x, pel_loc.y - dy_ik, pel_loc.z + dz)

        joints["Spine_Joint"].rotation_euler = (rest["Spine_Joint"][1].x + v_sp, rest["Spine_Joint"][1].y, rest["Spine_Joint"][1].z)
        joints["Chest_Joint"].rotation_euler = (rest["Chest_Joint"][1].x + v_ch, rest["Chest_Joint"][1].y, rest["Chest_Joint"][1].z)
        joints["Head_Joint"].rotation_euler = (rest["Head_Joint"][1].x + v_hd, rest["Head_Joint"][1].y, rest["Head_Joint"][1].z)
        joints["Shoulder_R"].rotation_euler = (rest["Shoulder_R"][1].x + v_sr, rest["Shoulder_R"][1].y, rest["Shoulder_R"][1].z)
        joints["Shoulder_L"].rotation_euler = (rest["Shoulder_L"][1].x + v_sl, rest["Shoulder_L"][1].y, rest["Shoulder_L"][1].z)
        joints["Elbow_R"].rotation_euler = (rest["Elbow_R"][1].x + v_er, rest["Elbow_R"][1].y, rest["Elbow_R"][1].z)

        for jn in (
            "Pelvis_Joint", "Spine_Joint", "Chest_Joint", "Head_Joint",
            "Shoulder_R", "Elbow_R", "Shoulder_L",
            "Hip_L", "Knee_L", "Ankle_L", "Hip_R", "Knee_R", "Ankle_R",
        ):
            key_loc_rot(joints[jn], f)

        # موجة الصدمة المتوسعة على سطح المنصة
        if landed and (f - land_frame) <= 22:
            u = (f - land_frame) / 22.0
            set_hidden(shock, False, f)
            sc = 0.25 + 4.0 * (1.0 - (1.0 - u) ** 2.2)
            shock.location = (0.0, 0.0, 0.012)
            shock.scale = (sc, sc, max(0.05, 1.0 - u))
            shock.keyframe_insert("location", frame=f)
            shock.keyframe_insert("scale", frame=f)
        else:
            set_hidden(shock, True, f)

        cam = joints.get("Main_Camera")
        if cam:
            cl = rest["Main_Camera"][0]
            cam.location = (cl.x, cl.y, cl.z + v_cz * 0.02)   # اهتزاز أخف للكاميرا عند الارتطام
            cam.keyframe_insert("location", frame=f)

        key_emission("Mat_Glow_IceCyan", glow, f)


# ==============================================================================
# 6. النمط الثالث: دورة المشي الفيزيائي الثقيل (Weighted Robotic Walk Cycle)
# ==============================================================================
def simulate_walk_cycle(joints, rest):
    scene = bpy.context.scene
    cycle_len = 48
    start_f, end_f = 1, cycle_len * 2
    scene.frame_start = start_f
    scene.frame_end = end_f
    dt = 1.0 / FPS
    omega = 2.0 * math.pi / (cycle_len * dt)

    sp_ch_z = SpringDamper(2.8, 130.0, 18.0)
    sp_hd_x = SpringDamper(0.9, 100.0, 11.0)
    sp_sh_l = SpringDamper(1.6, 110.0, 13.0)
    sp_sh_r = SpringDamper(2.2, 125.0, 16.0)
    sp_pel_x = SpringDamper(4.5, 160.0, 24.0)

    hr0_l, kr0_l, hy0_l = rest["Hip_L"][1].x, rest["Knee_L"][1].x, rest["Hip_L"][1].y
    z_leg_rest = leg_vertical_height(hr0_l, kr0_l, hy0_l)

    # تسخين النوابض لدورة واحدة لتصبح الحلقة سلسة
    for f in range(-cycle_len, end_f + 1):
        phase = f * dt * omega
        s = math.sin(phase)
        c = math.cos(phase)

        swing_l = max(0.0, c)
        swing_r = max(0.0, -c)

        hl_x = hr0_l - 0.34 * s
        kl_x = kr0_l + 0.08 + 0.56 * swing_l
        al_x = -(hl_x + kl_x) + 0.14 * swing_l

        hr_x = hr0_l + 0.34 * s
        kr_x = kr0_l + 0.08 + 0.56 * swing_r
        ar_x = -(hr_x + kr_x) + 0.14 * swing_r

        v_pel_x = sp_pel_x.step(-0.048 * s, dt)          # نقل الوزن فوق الساق المرتكزة
        v_ch_z = sp_ch_z.step(0.14 * s, dt)              # دوران معاكس للصدر
        v_hd_x = sp_hd_x.step(0.05 * math.cos(2 * phase), dt)
        v_sh_l = sp_sh_l.step(-0.34 * s, dt)
        v_sh_r = sp_sh_r.step(+0.18 * s, dt)

        if f < start_f:
            continue

        zl = leg_vertical_height(hl_x, kl_x, hy0_l)
        zr = leg_vertical_height(hr_x, kr_x, hy0_l)
        dz = max(zl, zr) - z_leg_rest

        pel_loc, pel_rot = rest["Pelvis_Joint"]
        joints["Pelvis_Joint"].location = (pel_loc.x + v_pel_x, pel_loc.y, pel_loc.z + dz)
        joints["Pelvis_Joint"].rotation_euler = (pel_rot.x + 0.05, -0.04 * s, pel_rot.z - 0.10 * s)

        joints["Hip_L"].rotation_euler = (hl_x, rest["Hip_L"][1].y, rest["Hip_L"][1].z)
        joints["Knee_L"].rotation_euler = (kl_x, rest["Knee_L"][1].y, rest["Knee_L"][1].z)
        joints["Ankle_L"].rotation_euler = (al_x, rest["Ankle_L"][1].y, rest["Ankle_L"][1].z)

        joints["Hip_R"].rotation_euler = (hr_x, rest["Hip_R"][1].y, rest["Hip_R"][1].z)
        joints["Knee_R"].rotation_euler = (kr_x, rest["Knee_R"][1].y, rest["Knee_R"][1].z)
        joints["Ankle_R"].rotation_euler = (ar_x, rest["Ankle_R"][1].y, rest["Ankle_R"][1].z)

        joints["Chest_Joint"].rotation_euler = (rest["Chest_Joint"][1].x + 0.06, rest["Chest_Joint"][1].y + 0.03 * s, rest["Chest_Joint"][1].z + v_ch_z)
        joints["Head_Joint"].rotation_euler = (rest["Head_Joint"][1].x + v_hd_x, rest["Head_Joint"][1].y, rest["Head_Joint"][1].z - v_ch_z * 0.55)
        joints["Shoulder_L"].rotation_euler = (rest["Shoulder_L"][1].x + v_sh_l, rest["Shoulder_L"][1].y, rest["Shoulder_L"][1].z)
        joints["Shoulder_R"].rotation_euler = (rest["Shoulder_R"][1].x + v_sh_r, rest["Shoulder_R"][1].y, rest["Shoulder_R"][1].z)

        for jn in (
            "Pelvis_Joint", "Chest_Joint", "Head_Joint",
            "Shoulder_L", "Shoulder_R",
            "Hip_L", "Knee_L", "Ankle_L", "Hip_R", "Knee_R", "Ankle_R",
        ):
            key_loc_rot(joints[jn], f)


# ==============================================================================
# 7. التشغيل الرئيسي
# ==============================================================================
def run_physics_animation():
    clear_fx_collection()
    joints = get_joint_map()
    rest = {}
    for name, obj in joints.items():
        if obj is not None:
            rest[name] = capture_or_restore_rest(obj)

    scene = bpy.context.scene
    scene.render.fps = FPS
    fx_col = get_fx_collection()

    if MODE == "COMBAT_RECOIL":
        simulate_combat_recoil(joints, rest, fx_col)
    elif MODE == "GRAVITY_DROP":
        simulate_gravity_drop(joints, rest, fx_col)
    elif MODE == "WALK_CYCLE":
        simulate_walk_cycle(joints, rest)
    else:
        raise ValueError(f"النمط غير مدعوم: {MODE}")

    scene.frame_set(1)
    bpy.context.view_layer.update()
    print(f"تم توليد الحركة الفيزيائية بنجاح بالنمط: {MODE} (Frames: {scene.frame_start}-{scene.frame_end})")


run_physics_animation()
