import bpy
import bmesh
import math
from mathutils import Vector, Matrix

# ==============================================================================
# 0. الإعدادات الرئيسية
# ==============================================================================
POSE = "HEROIC"          # "HEROIC" للوضعية البطولية، أو "A_POSE" للوضعية المحايدة للنمذجة
CLEAR_SCENE = True       # حذف محتويات المشهد الافتراضي قبل البناء
RENDER_WIDTH = 1080
RENDER_HEIGHT = 1440
CYCLES_SAMPLES = 96

# ==============================================================================
# 1. أدوات التنظيف وإدارة المجموعات (Collections) والمفاصل (Empty Joints)
# ==============================================================================
def clear_scene():
    if not CLEAR_SCENE:
        return
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col, do_unlink=True)
    for block_list in (
        bpy.data.meshes,
        bpy.data.curves,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.cameras,
    ):
        for item in list(block_list):
            if item.users == 0:
                block_list.remove(item)


def get_collection(name, parent=None):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    col = bpy.data.collections.new(name)
    if parent is None:
        bpy.context.scene.collection.children.link(col)
    else:
        parent.children.link(col)
    return col


def link_to_col(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def create_empty(name, location=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0), parent=None, col=None, size=0.05):
    emp = bpy.data.objects.new(name, None)
    emp.empty_display_type = 'PLAIN_AXES'
    emp.empty_display_size = size
    emp.location = location
    emp.rotation_euler = rotation
    if col:
        link_to_col(emp, col)
    else:
        bpy.context.scene.collection.objects.link(emp)
    if parent:
        emp.parent = parent
        emp.matrix_parent_inverse = Matrix.Identity(4)
    return emp


# ==============================================================================
# 2. خامات PBR المخصصة لثيم شخصيتك الأصلية (متوافقة مع Blender 3.6 / 4.x / 5.x)
# ==============================================================================
def set_bsdf(bsdf, names, value):
    for n in names:
        if n in bsdf.inputs:
            bsdf.inputs[n].default_value = value
            return


def make_pbr_material(
    name,
    base_color,
    metallic=0.85,
    roughness=0.22,
    noise_scale=65.0,
    rough_var=0.05,
    bump_strength=0.025,
    clearcoat=0.4,
    emission_color=None,
    emission_strength=0.0,
    wear=0.0,
    scratches=0.0,
    carbon=False,
    wear_color=(0.42, 0.44, 0.47),
):
    if name in bpy.data.materials:
        return bpy.data.materials[name]

    mat = bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except Exception:
        pass

    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)

    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (260, 0)
    set_bsdf(bsdf, ["Base Color"], (*base_color, 1.0))
    set_bsdf(bsdf, ["Metallic"], metallic)
    set_bsdf(bsdf, ["Roughness"], roughness)
    set_bsdf(bsdf, ["Specular IOR Level", "Specular"], 0.6)
    set_bsdf(bsdf, ["Coat Weight", "Clearcoat"], clearcoat)
    set_bsdf(bsdf, ["Coat Roughness", "Clearcoat Roughness"], 0.08)

    if emission_color is not None and emission_strength > 0.0:
        set_bsdf(bsdf, ["Emission Color", "Emission"], (*emission_color, 1.0))
        set_bsdf(bsdf, ["Emission Strength"], emission_strength)

    if rough_var > 0.0 or bump_strength > 0.0:
        tex_coord = nodes.new("ShaderNodeTexCoord")
        tex_coord.location = (-600, 0)

        noise = nodes.new("ShaderNodeTexNoise")
        noise.location = (-360, -80)
        noise.inputs["Scale"].default_value = noise_scale
        noise.inputs["Detail"].default_value = 9.0
        noise.inputs["Roughness"].default_value = 0.65
        links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])

        if rough_var > 0.0:
            map_r = nodes.new("ShaderNodeMapRange")
            map_r.location = (-80, -20)
            map_r.inputs["From Min"].default_value = 0.25
            map_r.inputs["From Max"].default_value = 0.78
            map_r.inputs["To Min"].default_value = max(0.03, roughness - rough_var)
            map_r.inputs["To Max"].default_value = min(0.95, roughness + rough_var)
            links.new(noise.outputs["Fac"], map_r.inputs["Value"])
            links.new(map_r.outputs["Result"], bsdf.inputs["Roughness"])

        if bump_strength > 0.0:
            bump = nodes.new("ShaderNodeBump")
            bump.location = (-40, -260)
            bump.inputs["Strength"].default_value = bump_strength
            bump.inputs["Distance"].default_value = 0.002
            links.new(noise.outputs["Fac"], bump.inputs["Height"])
            links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    add_surface_detail(nodes, links, bsdf, base_color, roughness, wear, scratches, carbon, wear_color)
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def add_surface_detail(nodes, links, bsdf, base_color, roughness, wear, scratches, carbon, wear_color):
    """اهتراء الحواف (Pointiness) + خدوش طولية + نسيج كربون: تفاصيل الخامة المعدنية الحقيقية."""
    if wear <= 0.0 and scratches <= 0.0 and not carbon:
        return
    tc = nodes.new("ShaderNodeTexCoord")
    mask = None

    def math_node(op, a, b):
        m = nodes.new("ShaderNodeMath")
        m.operation = op
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                m.inputs[i].default_value = v
            else:
                links.new(v, m.inputs[i])
        return m.outputs[0]

    if wear > 0.0:
        # الحواف البارزة فقط (Pointiness) مقطّعة بضجيج لتبدو كتقشّر طلاء حقيقي
        geo = nodes.new("ShaderNodeNewGeometry")
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.535
        ramp.color_ramp.elements[1].position = 0.585
        links.new(geo.outputs["Pointiness"], ramp.inputs["Fac"])
        chip = nodes.new("ShaderNodeTexNoise")
        chip.inputs["Scale"].default_value = 28.0
        chip.inputs["Detail"].default_value = 6.0
        links.new(tc.outputs["Object"], chip.inputs["Vector"])
        chip_r = nodes.new("ShaderNodeMapRange")
        chip_r.inputs["From Min"].default_value = 0.52
        chip_r.inputs["From Max"].default_value = 0.62
        links.new(chip.outputs["Fac"], chip_r.inputs["Value"])
        edge = math_node("MULTIPLY", ramp.outputs["Color"], chip_r.outputs["Result"])
        mask = math_node("MULTIPLY", edge, wear)

    if scratches > 0.0:
        # خدوش رفيعة ممتدة (ضجيج مضغوط على محور واحد)
        mp = nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1.0, 1.0, 45.0)
        mp.inputs["Rotation"].default_value = (0.4, 0.9, 0.2)
        links.new(tc.outputs["Object"], mp.inputs["Vector"])
        sn = nodes.new("ShaderNodeTexNoise")
        sn.inputs["Scale"].default_value = 22.0
        sn.inputs["Detail"].default_value = 3.0
        links.new(mp.outputs["Vector"], sn.inputs["Vector"])
        sr = nodes.new("ShaderNodeMapRange")
        sr.inputs["From Min"].default_value = 0.70
        sr.inputs["From Max"].default_value = 0.72
        links.new(sn.outputs["Fac"], sr.inputs["Value"])
        scr = math_node("MULTIPLY", sr.outputs["Result"], scratches * 0.35)
        mask = scr if mask is None else math_node("MAXIMUM", mask, scr)

    if mask is not None:
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = 'RGBA'
        mix.inputs[6].default_value = (*base_color, 1.0)
        mix.inputs[7].default_value = (*wear_color, 1.0)
        links.new(mask, mix.inputs["Factor"])
        links.new(mix.outputs[2], bsdf.inputs["Base Color"])
        # المعدن المكشوف أخشن قليلاً من الطلاء المصقول
        r_in = bsdf.inputs["Roughness"]
        prev = r_in.links[0].from_socket if r_in.is_linked else roughness
        links.new(math_node("ADD", prev, math_node("MULTIPLY", mask, 0.22)), r_in)
        # الطبقة الشفافة (Coat) تزول مكان التقشّر
        for cn in ("Coat Weight", "Clearcoat"):
            if cn in bsdf.inputs:
                cw = bsdf.inputs[cn].default_value
                links.new(math_node("MULTIPLY", math_node("SUBTRACT", 1.0, mask), cw), bsdf.inputs[cn])
                break

    if carbon:
        # نسيج ألياف الكربون المحبوك (Twill) للبدلة الداخلية
        ch = nodes.new("ShaderNodeTexChecker")
        ch.inputs["Scale"].default_value = 260.0
        ch.inputs["Color1"].default_value = (*base_color, 1.0)
        ch.inputs["Color2"].default_value = tuple(min(1.0, c * 2.2) for c in base_color) + (1.0,)
        links.new(tc.outputs["Object"], ch.inputs["Vector"])
        if not bsdf.inputs["Base Color"].is_linked:
            links.new(ch.outputs["Color"], bsdf.inputs["Base Color"])
        bp = nodes.new("ShaderNodeBump")
        bp.inputs["Strength"].default_value = 0.22
        bp.inputs["Distance"].default_value = 0.0008
        links.new(ch.outputs["Fac"], bp.inputs["Height"])
        links.new(bp.outputs["Normal"], bsdf.inputs["Normal"])


