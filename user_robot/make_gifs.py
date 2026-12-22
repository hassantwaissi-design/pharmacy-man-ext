import os, glob
from PIL import Image
NAME, FPS = os.environ.get("ROBOT", "robot"), int(os.environ.get("GIF_FPS", "15"))
HERE = os.path.dirname(os.path.abspath(__file__))
for mode in ("COMBAT_RECOIL", "GRAVITY_DROP", "WALK_CYCLE"):
    files = sorted(glob.glob(os.path.join(HERE, "_frames", mode, "*.png")))
    if not files: continue
    fr = [Image.open(f).convert("RGB").quantize(colors=200) for f in files]
    fr[0].save(os.path.join(HERE, f"{NAME}_{mode.lower()}.gif"), save_all=True,
               append_images=fr[1:], duration=int(1000 / FPS), loop=0, optimize=True)
    # contact sheet of 6 frames
    pick = [files[int(i * (len(files) - 1) / 5)] for i in range(6)]
    ims = [Image.open(p).convert("RGB") for p in pick]
    w, h = ims[0].size
    sheet = Image.new("RGB", (w * 6, h))
    for i, im in enumerate(ims): sheet.paste(im, (i * w, 0))
    sheet.save(os.path.join(HERE, f"{NAME}_{mode.lower()}_sheet.png"))
    print(mode, len(files))
