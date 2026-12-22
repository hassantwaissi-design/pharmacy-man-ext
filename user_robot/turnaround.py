"""ROBOT=saqr python3 turnaround.py : أمام / جانب / خلف في صورة واحدة"""
import os, math, runpy, tempfile, bpy
from PIL import Image
from mathutils import Vector
NAME = os.environ.get("ROBOT", "saqr"); HERE = os.path.dirname(os.path.abspath(__file__))
runpy.run_path(os.path.join(HERE, f"build_{NAME}.py"))
s = bpy.context.scene; c = s.camera; root = bpy.data.objects["Original_Hero_Root"]
c.location = (0, -4.9, 1.2); c.data.lens = 80
c.rotation_euler = (Vector((0, 0, .9)) - c.location).to_track_quat('-Z', 'Y').to_euler()
s.cycles.samples = 40; s.render.resolution_x, s.render.resolution_y = 720, 960
s.render.use_persistent_data = True
ims = []
with tempfile.TemporaryDirectory() as d:
    for i, a in enumerate((0, 90, 180)):
        root.rotation_euler.z = math.radians(a)
        s.render.filepath = os.path.join(d, f"{i}.png"); bpy.ops.render.render(write_still=True)
        ims.append(Image.open(s.render.filepath).convert("RGB"))
    out = Image.new("RGB", (2160, 960))
    for i, im in enumerate(ims): out.paste(im, (i * 720, 0))
out.save(os.path.join(HERE, f"{NAME}_turnaround.png"))
