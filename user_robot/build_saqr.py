"""SAQR - صقر : شخصية أصلية. درع منحوت بأوجه حادة، فواصل محفورة فعلياً في المجسم.
أسماء المفاصل مطابقة لـ physics_robot.py. شغّله داخل Blender 4.2+ ثم F12."""
import bpy, bmesh, math
from mathutils import Vector, Matrix, Euler

POSE = "HEROIC"            # "HEROIC" أو "A_POSE"
RES = (1080, 1440)
SAMPLES = 128
R = math.radians

# ============================== 1. المشهد ==============================
for o in list(bpy.data.objects): bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections): bpy.data.collections.remove(c)
for m in list(bpy.data.materials): bpy.data.materials.remove(m)
scene = bpy.context.scene
HERO = bpy.data.collections.new("SAQR"); scene.collection.children.link(HERO)
STUDIO = bpy.data.collections.new("Studio"); scene.collection.children.link(STUDIO)


def empty(name, loc, rot=(0, 0, 0), parent=None):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.05
    e.location, e.rotation_euler, e.parent = loc, rot, parent
    HERO.objects.link(e)
    return e


# ============================== 2. الخامات ==============================
def material(name, col, metal, rough, coat=0.0, wear=0.0, wear_col=(.5, .5, .5), weave=False, emit=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; N = nt.nodes; L = nt.links
    b = N["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*col, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = 0.12
    if emit:
        b.inputs["Emission Color"].default_value = (*col, 1)
        b.inputs["Emission Strength"].default_value = emit
        return m
    tc = N.new("ShaderNodeTexCoord")

    def noise(scale, detail=5.0):
        n = N.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value = scale; n.inputs["Detail"].default_value = detail
        L.new(tc.outputs["Object"], n.inputs["Vector"])
        return n.outputs["Fac"]

    def remap(sock, a, b_, c=0.0, d=1.0):
        r = N.new("ShaderNodeMapRange")
        for k, v in (("From Min", a), ("From Max", b_), ("To Min", c), ("To Max", d)):
            r.inputs[k].default_value = v
        L.new(sock, r.inputs["Value"]); return r.outputs["Result"]

    def op(kind, a, b_):
        n = N.new("ShaderNodeMath"); n.operation = kind
        for i, v in enumerate((a, b_)):
            if isinstance(v, (int, float)): n.inputs[i].default_value = v
            else: L.new(v, n.inputs[i])
        return n.outputs[0]

    rough_s = remap(noise(14), .3, .7, rough * .75, rough * 1.35)
    if wear:
        # عقدة Bevel تجد الحواف بدقة مهما كانت كثافة الشبكة، بعكس Pointiness
        bev = N.new("ShaderNodeBevel"); bev.samples = 6; bev.inputs["Radius"].default_value = .0035
        geo = N.new("ShaderNodeNewGeometry")
        dot = N.new("ShaderNodeVectorMath"); dot.operation = "DOT_PRODUCT"
        L.new(bev.outputs["Normal"], dot.inputs[0]); L.new(geo.outputs["Normal"], dot.inputs[1])
        edge = remap(dot.outputs["Value"], .995, .93)
        mask = op("MULTIPLY", op("MULTIPLY", edge, remap(noise(24, 8), .42, .60)), wear)
        mix = N.new("ShaderNodeMix"); mix.data_type = "RGBA"
        mix.inputs[6].default_value = (*col, 1); mix.inputs[7].default_value = (*wear_col, 1)
        L.new(mask, mix.inputs[0]); L.new(mix.outputs[2], b.inputs["Base Color"])
        L.new(op("MAXIMUM", mask, metal), b.inputs["Metallic"])
        L.new(op("MULTIPLY", op("SUBTRACT", 1.0, mask), coat), b.inputs["Coat Weight"])
    L.new(rough_s, b.inputs["Roughness"])
    bump = N.new("ShaderNodeBump")
    if weave:
        ch = N.new("ShaderNodeTexChecker"); ch.inputs["Scale"].default_value = 170
        L.new(tc.outputs["Object"], ch.inputs["Vector"]); L.new(ch.outputs["Fac"], bump.inputs["Height"])
        bump.inputs["Strength"].default_value = .35; bump.inputs["Distance"].default_value = .001
    else:
        L.new(noise(260, 2), bump.inputs["Height"])
        bump.inputs["Strength"].default_value = .05; bump.inputs["Distance"].default_value = .001
    L.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


M = {
    "graphite": material("SQ_Graphite", (.020, .023, .028), .75, .27, .6, .8, (.42, .43, .45)),
    "bone":     material("SQ_Bone", (.50, .44, .35), .15, .36, .35, .9, (.16, .15, .14)),
    "copper":   material("SQ_Copper", (.62, .24, .09), 1.0, .27, .1, .7, (.85, .55, .36)),
    "steel":    material("SQ_Steel", (.20, .21, .23), 1.0, .32, 0, .7, (.6, .6, .62)),
    "suit":     material("SQ_Suit", (.018, .018, .020), .1, .58, weave=True),
    "dark":     material("SQ_Recess", (.004, .004, .005), .2, .6),
    # الاسمان مطلوبان لكود الفيزياء
    "glow":     material("Mat_Glow_IceCyan", (1.0, .25, .012), 0, .3, emit=2.4),
    "glow2":    material("Mat_Glow_Amber", (1.0, .15, .008), 0, .3, emit=2.2),
    "floor":    material("SQ_Floor", (.035, .034, .036), 0, .62),
}


for sock in ("Roughness", "Normal"):        # أرضية ملساء بلا بقع
    inp = M["floor"].node_tree.nodes["Principled BSDF"].inputs[sock]
    M["floor"].node_tree.links.remove(inp.links[0])

# ============================== 3. أدوات النحت ==============================
def finish(bm, name, mat, parent, bev, groove, col=HERO, matrix=None, merge=4):
    """شطف الحواف ثم حفر فاصل حقيقي داخل كل وجه كبير."""
    if matrix: bm.transform(matrix)
    bmesh.ops.dissolve_limit(bm, angle_limit=R(merge), verts=bm.verts, edges=bm.edges)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if bev:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bev, segments=2, profile=.6,
                        affect='EDGES', clamp_overlap=True)
    if groove:
        margin, w, d = groove
        big = [f for f in bm.faces if 2 * f.calc_area() / max(f.calc_perimeter(), 1e-6) > (margin + 2 * w) * 1.7]
        if big:
            for t, dep in ((margin, 0), (w, -d), (w, d)):
                bmesh.ops.inset_individual(bm, faces=big, thickness=t, depth=dep, use_even_offset=True)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.set_sharp_from_angle(angle=R(38))
    me.materials.append(M[mat])
    o = bpy.data.objects.new(name, me); o.parent = parent; col.objects.link(o)
    wn = o.modifiers.new("WeightedNormal", 'WEIGHTED_NORMAL'); wn.keep_sharp = True
    return o


G = (.007, .0014, .0028)      # هامش الفاصل، عرضه، عمقه


def hull(name, pts, mat, parent, side=1, sym=False, bev=.004, groove=G, col=HERO):
    """لوح درع محدّب من نقاط. sym يعكس النقاط حول X=0، و side يختار اليمين/اليسار."""
    P = [(x * side, y, z) for x, y, z in pts]
    if sym: P += [(-x, y, z) for x, y, z in P if abs(x) > 1e-5]
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in P]
    r = bmesh.ops.convex_hull(bm, input=vs)
    junk = {v for v in r["geom_interior"] + r["geom_unused"] if isinstance(v, bmesh.types.BMVert) and v.is_valid}
    if junk: bmesh.ops.delete(bm, geom=list(junk), context='VERTS')
    return finish(bm, name, mat, parent, bev, groove, col, merge=17 if groove else 6)


