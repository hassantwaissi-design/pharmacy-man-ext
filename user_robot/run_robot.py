"""Driver: python3 run_robot.py hero | anim MODE [step] [w] [samples]"""
import sys, os, runpy, bpy
NAME = os.environ.get("ROBOT", "robot")   # ROBOT=saqr
HERE = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
runpy.run_path(os.path.join(HERE, f"build_{NAME}.py"), run_name="__main__")
sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.use_denoising = True
try: sc.view_settings.look = 'AgX - Medium High Contrast'
except Exception:
    try: sc.view_settings.look = 'Medium High Contrast'
    except Exception: pass
print('LOOK', sc.view_settings.look)
try: sc.cycles.device = 'CPU'
except Exception: pass
if args[0] == "hero":
    sc.cycles.samples = int(args[1]) if len(args) > 1 else 96
    sc.render.filepath = os.path.join(HERE, f"{NAME}_hero.png")
    bpy.ops.render.render(write_still=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, f"{NAME}.blend"))
else:
    mode = args[1]; step = int(args[2]); w = int(args[3]); spp = int(args[4])
    src = open(os.path.join(HERE, "physics_robot.py"), encoding="utf-8").read()
    src = src.replace('MODE = "COMBAT_RECOIL"', f'MODE = "{mode}"', 1)
    exec(compile(src, "physics_robot.py", "exec"), {"__name__": "__main__"})
    sc.render.resolution_x = w; sc.render.resolution_y = int(w * 1440 / 1080)
    sc.cycles.samples = spp
    sc.render.use_persistent_data = True
    out = os.path.join(HERE, "_frames", mode); os.makedirs(out, exist_ok=True)
    for f in range(sc.frame_start, sc.frame_end + 1, step):
        sc.frame_set(f)
        sc.render.filepath = os.path.join(out, f"{f:04d}.png")
        bpy.ops.render.render(write_still=True)
    print("ANIM DONE", mode, sc.frame_start, sc.frame_end)