def create_materials():
    return {
        # الدرع الأسود الأوبسيدي اللامع
        "obsidian": make_pbr_material(
            "Mat_Armor_Obsidian", (0.018, 0.020, 0.026),
            metallic=0.88, roughness=0.17, noise_scale=70.0, rough_var=0.06, bump_strength=0.022, clearcoat=0.85,
            wear=0.7, scratches=0.5
        ),
        # الأجزاء المطفية/الكربون للبطن والبدلة الداخلية
        "undersuit": make_pbr_material(
            "Mat_Undersuit_Carbon", (0.032, 0.035, 0.042),
            metallic=0.35, roughness=0.52, noise_scale=180.0, rough_var=0.07, bump_strength=0.0, clearcoat=0.05,
            carbon=True
        ),
        # الكروم الفضي المصقول (الفك، الحزام، الركبتين، حواف المدفع)
        "chrome": make_pbr_material(
            "Mat_Metal_Chrome", (0.58, 0.61, 0.67),
            metallic=0.96, roughness=0.26, noise_scale=95.0, rough_var=0.06, bump_strength=0.020, clearcoat=0.1,
            scratches=0.5, wear_color=(0.80, 0.82, 0.85)
        ),
        # المعدن الرمادي الداكن للمفاصل وأغلفة المدفع والكاحلين
        "gunmetal": make_pbr_material(
            "Mat_Metal_Gunmetal", (0.12, 0.13, 0.155),
            metallic=0.90, roughness=0.32, noise_scale=110.0, rough_var=0.06, bump_strength=0.030, clearcoat=0.15,
            wear=0.6, scratches=0.5, wear_color=(0.48, 0.50, 0.53)
        ),
        # النحاسي البرتقالي المصقول (حلقات العضدين، طوق المدفع، حافة النعل)
        "orange_metal": make_pbr_material(
            "Mat_Accent_CopperOrange", (0.88, 0.36, 0.08),
            metallic=0.94, roughness=0.24, noise_scale=85.0, rough_var=0.05, bump_strength=0.024, clearcoat=0.30,
            wear=1.0, scratches=0.5, wear_color=(0.60, 0.58, 0.55)
        ),
        # النعل المطاطي السفلي
        "rubber": make_pbr_material(
            "Mat_Sole_Rubber", (0.025, 0.027, 0.032),
            metallic=0.08, roughness=0.80, noise_scale=160.0, rough_var=0.05, bump_strength=0.045, clearcoat=0.0
        ),
        # الإضاءة البيضاء المزرقة الجليدية (القناع، الصدر، الحزام، الساعد، المدفع، المنصة)
        "glow_ice": make_pbr_material(
            "Mat_Glow_IceCyan", (0.30, 0.82, 1.0),
            metallic=0.0, roughness=0.08, noise_scale=0.0, rough_var=0.0, bump_strength=0.0, clearcoat=0.6,
            emission_color=(0.22, 0.78, 1.0), emission_strength=7.0
        ),
        # الإضاءة البرتقالية الكهرمانية الدافئة (مربعات الساقين الأمامية)
        "glow_amber": make_pbr_material(
            "Mat_Glow_Amber", (1.0, 0.56, 0.14),
            metallic=0.0, roughness=0.10, noise_scale=0.0, rough_var=0.0, bump_strength=0.0, clearcoat=0.5,
            emission_color=(1.0, 0.45, 0.08), emission_strength=6.0
        ),
        # سطح المنصة الدائرية الداكنة
        "pedestal": make_pbr_material(
            "Mat_Pedestal_Dark", (0.022, 0.024, 0.028),
            metallic=0.70, roughness=0.42, noise_scale=48.0, rough_var=0.10, bump_strength=0.030, clearcoat=0.10,
            wear=0.5, scratches=0.5, wear_color=(0.20, 0.21, 0.23)
        ),
        # أرضية الاستوديو المطفية
        "floor": make_pbr_material(
            "Mat_Studio_Floor", (0.020, 0.021, 0.024),
            metallic=0.0, roughness=0.55, noise_scale=20.0, rough_var=0.08, bump_strength=0.0, clearcoat=0.0
        ),
        # خطوط فواصل الألواح الغائرة
        "seam": make_pbr_material(
            "Mat_Panel_Seam", (0.004, 0.004, 0.005),
            metallic=0.2, roughness=0.65, noise_scale=0.0, rough_var=0.0, bump_strength=0.0, clearcoat=0.0
        ),
    }


# ==============================================================================
# 3. أدوات بناء الهندسة النقية (Pure bmesh)
# ==============================================================================
def finalize_mesh(
    bm,
    name,
    mat=None,
    col=None,
    parent=None,
    location=(0.0, 0.0, 0.0),
    rotation=(0.0, 0.0, 0.0),
    smooth=True,
    bevel_width=0.0,
    bevel_segments=2,
    subsurf=0,
    solidify=0.0,
    recalc_normals=True,
):
    if recalc_normals:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm.to_mesh(mesh)
    bm.free()

    if smooth and len(mesh.polygons) > 0:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    obj.rotation_euler = rotation
    if mat:
        obj.data.materials.append(mat)
    if col:
        link_to_col(obj, col)
    else:
        bpy.context.scene.collection.objects.link(obj)
    if parent:
        obj.parent = parent
        obj.matrix_parent_inverse = Matrix.Identity(4)

    if solidify > 0.0:
        m_sol = obj.modifiers.new("Solidify", 'SOLIDIFY')
        m_sol.thickness = solidify
        m_sol.offset = 1.0
        m_sol.use_even_offset = True

    if bevel_width > 0.0:
        m_bev = obj.modifiers.new("Bevel", 'BEVEL')
        m_bev.width = bevel_width
        m_bev.segments = bevel_segments
        m_bev.limit_method = 'ANGLE'
        m_bev.angle_limit = math.radians(30.0)
        m_bev.use_clamp_overlap = True

    if subsurf > 0:
        m_sub = obj.modifiers.new("Subsurf", 'SUBSURF')
        m_sub.levels = subsurf
        m_sub.render_levels = subsurf

    return obj


def make_box(name, size=(0.1, 0.1, 0.1), **kwargs):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    return finalize_mesh(bm, name, **kwargs)


def make_cyl(name, r1=0.05, r2=0.05, height=0.1, segments=32, **kwargs):
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=segments,
        radius1=r1, radius2=r2, depth=height
    )
    return finalize_mesh(bm, name, **kwargs)


def make_sphere(name, radius=(0.05, 0.05, 0.05), seg_u=36, seg_v=24, **kwargs):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg_u, v_segments=seg_v, radius=1.0)
    if isinstance(radius, (int, float)):
        radius = (radius, radius, radius)
    bmesh.ops.scale(bm, vec=radius, verts=bm.verts)
    return finalize_mesh(bm, name, **kwargs)