def pm(*pts):
    """يكرر كل نقطة على جهتي Y."""
    return [q for x, y, z in pts for q in ((x, y, z), (x, -y, z))]


def oct_loft(name, secs, mat, parent, side=1, bev=.004, groove=G, rot=(0, 0, 0), loc=(0, 0, 0), col=HERO):
    """مقاطع مثمّنة (z, cx, cy, hx, hy, chamfer)."""
    bm = bmesh.new(); rings = []
    for z, cx, cy, hx, hy, c in secs:
        ring = [(hx, -hy + c), (hx, hy - c), (hx - c, hy), (-hx + c, hy),
                (-hx, hy - c), (-hx, -hy + c), (-hx + c, -hy), (hx - c, -hy)]
        rings.append([bm.verts.new((cx * side + x, cy + y, z)) for x, y in ring])
    for a, b in zip(rings, rings[1:]):
        for i in range(8): bm.faces.new((a[i], a[(i + 1) % 8], b[(i + 1) % 8], b[i]))
    bm.faces.new(rings[0]); bm.faces.new(rings[-1])
    return finish(bm, name, mat, parent, bev, groove, col, Matrix.LocRotScale(Vector(loc), Euler(rot), None))


def box(name, size, loc, mat, parent, rot=(0, 0, 0), bev=.002, groove=None, col=HERO):
    x, y, z = (s / 2 for s in size)
    c = min(x, y) * .3
    return oct_loft(name, [(-z, 0, 0, x, y, c), (z, 0, 0, x, y, c)], mat, parent, 1, bev, groove, rot, loc, col)


def cyl(name, r, h, loc, mat, parent, rot=(0, 0, 0), seg=32, bev=.002, r2=None, col=HERO):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r2 or r, depth=h)
    bm.transform(Matrix.LocRotScale(Vector(loc), Euler(rot), None))
    bmesh.ops.bevel(bm, geom=[e for e in bm.edges if e.calc_face_angle(0) > R(50)], offset=bev, segments=2,
                    profile=.6, affect='EDGES', clamp_overlap=True)
    return finish(bm, name, mat, parent, 0, None, col)


def feather(name, root, tip, width, thick, mat, parent, side=1, groove=(.005, .0012, .002)):
    """شفرة على شكل ريشة: تتسع في الثلث الأول ثم تنتهي بحد مائل."""
    a, b, w, t = Vector(root), Vector(tip), Vector(width), Vector(thick)
    d = b - a; P = []
    for f, wa, wb, th in ((0, .55, .55, 1), (.35, 1, .9, 1), (.8, .75, .35, .6), (1, .5, .38, .35)):
        for s in (-1, 1):
            P += [a + d * f + w * wa + t * th * s, a + d * f - w * wb + t * th * s]
    return hull(name, [tuple(p) for p in P], mat, parent, side, bev=.0022, groove=groove)


