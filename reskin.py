#!/usr/bin/env python3
"""reskin.py - base reskin for every screen: recoloured accents, segment digits, dark keys.
   python3 reskin.py <unpacked folder> <output folder>
   Writes only the files it changes; pack with:  hu_tool.py pack dump1.bin <output folder> out.bin"""
import sys, os, glob, colorsys
from PIL import Image, ImageDraw, ImageFilter, ImageChops

SRC, OUT = sys.argv[1], sys.argv[2]
AMBER   = (255, 148, 28)
AMBER_D = (44, 25, 5)        # unlit LCD segment
WHITE   = (236, 232, 222)    # key legend
GREY    = (96, 96, 96)       # disabled legend
PANEL   = (10, 10, 11)

def load(scr, i):  return Image.open(f'{SRC}/ui/{scr}/{i:03d}.png').convert('RGBA')
def save(scr, i, im):
    d = f'{OUT}/ui/{scr}'; os.makedirs(d, exist_ok=True); im.save(f'{d}/{i:03d}.png')

# ------------------------------------------------------------------ building blocks
def keycap(w, h, lit=False, pressed=False, radius=7, pad=3):
    """a hard plastic key: dark face, bevel, optional amber indicator"""
    S = 4; W, H = w*S, h*S
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    box = [pad*S, pad*S, W-pad*S-1, H-pad*S-1]; r = radius*S
    d.rounded_rectangle(box, r, fill=(3, 3, 3, 255))                                   # shadow gap
    top, bot = ((30, 31, 34), (17, 18, 20)) if not pressed else ((20, 20, 22), (26, 27, 30))
    face = Image.new('RGBA', (W, H)); fd = ImageDraw.Draw(face)
    for y in range(H):
        t = y/(H-1); fd.line([(0, y), (W, y)], fill=tuple(int(top[k]+(bot[k]-top[k])*t) for k in range(3))+(255,))
    m = Image.new('L', (W, H), 0); ImageDraw.Draw(m).rounded_rectangle([box[0]+S, box[1]+S, box[2]-S, box[3]-S], r-S, fill=255)
    im.paste(face, (0, 0), m)
    d.rounded_rectangle([box[0]+S, box[1]+S, box[2]-S, box[3]-S], r-S, outline=(58, 59, 63, 255) if not pressed else (40, 40, 43, 255), width=S//2+1)
    if lit:
        d.rounded_rectangle([box[0]+S, box[1]+S, box[2]-S, box[3]-S], r-S, outline=AMBER+(255,), width=S)
        bw = int(W*0.34); d.rounded_rectangle([(W-bw)//2, box[1]+3*S, (W+bw)//2, box[1]+5*S], S, fill=AMBER+(255,))
    return im.resize((w, h), Image.LANCZOS)

def glyph_mask(im, mode='alpha'):
    """8-bit coverage mask of the pictogram in an existing image"""
    r, g, b, a = im.split()
    if mode == 'alpha':  return a
    if mode == 'white':  # white-ish pixels on a coloured tile
        mn = ImageChops.darker(ImageChops.darker(r, g), b)
        return ImageChops.multiply(mn.point(lambda v: 0 if v < 150 else min(255, (v-150)*255//80)), a)
    raise ValueError(mode)

def tint(mask, colour, size=None):
    im = Image.new('RGBA', mask.size, colour+(0,)); im.putalpha(mask); return im

def on_key(w, h, mask, colour, lit=False, pressed=False, radius=7):
    k = keycap(w, h, lit=lit, pressed=pressed, radius=radius); g = tint(mask, colour)
    k.alpha_composite(g, ((w-g.width)//2, (h-g.height)//2)); return k

SEG = {'0':'abcdef','1':'bc','2':'abdeg','3':'abcdg','4':'bcfg','5':'acdfg','6':'acdefg','7':'abc','8':'abcdefg','9':'abcdfg'}
def seg_char(ch, w, h, lit=AMBER, ghost=AMBER_D, slant=0.10):
    """seven-segment LCD character (ghost segments faintly visible, like an unlit LCD)"""
    S = 4; W, H = w*S, h*S
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    if ch in '.:':
        r = max(S*1.6, W*0.16)
        pts = [(W*0.42, H*0.88)] if ch == '.' else [(W*0.55, H*0.36), (W*0.47, H*0.70)]
        for cx, cy in pts: d.ellipse([cx-r, cy-r, cx+r, cy+r], fill=lit+(255,))
        return im.resize((w, h), Image.LANCZOS)
    mx, my = W*0.13, H*0.07; t = max(S*2.0, min(W, H)*0.135); g = t*0.18
    x0, x1 = mx, W-mx; y0, y1, ym = my, H-my, H/2
    def sk(x, y): return (x + (H/2-y)*slant, y)
    def hbar(y, xa, xb):
        return [sk(xa+g, y), sk(xa+g+t/2, y-t/2), sk(xb-g-t/2, y-t/2), sk(xb-g, y), sk(xb-g-t/2, y+t/2), sk(xa+g+t/2, y+t/2)]
    def vbar(x, ya, yb):
        return [sk(x, ya+g), sk(x+t/2, ya+g+t/2), sk(x+t/2, yb-g-t/2), sk(x, yb-g), sk(x-t/2, yb-g-t/2), sk(x-t/2, ya+g+t/2)]
    segs = {'a': hbar(y0+t/2, x0, x1), 'g': hbar(ym, x0, x1), 'd': hbar(y1-t/2, x0, x1),
            'f': vbar(x0+t/2, y0+t/2, ym), 'b': vbar(x1-t/2, y0+t/2, ym),
            'e': vbar(x0+t/2, ym, y1-t/2), 'c': vbar(x1-t/2, ym, y1-t/2)}
    for s, poly in segs.items():
        d.polygon(poly, fill=(lit if s in SEG[ch] else ghost)+(255,))
    return im.resize((w, h), Image.LANCZOS)

def amberise(im, strength=1.0):
    """recolour the cool accent colours (cyan / blue / violet) to amber, keep everything else"""
    px = im.load(); w, h = im.size; changed = False
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a == 0: continue
            hh, s, v = colorsys.rgb_to_hsv(r/255, g/255, b/255)
            if s > 0.22 and 0.40 < hh < 0.78:
                v2 = min(1.0, v*1.2+0.12); s2 = max(s, 0.85)
                r2, g2, b2 = colorsys.hsv_to_rgb(32/360, s2, v2)
                px[x, y] = (int(r2*255), int(g2*255), int(b2*255), a); changed = True
    return changed

done = set()
def put(scr, i, im): save(scr, i, im); done.add((scr, i))

# ------------------------------------------------------------------ wallpaper: matte black fascia
def wallpaper():
    W, H = 1024, 600
    im = Image.new('RGB', (W, H), PANEL); d = ImageDraw.Draw(im)
    for y in range(H):                                   # very faint vertical falloff
        v = 11 + int(7*(1-abs(y-H*0.42)/(H*0.6)))
        d.line([(0, y), (W, y)], fill=(v, v, v+1))
    noise = Image.effect_noise((W, H), 9).point(lambda v: (v-128)//6 + 128)
    im = ImageChops.add(im, Image.merge('RGB', (noise,)*3), scale=1, offset=-128)
    os.makedirs(f'{OUT}/rootfs/apps/WallPaper', exist_ok=True)
    im.save(f'{OUT}/rootfs/apps/WallPaper/1.jpg', quality=88)

# ------------------------------------------------------------------ radio screens
def radio(scr, small0, big0, has_rds):
    put(scr, 0, keycap(145, 70))                               # preset key
    put(scr, 1, keycap(145, 70, lit=True))                     # selected preset
    sc = load(scr, 2); put(scr, 2, tint(sc.split()[3], AMBER))                      # tuning scale
    n = Image.new('RGBA', (15, 62), (0, 0, 0, 0)); d = ImageDraw.Draw(n)            # dial pointer
    d.rectangle([6, 0, 8, 61], fill=(255, 70, 30, 255)); d.polygon([(2, 0), (12, 0), (7, 9)], fill=(255, 70, 30, 255)); put(scr, 3, n)
    for i, col in ((4, WHITE), (5, AMBER), (6, WHITE), (7, AMBER)):                 # seek keys
        src = load(scr, 4 if i in (4, 5) else 6); put(scr, i, tint(src.split()[3], col))
    for i in (8, 9, 10, 11, 12, 13, 14):                                            # MHz / kHz, band names
        put(scr, i, tint(load(scr, i).split()[3], AMBER))
    for i in range(15, 23):                                                         # annunciators: lit / unlit
        src = load(scr, i); lit = (i % 2 == 1) if scr == 'RadioRds' else (i % 2 == 1)
        a = src.split()[3]; bright = max(src.convert('L').getextrema())
        put(scr, i, tint(a.point(lambda v: min(255, v*2)), AMBER if bright > 200 else AMBER_D))
    for k, ch in enumerate('0.987654321'):
        s = load(scr, small0+k); put(scr, small0+k, seg_char(ch, *s.size, ghost=(22, 13, 3)))
        b = load(scr, big0+k);   put(scr, big0+k,   seg_char(ch, *b.size))

def radio_toolbar(scr, first, last):
    """bottom row: every button becomes a key with its legend; active = amber, disabled = grey"""
    for i in range(first, last+1):
        src = load(scr, i); w, h = src.size
        lum = src.convert('L'); a = src.split()[3]
        r, g, b, _ = src.split()
        # classify by the colour of the brightest opaque pixels
        best = max(((px[3], px) for px in src.getdata() if px[3] > 200), default=(0, (255, 255, 255, 255)), key=lambda t: t[1][0]+t[1][1]+t[1][2])[1]
        hh, s, v = colorsys.rgb_to_hsv(best[0]/255, best[1]/255, best[2]/255)
        col = AMBER if (s > 0.3 and 0.4 < hh < 0.78) else (GREY if v < 0.55 else WHITE)
        put(scr, i, on_key(w, h, a, col, lit=(col == AMBER)))

# ------------------------------------------------------------------ main menu
def main_menu():
    scr = 'Main'
    strip = Image.new('RGBA', (98, 480), (16, 16, 18, 255)); d = ImageDraw.Draw(strip)
    d.line([(97, 0), (97, 479)], fill=(52, 38, 18, 255)); d.line([(96, 0), (96, 479)], fill=(4, 4, 4, 255)); put(scr, 0, strip)
    for i in (11, 13, 15):                                     # radio / usb / bluetooth tiles (+ pressed variants)
        src = load(scr, i); m = glyph_mask(src, 'white')
        put(scr, i,   on_key(*src.size, m, WHITE, radius=10))
        put(scr, i+1, on_key(*src.size, m, AMBER, lit=True, pressed=True, radius=10))
    for i in (17, 19):                                         # phone-link tiles: keep their marks, drop the colour
        src = load(scr, i); r, g, b, a = src.split()
        if i == 17: m = glyph_mask(src, 'white')
        else:                                                  # multi-colour mark: saturated or near-white pixels
            sat = Image.merge('RGB', (r, g, b)).convert('HSV').split()[1]
            mn = ImageChops.darker(ImageChops.darker(r, g), b)
            m = ImageChops.lighter(sat.point(lambda v: 255 if v > 110 else 0), mn.point(lambda v: 255 if v > 232 else 0)).filter(ImageFilter.GaussianBlur(0.7))
        keep = Image.new('L', src.size, 0); ImageDraw.Draw(keep).rectangle([24, 44, src.width-25, src.height-45], fill=255)
        m = ImageChops.multiply(m, keep)
        put(scr, i,   on_key(*src.size, m, WHITE, radius=10))
        put(scr, i+1, on_key(*src.size, m, AMBER, lit=True, pressed=True, radius=10))
    def lcd(w, h):                                             # an LCD window: dark amber-black glass, thin frame
        S = 4; im = Image.new('RGBA', (w*S, h*S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        d.rounded_rectangle([3*S, 3*S, w*S-3*S-1, h*S-3*S-1], 10*S, fill=(20, 13, 5, 255), outline=(70, 46, 14, 255), width=2*S)
        d.rounded_rectangle([6*S, 6*S, w*S-6*S-1, h*S-6*S-1], 8*S, outline=(8, 5, 2, 255), width=S)
        return im.resize((w, h), Image.LANCZOS)
    # media widget: LCD window with an original cassette pictogram
    w21 = lcd(495, 193); d = ImageDraw.Draw(w21); cx, cy = 400, 96
    d.rounded_rectangle([cx-68, cy-44, cx+68, cy+44], 8, outline=AMBER+(255,), width=3)
    d.rounded_rectangle([cx-46, cy-24, cx+46, cy+10], 12, outline=AMBER+(255,), width=2)
    for ox in (-24, 24):
        d.ellipse([cx+ox-9, cy-16, cx+ox+9, cy+2], outline=AMBER+(255,), width=2); d.ellipse([cx+ox-2, cy-9, cx+ox+2, cy-5], fill=AMBER+(255,))
    d.polygon([(cx-40, cy+44), (cx-30, cy+24), (cx+30, cy+24), (cx+40, cy+44)], outline=AMBER+(255,))
    put(scr, 21, w21)
    # radio widget: LCD window, keep the antenna pictogram in amber
    src = load(scr, 22); w22 = lcd(495, 193)
    m = glyph_mask(src, 'white').crop((0, 0, 110, 193)); w22.alpha_composite(tint(m, AMBER), (0, 0)); put(scr, 22, w22)
    for i in (23, 24, 25): put(scr, i, tint(load(scr, i).split()[3], WHITE))
    for i in (30, 31, 32): put(scr, i, tint(load(scr, i).split()[3], AMBER))
    put(scr, 33, tint(load(scr, 33).split()[3], AMBER))
    for k, ch in enumerate('0987654321:.'):
        s = load(scr, 34+k); put(scr, 34+k, seg_char(ch, *s.size))

def system_bar():
    scr = 'SystemBar'
    bar = Image.new('RGBA', (1280, 44), (12, 12, 13, 255)); d = ImageDraw.Draw(bar)
    d.line([(0, 43), (1279, 43)], fill=(64, 42, 14, 255)); d.line([(0, 42), (1279, 42)], fill=(3, 3, 3, 255)); put(scr, 0, bar)

wallpaper()
radio('RadioRds', 50, 61, True); radio_toolbar('RadioRds', 24, 46)
radio('Radio', 36, 47, False)
main_menu(); system_bar()

# ------------------------------------------------------------------ everything else: cool accents -> amber
n = 0
for f in sorted(glob.glob(f'{SRC}/ui/*/*.png')):
    scr = os.path.basename(os.path.dirname(f)); i = int(os.path.basename(f)[:3])
    if (scr, i) in done: continue
    if scr == 'SetupRadioArea' and i >= 3: continue            # region flags: pictures, not accents - keep their own colours
    im = Image.open(f).convert('RGBA')
    if im.width*im.height > 400000: continue                   # full-screen backgrounds stay as they are
    if amberise(im): save(scr, i, im); n += 1
print(f'custom images: {len(done)}, recoloured accents in {n} more images')