def make_torus(name, major_r=0.08, minor_r=0.015, scale_z=1.0, major_seg=48, minor_seg=14, **kwargs):
    bm = bmesh.new()
    ring_verts = []
    for i in range(major_seg):
        theta = 2.0 * math.pi * i / major_seg
        ct, st = math.cos(theta), math.sin(theta)
        verts = []
        for j in range(minor_seg):
            phi = 2.0 * math.pi * j / minor_seg
            cp, sp = math.cos(phi), math.sin(phi)
            r = major_r + minor_r * cp
            v = bm.verts.new((r * ct, r * st, minor_r * sp * scale_z))
            verts.append(v)
        ring_verts.append(verts)

    for i in range(major_seg):
        ni = (i + 1) % major_seg
        for j in range(minor_seg):
            nj = (j + 1) % minor_seg
            bm.faces.new((
                ring_verts[i][j],
                ring_verts[ni][j],
                ring_verts[ni][nj],
                ring_verts[i][nj],
            ))
    return finalize_mesh(bm, name, **kwargs)


def make_loft(
    name,
    rings,
    segments=32,
    cap_bottom=True,
    cap_top=True,
    squash_y_neg=1.0,
    squash_y_pos=1.0,
    default_sq=0.0,
    **kwargs,
):
    bm = bmesh.new()
    ring_verts = []
    for ring in rings:
        cx, cy, cz, rx, ry = ring[:5]
        sq = ring[5] if len(ring) > 5 else default_sq
        exp_p = max(0.32, 1.0 - sq * 0.65)
        verts = []
        for i in range(segments):
            ang = 2.0 * math.pi * i / segments
            ca, sa = math.cos(ang), math.sin(ang)
            sx = math.copysign(abs(ca) ** exp_p, ca)
            sy = math.copysign(abs(sa) ** exp_p, sa)
            sy *= squash_y_neg if sy < 0 else squash_y_pos
            verts.append(bm.verts.new((cx + sx * rx, cy + sy * ry, cz)))
        ring_verts.append(verts)

    for r_i in range(len(ring_verts) - 1):
        r0, r1 = ring_verts[r_i], ring_verts[r_i + 1]
        for i in range(segments):
            ni = (i + 1) % segments
            bm.faces.new((r0[i], r0[ni], r1[ni], r1[i]))

    if cap_bottom and ring_verts:
        bm.faces.new(list(reversed(ring_verts[0])))
    if cap_top and ring_verts:
        bm.faces.new(ring_verts[-1])

    return finalize_mesh(bm, name, **kwargs)


def make_arc_plate(
    name, center=(0.0, 0.0, 0.0), radii=(0.15, 0.15, 0.16),
    theta_deg=(-45, 45), phi_deg=(0, 20), seg_u=28, seg_v=8, **kwargs
):
    """ينشئ شريحة درع أو قناعاً منحنياً يلتف بدقة على سطح بيضاوي أمامي (-Y)."""
    bm = bmesh.new()
    cx, cy, cz = center
    rx, ry, rz = radii
    t0, t1 = math.radians(theta_deg[0]), math.radians(theta_deg[1])
    p0, p1 = math.radians(phi_deg[0]), math.radians(phi_deg[1])

    grid = []
    for iv in range(seg_v + 1):
        phi = p0 + (p1 - p0) * (iv / seg_v)
        cp, sp = math.cos(phi), math.sin(phi)
        row = []
        for iu in range(seg_u + 1):
            theta = t0 + (t1 - t0) * (iu / seg_u)
            st, ct = math.sin(theta), math.cos(theta)
            row.append(bm.verts.new((cx + rx * cp * st, cy - ry * cp * ct, cz + rz * sp)))
        grid.append(row)

    c_vec = Vector(center)
    for iv in range(seg_v):
        for iu in range(seg_u):
            f = bm.faces.new((
                grid[iv][iu],
                grid[iv][iu + 1],
                grid[iv + 1][iu + 1],
                grid[iv + 1][iu],
            ))
            if (f.calc_center_median() - c_vec).dot(f.normal) < 0:
                f.normal_flip()

    kwargs.setdefault("recalc_normals", False)
    return finalize_mesh(bm, name, **kwargs)


def make_tube(name, points, radius=0.006, mat=None, col=None, parent=None, cyclic=False):
    crv = bpy.data.curves.new(name + "_Crv", type='CURVE')
    crv.dimensions = '3D'
    crv.bevel_depth = radius
    crv.bevel_resolution = 4
    crv.resolution_u = 16
    crv.use_fill_caps = True

    sp_type = 'NURBS' if len(points) >= 3 else 'POLY'
    sp = crv.splines.new(sp_type)
    sp.points.add(len(points) - 1)
    for i, pt in enumerate(points):
        sp.points[i].co = (pt[0], pt[1], pt[2], 1.0)
    sp.use_cyclic_u = cyclic
    if sp_type == 'NURBS':
        sp.use_endpoint_u = not cyclic
        sp.order_u = min(4, len(points))

    if mat:
        crv.materials.append(mat)
    obj = bpy.data.objects.new(name, crv)
    if col:
        link_to_col(obj, col)
    else:
        bpy.context.scene.collection.objects.link(obj)
    if parent:
        obj.parent = parent
        obj.matrix_parent_inverse = Matrix.Identity(4)
    return obj


def seam_ring(name, radius, z, mats, col, parent, location_xy=(0.0, 0.0), rotation=(0.0, 0.0, 0.0), minor=0.0022):
    """خط فاصل غائر رفيع يلتف حول قطعة درع (Panel line)."""
    return make_torus(
        name, major_r=radius, minor_r=minor, major_seg=48, minor_seg=6,
        location=(location_xy[0], location_xy[1], z), rotation=rotation,
        mat=mats["seam"], col=col, parent=parent
    )


def vent_grill(name, center, mats, col, parent, count=5, size=(0.050, 0.010, 0.006), gap=0.011, rotation=(0, 0, 0), frame=True):
    """شبكة فتحات تبريد: إطار معدني + شرائح سوداء."""
    cx, cy, cz = center
    if frame:
        make_box(
            name + "_Frame", size=(size[0] + 0.014, size[1], count * gap + 0.010),
            location=(cx, cy + 0.002, cz), rotation=rotation,
            mat=mats["gunmetal"], col=col, parent=parent, bevel_width=0.002
        )
    for i in range(count):
        dz = (i - (count - 1) / 2.0) * gap
        make_box(
            f"{name}_{i}", size=(size[0], size[1], size[2]),
            location=(cx, cy - 0.002, cz + dz), rotation=rotation,
            mat=mats["seam"], col=col, parent=parent
        )


# ==============================================================================
# 4. المنصة الدائرية بالحلقة المضيئة
# ==============================================================================
def build_pedestal(mats, col):
    make_cyl(
        "Pedestal_Outer_Base", r1=0.63, r2=0.60, height=0.052, segments=72,
        location=(0, 0, -0.044), mat=mats["pedestal"], col=col, bevel_width=0.008, bevel_segments=3
    )
    make_cyl(
        "Pedestal_Inner_Plate", r1=0.52, r2=0.51, height=0.024, segments=72,
        location=(0, 0, -0.012), mat=mats["pedestal"], col=col, bevel_width=0.005, bevel_segments=3
    )
    # حلقة الإضاءة البيضاء المزرقة المميزة فوق المنصة
    make_torus(
        "Pedestal_Glow_Ring", major_r=0.518, minor_r=0.015, scale_z=0.35, major_seg=80, minor_seg=14,
        location=(0, 0, -0.001), mat=mats["glow_ice"], col=col
    )
    for i in range(4):
        ang = i * (math.pi / 2.0) + math.pi / 4.0
        px, py = math.cos(ang) * 0.568, math.sin(ang) * 0.568
        make_box(
            f"Pedestal_Clasp_{i}", size=(0.042, 0.026, 0.014),
            location=(px, py, -0.018), rotation=(0, 0, ang),
            mat=mats["gunmetal"], col=col, bevel_width=0.002
        )
    seam_ring("Pedestal_Seam", 0.585, -0.018, mats, col, None)