# ============================== 4. الجذع ==============================
root = empty("Original_Hero_Root", (0, 0, 0))
pelvis = empty("Pelvis_Joint", (0, 0, .94), parent=root)
spine = empty("Spine_Joint", (0, 0, .13), parent=pelvis)
chest = empty("Chest_Joint", (0, 0, .155), parent=spine)

oct_loft("Pelvis_Core", [(-.10, 0, 0, .035, .05, .015), (-.02, 0, 0, .10, .075, .03), (.10, 0, 0, .115, .08, .035)], "suit", pelvis, groove=None)
hull("Codpiece", [(0, -.112, .07), (.05, -.098, .075), (.034, -.098, -.02), (0, -.105, -.085), (.018, -.06, -.10), (.05, -.04, .07), (.035, -.04, -.03)], "graphite", pelvis, sym=True)
hull("Seat", [(.09, .06, .07), (.07, .10, .05), (.075, .09, -.05), (.03, .06, -.09), (.03, .03, .05)], "graphite", pelvis, sym=True)
oct_loft("Belt", [(.082, 0, 0, .128, .092, .04), (.118, 0, 0, .124, .09, .04)], "steel", pelvis, groove=None)
hull("Buckle", [(0, -.122, .135), (.034, -.108, .118), (.024, -.108, .085), (0, -.122, .062), (0, -.07, .1), (.03, -.07, .1)], "copper", pelvis, sym=True, groove=None)
hull("Buckle_Gem", [(0, -.128, .117), (.013, -.119, .100), (0, -.128, .082), (0, -.10, .1)], "glow", pelvis, sym=True, bev=.001, groove=None)

oct_loft("Abdomen_Suit", [(-.03, 0, 0, .108, .078, .035), (.07, 0, 0, .10, .076, .035), (.18, 0, 0, .125, .085, .035)], "suit", spine, groove=None)
for i in range(3):
    z, w = .015 + i * .046, .046 + i * .006
    hull(f"Ab_{i}", [(.004, -.108 - i * .004, z + .018), (.004, -.112 - i * .004, z - .014), (w, -.094 - i * .003, z + .022),
                     (w - .006, -.094 - i * .003, z - .012), (.004, -.06, z), (w, -.06, z)], "graphite", spine, 1, groove=(.005, .0011, .002))
    hull(f"Ab_{i}_R", [(.004, -.108 - i * .004, z + .018), (.004, -.112 - i * .004, z - .014), (w, -.094 - i * .003, z + .022),
                     (w - .006, -.094 - i * .003, z - .012), (.004, -.06, z), (w, -.06, z)], "graphite", spine, -1, groove=(.005, .0011, .002))

oct_loft("Chest_Core", [(-.01, 0, 0, .115, .08, .03), (.1, 0, 0, .165, .10, .04), (.2, 0, 0, .165, .09, .04), (.25, 0, .005, .07, .06, .025)], "suit", chest, groove=None)
hull("Back_Plate", [(.12, .085, .215), (.09, .10, .03), (0, .13, .10), (0, .135, .20), (.15, .04, .2), (.10, .04, .02), (.05, .10, -.03)], "graphite", chest, sym=True)
for s in (1, -1):
    t = "L" if s > 0 else "R"
    hull(f"Oblique_{t}", [(.055, -.092, .015), (.105, -.06, .02), (.12, .03, .02), (.112, .03, .115), (.108, -.06, .12), (.065, -.095, .10), (.08, 0, .07)], "steel", spine, s)
    hull(f"Pec_{t}", [(.020, -.158, .165), (.022, -.150, .070), (.085, -.146, .045), (.165, -.100, .070), (.198, -.060, .165), (.165, -.062, .232),
                      (.055, -.085, .245), (.025, -.115, .222), (.022, -.05, .07), (.18, 0, .12), (.16, 0, .22), (.03, -.02, .22)], "graphite", chest, s, bev=.005)
    hull(f"Rib_{t}", [(.018, -.138, .062), (.085, -.133, .036), (.158, -.085, .058), (.135, -.07, -.03), (.055, -.112, -.045), (.02, -.122, -.005), (.03, -.06, 0), (.14, .02, .03), (.12, .02, -.03)], "bone", chest, s)
    box(f"Rib_Glow_{t}", (.062, .008, .007), (s * .098, -.117, .010), "glow", chest, (0, R(-14) * s, R(27) * s), .001)
    hull(f"Clavicle_{t}", [(.05, -.09, .243), (.155, -.05, .238), (.16, .05, .238), (.07, .07, .25), (.065, -.045, .275), (.075, .04, .28)], "steel", chest, s)
    # ياقة عالية مفتوحة من الأمام
    hull(f"Collar_{t}", [(.040, -.092, .235), (.090, -.055, .240), (.100, .045, .245), (.088, .055, .318), (.080, -.050, .295), (.045, -.085, .262), (.072, .03, .24), (.070, .035, .31)], "graphite", chest, s, groove=(.006, .0012, .002))
    # فتحات تبريد غائرة على الصدر
    for k in range(3):
        box(f"Pec_Slot_{t}_{k}", (.040, .012, .0045), (s * (.128 + k * .003), -.112 + k * .006, .135 + k * .012), "dark", chest, (0, R(-10) * s, R(32) * s), .0006)
    # ريش ظهر مطوي يصنع ظل الشخصية من الأمام
    for k, (tip, m) in enumerate((((.235, .20, .455), "graphite"), ((.300, .21, .300), "bone"), ((.285, .20, .130), "graphite"))):
        feather(f"Wing_{t}_{k}", (.07, .135, .17 - k * .03), tip, (-.016 + k * .008, 0, .030) if k else (.030, 0, -.012), (0, .008, 0), m, chest, s)
    cyl(f"Wing_Hub_{t}", .034, .05, (s * .075, .13, .15), "copper", chest, (math.pi / 2, 0, 0), 6)
