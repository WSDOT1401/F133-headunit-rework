#!/usr/bin/env python3
"""minimal_radio.py (derived from gp_radio.py) - 'Grand Prix' style layout for the radio tuning screen + top bar reduced to a pull-down notch.
   python3 gp_radio.py <unpacked folder> <output folder that already holds the reskin.py output>"""
import sys, os, struct, zlib, importlib.util, glob
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops
HERE = os.path.dirname(os.path.abspath(__file__))
SRC, OUT = sys.argv[1], sys.argv[2]
sys.path.insert(0, HERE); import layout
def _find(name):
    for d in (HERE, os.path.dirname(HERE), os.path.expanduser('~/work')):
        if os.path.exists(os.path.join(d, name)): return os.path.join(d, name)
    raise SystemExit(name + ' not found')
spec = importlib.util.spec_from_file_location('hu', _find('hu_tool.py')); hu = importlib.util.module_from_spec(spec); spec.loader.exec_module(hu)
v1 = open(_find('reskin.py')).read()
exec(v1[v1.index('AMBER   ='):v1.index('done = set()')])          # palette + keycap / seg_char / tint / glyph_mask
AMBER_BGR = 0x1C94FF                                               # text colours are stored as 0x00BBGGRR

def font(size, weight='SemiBold'):
    """Key legends: DIN 1451 (Bahnschrift, the copy that ships with Windows) if fonts/bahnschrift.ttf is present, otherwise Inter."""
    for d in (HERE, os.path.dirname(HERE)):
        p = os.path.join(d, 'fonts', 'bahnschrift.ttf')
        if os.path.exists(p):
            f = ImageFont.truetype(p, int(size*1.08)); f.set_variation_by_axes([{'Medium': 400, 'SemiBold': 500, 'Bold': 700}.get(weight, 500), 100]); return f
    for d in (HERE, os.path.dirname(HERE)):
        p = os.path.join(d, 'fonts', f'Inter-{weight}.otf')
        if os.path.exists(p): return ImageFont.truetype(p, size)
    raise SystemExit('no font found in the fonts folder')
def spaced(d, xy, text, f, fill, track=0.04):
    """centred text with a little letter-spacing"""
    ws = [d.textlength(c, font=f) for c in text]; gap = f.size*track; x = xy[0] - (sum(ws) + gap*(len(text)-1))/2
    for c, w in zip(text, ws): d.text((x, xy[1]), c, font=f, fill=fill, anchor='lm'); x += w + gap

def set_img(sc, i, pil, fmt=None):
    while i >= len(sc.images): sc.images.append(dict(w=1, h=1, fmt=fmt or 3, f2=3, extra=b'', comp=zlib.compress(b'\0'*4, 9)))
    im = sc.images[i]
    if fmt: im['fmt'] = fmt
    im['w'], im['h'] = pil.size; im['comp'] = zlib.compress(hu.pil_to_raw(pil, pil.size[0], pil.size[1], im['fmt']), 9)
    p = f'{OUT}/ui/{SCR}/{i:03d}.png'
    if os.path.exists(p): os.remove(p)                             # the v1 PNG has the old size
def get_img(sc, i): return hu.raw_to_pil(sc.images[i]).convert('RGBA')
def rect(b, n, x, y, w, h): struct.pack_into('<4i', b, n['rect_off'], x, y, w, h)


LIT   = (255, 176, 56)        # warm yellow-orange, like period instrument lighting
DIM   = (40, 27, 8)
INK   = (232, 230, 224)
BLACK = (11, 11, 12)