# ==============================================================================
# 5. الجذع والبطن والحوض والظهر الأنيق (بدون حقيبة نفاثة)
# ==============================================================================
def build_torso_and_pelvis(root, mats, col):
    pelvis = create_empty("Pelvis_Joint", location=(0.0, 0.0, 0.94), parent=root, col=col)

    # درع الحوض (أوبسيدي أسود)
    make_loft(
        "Pelvis_Armor",
        rings=[
            (0.0, 0.00, -0.072, 0.068, 0.074, 0.25),
            (0.0, -0.004, -0.018, 0.130, 0.106, 0.30),
            (0.0, 0.00, 0.055, 0.144, 0.112, 0.34),
            (0.0, 0.00, 0.095, 0.136, 0.106, 0.32),
        ],
        segments=32, mat=mats["obsidian"], col=col, parent=pelvis, bevel_width=0.004, subsurf=1
    )
    # حزام الكروم الفضي مع الإبزيم المضيء بالأبيض المزرق
    make_cyl(
        "Waist_Chrome_Belt", r1=0.139, r2=0.135, height=0.036, segments=36,
        location=(0.0, 0.0, 0.112), mat=mats["chrome"], col=col, parent=pelvis, bevel_width=0.004
    )
    make_box(
        "Belt_Buckle_Frame", size=(0.088, 0.028, 0.038),
        location=(0.0, -0.112, 0.112), mat=mats["gunmetal"], col=col, parent=pelvis, bevel_width=0.005
    )
    make_box(
        "Belt_Buckle_Glow", size=(0.068, 0.016, 0.022),
        location=(0.0, -0.123, 0.112), mat=mats["glow_ice"], col=col, parent=pelvis, bevel_width=0.003
    )

    # البطن الميكانيكي المقسّم إلى ألواح عضلية مدرعة (Segmented Abs)
    spine = create_empty("Spine_Joint", location=(0.0, 0.0, 0.13), parent=pelvis, col=col)
    make_loft(
        "Abdomen_Undersuit",
        rings=[
            (0.0, 0.0, -0.01, 0.120, 0.096, 0.30),
            (0.0, -0.004, 0.07, 0.132, 0.106, 0.30),
            (0.0, -0.008, 0.145, 0.146, 0.116, 0.30),
        ],
        segments=32, mat=mats["undersuit"], col=col, parent=spine
    )
    for row_i in range(3):
        rz = 0.024 + row_i * 0.044
        rw = 0.068 + row_i * 0.006
        ry = -0.096 - row_i * 0.006
        for side in (-1, 1):
            make_box(
                f"Ab_Plate_{row_i}_{'L' if side > 0 else 'R'}",
                size=(rw, 0.030, 0.034),
                location=(side * (rw * 0.56), ry, rz),
                rotation=(math.radians(-4), 0.0, side * math.radians(-10)),
                mat=mats["obsidian"], col=col, parent=spine, bevel_width=0.006, bevel_segments=3
            )

    # الصدر العريض (أوبسيدي أسود لامع + علامة الإضاءة العمودية والشريط الأفقي)
    chest = create_empty("Chest_Joint", location=(0.0, 0.0, 0.155), parent=spine, col=col)
    make_loft(
        "Chest_Armor_Shell",
        rings=[
            (0.0, -0.010, -0.005, 0.146, 0.118, 0.32),
            (0.0, -0.012, 0.080, 0.190, 0.140, 0.38),
            (0.0, -0.005, 0.170, 0.198, 0.136, 0.34),
            (0.0, 0.002, 0.228, 0.162, 0.110, 0.28),
        ],
        segments=36, mat=mats["obsidian"], col=col, parent=chest, bevel_width=0.005, subsurf=1
    )
    # الشريط العمودي المضيء العريض وسط الصدر
    make_box(
        "Chest_Glow_Vertical_Bezel", size=(0.048, 0.022, 0.128),
        location=(0.0, -0.146, 0.142), rotation=(math.radians(-8), 0.0, 0.0),
        mat=mats["gunmetal"], col=col, parent=chest, bevel_width=0.004
    )
    make_box(
        "Chest_Glow_Vertical", size=(0.032, 0.016, 0.116),
        location=(0.0, -0.154, 0.142), rotation=(math.radians(-8), 0.0, 0.0),
        mat=mats["glow_ice"], col=col, parent=chest, bevel_width=0.004
    )
    # الشريط الأفقي المضيء أسفل الصدر الملتف حول الجانبين
    make_tube(
        "Chest_Glow_Horizontal",
        [
            (-0.155, -0.088, 0.056),
            (-0.088, -0.142, 0.078),
            (0.0, -0.156, 0.082),
            (0.088, -0.142, 0.078),
            (0.155, -0.088, 0.056),
        ],
        radius=0.0068, mat=mats["glow_ice"], col=col, parent=chest
    )
    # شرائط التثبيت الكرومية الجانبية للصدر والرقبة
    for side in (-1, 1):
        make_cyl(
            f"Chest_Bolt_{'L' if side > 0 else 'R'}", r1=0.010, r2=0.008, height=0.018, segments=16,
            location=(side * 0.152, -0.110, 0.172), rotation=(math.pi / 2.0, 0.0, side * math.radians(-30)),
            mat=mats["chrome"], col=col, parent=chest
        )

    # فتحات تبريد صغيرة أعلى الصدر + فواصل ألواح الصدر
    for side in (-1, 1):
        t = "L" if side > 0 else "R"
        vent_grill(
            f"Chest_Vent_{t}", (side * 0.092, -0.140, 0.196), mats, col, chest, count=4,
            size=(0.040, 0.010, 0.005), gap=0.010, rotation=(math.radians(-14), 0.0, side * math.radians(-18))
        )
        make_tube(
            f"Chest_Seam_{t}",
            [(side * 0.035, -0.152, 0.215), (side * 0.060, -0.150, 0.150), (side * 0.075, -0.146, 0.098), (side * 0.150, -0.100, 0.090)],
            radius=0.0022, mat=mats["seam"], col=col, parent=chest
        )
    seam_ring("Waist_Seam", 0.142, 0.0, mats, col, chest)

    # ظهر أنيق مدرّع بفقرات كرومية وشريط طاقة عمودي رفيع (بدون أجنحة)
    make_box(
        "Back_Spine_Plate", size=(0.115, 0.044, 0.165),
        location=(0.0, 0.132, 0.115), mat=mats["gunmetal"], col=col, parent=chest, bevel_width=0.008
    )
    make_box(
        "Back_Spine_Glow", size=(0.014, 0.016, 0.120),
        location=(0.0, 0.152, 0.115), mat=mats["glow_ice"], col=col, parent=chest, bevel_width=0.003
    )

    # طوق الرقبة والرقبة الميكانيكية المحززة
    make_cyl(
        "Neck_Collar_Chrome", r1=0.092, r2=0.082, height=0.028, segments=32,
        location=(0.0, 0.0, 0.232), mat=mats["chrome"], col=col, parent=chest, bevel_width=0.004
    )
    for i in range(4):
        make_cyl(
            f"Neck_Rib_{i}", r1=0.056 - i * 0.001, r2=0.054 - i * 0.001, height=0.018, segments=28,
            location=(0.0, 0.002, 0.252 + i * 0.019), mat=mats["undersuit"], col=col, parent=chest, bevel_width=0.0025
        )
    return pelvis, chest