# عظمة صدر الصقر (Keel)
hull("Keel", [(0, -.186, .150), (0, -.150, -.020), (.024, -.152, .195), (.030, -.150, .110), (.012, -.128, -.01), (0, -.135, .238), (.018, -.10, .1), (.014, -.10, .22)], "copper", chest, sym=True)
hull("Keel_Core", [(0, -.196, .152), (0, -.183, .195), (.0135, -.178, .152), (0, -.178, .088), (0, -.15, .15)], "glow", chest, sym=True, bev=.001, groove=None)

# ============================== 5. الخوذة ==============================
for i in range(4):
    cyl(f"Neck_{i}", .050 - i * .002, .017, (0, .005, .252 + i * .019), "suit" if i % 2 else "steel", chest, seg=24)
head = empty("Head_Joint", (0, 0, .300), (0, 0, R(-20)) if POSE == "HEROIC" else (0, 0, 0), chest)
hull("Helm_Skull", [(.032, -.06, .245), (.036, .05, .255), (.028, .125, .215), (.084, -.07, .16), (.092, .04, .175), (.066, .135, .14),
                    (.076, -.05, .06), (.080, .05, .045), (.052, .115, .04)], "graphite", head, sym=True, bev=.006)
# حاجب مائل ينتهي بمنقار فوق العينين
hull("Helm_Brow", [(0, -.176, .118), (0, -.160, .165), (.030, -.140, .150), (.092, -.072, .176), (.090, -.060, .205), (.034, -.085, .256),
                   (.016, -.03, .274), (.05, .02, .262), (.086, .01, .205), (0, -.12, .235), (0, -.08, .15)], "graphite", head, sym=True, bev=.004)
hull("Helm_Beak", [(0, -.196, .110), (0, -.180, .158), (.017, -.164, .122), (0, -.162, .200), (.010, -.150, .19), (0, -.206, .070), (0, -.192, .030), (.013, -.168, .062), (0, -.14, .06), (.014, -.14, .12)], "copper", head, sym=True, bev=.0018, groove=None)
hull("Helm_Mask", [(0, -.168, .104), (0, -.166, .055), (.036, -.124, .100), (.030, -.112, .030), (.070, -.070, .105), (.058, -.060, .022), (0, -.06, .05), (.05, 0, .03), (.05, 0, .1)], "graphite", head, sym=True, bev=.003, groove=None)
hull("Helm_Jaw", [(0, -.168, .026), (.022, -.128, .034), (.040, -.092, .024), (.034, -.080, .002), (0, -.138, .004), (0, -.07, .015)], "steel", head, sym=True, bev=.002, groove=None)
hull("Helm_Recess", [(0, -.150, .128), (.080, -.076, .160), (.080, -.074, .108), (0, -.146, .098), (.05, -.04, .13)], "dark", head, sym=True, bev=.001, groove=None)
for s in (1, -1):
    t = "L" if s > 0 else "R"
    hull(f"Eye_{t}", [(.014, -.153, .117), (.080, -.092, .152), (.084, -.084, .140), (.050, -.119, .117), (.016, -.150, .108), (.05, -.08, .125)], "glow", head, s, bev=.0008, groove=None)
    hull(f"Cheek_{t}", [(.034, -.133, .092), (.082, -.076, .122), (.094, -.010, .128), (.090, .020, .050), (.066, -.050, .000), (.040, -.112, .022), (.06, -.03, .05)], "bone", head, s, bev=.003, groove=(.006, .0012, .002))
    for k in range(3):
        box(f"Cheek_Slot_{t}_{k}", (.004, .022, .004), (s * (.0815 - k * .003), -.046, .066 - k * .011), "dark", head, (0, R(18) * s, R(18) * s), .0005)
    # ثلاث ريشات منسدلة للخلف بدل أي أقراص أو قرون
    for k, (tip, m) in enumerate((((.100, .195, .275), "graphite"), ((.112, .185, .212), "copper"), ((.104, .160, .150), "graphite"))):
        feather(f"Helm_Feather_{t}_{k}", (.090, -.028 + k * .008, .176 - k * .024), tip, (0, -.006, .017), (.0055, 0, 0), m, head, s, groove=None)