def flat_key(w, h, lit=False, pressed=False, r=5):
    S = 4; im = Image.new('RGBA', (w*S, h*S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    face = (30, 30, 32) if pressed else (22, 22, 24)
    d.rounded_rectangle([2*S, 2*S, w*S-2*S-1, h*S-2*S-1], r*S, fill=face+(255,), outline=((LIT if lit else (52, 52, 55))+(255,)), width=S if not lit else int(1.5*S))
    return im.resize((w, h), Image.LANCZOS)
def text_key(w, h, label, size, pressed=False):
    k = flat_key(w, h, lit=pressed, pressed=pressed); d = ImageDraw.Draw(k)
    spaced(d, (w/2, h/2), label, font(size), (LIT if pressed else INK)+(255,)); return k
def chevron_key(w, h, up, pressed=False):
    k = flat_key(w, h, lit=pressed, pressed=pressed); d = ImageDraw.Draw(k); cx, cy, a = w/2, h/2, 30
    pts = [(cx-a, cy+a/2), (cx, cy-a/2), (cx+a, cy+a/2)] if up else [(cx-a, cy-a/2), (cx, cy+a/2), (cx+a, cy-a/2)]
    d.line(pts, fill=(LIT if pressed else INK)+(255,), width=6, joint='curve'); return k

# ---- positive LCD: dark segments over an orange backlight, faint unlit segments, soft shadow
LCD_HI, LCD_LO = (255, 160, 46), (226, 112, 16)
SEG_FG, SEG_GHOST_A, SEG_SHADOW_A = (34, 20, 6), 20, 46
def _lcd_compose(lit_mask, ghost_mask):
    w, h = lit_mask.size; im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    g = Image.new('RGBA', (w, h), (0, 0, 0, 0)); g.putalpha(ghost_mask.point(lambda v: v*SEG_GHOST_A//255)); im.alpha_composite(g)
    sh = Image.new('RGBA', (w, h), (0, 0, 0, 0)); sh.putalpha(ImageChops.offset(lit_mask, 2, 2).filter(ImageFilter.GaussianBlur(1.2)).point(lambda v: v*SEG_SHADOW_A//255)); im.alpha_composite(sh)
    f = Image.new('RGBA', (w, h), SEG_FG+(0,)); f.putalpha(lit_mask.point(lambda v: v*240//255)); im.alpha_composite(f); return im
def lcd7(ch, w, h, ghost=False):
    m = seg_char(ch, w, h, lit=(255, 0, 0), ghost=(0, 255, 0)); r, g, b, a = m.split()
    return _lcd_compose(ImageChops.multiply(r, a), ImageChops.multiply(g, a) if ghost else Image.new('L', (w, h), 0))
S14 = {'F': 'a f e g1 g2', 'M': 'f e b c h j', 'A': 'a b c e f g1 g2', 'H': 'b c e f g1 g2', 'Z': 'a d j k', 'K': 'f e g1 j m', 'S': 'a f g1 g2 c d', 'T': 'a i l',
       '-': 'g1 g2', '1': 'b c', '2': 'a b g1 g2 e d', '3': 'a b c d g2', ' ': ''}
def lcd14(text, cw, ch, lit=True, gap=4):
    """alphanumeric LCD field built from 14-segment characters"""
    S = 4; n = len(text); W = (cw*n + gap*(n-1))*S; H = ch*S
    lm = Image.new('L', (W, H), 0); gm = Image.new('L', (W, H), 0); dl, dg = ImageDraw.Draw(lm), ImageDraw.Draw(gm)
    t = max(S*1.6, cw*S*0.13); q = t*0.22; sl = 0.08
    for idx, c in enumerate(text):
        ox = idx*(cw+gap)*S; x0, x1 = ox + cw*S*0.10, ox + cw*S*0.90; y0, y1, ym = H*0.06, H*0.94, H/2; xm = (x0+x1)/2
        def sk(x, y): return (x + (H/2-y)*sl, y)
        def hb(y, xa, xb): return [sk(xa+q, y), sk(xa+q+t/2, y-t/2), sk(xb-q-t/2, y-t/2), sk(xb-q, y), sk(xb-q-t/2, y+t/2), sk(xa+q+t/2, y+t/2)]
        def vb(x, ya, yb): return [sk(x, ya+q), sk(x+t/2, ya+q+t/2), sk(x+t/2, yb-q-t/2), sk(x, yb-q), sk(x-t/2, yb-q-t/2), sk(x-t/2, ya+q+t/2)]
        def dg_(xa, ya, xb, yb):
            dx = t*0.55; return [sk(xa-dx if xa < xb else xa+dx, ya), sk(xa, ya), sk(xb+dx if xa < xb else xb-dx, yb), sk(xb, yb)]
        segs = {'a': hb(y0+t/2, x0, x1), 'd': hb(y1-t/2, x0, x1), 'g1': hb(ym, x0, xm+q), 'g2': hb(ym, xm-q, x1),
                'f': vb(x0+t/2, y0+t/2, ym), 'e': vb(x0+t/2, ym, y1-t/2), 'b': vb(x1-t/2, y0+t/2, ym), 'c': vb(x1-t/2, ym, y1-t/2),
                'i': vb(xm, y0+t/2, ym), 'l': vb(xm, ym, y1-t/2),
                'h': dg_(x0+t*1.3, y0+t*1.3, xm-t*0.7, ym-t*0.7), 'j': dg_(x1-t*1.3, y0+t*1.3, xm+t*0.7, ym-t*0.7),
                'k': dg_(x0+t*1.3, y1-t*1.3, xm-t*0.7, ym+t*0.7), 'm': dg_(x1-t*1.3, y1-t*1.3, xm+t*0.7, ym+t*0.7)}
        on = set(S14[c].split()) if lit else set()
        for nme, poly in segs.items(): (dl if nme in on else dg).polygon(poly, fill=255)
    size = (cw*n + gap*(n-1), ch)
    return _lcd_compose(lm.resize(size, Image.LANCZOS), gm.resize(size, Image.LANCZOS))

DIG_W, DOT_W, DIG_H = 61, 24, 78
FREQ_RIGHT, FREQ_Y = 805, 177       # screen position of the right edge / top of the frequency digits
DOOR_TEXT = ''                 # lettering for the plate on the cassette door
def backdrop(GX=266, GY=160, GW=748, GH=112):
    S = 2; im = Image.new('RGB', (1280*S, 480*S), BLACK); d = ImageDraw.Draw(im)
    d.rounded_rectangle([(GX-4)*S, (GY-4)*S, (GX+GW+4)*S, (GY+GH+4)*S], 9*S, fill=(3, 3, 3))
    gw, gh = GW*S, GH*S; glass = Image.new('RGB', (gw, gh)); px = glass.load()
    grad = Image.radial_gradient('L').resize((gw, gh))                       # 0 at the centre, 255 at the corners
    gl = grad.load()
    for y in range(gh):
        for x in range(gw):
            t = min(1.0, (gl[x, y]/255)**1.6); px[x, y] = tuple(int(LCD_HI[k] + (LCD_LO[k]-LCD_HI[k])*t) for k in range(3))
    mask = Image.new('L', (gw, gh), 0); ImageDraw.Draw(mask).rounded_rectangle([0, 0, gw-1, gh-1], 6*S, fill=255)
    im.paste(glass, (GX*S, GY*S), mask)
    sh = Image.new('L', im.size, 0); sd = ImageDraw.Draw(sh)                    # glass sits slightly recessed: soft inner shadow, top and left
    sd.rounded_rectangle([GX*S, GY*S, (GX+GW)*S, (GY+GH)*S], 6*S, outline=255, width=5*S)
    sh = sh.filter(ImageFilter.GaussianBlur(4*S)); dark = Image.new('RGB', im.size, (60, 24, 0))
    im.paste(dark, (0, 0), ImageChops.multiply(sh, mask.resize((gw, gh)).crop((0, 0, 1, 1)).resize(im.size) if False else sh).point(lambda v: v*110//255).crop((0, 0)+im.size))
    d = ImageDraw.Draw(im); d.rounded_rectangle([(GX-1)*S, (GY-1)*S, (GX+GW+1)*S, (GY+GH+1)*S], 7*S, outline=(20, 14, 8), width=2*S)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([40*S, 292*S, 1240*S, 466*S], 8*S, fill=(17, 17, 19), outline=(46, 46, 49), width=S)          # deck door
    d.rounded_rectangle([56*S, 310*S, 1224*S, 356*S], 4*S, fill=(5, 5, 6), outline=(34, 34, 37), width=S)            # tape slot
    d.line([(64*S, 333*S), (1216*S, 333*S)], fill=(26, 26, 28), width=S)
    d.rounded_rectangle([400*S, 388*S, 880*S, 440*S], 4*S, fill=(10, 10, 11), outline=(58, 58, 62), width=S)           # label plate on the door
    if DOOR_TEXT: spaced(d, (640*S, 414*S), DOOR_TEXT, font(17*S, 'Medium'), (200, 198, 192), track=0.22)
    im = im.resize((1280, 480), Image.LANCZOS)
    n = Image.effect_noise((1280, 480), 14).point(lambda v: (v-128)//5 + 128)          # dither: hides colour banding in 16-bit colour
    nz = ImageChops.add(im, Image.merge('RGB', (n,)*3), scale=1, offset=-128)
    gm = Image.new('L', (1280, 480), 0); ImageDraw.Draw(gm).rounded_rectangle([GX, GY, GX+GW, GY+GH], 6, fill=255)
    im.paste(nz, (0, 0), gm)
    im = im.convert('RGBA')
    x = FREQ_RIGHT                                                    # unlit segments of every digit cell, where the digits will sit
    for cell in ('8', '8', '.', '8', '8', '8'):
        w = DOT_W if cell == '.' else DIG_W; x -= w
        m = seg_char(cell, w, DIG_H, lit=(255, 0, 0), ghost=(255, 0, 0)); r, g, b, a = m.split()
        gl = Image.new('RGBA', (w, DIG_H), (0, 0, 0, 0)); gl.putalpha(ImageChops.multiply(r, a).point(lambda v: v*SEG_GHOST_A//255)); im.alpha_composite(gl, (x, FREQ_Y))
    return im

def build_radio(fn, small0, big0):
    global SCR; SCR = fn[:-5]
    b = bytearray(open(f'{SRC}/rootfs/apps/Data/{fn}', 'rb').read()); nodes = layout.parse(b)
    wins = [n for n in nodes if n['type'] == 'window']
    w_pre, w_dial, w_freq, w_tool = wins[0], wins[1], wins[2], wins[3]
    def kids(w):
        nxt = min([x['off'] for x in wins if x['off'] > w['off']] + [len(b)])
        return [n for n in nodes if n['depth'] == 1 and w['off'] < n['off'] < nxt]
    def hide(n): rect(b, n, n['rect'][0], 900, n['rect'][2], n['rect'][3])
    NEWBG = len(hu.Screen(bytes(b)).images); PKEY = NEWBG + 1                 # new images: backdrop, then 6 + 6 numbered preset keys
    rect(b, w_pre, 0, 0, 1280, 480); struct.pack_into('<I', b, w_pre['off']+0xE4, NEWBG)
    for k, n in enumerate(kids(w_pre)):                                       # presets: top row, numbered 1-6
        rect(b, n, 40+k*151, 38, 139, 84)
        struct.pack_into('<3I', b, n['off']+0xE4, PKEY+k, PKEY+6+k, PKEY+6+k)
        t, co = struct.unpack_from('<II', b, n['off']+0x108)
        if n['off'] < co < n['off']+n['size'] and t == 0: struct.pack_into('<4i', b, co+0x19c, 0, 900, 1, 1)     # frequency text on the key: not shown
    rect(b, w_dial, 56, 310, 1168, 46)                                   # band slider, in the slot on the cassette door
    for n in kids(w_dial):
        if n['type'] == 'image':    rect(b, n, 10, 12, 1148, 28)
        elif n['type'] == 'slider': rect(b, n, 10, 3, 1148, 40)
        else: hide(n)
    rect(b, w_freq, 40, 160, 1050, 112)
    place = {'ViewShowStrMainFreq': (FREQ_RIGHT-40-480, FREQ_Y-160, 480, 78), 'ViewShowImageBand': (246, 8, 108, 34), 'ViewShowImageSt': (246, 70, 50, 34)}
    for n in kids(w_freq):
        if n['name'] == 'ViewShowStrMainFreq': struct.pack_into('<I', b, n['off']+0x1c8, 0x26)      # right-aligned: digits keep their cells
        if n['name'] in place: rect(b, n, *place[n['name']])
        elif n['type'] == 'button' and n['name'] == '':
            bid = struct.unpack_from('<I', b, n['off']+0xF8)[0]; rect(b, n, 110 if bid == 0x4008 else 0, 0, 100, 112)                 # tune down | tune up, left of the display
        elif n['type'] == 'image' and n['name'] == '': rect(b, n, 876, 70, 78, 34)        # MHz / kHz
        else: hide(n)
    rect(b, w_tool, 790, 38, 450, 274); struct.pack_into('<I', b, w_tool['off']+0xE4, 0xffffffff)
    keyimg = {}
    for n in kids(w_tool):
        bid = struct.unpack_from('<I', b, n['off']+0xF8)[0]; imgs = struct.unpack_from('<4I', b, n['off']+0xE4)
        if n['name'] == '' and bid in (0x86, 0x91, 0x89):
            label = {0x86: 'FM', 0x91: 'AM', 0x89: 'SCAN'}[bid]
            if bid == 0x86: struct.pack_into('<I', b, n['off']+0xF8, 0x87)     # FM
            if bid == 0x91: struct.pack_into('<I', b, n['off']+0xF8, 0x88)     # AM
            rect(b, n, *{'AM': (156, 0, 139, 84), 'FM': (307, 0, 139, 84), 'SCAN': (240, 122, 210, 112)}[label])
            keyimg[imgs[0]] = (label, False); keyimg[imgs[1]] = (label, True)
        else: hide(n)

    sc = hu.Screen(bytes(b))
    set_img(sc, NEWBG, backdrop(), fmt=2)
    sw, tw = 1148, 9                                                       # scale: ticks span the pointer's travel
    sc_im = Image.new('RGBA', (sw, 28), (0, 0, 0, 0)); d = ImageDraw.Draw(sc_im)
    for i in range(0, 206):
        x = tw/2 + i*(sw-tw)/205; h = 20 if i % 10 == 5 else (12 if i % 5 == 0 else 6)      # long tick on each whole MHz
        d.line([(x, 27-h), (x, 27)], fill=LIT+(255 if i % 5 == 0 else 130,), width=2 if i % 10 == 5 else 1)
    set_img(sc, 2, sc_im)
    nd = Image.new('RGBA', (tw, 40), (0, 0, 0, 0)); d = ImageDraw.Draw(nd)
    d.rectangle([3, 0, 5, 39], fill=(255, 72, 32, 255)); d.polygon([(0, 0), (8, 0), (4, 7)], fill=(255, 72, 32, 255)); set_img(sc, 3, nd)
    for k in range(6):
        set_img(sc, PKEY+k,   text_key(139, 84, str(k+1), 43, False), fmt=3)
        set_img(sc, PKEY+6+k, text_key(139, 84, str(k+1), 43, True), fmt=3)
    set_img(sc, 6, chevron_key(100, 112, True));  set_img(sc, 7, chevron_key(100, 112, True, True))
    set_img(sc, 4, chevron_key(100, 112, False)); set_img(sc, 5, chevron_key(100, 112, False, True))
    for i, (label, pressed) in keyimg.items():
        set_img(sc, i, text_key(210, 112, label, 44, pressed) if label == 'SCAN' else text_key(139, 84, label, 36, pressed))
    for k, ch in enumerate('0.987654321'):
        set_img(sc, big0+k,   lcd7(ch, DOT_W if ch == '.' else DIG_W, DIG_H))
        set_img(sc, small0+k, seg_char(ch, 10 if ch == '.' else 24, 32, lit=LIT, ghost=(22, 22, 24)))
    for i, txt in ((10, 'FM-1'), (11, 'FM-2'), (12, 'FM-3'), (13, 'AM-1'), (14, 'AM-2')): set_img(sc, i, lcd14(txt, 24, 34))
    set_img(sc, 8, lcd14('MHZ', 23, 34)); set_img(sc, 9, lcd14('KHZ', 23, 34))
    set_img(sc, 15, lcd14('ST', 23, 34)); set_img(sc, 16, lcd14('ST', 23, 34, lit=False))
    os.makedirs(f'{OUT}/rootfs/apps/Data', exist_ok=True); open(f'{OUT}/rootfs/apps/Data/{fn}', 'wb').write(sc.build())

def build_notch():
    global SCR; SCR = 'SystemBar'
    b = bytearray(open(f'{SRC}/rootfs/apps/Data/SystemBar.data', 'rb').read()); nodes = layout.parse(b)
    for n in nodes:
        if n['type'] == 'window' and n['name'] == 'ViewShowWndSystemBar': rect(b, n, 0, 0, 130, 22)
        elif n['parent'] == 'ViewShowWndSystemBar': rect(b, n, n['rect'][0], 300, n['rect'][2], n['rect'][3])
    sc = hu.Screen(bytes(b)); S = 4; t = Image.new('RGBA', (1280*S, 44*S), (0, 0, 0, 0)); d = ImageDraw.Draw(t)
    d.rounded_rectangle([36*S, 8*S, 96*S, 12*S], 2*S, fill=(74, 74, 78, 255))
    set_img(sc, 0, t.resize((1280, 44), Image.LANCZOS))
    open(f'{OUT}/rootfs/apps/Data/SystemBar.data', 'wb').write(sc.build())

build_radio('RadioRds.data', 50, 61)
build_notch()
v = bytearray(open(f'{SRC}/rootfs/apps/Data/VolumeBar.data', 'rb').read())
w = [n for n in layout.parse(v) if n['type'] == 'window'][0]; rect(v, w, 295, 372, 690, 69)      # volume pop-up: under the display
open(f'{OUT}/rootfs/apps/Data/VolumeBar.data', 'wb').write(v)
# plain black wallpaper for every other screen
os.makedirs(f'{OUT}/rootfs/apps/WallPaper', exist_ok=True); Image.new('RGB', (1024, 600), BLACK).save(f'{OUT}/rootfs/apps/WallPaper/1.jpg', quality=90)
print('built minimal radio screen')