# ==============================================================================
# 6. الرأس والخوذة المغلقة ذات القناع المضيء (بدون وجه بشري)
# ==============================================================================
def build_helmet_head(chest, mats, col):
    head = create_empty("Head_Joint", location=(0.0, 0.0, 0.275), parent=chest, col=col)
    hc = (0.0, 0.005, 0.145)
    rx, ry, rz = 0.142, 0.150, 0.162

    # قبة الخوذة السوداء الأوبسيدية المغلقة بالكامل
    make_sphere(
        "Helmet_Core_Dome", radius=(rx, ry, rz), seg_u=44, seg_v=30,
        location=hc, mat=mats["obsidian"], col=col, parent=head, subsurf=1
    )

    # خلفية داكنة غائرة حول القناع
    make_arc_plate(
        "Visor_Backing_Recess", center=hc, radii=(rx + 0.002, ry + 0.002, rz + 0.002),
        theta_deg=(-51, 51), phi_deg=(1, 21), seg_u=32, seg_v=6,
        solidify=0.005, mat=mats["gunmetal"], col=col, parent=head, bevel_width=0.0015
    )

    # الشريط المضيء الجليدي الأفقي العريض (Visor)
    make_arc_plate(
        "Visor_Glow_Band", center=hc, radii=(rx + 0.005, ry + 0.005, rz + 0.005),
        theta_deg=(-48, 48), phi_deg=(4.5, 17.5), seg_u=32, seg_v=6,
        solidify=0.005, mat=mats["glow_ice"], col=col, parent=head, bevel_width=0.002
    )

    # إطار الحاجب العلوي والسفلي المصقول بالكروم
    make_arc_plate(
        "Visor_Chrome_Brow", center=hc, radii=(rx + 0.007, ry + 0.007, rz + 0.007),
        theta_deg=(-53, 53), phi_deg=(18.5, 25.0), seg_u=32, seg_v=4,
        solidify=0.009, mat=mats["chrome"], col=col, parent=head, bevel_width=0.0025
    )
    make_arc_plate(
        "Visor_Chrome_LowerRim", center=hc, radii=(rx + 0.006, ry + 0.006, rz + 0.006),
        theta_deg=(-51, 51), phi_deg=(-2.0, 3.8), seg_u=32, seg_v=4,
        solidify=0.008, mat=mats["chrome"], col=col, parent=head, bevel_width=0.002
    )

    # واقي الذقن الفكي الكرومي الأنيق أسفل القناع
    make_arc_plate(
        "Helmet_Jaw_Chrome", center=hc, radii=(rx + 0.001, ry + 0.004, rz - 0.001),
        theta_deg=(-36, 36), phi_deg=(-48, -28), seg_u=24, seg_v=6,
        solidify=0.011, mat=mats["chrome"], col=col, parent=head, bevel_width=0.003
    )

    # ألواح الخدّين المعدنية بفتحات تهوية (كما في الصورة المرجعية)
    for side in (-1, 1):
        t = "L" if side > 0 else "R"
        th = (32, 62) if side > 0 else (-62, -32)
        make_arc_plate(
            f"Helmet_Cheek_Plate_{t}", center=hc, radii=(rx + 0.004, ry + 0.004, rz + 0.003),
            theta_deg=th, phi_deg=(-36, -3), seg_u=10, seg_v=8,
            solidify=0.009, mat=mats["gunmetal"], col=col, parent=head, bevel_width=0.002
        )
    # لوح جبهة مثلثي صغير أسفل الزعنفة
    make_loft(
        "Helmet_Brow_Wedge",
        rings=[
            (0.0, -0.150, 0.205, 0.026, 0.010, 0.6),
            (0.0, -0.138, 0.255, 0.012, 0.012, 0.6),
        ],
        segments=12, mat=mats["gunmetal"], col=col, parent=head, bevel_width=0.002
    )
    seam_ring("Helmet_Seam_Back", 0.150, 0.145, mats, col, head, location_xy=(0.0, 0.035), rotation=(0.0, math.pi / 2.0, 0.0), minor=0.0018)

    # الزعنفة المركزية الحادة الصغيرة أعلى تاج الخوذة
    make_loft(
        "Helmet_Crown_Crest",
        rings=[
            (0.0, -0.095, 0.258, 0.022, 0.036, 0.55),
            (0.0, -0.025, 0.305, 0.028, 0.048, 0.65),
            (0.0, 0.055, 0.312, 0.026, 0.044, 0.65),
            (0.0, 0.130, 0.268, 0.018, 0.030, 0.55),
        ],
        segments=18, mat=mats["obsidian"], col=col, parent=head, bevel_width=0.003, subsurf=1
    )
    make_box(
        "Helmet_Crest_Trim", size=(0.018, 0.138, 0.012),
        location=(0.0, 0.020, 0.340), rotation=(math.radians(8), 0.0, 0.0),
        mat=mats["chrome"], col=col, parent=head, bevel_width=0.0025
    )

    # أقراص الأذنين الدائرية الكرومية + فتحات التهوية الجانبية
    for side in (-1, 1):
        tag = "L" if side > 0 else "R"
        rot_y = math.pi / 2.0 if side > 0 else -math.pi / 2.0
        make_cyl(
            f"Helmet_Ear_Base_{tag}", r1=0.056, r2=0.048, height=0.034, segments=32,
            location=(side * 0.145, 0.005, 0.142), rotation=(0, rot_y, 0),
            mat=mats["chrome"], col=col, parent=head, bevel_width=0.004
        )
        make_cyl(
            f"Helmet_Ear_Core_{tag}", r1=0.034, r2=0.032, height=0.024, segments=28,
            location=(side * 0.156, 0.005, 0.142), rotation=(0, rot_y, 0),
            mat=mats["gunmetal"], col=col, parent=head, bevel_width=0.002
        )
        # فتحات جانبية مائلة أسفل الأذنين
        for v_i in range(3):
            make_box(
                f"Cheek_Vent_{tag}_{v_i}", size=(0.012, 0.024, 0.006),
                location=(side * 0.124, -0.058 + v_i * 0.022, 0.068),
                rotation=(math.radians(22), 0.0, side * math.radians(-28)),
                mat=mats["gunmetal"], col=col, parent=head, bevel_width=0.001
            )


# ==============================================================================
# 7. الأكتاف الدائرية + الحلقات البرتقالية النحاسية المميزة للعضدين
# ==============================================================================
def build_shoulder_and_bicep(shoulder_parent, side, mats, col):
    tag = "L" if side > 0 else "R"
    # مفصل الكتف الداخلي
    make_sphere(
        f"Shoulder_Joint_{tag}", radius=0.055, seg_u=24, seg_v=18,
        location=(0, 0, 0), mat=mats["gunmetal"], col=col, parent=shoulder_parent
    )
    # قبة الكتف السوداء اللامعة المستديرة المميزة للتصميم
    make_sphere(
        f"Shoulder_Dome_{tag}", radius=(0.095, 0.098, 0.092), seg_u=32, seg_v=24,
        location=(side * 0.042, 0.0, 0.018), mat=mats["obsidian"], col=col, parent=shoulder_parent, subsurf=1
    )
    make_cyl(
        f"Shoulder_Bolt_{tag}", r1=0.012, r2=0.010, height=0.018, segments=16,
        location=(side * 0.072, -0.082, 0.005), rotation=(math.pi / 2.0, 0.0, side * math.radians(-22)),
        mat=mats["chrome"], col=col, parent=shoulder_parent
    )
    # فواصل ألواح قبة الكتف + شريط معدني
    seam_ring(f"Shoulder_Seam_A_{tag}", 0.094, 0.018, mats, col, shoulder_parent, location_xy=(side * 0.042, 0.0), rotation=(0.0, math.pi / 2.0, 0.0))
    seam_ring(f"Shoulder_Seam_B_{tag}", 0.090, 0.030, mats, col, shoulder_parent, location_xy=(side * 0.042, 0.0))
    make_cyl(
        f"Shoulder_Band_{tag}", r1=0.097, r2=0.094, height=0.020, segments=40,
        location=(side * 0.042, 0.0, -0.030), mat=mats["gunmetal"], col=col, parent=shoulder_parent, bevel_width=0.003
    )

    # الحلقة النحاسية البرتقالية المميزة على العضد العلوي (Signature Theme)
    make_torus(
        f"Bicep_Orange_Ring_{tag}", major_r=0.060, minor_r=0.016, scale_z=0.95, major_seg=36, minor_seg=14,
        location=(0.0, 0.0, -0.064), mat=mats["orange_metal"], col=col, parent=shoulder_parent
    )
    make_cyl(
        f"Bicep_Trim_Chrome_{tag}", r1=0.056, r2=0.054, height=0.014, segments=32,
        location=(0.0, 0.0, -0.088), mat=mats["chrome"], col=col, parent=shoulder_parent, bevel_width=0.002
    )
    # العضد الميكانيكي
    make_loft(
        f"UpperArm_{tag}",
        rings=[
            (0, 0, -0.092, 0.052, 0.052, 0.15),
            (0, 0, -0.188, 0.046, 0.046, 0.15),
        ],
        segments=24, mat=mats["undersuit"], col=col, parent=shoulder_parent
    )