# ============================== 6. الذراعان ==============================
def arm(side, sh_rot, el_rot):
    t = "L" if side > 0 else "R"
    sh = empty(f"Shoulder_{t}", (side * .252, 0, .185), sh_rot, chest)
    cyl(f"Shoulder_Ball_{t}", .052, .12, (side * -.015, 0, 0), "steel", sh, (0, math.pi / 2, 0))
    # كتف من ثلاث طبقات متدرجة
    hull(f"Pauldron_A_{t}", pm((-.058, .070, .088), (.005, .088, .122), (.098, .058, .098), (.090, .088, .032), (-.045, .100, .035)) + [(.138, 0, .070), (.02, 0, .135)], "graphite", sh, side, bev=.005, groove=(.010, .0016, .003))
    hull(f"Pauldron_Trim_{t}", pm((-.030, .098, .040), (.094, .087, .040), (.092, .085, .026), (-.025, .096, .026)) + [(.144, 0, .048), (.142, 0, .030)], "copper", sh, side, bev=.002, groove=None)
    hull(f"Pauldron_B_{t}", pm((-.010, .090, .030), (.090, .078, .030), (.086, .068, -.040), (.010, .078, -.038)) + [(.136, 0, .025), (.122, 0, -.055)], "bone", sh, side, bev=.004, groove=(.009, .0015, .003))
    hull(f"Pauldron_C_{t}", pm((.010, .072, -.030), (.080, .062, -.030), (.074, .050, -.095), (.020, .060, -.085)) + [(.112, 0, -.040), (.096, 0, -.118)], "graphite", sh, side, bev=.003)
    cyl(f"Pauldron_Bolt_{t}", .011, .012, (side * .030, -.094, .058), "steel", sh, (math.pi / 2, 0, 0), 6, .0015)
    oct_loft(f"UpperArm_{t}", [(-.03, 0, 0, .046, .048, .018), (-.14, 0, 0, .050, .054, .02), (-.25, 0, 0, .040, .042, .016)], "suit", sh, groove=None)
    oct_loft(f"Bicep_{t}", [(-.110, 0, -.002, .055, .060, .022), (-.165, 0, -.002, .057, .062, .022), (-.215, 0, 0, .049, .053, .02)], "graphite", sh)
    el = empty(f"Elbow_{t}", (0, 0, -.260), el_rot, sh)
    cyl(f"Elbow_{t}_Hinge", .038, .112, (0, 0, 0), "steel", el, (0, math.pi / 2, 0), 8)
    cyl(f"Elbow_{t}_Cap", .022, .124, (0, 0, 0), "copper", el, (0, math.pi / 2, 0), 6)
    hull(f"Elbow_{t}_Guard", [(0, .078, .03), (.034, .052, .035), (.034, .052, -.05), (0, .066, -.07), (.03, .02, .02), (.03, .02, -.05)], "bone", el, sym=True, bev=.003, groove=None)
    oct_loft(f"Forearm_{t}", [(-.020, 0, 0, .046, .048, .018), (-.075, 0, 0, .064, .068, .025), (-.150, 0, 0, .064, .068, .025), (-.235, 0, 0, .046, .050, .018)], "graphite", el, bev=.005)
    hull(f"Vambrace_{t}", [(.054, -.045, -.05), (.054, .045, -.05), (.082, 0, -.045), (.080, -.034, -.12), (.080, .034, -.12), (.056, -.034, -.225), (.056, .034, -.225), (.066, 0, -.245), (.03, 0, -.1)], "bone", el, side, bev=.003)
    return sh, el


heroic = POSE == "HEROIC"
shR, elR = arm(-1, (R(-12), R(12), R(5)) if heroic else (0, R(26), 0), (R(-72), R(3), 0) if heroic else (0, 0, 0))
shL, elL = arm(1, (R(4), R(-13), 0) if heroic else (0, R(-26), 0), (R(-24), R(6), 0) if heroic else (0, 0, 0))

# يسار: ريش ساعد + يد مفصلية
for k in range(2):
    feather(f"Arm_Feather_{k}", (.072, .020 + k * .026, -.205 + k * .02), (.108 - k * .008, .075 + k * .03, .075 - k * .055), (0, .017, .004), (.005, 0, 0), ("copper", "graphite")[k], elL, groove=None)