# ==============================================================================
# 8. الذراع اليمنى: مدفع الطاقة الثقيل بالحلقة البرتقالية النحاسية
# ==============================================================================
def build_right_arm_cannon(chest, mats, col):
    if POSE == "HEROIC":
        sh_rot = (math.radians(-12), math.radians(10), math.radians(-6))
        el_rot = (math.radians(-76), math.radians(4), 0.0)
    else:
        sh_rot = (0.0, math.radians(26), 0.0)
        el_rot = (0.0, math.radians(4), 0.0)

    sh = create_empty("Shoulder_R", location=(-0.228, 0.0, 0.180), rotation=sh_rot, parent=chest, col=col)
    build_shoulder_and_bicep(sh, -1, mats, col)

    el = create_empty("Elbow_R", location=(0.0, 0.0, -0.210), rotation=el_rot, parent=sh, col=col)
    make_cyl(
        "Elbow_Joint_R", r1=0.045, r2=0.045, height=0.094, segments=24,
        location=(0, 0, 0), rotation=(0, math.pi / 2.0, 0),
        mat=mats["gunmetal"], col=col, parent=el, bevel_width=0.003
    )

    # جسم المدفع الرئيسي (معدن داكن مع فتحات تبريد جانبية)
    make_loft(
        "Cannon_Body",
        rings=[
            (0, 0, 0.025, 0.058, 0.058, 0.12),
            (0, 0, -0.045, 0.098, 0.098, 0.12),
            (0, 0, -0.145, 0.124, 0.124, 0.10),
            (0, 0, -0.245, 0.120, 0.120, 0.10),
        ],
        segments=36, mat=mats["gunmetal"], col=col, parent=el, bevel_width=0.005, subsurf=1
    )
    # شقوق التبريد الميكانيكية المحيطة بالمدفع
    for i in range(6):
        ang = math.radians(150 + i * 16)
        px, py = math.cos(ang) * 0.120, math.sin(ang) * 0.120
        make_box(
            f"Cannon_Vent_{i}", size=(0.018, 0.016, 0.125),
            location=(px, py, -0.145), rotation=(0, 0, ang),
            mat=mats["obsidian"], col=col, parent=el, bevel_width=0.002
        )

    # الطوق الأمامي النحاسي البرتقالي العريض المميز (Signature Cannon Collar)
    make_cyl(
        "Cannon_Orange_Collar", r1=0.132, r2=0.126, height=0.068, segments=40,
        location=(0, 0, -0.268), mat=mats["orange_metal"], col=col, parent=el, bevel_width=0.006, bevel_segments=3
    )
    # حلقة الكروم الداخلية حول الفوهة
    make_torus(
        "Cannon_Chrome_Lip", major_r=0.106, minor_r=0.016, major_seg=40, minor_seg=14,
        location=(0, 0, -0.308), mat=mats["chrome"], col=col, parent=el
    )
    # زعانف التوربين الداخلية + نواة البلازما المضيئة
    make_cyl(
        "Cannon_Bore_Dark", r1=0.094, r2=0.088, height=0.040, segments=36,
        location=(0, 0, -0.282), mat=mats["obsidian"], col=col, parent=el
    )
    for i in range(12):
        ang = 2.0 * math.pi * i / 12.0
        px, py = math.cos(ang) * 0.072, math.sin(ang) * 0.072
        make_box(
            f"Cannon_Fin_{i}", size=(0.032, 0.008, 0.018),
            location=(px, py, -0.306), rotation=(0, 0, ang),
            mat=mats["chrome"], col=col, parent=el
        )
    make_cyl(
        "Cannon_Core_Glow", r1=0.062, r2=0.052, height=0.022, segments=32,
        location=(0, 0, -0.304), mat=mats["glow_ice"], col=col, parent=el, bevel_width=0.004
    )
    # حلقة طاقة داخلية + ضوء نقطي يضيء ما حول الفوهة
    make_torus(
        "Cannon_Energy_Ring", major_r=0.046, minor_r=0.006, major_seg=36, minor_seg=8,
        location=(0, 0, -0.318), mat=mats["glow_ice"], col=col, parent=el
    )
    ld = bpy.data.lights.new("Cannon_Muzzle_Light_Data", type='POINT')
    ld.energy = 6.0
    ld.color = (0.35, 0.82, 1.0)
    ld.shadow_soft_size = 0.05
    lo = bpy.data.objects.new("Cannon_Muzzle_Light", ld)
    lo.location = (0, 0, -0.36)
    link_to_col(lo, col)
    lo.parent = el
    lo.matrix_parent_inverse = Matrix.Identity(4)
    # حلقة خلفية برتقالية + شبكات تبريد جانبية مستطيلة
    make_torus(
        "Cannon_Rear_Orange_Ring", major_r=0.100, minor_r=0.012, major_seg=40, minor_seg=12,
        location=(0, 0, -0.040), mat=mats["orange_metal"], col=col, parent=el
    )
    for gi, ang in enumerate((math.radians(20), math.radians(-20), math.radians(200))):
        g = create_empty(f"Cannon_Grill_Pivot_{gi}", location=(math.cos(ang) * 0.122, math.sin(ang) * 0.122, -0.150),
                         rotation=(0.0, 0.0, ang + math.pi / 2.0), parent=el, col=col, size=0.01)
        vent_grill(f"Cannon_Grill_{gi}", (0.0, 0.0, 0.0), mats, col, g, count=6,
                   size=(0.044, 0.010, 0.006), gap=0.012)
    seam_ring("Cannon_Seam_A", 0.123, -0.095, mats, col, el)
    seam_ring("Cannon_Seam_B", 0.121, -0.210, mats, col, el)


# ==============================================================================
# 9. الذراع اليسرى: الساعد المدرّع ذو الأشرطة المضيئة والقبضة الميكانيكية
# ==============================================================================
def build_left_arm_gauntlet(chest, mats, col):
    if POSE == "HEROIC":
        sh_rot = (math.radians(-4), math.radians(-16), 0.0)
        el_rot = (math.radians(-18), math.radians(6), 0.0)
    else:
        sh_rot = (0.0, math.radians(-26), 0.0)
        el_rot = (0.0, math.radians(-4), 0.0)

    sh = create_empty("Shoulder_L", location=(0.228, 0.0, 0.180), rotation=sh_rot, parent=chest, col=col)
    build_shoulder_and_bicep(sh, 1, mats, col)

    el = create_empty("Elbow_L", location=(0.0, 0.0, -0.210), rotation=el_rot, parent=sh, col=col)
    make_cyl(
        "Elbow_Joint_L", r1=0.045, r2=0.045, height=0.094, segments=24,
        location=(0, 0, 0), rotation=(0, math.pi / 2.0, 0),
        mat=mats["gunmetal"], col=col, parent=el, bevel_width=0.003
    )

    # درع الساعد الأسود اللامع
    make_loft(
        "Gauntlet_L",
        rings=[
            (0, 0, 0.02, 0.055, 0.055, 0.18),
            (0, 0, -0.07, 0.084, 0.084, 0.22),
            (0, 0, -0.18, 0.090, 0.090, 0.22),
            (0, 0, -0.235, 0.078, 0.078, 0.20),
        ],
        segments=32, mat=mats["obsidian"], col=col, parent=el, bevel_width=0.005, subsurf=1
    )
    # أشرطة الإضاءة البيضاء المزرقة العمودية على الساعد
    make_box(
        "Gauntlet_Glow_Outer", size=(0.016, 0.016, 0.145),
        location=(0.086, 0.0, -0.135), mat=mats["glow_ice"], col=col, parent=el, bevel_width=0.0025
    )
    make_box(
        "Gauntlet_Glow_Front", size=(0.016, 0.016, 0.140),
        location=(0.026, -0.084, -0.135), rotation=(0, 0, math.radians(-16)),
        mat=mats["glow_ice"], col=col, parent=el, bevel_width=0.0025
    )
    # سوار المعصم الكرومي
    make_cyl(
        "Wrist_Cuff_Chrome_L", r1=0.082, r2=0.076, height=0.026, segments=32,
        location=(0, 0, -0.242), mat=mats["chrome"], col=col, parent=el, bevel_width=0.003
    )

    # اليد الميكانيكية المفصلية (شبه مفتوحة في الوضعية البطولية)
    wrist = create_empty("Wrist_L", location=(0.0, 0.0, -0.268), parent=el, col=col)
    make_box(
        "Hand_Palm_L", size=(0.068, 0.062, 0.076),
        location=(0.0, -0.002, -0.036), mat=mats["obsidian"], col=col, parent=wrist, bevel_width=0.010
    )
    # زاوية موجبة حول Y تطوي الأصابع نحو الكف (-X) بدل فتحها للخارج
    curl_1 = math.radians(24) if POSE == "HEROIC" else math.radians(8)
    curl_2 = math.radians(32) if POSE == "HEROIC" else math.radians(10)
    for idx in range(4):
        fy = -0.024 + idx * 0.016
        fp1 = create_empty(f"Finger_{idx}_A", location=(0.010, fy, -0.074), rotation=(0.0, curl_1, 0.0), parent=wrist, col=col)
        make_sphere(f"Knuckle_{idx}", radius=0.0105, seg_u=12, seg_v=8, location=(0, 0, 0), mat=mats["chrome"], col=col, parent=fp1)
        make_cyl(f"Finger_{idx}_S1", r1=0.0105, r2=0.0095, height=0.040, segments=12, location=(0, 0, -0.018), mat=mats["obsidian"], col=col, parent=fp1, bevel_width=0.002)
        fp2 = create_empty(f"Finger_{idx}_B", location=(0, 0, -0.036), rotation=(0.0, curl_2, 0.0), parent=fp1, col=col)
        make_cyl(f"Finger_{idx}_S2", r1=0.0095, r2=0.0075, height=0.034, segments=12, location=(0, 0, -0.015), mat=mats["gunmetal"], col=col, parent=fp2, bevel_width=0.002)

    th = create_empty("Thumb_L", location=(-0.028, -0.032, -0.044), rotation=(math.radians(-30), math.radians(-22), 0.0), parent=wrist, col=col)
    make_cyl("Thumb_S1", r1=0.010, r2=0.0085, height=0.045, segments=12, location=(0, 0, -0.022), mat=mats["gunmetal"], col=col, parent=th, bevel_width=0.002)


# ==============================================================================
# 10. الأرجل والأحذية المتسعة والمربعات البرتقالية المضيئة
# ==============================================================================
def build_leg(pelvis, side, mats, col):
    tag = "L" if side > 0 else "R"
    hip_rot = (math.radians(-3), side * math.radians(-7), 0.0) if POSE == "HEROIC" else (0.0, side * math.radians(-3), 0.0)
    knee_rot = (math.radians(6), 0.0, 0.0) if POSE == "HEROIC" else (0.0, 0.0, 0.0)
    ank_rot = (math.radians(-3), side * math.radians(7), 0.0) if POSE == "HEROIC" else (0.0, side * math.radians(3), 0.0)

    hip = create_empty(f"Hip_{tag}", location=(side * 0.098, 0.0, -0.025), rotation=hip_rot, parent=pelvis, col=col)
    make_sphere(f"Hip_Joint_{tag}", radius=0.056, seg_u=24, seg_v=16, location=(0, 0, 0), mat=mats["undersuit"], col=col, parent=hip)

    # الفخذ الأسود اللامع
    make_loft(
        f"Thigh_Armor_{tag}",
        rings=[
            (0, 0, -0.02, 0.074, 0.076, 0.25),
            (0, -0.004, -0.15, 0.068, 0.072, 0.25),
            (0, -0.004, -0.29, 0.058, 0.062, 0.22),
        ],
        segments=28, mat=mats["obsidian"], col=col, parent=hip, bevel_width=0.004, subsurf=1
    )

    # لوح فخذ أمامي بارز + فواصل
    make_box(
        f"Thigh_Front_Plate_{tag}", size=(0.080, 0.030, 0.150),
        location=(0.0, -0.066, -0.150), rotation=(math.radians(2), 0.0, 0.0),
        mat=mats["obsidian"], col=col, parent=hip, bevel_width=0.010, bevel_segments=3
    )
    seam_ring(f"Thigh_Seam_{tag}", 0.071, -0.080, mats, col, hip)

    # مفصل الركبة الميكانيكي + واقي الركبة الكرومي الحاد
    knee = create_empty(f"Knee_{tag}", location=(0.0, 0.0, -0.325), rotation=knee_rot, parent=hip, col=col)
    make_cyl(
        f"Knee_Joint_{tag}", r1=0.052, r2=0.052, height=0.104, segments=24,
        location=(0, 0.004, 0), rotation=(0, math.pi / 2.0, 0),
        mat=mats["gunmetal"], col=col, parent=knee, bevel_width=0.003
    )
    make_box(
        f"Knee_Guard_Chrome_{tag}", size=(0.072, 0.044, 0.092),
        location=(0.0, -0.066, 0.008), rotation=(math.radians(-10), 0, 0),
        mat=mats["chrome"], col=col, parent=knee, bevel_width=0.008, bevel_segments=3
    )

    # أقراص الركبة الجانبية الدائرية (مثل الصورة المرجعية)
    for s2 in (-1, 1):
        ry2 = math.pi / 2.0 if s2 > 0 else -math.pi / 2.0
        make_cyl(
            f"Knee_Pod_{tag}_{s2}", r1=0.040, r2=0.034, height=0.020, segments=28,
            location=(s2 * 0.066, 0.004, 0.0), rotation=(0, ry2, 0),
            mat=mats["gunmetal"], col=col, parent=knee, bevel_width=0.003
        )
        make_cyl(
            f"Knee_Pod_Cap_{tag}_{s2}", r1=0.020, r2=0.018, height=0.012, segments=20,
            location=(s2 * 0.078, 0.004, 0.0), rotation=(0, ry2, 0),
            mat=mats["chrome"], col=col, parent=knee, bevel_width=0.002
        )

    # الحذاء السفلي المتسع للأسفل (Flared Bell-Boot)
    make_loft(
        f"Shin_Flared_Boot_{tag}",
        rings=[
            (0, -0.008, 0.015, 0.066, 0.076, 0.34),
            (0, -0.010, -0.090, 0.084, 0.096, 0.32),
            (0, -0.012, -0.230, 0.114, 0.124, 0.30),
            (0, -0.014, -0.380, 0.138, 0.146, 0.28),
        ],
        segments=36, mat=mats["obsidian"], col=col, parent=knee, bevel_width=0.006, subsurf=1
    )

    # لوح معدني أمامي أعلى الساق + فواصل
    make_box(
        f"Shin_Upper_Plate_{tag}", size=(0.074, 0.022, 0.080),
        location=(0.0, -0.090, -0.055), rotation=(math.radians(-8), 0, 0),
        mat=mats["gunmetal"], col=col, parent=knee, bevel_width=0.006, bevel_segments=2
    )
    seam_ring(f"Shin_Seam_A_{tag}", 0.098, -0.100, mats, col, knee, location_xy=(0.0, -0.010))
    seam_ring(f"Shin_Seam_B_{tag}", 0.128, -0.290, mats, col, knee, location_xy=(0.0, -0.012))

    # المربع الكهرماني البرتقالي المضيء المميز أمام كل ساق
    make_box(
        f"Shin_Amber_Bezel_{tag}", size=(0.064, 0.022, 0.064),
        location=(0.0, -0.106, -0.142), rotation=(math.radians(-10), 0, 0),
        mat=mats["gunmetal"], col=col, parent=knee, bevel_width=0.005
    )
    make_box(
        f"Shin_Amber_Glow_{tag}", size=(0.048, 0.018, 0.048),
        location=(0.0, -0.114, -0.142), rotation=(math.radians(-10), 0, 0),
        mat=mats["glow_amber"], col=col, parent=knee, bevel_width=0.004
    )

    # الكاحل والقدم المدرعة بحافة النعل النحاسية البرتقالية
    ankle = create_empty(f"Ankle_{tag}", location=(0.0, 0.0, -0.420), rotation=ank_rot, parent=knee, col=col)
    rot_y = math.pi / 2.0 if side > 0 else -math.pi / 2.0

    # أقراص الكاحل الجانبية المعدنية
    make_cyl(
        f"Ankle_Pod_{tag}", r1=0.052, r2=0.044, height=0.032, segments=32,
        location=(side * 0.136, -0.004, 0.036), rotation=(0, rot_y, 0),
        mat=mats["chrome"], col=col, parent=ankle, bevel_width=0.004
    )
    make_cyl(
        f"Ankle_Pod_Cap_{tag}", r1=0.026, r2=0.024, height=0.020, segments=24,
        location=(side * 0.148, -0.004, 0.036), rotation=(0, rot_y, 0),
        mat=mats["gunmetal"], col=col, parent=ankle, bevel_width=0.002
    )

    # غطاء القدم الأوبسيدي اللامع + جسر كرومي
    make_loft(
        f"Boot_Foot_Shell_{tag}",
        rings=[
            (0.0, -0.048, -0.132, 0.118, 0.175, 0.36),
            (0.0, -0.052, -0.080, 0.112, 0.160, 0.34),
            (0.0, -0.028, -0.022, 0.104, 0.125, 0.30),
        ],
        segments=32, squash_y_neg=1.08, squash_y_pos=0.88,
        mat=mats["obsidian"], col=col, parent=ankle, bevel_width=0.006, subsurf=1
    )
    make_box(
        f"Boot_Toe_Bridge_{tag}", size=(0.138, 0.068, 0.046),
        location=(0.0, -0.168, -0.098), rotation=(math.radians(24), 0, 0),
        mat=mats["gunmetal"], col=col, parent=ankle, bevel_width=0.008
    )

    # الحافة النحاسية البرتقالية المميزة حول أسفل الحذاء
    make_loft(
        f"Sole_Orange_Trim_{tag}",
        rings=[
            (0.0, -0.050, -0.150, 0.125, 0.184, 0.38),
            (0.0, -0.050, -0.130, 0.122, 0.180, 0.36),
        ],
        segments=32, squash_y_neg=1.08, squash_y_pos=0.88,
        mat=mats["orange_metal"], col=col, parent=ankle, bevel_width=0.003
    )
    # النعل المطاطي السفلي الملامس للمنصة
    make_loft(
        f"Sole_Rubber_Pad_{tag}",
        rings=[
            (0.0, -0.050, -0.170, 0.128, 0.188, 0.40),
            (0.0, -0.050, -0.148, 0.126, 0.185, 0.38),
        ],
        segments=32, squash_y_neg=1.08, squash_y_pos=0.88,
        mat=mats["rubber"], col=col, parent=ankle, bevel_width=0.003
    )