box("Forearm_Glow", (.007, .010, .095), (.020, -.071, -.112), "glow", elL, bev=.001)
box("Wrist_Cuff", (.098, .106, .022), (0, 0, -.240), "steel", elL, bev=.003)
wrist = empty("Wrist_L", (0, 0, -.262), parent=elL)
hull("Palm", pm((.020, .036, .012), (-.020, .034, .012), (.020, .046, -.055), (-.018, .044, -.055), (.017, .040, -.085), (-.014, .040, -.085)), "suit", wrist, bev=.004, groove=None)
hull("Hand_Plate", pm((.018, .034, .005), (.030, .026, .0), (.031, .034, -.055), (.018, .043, -.058), (.018, .038, -.082)), "graphite", wrist, bev=.003, groove=(.005, .0011, .002))
for i in range(4):
    y, ln = -.0345 + i * .023, (.042, .047, .045, .037)[i]
    prev, z0 = wrist, -.084
    for j, (nm, k, ang) in enumerate((("A", 1.0, 20), ("B", .8, 26), ("C", .62, 20))):
        f = empty(f"Finger_{i}_{nm}", (.006 if j == 0 else 0, y if j == 0 else 0, z0), (0, R(ang + i * 3) if heroic else R(8), 0), prev)
        l = ln * k; r = .0098 - j * .0011
        cyl(f"Finger_{i}_{nm}_Joint", r * .95, r * 2.0, (0, 0, 0), "steel", f, (math.pi / 2, 0, 0), 12, .001)
        oct_loft(f"Finger_{i}_{nm}_Seg", [(-.004, 0, 0, r, r, .003), (-l + .003, 0, 0, r * .88, r * .88, .003)], "graphite", f, bev=.0012, groove=None)
        prev, z0 = f, -l
thumb = empty("Thumb_L", (-.006, -.042, -.022), (R(-34), R(16), 0), wrist)
oct_loft("Thumb_1", [(.006, 0, 0, .012, .012, .004), (-.040, 0, 0, .010, .010, .004)], "graphite", thumb, bev=.0014, groove=None)
th2 = empty("Thumb_L_B", (0, 0, -.042), (R(26), R(14), 0), thumb)
oct_loft("Thumb_2", [(.002, 0, 0, .0098, .0098, .003), (-.032, 0, 0, .008, .008, .003)], "steel", th2, bev=.0014, groove=None)

# يمين: "المخلب" - سلاح سكّتين مفتوحتين تتجمع الطاقة بينهما
oct_loft("Talon_Housing", [(-.150, 0, 0, .062, .080, .026), (-.190, 0, 0, .080, .108, .034), (-.310, 0, 0, .080, .108, .034), (-.345, 0, 0, .058, .088, .026)], "graphite", elR, bev=.005, groove=(.010, .0016, .003))
oct_loft("Talon_Collar", [(-.205, 0, 0, .084, .112, .036), (-.226, 0, 0, .084, .112, .036)], "copper", elR, bev=.002, groove=None)
oct_loft("Talon_Bore", [(-.335, 0, 0, .040, .050, .016), (-.375, 0, 0, .034, .044, .014)], "steel", elR, groove=None)
for sy in (1, -1):
    hull(f"Talon_Rail_{sy}", [(x, y * sy, z) for x in (.030, -.030) for y, z in ((.052, -.30), (.112, -.29), (.120, -.40), (.050, -.42))] +
         [(x, y * sy, z) for x in (.012, -.012) for y, z in ((.082, -.590), (.044, -.560))], "bone" if sy < 0 else "graphite", elR, bev=.003)
    hull(f"Talon_Edge_{sy}", [(x, y * sy, z) for x in (.007, -.007) for y, z in ((.108, -.30), (.128, -.40), (.086, -.608), (.074, -.58))], "copper", elR, bev=.0015, groove=None)
    box(f"Talon_Strip_{sy}", (.012, .006, .150), (0, sy * .0475, -.455), "glow", elR, bev=.001)
for sx in (1, -1):
    for k in range(5):
        box(f"Talon_Vent_{sx}_{k}", (.008, .090, .007), (sx * .079, 0, -.245 - k * .013), "dark", elR, bev=.001)
hull("Cannon_Core_Glow", [(0, 0, .055), (0, 0, -.075), (.016, 0, 0), (-.016, 0, 0), (0, .021, 0), (0, -.021, 0)], "glow", elR, bev=.001, groove=None).location = (0, 0, -.430)