def ground_character(root):
    bpy.context.view_layer.update()
    min_z = 999.0
    for obj in bpy.data.objects:
        if obj.type == 'MESH' and (obj.name.startswith("Sole_Rubber_Pad_") or obj.name.startswith("Sole_Orange_Trim_")):
            for corner in obj.bound_box:
                wc = obj.matrix_world @ Vector(corner)
                if wc.z < min_z:
                    min_z = wc.z
    if min_z < 900.0:
        root.location.z -= min_z
    bpy.context.view_layer.update()


# ==============================================================================
# 11. إضاءة الاستوديو السينمائية والكاميرا والرندر
# ==============================================================================
def setup_studio(col):
    world = bpy.context.scene.world
    if world is None:
        world = bpy.data.worlds.new("Studio_World")
        bpy.context.scene.world = world
    try:
        world.use_nodes = True
    except Exception:
        pass
    wnodes = world.node_tree.nodes
    wlinks = world.node_tree.links
    wnodes.clear()
    bg = wnodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.040, 0.044, 0.052, 1.0)
    bg.inputs["Strength"].default_value = 0.85
    wout = wnodes.new("ShaderNodeOutputWorld")
    wlinks.new(bg.outputs["Background"], wout.inputs["Surface"])

    # أرضية عاكسة ناعمة أسفل المنصة لالتقاط وهج الإضاءة
    make_cyl(
        "Studio_Floor", r1=8.0, r2=8.0, height=0.02, segments=64,
        location=(0, 0, -0.080), mat=mats_global["floor"], col=col
    )

    def add_area_light(name, location, target, energy, size, color):
        ld = bpy.data.lights.new(name + "_Data", type='AREA')
        ld.energy = energy
        ld.size = size
        ld.color = color
        lo = bpy.data.objects.new(name, ld)
        lo.location = location
        direction = Vector(target) - Vector(location)
        lo.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
        link_to_col(lo, col)

    # إضاءة ثلاثية النقاط مصممة خصيصاً لإبراز لمعان الدرع الأسود
    add_area_light("Key_Light", (-2.1, -2.5, 2.8), (0, 0, 1.05), energy=260.0, size=1.8, color=(1.0, 0.98, 0.96))
    add_area_light("Fill_Light", (2.5, -2.1, 1.9), (0, 0, 0.95), energy=115.0, size=2.4, color=(0.86, 0.93, 1.0))
    add_area_light("Rim_Light_Cool", (1.2, 2.6, 2.5), (0, 0, 1.15), energy=280.0, size=1.4, color=(0.68, 0.90, 1.0))
    add_area_light("Rim_Light_Warm", (-2.2, 2.0, 1.7), (0, 0, 0.90), energy=130.0, size=1.3, color=(1.0, 0.78, 0.56))
    # إضاءة دافئة ناعمة على الأرضية (التدرج الدافئ في الصورة المرجعية)
    add_area_light("Floor_Warm_Bounce", (2.6, -0.6, 0.6), (0, 0, 0.0), energy=70.0, size=3.0, color=(1.0, 0.78, 0.55))
    add_area_light("Top_Light", (0.0, -0.4, 3.4), (0, 0, 1.0), energy=140.0, size=1.2, color=(1.0, 1.0, 1.0))

    cam_data = bpy.data.cameras.new("Main_Camera_Data")
    cam_data.lens = 50.0
    cam_obj = bpy.data.objects.new("Main_Camera", cam_data)
    cam_obj.location = (-0.78, -3.45, 1.12)
    direction = Vector((0.0, 0.0, 0.90)) - cam_obj.location
    cam_obj.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    link_to_col(cam_obj, col)
    bpy.context.scene.camera = cam_obj

    scene = bpy.context.scene
    scene.render.resolution_x = RENDER_WIDTH
    scene.render.resolution_y = RENDER_HEIGHT
    scene.render.resolution_percentage = 100

    # ضبط Cycles مباشرة (فحص قائمة المحركات يفشل عند التشغيل بدون واجهة)
    try:
        scene.render.engine = 'CYCLES'
        scene.cycles.samples = CYCLES_SAMPLES
        scene.cycles.use_denoising = True
    except Exception:
        pass
    try:
        scene.view_settings.view_transform = 'AgX'
    except Exception:
        pass
    for look in ('AgX - Medium High Contrast', 'Medium High Contrast'):
        try:
            scene.view_settings.look = look
            break
        except Exception:
            pass


# ==============================================================================
# 12. التشغيل الكامل
# ==============================================================================
mats_global = {}

def build_original_robot():
    global mats_global
    clear_scene()
    mats_global = create_materials()
    mats = mats_global

    col_root = get_collection("Original_Robot_Hero")
    col_torso = get_collection("Torso_Pelvis", col_root)
    col_head = get_collection("Helmet_Head", col_root)
    col_arm_r = get_collection("Right_Arm_Cannon", col_root)
    col_arm_l = get_collection("Left_Arm_Gauntlet", col_root)
    col_legs = get_collection("Legs_Boots", col_root)
    col_studio = get_collection("Studio_Scene")

    build_pedestal(mats, col_studio)

    root = create_empty("Original_Hero_Root", location=(0.0, 0.0, 0.0), col=col_root, size=0.14)
    pelvis, chest = build_torso_and_pelvis(root, mats, col_torso)
    build_helmet_head(chest, mats, col_head)
    build_right_arm_cannon(chest, mats, col_arm_r)
    build_left_arm_gauntlet(chest, mats, col_arm_l)
    build_leg(pelvis, 1, mats, col_legs)
    build_leg(pelvis, -1, mats, col_legs)

    ground_character(root)
    setup_studio(col_studio)

    print("تم بناء مجسم شخصيتك الأصلية بنجاح! اضغط F12 للرندر.")


build_original_robot()