# ============================== 7. الساقان ==============================
def leg(side):
    t = "L" if side > 0 else "R"
    hr, kr, ar = ((R(-3), side * R(-7), 0), (R(6), 0, 0), (R(-3), side * R(7), 0)) if heroic else ((0, 0, 0),) * 3
    hip = empty(f"Hip_{t}", (side * .118, 0, -.025), hr, pelvis)
    oct_loft(f"Thigh_Suit_{t}", [(.02, 0, 0, .058, .062, .024), (-.12, 0, 0, .068, .074, .028), (-.325, 0, 0, .044, .048, .018)], "suit", hip, groove=None)
    hull(f"Thigh_Front_{t}", [(.048, -.068, -.035), (.052, -.076, -.15), (.034, -.066, -.255), (0, -.096, -.05), (0, -.106, -.15), (0, -.082, -.285), (.066, -.02, -.05), (.066, -.02, -.16), (.046, -.02, -.25)], "graphite", hip, sym=True, bev=.005, groove=(.009, .0015, .003))
    hull(f"Thigh_Outer_{t}", [(.055, -.060, -.02), (.092, -.040, .010), (.096, .045, .0), (.092, .045, -.15), (.078, .0, -.235), (.082, -.045, -.15), (.05, .065, -.02), (.05, .06, -.15), (.05, 0, -.2)], "bone", hip, side, bev=.004, groove=(.009, .0015, .003))
    hull(f"Thigh_Back_{t}", [(.045, .070, -.06), (.05, .080, -.15), (.034, .058, -.265), (0, .092, -.13), (.055, .02, -.08), (.045, .02, -.25)], "graphite", hip, sym=True)
    # تنورة الورك
    hull(f"Tasset_{t}", [(.018, -.090, .085), (.080, -.050, .095), (.085, .050, .095), (.108, .045, -.035), (.104, -.050, -.050), (.030, -.112, -.035), (.05, 0, .06), (.07, 0, -.02)], "graphite", hip, side, bev=.004, groove=(.009, .0015, .003))
    hull(f"Tasset_Trim_{t}", [(.030, -.115, -.033), (.107, -.052, -.048), (.111, .046, -.033), (.112, .046, -.046), (.108, -.052, -.062), (.032, -.116, -.047), (.08, 0, -.04)], "copper", hip, side, bev=.0018, groove=None)

    knee = empty(f"Knee_{t}", (0, 0, -.325), kr, hip)
    cyl(f"Knee_Hinge_{t}", .044, .118, (0, .004, 0), "steel", knee, (0, math.pi / 2, 0), 8)
    cyl(f"Knee_Cap_{t}", .024, .132, (0, .004, 0), "copper", knee, (0, math.pi / 2, 0), 6)
    hull(f"Knee_Guard_{t}", [(0, -.112, .092), (.036, -.078, .050), (.043, -.076, -.020), (0, -.122, .010), (.022, -.080, -.070), (0, -.098, -.085), (.036, -.035, .04), (.036, -.035, -.03)], "bone", knee, sym=True, bev=.003)
    oct_loft(f"Shin_Suit_{t}", [(.0, 0, 0, .040, .044, .016), (-.2, 0, .01, .050, .055, .02), (-.425, 0, 0, .036, .038, .014)], "suit", knee, groove=None)
    hull(f"Greave_{t}", [(0, -.096, -.070), (.048, -.072, -.045), (.066, -.056, -.150), (.060, -.058, -.330), (0, -.118, -.170), (0, -.108, -.330), (.024, -.088, -.392), (.076, .000, -.135), (.064, .004, -.350), (.054, .000, -.040)], "graphite", knee, sym=True, bev=.005, groove=(.011, .0016, .003))
    hull(f"Greave_Keel_{t}", [(0, -.126, -.170), (.010, -.106, -.120), (.014, -.104, -.250), (0, -.121, -.330), (0, -.104, -.100), (0, -.09, -.2)], "copper", knee, sym=True, bev=.0018, groove=None)
    hull(f"Calf_{t}", [(.052, .004, -.040), (.080, .022, -.130), (.044, .100, -.125), (.036, .078, -.050), (.056, .012, -.345), (.032, .062, -.350)], "bone", knee, sym=True, bev=.005, groove=(.010, .0016, .003))
    for sx in (1, -1):
        box(f"Shin_Glow_{t}_{sx}", (.006, .008, .072), (sx * .0385, -.0795, -.235), "glow2", knee, (0, 0, R(42) * sx), .001)
    for k in range(2):
        feather(f"Heel_Feather_{t}_{k}", (.064, .030, -.330 + k * .035), (.094, .150 - k * .012, -.215 + k * .085), (0, .010, .017), (.005, 0, 0), ("graphite", "copper")[k], knee, side, groove=None)

    ank = empty(f"Ankle_{t}", (0, 0, -.420), ar, knee)
    cyl(f"Ankle_Hinge_{t}", .040, .100, (0, 0, 0), "steel", ank, (0, math.pi / 2, 0), 16)
    hull(f"Foot_{t}", [(.044, -.050, .022), (.046, .050, .012), (.058, .085, -.060), (.060, .090, -.148), (.068, -.060, -.148), (.066, -.105, -.100), (.050, -.115, -.075), (.0, -.125, -.066), (0, -.070, .024)], "graphite", ank, sym=True, bev=.005, groove=(.010, .0016, .003))
    hull(f"Foot_Strap_{t}", [(.052, -.066, -.012), (.071, -.066, -.105), (.071, -.030, -.105), (.053, -.026, .0), (0, -.096, -.008), (0, -.05, .012)], "steel", ank, sym=True, bev=.003, groove=None)
    # ثلاثة مخالب أمامية + مهماز خلفي
    for k, a in enumerate((-15, 0, 15)):
        ca, sa = math.cos(R(a)), math.sin(R(a)); x0 = (k - 1) * .042; reach = .150 if k == 1 else .125
        def tr(p, x0=x0, ca=ca, sa=sa): return (x0 + p[0] * ca + p[1] * -sa, -.085 + p[0] * sa + p[1] * ca, p[2])
        hull(f"Toe_{t}_{k}", [tr(p) for p in ((.022, 0, -.082), (-.022, 0, -.082), (.025, 0, -.150), (-.025, 0, -.150), (.021, -reach * .6, -.098), (-.021, -reach * .6, -.098), (.022, -reach * .75, -.150), (-.022, -reach * .75, -.150), (0, -reach * .55, -.086))], "graphite" if k != 1 else "bone", ank, bev=.0035, groove=(.006, .0012, .002))
        hull(f"Claw_{t}_{k}", [tr(p) for p in ((.017, -reach * .62, -.104), (-.017, -reach * .62, -.104), (.018, -reach * .62, -.158), (-.018, -reach * .62, -.158), (.004, -reach - .045, -.160), (-.004, -reach - .045, -.160), (0, -reach * .95, -.114))], "copper", ank, bev=.0018, groove=None)
        hull(f"Sole_Toe_{t}_{k}", [tr(p) for p in ((.023, .02, -.146), (-.023, .02, -.146), (.020, -reach * .8, -.146), (-.020, -reach * .8, -.146), (.022, .02, -.168), (-.022, .02, -.168), (.018, -reach * .75, -.168), (-.018, -reach * .75, -.168))], "dark", ank, bev=.002, groove=None)
    hull(f"Spur_{t}", [(.026, .070, -.070), (.030, .075, -.150), (.006, .150, -.158), (0, .118, -.085)], "copper", ank, sym=True, bev=.002, groove=None)
    hull(f"Sole_{t}", [(.060, -.075, -.144), (.055, .092, -.144), (.057, -.070, -.168), (.050, .088, -.168)], "dark", ank, sym=True, bev=.003, groove=None)


leg(1); leg(-1)
# نسب بطولية: أرجل وأحذية أضخم (الفخذ والساق والقدم)
for o in HERO.objects:
    if o.type == 'MESH' and o.parent:
        k = {"Hip": (1.14, 1.12, 1), "Kne": (1.22, 1.18, 1), "Ank": (1.20, 1.14, 1)}.get(o.parent.name[:3])
        if k: o.data.transform(Matrix.Diagonal((*k, 1)))
bpy.context.view_layer.update()
root.location.z -= min((o.matrix_world @ v.co).z for o in HERO.objects if o.type == 'MESH' and o.name.startswith("Sole_") for v in o.data.vertices)

# ============================== 8. الاستوديو ==============================
cyl("Plinth", .66, .07, (0, 0, -.035), "graphite", None, (0, 0, 0), 6, .008, col=STUDIO)
cyl("Plinth_Base", .74, .05, (0, 0, -.085), "steel", None, (0, 0, 0), 6, .008, col=STUDIO)
for i in range(6):
    a = R(60 * i)
    box(f"Plinth_Light_{i}", (.46, .012, .010), (math.cos(a) * .535, math.sin(a) * .535, -.001), "glow", None, (0, 0, a + R(90)), .002, col=STUDIO)
bm = bmesh.new()       # خلفية منحنية بلا خط أفق
prof = [(-7, 0), (2.2, 0)] + [(2.2 + 2 * math.sin(R(a)), 2 - 2 * math.cos(R(a))) for a in range(6, 91, 6)] + [(4.2, 9)]
rows = [[bm.verts.new((x, y, z - .11)) for x in (-12, 12)] for y, z in prof]
for a, b in zip(rows, rows[1:]): bm.faces.new((a[0], a[1], b[1], b[0]))
me = bpy.data.meshes.new("Backdrop"); bm.to_mesh(me); bm.free(); me.materials.append(M["floor"])
me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
STUDIO.objects.link(bpy.data.objects.new("Backdrop", me))

world = scene.world or bpy.data.worlds.new("World"); scene.world = world; world.use_nodes = True
bg = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
bg.inputs[0].default_value = (.05, .06, .08, 1); bg.inputs[1].default_value = .5


def light(name, loc, target, energy, size, color, size_y=None):
    d = bpy.data.lights.new(name, 'AREA'); d.energy, d.size, d.color = energy, size, color
    if size_y: d.shape = 'RECTANGLE'; d.size_y = size_y
    o = bpy.data.objects.new(name, d); o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    STUDIO.objects.link(o)


light("Key", (-2.4, -2.6, 3.0), (0, 0, 1.1), 260, 1.3, (1, .95, .88))
light("Fill_Strip", (2.6, -1.8, 1.4), (0, 0, 1.0), 90, .5, (.72, .84, 1), 2.4)
light("Rim_Cool", (2.0, 2.0, 2.4), (0, 0, 1.2), 330, .6, (.62, .80, 1), 2.0)
light("Rim_Warm", (-2.1, 1.8, 1.8), (0, 0, 1.1), 260, .6, (1, .62, .34), 2.0)
light("Backdrop_Glow", (0, 1.0, 4.2), (0, 4.2, 1.0), 170, 1.5, (.60, .74, 1))

cd = bpy.data.cameras.new("Main_Camera"); cd.lens = 74
cam = bpy.data.objects.new("Main_Camera", cd); cam.location = (-2.75, -4.0, 1.25)
cam.rotation_euler = (Vector((-.03, 0, .86)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
STUDIO.objects.link(cam); scene.camera = cam

scene.render.resolution_x, scene.render.resolution_y = RES
scene.render.engine = 'CYCLES'
scene.cycles.samples = SAMPLES; scene.cycles.use_denoising = True
scene.view_settings.view_transform = 'AgX'
for look in ('AgX - Medium High Contrast', 'Medium High Contrast'):
    try: scene.view_settings.look = look; break
    except TypeError: pass
print("SAQR built:", sum(o.type == 'MESH' for o in HERO.objects), "parts")
