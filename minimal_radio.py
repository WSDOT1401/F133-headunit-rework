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

def flat_key(w, h, state='normal', r=5):
    """key face. normal: flat with a faint top edge | pressed: sunk in, shaded from the top | selected: lit outline"""
    S = 4; im = Image.new('RGBA', (w*S, h*S), (0, 0, 0, 0)); d = ImageDraw.Draw(im); box = [2*S, 2*S, w*S-2*S-1, h*S-2*S-1]
    if state == 'pressed':
        d.rounded_rectangle(box, r*S, fill=(13, 13, 14, 255), outline=(6, 6, 6, 255), width=S)
        sh = Image.new('L', im.size, 0); sd = ImageDraw.Draw(sh)                    # shadow cast by the rim onto the sunk face
        sd.rounded_rectangle(box, r*S, outline=255, width=7*S); sd.rectangle([box[0], box[1], box[2], box[1]+9*S], fill=255)
        sh = sh.filter(ImageFilter.GaussianBlur(5*S)); m = Image.new('L', im.size, 0); ImageDraw.Draw(m).rounded_rectangle([box[0]+S, box[1]+S, box[2]-S, box[3]-S], (r-1)*S, fill=255)
        im.paste(Image.new('RGBA', im.size, (0, 0, 0, 255)), (0, 0), ImageChops.multiply(sh, m).point(lambda v: v*150//255))
        d = ImageDraw.Draw(im); d.rounded_rectangle(box, r*S, outline=(34, 34, 37, 255), width=S)
    else:
        lit = state == 'selected'
        d.rounded_rectangle(box, r*S, fill=((30, 30, 32) if lit else (22, 22, 24))+(255,), outline=((LIT if lit else (52, 52, 55))+(255,)), width=int(1.5*S) if lit else S)
        if not lit: d.line([(box[0]+r*S, box[1]+S*1.5), (box[2]-r*S, box[1]+S*1.5)], fill=(40, 40, 43, 255), width=S)
    return im.resize((w, h), Image.LANCZOS)
def _legend(k, draw, state):
    """draw the legend: off-white normally; lit, glowing and 2 px lower when pressed; lit when selected"""
    dy = 2 if state == 'pressed' else 0; col = INK if state == 'normal' else LIT
    lay = Image.new('RGBA', k.size, (0, 0, 0, 0)); draw(ImageDraw.Draw(lay), dy, col+(255,))
    if state == 'pressed':
        glow = lay.filter(ImageFilter.GaussianBlur(5)); glow.putalpha(glow.split()[3].point(lambda v: v*150//255)); k.alpha_composite(glow)
    k.alpha_composite(lay); return k
def _state(pressed): return pressed if isinstance(pressed, str) else ('pressed' if pressed else 'normal')
def text_key(w, h, label, size, pressed=False):
    st = _state(pressed); f = font(size); lines = label.split('\n')
    def draw(d, dy, col):
        for i, t in enumerate(lines): spaced(d, (w/2, h/2+dy+(i-(len(lines)-1)/2)*size*1.15), t, f, col)
    return _legend(flat_key(w, h, st), draw, st)
def icon_key(w, h, mask, pressed=False):
    st = _state(pressed)
    def draw(d, dy, col):
        d.bitmap(((w-mask.width)//2, (h-mask.height)//2+dy), mask, fill=col)
    return _legend(flat_key(w, h, st), draw, st)
def chevron_key(w, h, up, pressed=False):
    st = _state(pressed); cx, cy, a = w/2, h/2, 30
    def draw(d, dy, col):
        pts = [(cx-a, cy+a/2+dy), (cx, cy-a/2+dy), (cx+a, cy+a/2+dy)] if up else [(cx-a, cy-a/2+dy), (cx, cy+a/2+dy), (cx+a, cy-a/2+dy)]
        d.line(pts, fill=col, width=6, joint='curve')
    return _legend(flat_key(w, h, st), draw, st)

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
for _c, _s in {'P': 'a b e f g1 g2', 'A': 'a b c e f g1 g2', 'U': 'b c d e f', 'S': 'a f g1 g2 c d', 'E': 'a d e f g1 g2', 'L': 'd e f', 'Y': 'h j l', ' ': ''}.items(): S14.setdefault(_c, _s)
S14.update({'0': 'a b c d e f j k', '4': 'f g1 g2 b c', '5': 'a f g1 g2 c d', '6': 'a f e d c g1 g2', '7': 'a b c', '8': 'a b c d e f g1 g2', '9': 'a b c d f g1 g2',
            'B': 'a b c d i l g2', 'C': 'a f e d', 'D': 'a b c d i l', 'G': 'a f e d c g2', 'I': 'a d i l', 'J': 'b c d e', 'N': 'f e h m b c', 'O': 'a b c d e f', 'Q': 'a b c d e f m',
            'R': 'a b e f g1 g2 m', 'V': 'f e k j', 'W': 'f e k m b c', 'X': 'h j k m', '+': 'g1 g2 i l', '*': 'g1 g2 h i j k l m', '/': 'j k', '\\': 'h m', '=': 'g1 g2 d', '_': 'd',
            "'": 'i', '"': 'i b', '(': 'j m', ')': 'h k', '<': 'j m', '>': 'h k', '$': 'a f g1 g2 c d i l', '?': 'a b g2 l', '[': 'a f e d', ']': 'a b c d', '|': 'i l'})
def lcd14(text, cw, ch, lit=True, gap=4, mask=False, weight=0.13):
    """alphanumeric LCD field built from 14-segment characters"""
    S = 4; n = len(text); W = (cw*n + gap*(n-1))*S; H = ch*S
    lm = Image.new('L', (W, H), 0); gm = Image.new('L', (W, H), 0); dl, dg = ImageDraw.Draw(lm), ImageDraw.Draw(gm)
    t = max(S*1.6, cw*S*weight); q = t*0.22; sl = 0.08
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
    if mask: return lm.resize(size, Image.LANCZOS)
    return _lcd_compose(lm.resize(size, Image.LANCZOS), gm.resize(size, Image.LANCZOS))

KEY_W, KEY_H, KEY_PITCH, KEY_X0, KEY_Y = 124, 84, 134.5, 40, 38      # top row: nine equal keys
def key_x(i): return round(KEY_X0 + i*KEY_PITCH)
DIG_W, DOT_W, DIG_H = 61, 24, 78
FREQ_RIGHT, FREQ_Y = 805, 177       # screen position of the right edge / top of the frequency digits
DOOR_KEY_W, DOOR_KEY_H, DOOR_KEY_Y = 124, 84, 370                    # same size as the top-row keys
PLATE = (324, DOOR_KEY_Y, 632, DOOR_KEY_H)                           # plate between the door keys (x, y, w, h)
DOOR_KEYS = {0x8c: ('CARPLAY', 0x208, 56), 0x43: ('ANDROIDAUTO', 0x209, 190),                        # spare radio key -> (symbol, command, x)
             'ViewShowButtonAf': ('USB', 0x1d, 966), 'ViewShowButtonTa': ('SETUP', 0x16, 1100)}
def fw_symbol(screen, i, h, white=None):
    """a symbol the firmware already uses for that function, as a mask: its alpha, or (white=threshold) the white drawing on a coloured tile"""
    im = Image.open(f'{SRC}/ui/{screen}/{i:03d}.png').convert('RGBA')
    if white is None: g = im.split()[3]
    else:
        r, gr, bl, a = im.split(); g = ImageChops.darker(ImageChops.darker(r, gr), bl).point(lambda v: max(0, min(255, (v-white)*255//(250-white)))); g = ImageChops.multiply(g, a)
    g = g.crop(g.getbbox()); return g.resize((round(g.width*h/g.height), h), Image.LANCZOS)
def door_symbol(label):
    return {'CARPLAY': lambda: fw_symbol('Main', 17, 44, 215), 'ANDROIDAUTO': lambda: fw_symbol('MainLink', 4, 40, 200),
            'USB': lambda: fw_symbol('MainApp', 4, 46, 215), 'SETUP': lambda: fw_symbol('SystemBar', 26, 42)}[label]()
DOOR_TEXT = ('digital', 'GRAND PRIX')                 # lettering for the plate on the cassette door
def backdrop(GX=266, GY=160, GW=748, GH=112, ghost=True):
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
    d.rounded_rectangle([324*S, DOOR_KEY_Y*S, 956*S, (DOOR_KEY_Y+DOOR_KEY_H)*S], 4*S, fill=(10, 10, 11), outline=(58, 58, 62), width=S)           # label plate on the door
    if DOOR_TEXT:                                                          # lettering on the plate: (small word, large word), centred as one line
        small, big = DOOR_TEXT; fs, fb = font(25*S, 'Medium'), font(34*S, 'SemiBold'); col = (200, 198, 192); cy = (DOOR_KEY_Y+DOOR_KEY_H/2+3)*S         # capitals sit above the font's own middle line: nudge down to centre them optically
        ws = d.textlength(small, font=fs); gap = 16*S; tb = fb.size*0.16; wb = sum(d.textlength(c, font=fb) for c in big) + tb*(len(big)-1); x = 640*S - (ws+gap+wb)/2
        d.text((x, cy+4*S), small, font=fs, fill=col, anchor='lm'); spaced(d, (x+ws+gap+wb/2, cy), big, fb, col, track=0.16)
    im = im.resize((1280, 480), Image.LANCZOS)
    n = Image.effect_noise((1280, 480), 14).point(lambda v: (v-128)//5 + 128)          # dither: hides colour banding in 16-bit colour
    nz = ImageChops.add(im, Image.merge('RGB', (n,)*3), scale=1, offset=-128)
    gm = Image.new('L', (1280, 480), 0); ImageDraw.Draw(gm).rounded_rectangle([GX, GY, GX+GW, GY+GH], 6, fill=255)
    im.paste(nz, (0, 0), gm)
    im = im.convert('RGBA')
    x = FREQ_RIGHT                                                    # unlit segments of every digit cell, where the digits will sit
    for cell in ('8', '8', '.', '8', '8', '8') if ghost else ():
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
    NEWBG = len(hu.Screen(bytes(b)).images); PKEY = NEWBG + 1                 # new images: backdrop, then 6 normal + 6 selected + 6 pressed preset keys
    rect(b, w_pre, 0, 0, 1280, 480); struct.pack_into('<I', b, w_pre['off']+0xE4, NEWBG)
    for k, n in enumerate(kids(w_pre)):                                       # presets: top row, numbered 1-6
        rect(b, n, key_x(k), KEY_Y, KEY_W, KEY_H)
        struct.pack_into('<3I', b, n['off']+0xE4, PKEY+k, PKEY+12+k, PKEY+6+k)       # normal, pressed, selected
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
    TX, TY = 40, KEY_Y; rect(b, w_tool, TX, TY, 1200, 466-TY); struct.pack_into('<I', b, w_tool['off']+0xE4, 0xffffffff)      # one transparent layer over the whole panel
    keyimg = {}
    for n in kids(w_tool):
        bid = struct.unpack_from('<I', b, n['off']+0xF8)[0]; imgs = struct.unpack_from('<4I', b, n['off']+0xE4)
        if n['name'] == '' and bid in (0x86, 0x91, 0x89, 0x8b):
            label = {0x86: 'FM', 0x91: 'BRIGHT', 0x89: 'SCAN', 0x8b: 'BT'}[bid]
            if bid == 0x86: struct.pack_into('<I', b, n['off']+0xF8, 0x87)     # FM
            if bid == 0x91: struct.pack_into('<I', b, n['off']+0xF8, BRIGHT_CMD)     # spare key -> brightness
            if bid == 0x8b: struct.pack_into('<I', b, n['off']+0xF8, 0x27)     # spare key -> Bluetooth music
            rect(b, n, *{'FM': (key_x(6)-TX, 0, KEY_W, KEY_H), 'BT': (key_x(7)-TX, 0, KEY_W, KEY_H), 'BRIGHT': (key_x(8)-TX, 0, KEY_W, KEY_H), 'SCAN': (1030-TX, 160-TY, 210, 112)}[label])
            keyimg[imgs[0]] = (label, False); keyimg[imgs[1]] = (label, True)
        elif (n['name'] or bid) in DOOR_KEYS:                                 # spare keys -> app keys on the cassette door, below the slider
            label, command, x = DOOR_KEYS[n['name'] or bid]
            b[n['off']+8:n['off']+0xD4] = bytes(0xD4-8)                          # named keys only answer to their own function: blank the name
            struct.pack_into('<I', b, n['off']+0xF8, command); struct.pack_into('<2i', b, n['off']+0xEC, -1, -1); rect(b, n, x-TX, DOOR_KEY_Y-TY, DOOR_KEY_W, DOOR_KEY_H)
            keyimg[imgs[0]] = (label, False); keyimg[imgs[1]] = (label, True)
        else: hide(n)
    # clock on the plate: a text field renamed to the system clock sits on the blank plate. Over it lies the stereo-enable key, whose picture follows its
    # state: lettered plate normally, nothing when selected. Pressing the plate therefore flips between lettering and clock (and stereo / mono).
    rect(b, w_freq, 40, 160, 1200, 466-160)
    clk = [x for x in nodes if x['name'] == 'ViewShowStrPtyType'][0]; nm = 'ViewShowStrTimeStatic'.encode('utf-16-le'); b[clk['off']+8:clk['off']+0x19c] = nm + bytes(0x19c-8-len(nm))
    struct.pack_into('<4i', b, clk['off']+0x19c, PLATE[0]-40, PLATE[1]-160+(PLATE[3]-FONT_H)//2, PLATE[2], FONT_H); c = LIT[0] | LIT[1] << 8 | LIT[2] << 16
    struct.pack_into('<4I', b, clk['off']+0x1b0, c, c, c, c); struct.pack_into('<I', b, clk['off']+0x1c8, 0x25); struct.pack_into('<I', b, clk['off']+0x1ac, 0)
    st = [x for x in nodes if x['name'] == 'ViewShowButtonStEn'][0]; rect(b, st, PLATE[0]-40, PLATE[1]-160, PLATE[2], PLATE[3])
    COVER = len(hu.Screen(bytes(b)).images) + 19; struct.pack_into('<4i', b, st['off']+0xE4, COVER, COVER, COVER+1, -1)       # normal / pressed: lettered plate; selected: clear, the clock shows
    cnt = struct.unpack_from('<I', b, w_freq['off']+0xF4)[0]; tab = [struct.unpack_from('<II', b, w_freq['off']+0x1d4+k*8) for k in range(cnt)]
    tab = [e for e in tab if e[1] != st['off']] + [e for e in tab if e[1] == st['off']]                     # draw the cover last, over the clock
    for k, e in enumerate(tab): struct.pack_into('<II', b, w_freq['off']+0x1d4+k*8, *e)

    sc = hu.Screen(bytes(b))
    S = 2; pl = Image.new('RGB', (PLATE[2]*S, PLATE[3]*S), (17, 17, 19)); ImageDraw.Draw(pl).rounded_rectangle([0, 0, PLATE[2]*S-1, PLATE[3]*S-1], 4*S, fill=(10, 10, 11), outline=(58, 58, 62), width=S)
    bg = backdrop(); cover = bg.crop((PLATE[0], PLATE[1], PLATE[0]+PLATE[2], PLATE[1]+PLATE[3])).convert('RGBA'); bg.paste(pl.resize(PLATE[2:], Image.LANCZOS), PLATE[:2])
    set_img(sc, NEWBG, bg, fmt=2)
    sw, tw = 1148, 9                                                       # scale: ticks span the pointer's travel
    sc_im = Image.new('RGBA', (sw, 28), (0, 0, 0, 0)); d = ImageDraw.Draw(sc_im)
    for i in range(0, 206):
        x = tw/2 + i*(sw-tw)/205; h = 20 if i % 10 == 5 else (12 if i % 5 == 0 else 6)      # long tick on each whole MHz
        d.line([(x, 27-h), (x, 27)], fill=LIT+(255 if i % 5 == 0 else 130,), width=2 if i % 10 == 5 else 1)
    set_img(sc, 2, sc_im)
    nd = Image.new('RGBA', (tw, 40), (0, 0, 0, 0)); d = ImageDraw.Draw(nd)
    d.rectangle([3, 0, 5, 39], fill=(255, 72, 32, 255)); d.polygon([(0, 0), (8, 0), (4, 7)], fill=(255, 72, 32, 255)); set_img(sc, 3, nd)
    for k in range(6):
        set_img(sc, PKEY+k,   text_key(KEY_W, KEY_H, str(k+1), 43, False), fmt=3)
        set_img(sc, PKEY+6+k, text_key(KEY_W, KEY_H, str(k+1), 43, 'selected'), fmt=3)
        set_img(sc, PKEY+12+k, text_key(KEY_W, KEY_H, str(k+1), 43, 'pressed'), fmt=3)
    set_img(sc, 6, chevron_key(100, 112, True));  set_img(sc, 7, chevron_key(100, 112, True, True))
    set_img(sc, 4, chevron_key(100, 112, False)); set_img(sc, 5, chevron_key(100, 112, False, True))
    for i, (label, pressed) in keyimg.items():
        if label == 'SCAN': set_img(sc, i, text_key(210, 112, label, 44, pressed))
        elif label in [v[0] for v in DOOR_KEYS.values()]: set_img(sc, i, icon_key(DOOR_KEY_W, DOOR_KEY_H, door_symbol(label), pressed))
        elif label == 'BT':                                                 # the firmware's own Bluetooth symbol, sized to sit with the FM legend
            set_img(sc, i, icon_key(KEY_W, KEY_H, bt_symbol(), pressed))
        elif label == 'BRIGHT': set_img(sc, i, icon_key(KEY_W, KEY_H, sun_mask(), pressed))
        else: set_img(sc, i, text_key(KEY_W, KEY_H, label, 36, pressed))
    for k, ch in enumerate('0.987654321'):
        set_img(sc, big0+k,   lcd7(ch, DOT_W if ch == '.' else DIG_W, DIG_H))
        set_img(sc, small0+k, seg_char(ch, 10 if ch == '.' else 24, 32, lit=LIT, ghost=(22, 22, 24)))
    for i, txt in ((10, 'FM-1'), (11, 'FM-2'), (12, 'FM-3'), (13, 'AM-1'), (14, 'AM-2')): set_img(sc, i, lcd14(txt, 24, 34))
    set_img(sc, 8, lcd14('MHZ', 23, 34)); set_img(sc, 9, lcd14('KHZ', 23, 34))
    set_img(sc, 15, lcd14('ST', 23, 34)); set_img(sc, 16, lcd14('ST', 23, 34, lit=False))
    set_img(sc, COVER, cover, fmt=3); set_img(sc, COVER+1, Image.new('RGBA', PLATE[2:], (0, 0, 0, 0)), fmt=3)
    os.makedirs(f'{OUT}/rootfs/apps/Data', exist_ok=True); open(f'{OUT}/rootfs/apps/Data/{fn}', 'wb').write(sc.build())

BRIGHT_CMD = 0x2a6             # opens the display settings page (brightness slider); 0x58 would switch the screen off instead
def sys_symbol(i, h):
    """one of the firmware's own pull-down symbols, as a mask"""
    g = Image.open(f'{SRC}/ui/SystemBar/{i:03d}.png').convert('RGBA').split()[3]; g = g.crop(g.getbbox())
    return g.resize((round(g.width*h/g.height), h), Image.LANCZOS)
def bt_symbol(h=38): return sys_symbol(22, h)
def sun_mask(h=44):
    """brightness symbol: disc with eight rays"""
    import math
    S = 4; m = Image.new('L', (h*S, h*S), 0); d = ImageDraw.Draw(m); c = h*S/2; r = h*S*0.21
    d.ellipse([c-r, c-r, c+r, c+r], fill=255)
    for k in range(8):
        a = k*math.pi/4; d.line([(c+math.cos(a)*h*S*0.33, c+math.sin(a)*h*S*0.33), (c+math.cos(a)*h*S*0.48, c+math.sin(a)*h*S*0.48)], fill=255, width=round(h*S*0.085))
    return m.resize((h, h), Image.LANCZOS)
def skip_mask(forward, h=44):
    """|<  or  >|  track-skip symbol"""
    S = 4; w = round(h*0.95); m = Image.new('L', (w*S, h*S), 0); d = ImageDraw.Draw(m); bar = round(h*0.14)*S
    d.rectangle([0, 0, bar, h*S-1], fill=255); d.polygon([(w*S-1, 0), (w*S-1, h*S-1), (bar+3*S, h*S//2)], fill=255)
    m = m.resize((w, h), Image.LANCZOS)
    return m.transpose(Image.FLIP_LEFT_RIGHT) if forward else m

BT_PRESET_CMD = int(os.environ.get('BT_PRESET_CMD', '0x12'), 0)          # what keys 1-6 send from the Bluetooth screen
def build_btmusic():
    """Bluetooth music as a second mode of the same panel: title / artist on the display, skip keys beside it, top row returns to the radio."""
    global SCR; SCR = 'BtMusic'; fn = 'BtMusic.data'
    b = bytearray(open(f'{SRC}/rootfs/apps/Data/{fn}', 'rb').read()); nodes = layout.parse(b)
    wins = [n for n in nodes if n['type'] == 'window']; w_bar, w_side, w_main = wins[:3]
    def kids(w):
        nxt = min([x['off'] for x in wins if x['off'] > w['off']] + [len(b)])
        return [n for n in nodes if n['depth'] == 1 and w['off'] < n['off'] < nxt]
    def hide(n): rect(b, n, n['rect'][0], 900, n['rect'][2], n['rect'][3])
    def cmd(n): return struct.unpack_from('<I', b, n['off']+0xF8)[0]
    new = {}; nxt_img = [len(hu.Screen(bytes(b)).images)]
    def add(pil, fmt=3): i = nxt_img[0]; nxt_img[0] += 1; new[i] = (pil, fmt); return i
    def key(n, x, y, command, normal, pressed):
        rect(b, n, x, y, *normal.size); struct.pack_into('<4i', b, n['off']+0xE4, add(normal), add(pressed), -1, -1); struct.pack_into('<I', b, n['off']+0xF8, command)
    def ink(n, x, y, w, h, align, size=0):                                          # firmware-drawn text, in the display's dark segment colour
        rect(b, n, x, y, w, h); c = SEG_FG[0] | SEG_FG[1] << 8 | SEG_FG[2] << 16
        struct.pack_into('<4I', b, n['off']+0x1b0, c, c, c, c); struct.pack_into('<I', b, n['off']+0x1c8, align)
        struct.pack_into('<I', b, n['off']+0x1ac, size)                      # visible height: it clips the text, it does not scale it (0 = full)
        if n['name'].startswith('ViewShowStrID3'): struct.pack_into('<I', b, n['off']+0x1c0, 1)       # same flag the media player's title field carries: long text scrolls
    GX, GY, GW, GH = 266, 160, 748, 112
    PW, PH = 204, 38; PX, PY = GX+GW-16-PW, GY+68                            # bottom-right field: elapsed time while playing, PAUSED otherwise
    bg = backdrop(ghost=False); bg.alpha_composite(icon_key(KEY_W, KEY_H, bt_symbol(), 'selected'), (key_x(7), KEY_Y))   # Bluetooth key shown lit: this is the current mode
    rect(b, w_bar, 0, 0, 1280, 480); struct.pack_into('<I', b, w_bar['off']+0xE4, add(bg.convert('RGB'), 2))
    for n in kids(w_bar):
        if n['type'] == 'button': key(n, key_x(6), KEY_Y, 0x12, text_key(KEY_W, KEY_H, 'FM', 36), text_key(KEY_W, KEY_H, 'FM', 36, True))       # FM: back to the radio
        elif n['name'] == 'ViewShowStrBtMusicInfo': ink(n, GX+GW-18-190, GY+8, 190, FONT_H, 0x26)      # connection state, small (see the language file below)                # width is measured at full size, so the field is wider than the shrunk text      # connection state, top right of the display
        elif n['type'] == 'string' and n['name'] == '':                      # spare caption field -> elapsed time (the media player's field name), bottom right of the display
            nm = 'ViewShowStrPlayTime'.encode('utf-16-le'); b[n['off']+8:n['off']+0x19c] = nm + bytes(0x19c-8-len(nm))
            n['name'] = 'ViewShowStrPlayTime'; ink(n, PX+2, PY+2, PW-4, FONT_H, 0x26)
        else: hide(n)
    rect(b, w_side, KEY_X0, KEY_Y, 1200, 466-KEY_Y); struct.pack_into('<i', b, w_side['off']+0xE4, -1)
    def row(p):                                                              # 1-6 are one control here (all return to the radio): it frees four buttons for the door keys
        im = Image.new('RGBA', (key_x(5)+KEY_W-KEY_X0, KEY_H), (0, 0, 0, 0))
        for k in range(6): im.alpha_composite(text_key(KEY_W, KEY_H, str(k+1), 43, p), (key_x(k)-KEY_X0, 0))
        return im
    door = list(DOOR_KEYS.values())
    for k, n in enumerate(kids(w_side)):
        if k == 0: key(n, 0, 0, 0x12, row(False), row(True)); continue
        label, command, x = door[k-1]
        key(n, x-KEY_X0, DOOR_KEY_Y-KEY_Y, command, icon_key(DOOR_KEY_W, DOOR_KEY_H, door_symbol(label)), icon_key(DOOR_KEY_W, DOOR_KEY_H, door_symbol(label), True))
    MX, MY = 40, KEY_Y; rect(b, w_main, MX, MY, 1200, 356-MY)                 # reaches down to the slot on the cassette door
    clear = Image.new('RGBA', (GW, GH), (0, 0, 0, 0)); S = 2
    shade = Image.new('RGBA', (GW*S, GH*S), (0, 0, 0, 0)); ImageDraw.Draw(shade).rounded_rectangle([0, 0, GW*S-1, GH*S-1], 6*S, fill=(40, 16, 0, 56)); shade = shade.resize((GW, GH), Image.LANCZOS)
    for n in kids(w_main):
        c = cmd(n) if n['type'] == 'button' else None
        if c == 0xe3:   key(n, 0, GY-MY, 0xe3, icon_key(210, 112, skip_mask(False)), icon_key(210, 112, skip_mask(False), True))            # restart / previous
        elif c == 0xe4: key(n, 1030-MX, GY-MY, 0xe4, icon_key(210, 112, skip_mask(True)), icon_key(210, 112, skip_mask(True), True))        # next
        elif c == 0xe0:                                                      # the display itself is play / pause
            key(n, GX-MX, GY-MY, 0xe0, clear, shade)
            st = [x for x in nodes if x['name'] == 'ViewShowImageReversePlayState'][0]; rect(b, st, PX-GX, PY-GY, PW, PH)
        elif c == 0x2a5: key(n, key_x(8)-MX, 0, BRIGHT_CMD, icon_key(KEY_W, KEY_H, sun_mask()), icon_key(KEY_W, KEY_H, sun_mask(), True))      # brightness
        elif n['name'] == 'ViewShowStrID3Title':  ink(n, GX-MX+20, GY-MY+8, 500, FONT_H, 0x24)                    # full size: the firmware can shrink text but not enlarge it
        elif n['name'] == 'ViewShowStrID3Artist': ink(n, GX-MX+20, GY-MY+70, PX-GX-36, FONT_H, 0x24)
        elif n['name'] == 'ViewShowStrID3Album': pass                        # becomes the position slider below
        else: hide(n)
    # song position: this screen has no progress bar, so the media player's slider record is grafted over the unused album field.
    # It only moves if the firmware reports a position for Bluetooth playback - not verifiable without a phone.
    pa = open(f'{SRC}/rootfs/apps/Data/PlayerAudio.data', 'rb').read(); src = [x for x in layout.parse(pa) if x['name'] == 'ViewShowSliderPlayPos'][0]
    alb = [x for x in nodes if x['name'] == 'ViewShowStrID3Album'][0]; assert src['size'] <= alb['size']
    b[alb['off']:alb['off']+src['size']] = pa[src['off']:src['off']+src['size']]
    cnt = struct.unpack_from('<I', b, w_main['off']+0xF4)[0]
    for k in range(cnt):
        if struct.unpack_from('<I', b, w_main['off']+0x1d4+k*8+4)[0] == alb['off']: struct.pack_into('<I', b, w_main['off']+0x1d4+k*8, 2)     # child type: string -> slider
    sw, tw = 1148, 9
    def scale(col):
        im = Image.new('RGBA', (sw, 40), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        for i in range(0, 101):
            x = tw/2 + i*(sw-tw)/100; h = 20 if i % 10 == 0 else (12 if i % 5 == 0 else 6)
            d.line([(x, 36-h), (x, 36)], fill=col+(255 if i % 5 == 0 else 150,), width=2 if i % 10 == 0 else 1)
        return im
    nd = Image.new('RGBA', (tw, 40), (0, 0, 0, 0)); d = ImageDraw.Draw(nd); d.rectangle([3, 0, 5, 39], fill=(255, 72, 32, 255)); d.polygon([(0, 0), (8, 0), (4, 7)], fill=(255, 72, 32, 255))
    struct.pack_into('<4i', b, alb['off']+0xD4, 66-MX, 313-MY, sw, 40)
    struct.pack_into('<4i', b, alb['off']+0xE4, add(scale((92, 62, 20))), add(scale(LIT)), add(nd), -1)       # track (dim), played part (lit), pointer
    sc = hu.Screen(bytes(b))
    idle = 19 if get_img(sc, 19).getpixel((40, 40))[3] > get_img(sc, 20).getpixel((40, 40))[3] else 20        # the play triangle is solid in the middle
    for i, (pil, fmt) in new.items(): set_img(sc, i, pil, fmt=fmt)
    paused = bg.crop((PX, PY, PX+PW, PY+PH)).convert('RGBA'); lab = lcd14('PAUSED', 23, 34); paused.alpha_composite(lab, (PW-2-lab.width, 2))     # opaque piece of the glass: covers the time while paused
    set_img(sc, idle, paused); set_img(sc, 39-idle, Image.new('RGBA', (PW, PH), (0, 0, 0, 0)))
    open(f'{OUT}/rootfs/apps/Data/{fn}', 'wb').write(sc.build())
    # the connection-state phrases are fixed text from the language file: spell the English ones with the small character set
    t = open(f'{SRC}/rootfs/apps/Language/Bt.txt', 'rb').read().decode('utf-16'); rows = [l.split('\t') for l in t.split('\r\n')]
    for r in rows:
        if len(r) > 2 and r[1] in ('连接中...', '未连接', '已连接', '蓝牙关闭'): r[2] = small_text(r[2])
    os.makedirs(f'{OUT}/rootfs/apps/Language', exist_ok=True); open(f'{OUT}/rootfs/apps/Language/Bt.txt', 'wb').write('\r\n'.join('\t'.join(r) for r in rows).encode('utf-16'))

def small_text(s): return ''.join(chr(0xE000 + ord(c)) for c in s.upper())
def _at(g, m, x, y): g.paste(m, (x, y)); return g
FONT_H = int(os.environ.get('FONT_H', '34'))          # the font file is rebuilt taller than its original 30 px so text can match the band label
MENU_FONT_SIZE = 22
def build_font(cw=24, ch=34, top=0, adv=28):
    """The firmware draws all live text from one 30-pixel alpha font. Latin letters, digits and common signs are swapped for
       14-segment characters so text on the display matches the rest of it; every other script keeps its own glyphs."""
    fn = 'Font30_8Bit.vft'; f = open(f'{SRC}/rootfs/apps/{fn}', 'rb').read(); H0 = 30; H = FONT_H; pad = (H-H0)//2
    assert f[:8] == 'VIFT'.encode('utf-16-le') and f[0x14] == H0
    tsz = struct.unpack_from('<I', f, 0x10)[0]; tab = zlib.decompress(f[0x18:0x18+tsz]); base = 0x18 + tsz
    def cell(w, m=None, x=1):
        g = Image.new('L', (w, H), 0)
        if m: g.paste(m, (x, top))
        return g
    def dots(ys):
        g = Image.new('L', (9, H), 0); d = ImageDraw.Draw(g)
        for y in ys: d.rectangle([2, y, 5, y+3], fill=255)
        return g
    new = {' ': cell(adv), '.': dots([top+ch-4]), ',': dots([top+ch-4]), ':': dots([top+7, top+ch-10])}
    for c, segs in S14.items():
        if c != ' ': new[c] = cell(adv, lcd14(c, cw, ch, mask=True, weight=0.13), 2)
    for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
        if c in new: new[c.lower()] = new[c]
    sm = Image.new('L', (6, H), 0); ImageDraw.Draw(sm).rectangle([2, 17, 3, 18], fill=255); new[small_text('.')] = sm     # second, small set in the private-use range, for fixed phrases
    for c in S14: new[small_text(c)] = cell(14, None if c == ' ' else lcd14(c, 12, 17, mask=True), 1) if c == ' ' else _at(cell(14), lcd14(c, 12, 17, mask=True), 1, 2)
    mf = font(MENU_FONT_SIZE, 'Medium'); base_y = pad + 24                    # menu text: DIN 1451 on the original baseline, in the copies at U+E120..
    for i in range(0x20, 0x7F):
        g = Image.new('L', (max(1, round(mf.getlength(chr(i)))), H), 0); ImageDraw.Draw(g).text((0, base_y), chr(i), font=mf, fill=255, anchor='ls'); new[chr(0xE100+i)] = g
    out_tab = bytearray(len(tab)); blobs = []; off = 0; seen = {}
    for cp in range(65536):
        w, z, o = struct.unpack_from('<HHI', tab, (cp-0xE100 if 0xE120 <= cp < 0xE17F else cp)*8)          # U+E120..: the original Latin glyphs, kept for the menus
        if chr(cp) in new and (w or cp >= 0xE000): g = new[chr(cp)] if 0xE120 <= cp < 0xE17F else new[chr(cp)].point(lambda v: (v+32)//64*64 if v < 224 else 255); w = g.width; blob = zlib.compress(g.tobytes() + b'\0', 9)
        elif w:                                                            # every other glyph: same pixels, centred in the taller cell
            blob = f[base+o:base+o+z]
            if H != H0: blob = zlib.compress(bytes(w*pad) + zlib.decompress(blob)[:w*H0] + bytes(w*(H-H0-pad)) + b'\0', 9)
        else: continue
        if blob in seen: struct.pack_into('<HHI', out_tab, cp*8, w, len(blob), seen[blob]); continue       # identical glyphs (a/A, repeated blanks) are stored once
        seen[blob] = off; struct.pack_into('<HHI', out_tab, cp*8, w, len(blob), off); blobs.append(blob); off += len(blob)
    zt = zlib.compress(bytes(out_tab), 9); hdr = bytearray(f[:0x18]); struct.pack_into('<I', hdr, 0x10, len(zt)); hdr[0x14] = H
    data = bytes(hdr) + zt + b''.join(blobs); print('font', len(data), 'of', len(f)); assert len(data) <= len(f), 'font grew: it must fit in the original file slot'
    os.makedirs(f'{OUT}/rootfs/apps', exist_ok=True); open(f'{OUT}/rootfs/apps/{fn}', 'wb').write(data)

def plain_text(s): return ''.join(chr(0xE100 + ord(c)) if ' ' <= c <= '~' else c for c in s)
def build_language():
    """Menu wording is fixed text from the language files. It is respelled with the copies of the original glyphs (U+E120..), so menus keep the
       stock font and size; only text that arrives live (song title, artist) uses the standard characters, which are now the large segment set."""
    keep = ('未知歌曲', '未知艺人')                                          # placeholders shown on the display itself
    os.makedirs(f'{OUT}/rootfs/apps/Language', exist_ok=True)
    for p in sorted(glob.glob(f'{SRC}/rootfs/apps/Language/*.txt')):
        q = f'{OUT}/rootfs/apps/Language/{os.path.basename(p)}'
        rows = [l.split('\t') for l in open(q if os.path.exists(q) else p, 'rb').read().decode('utf-16').split('\r\n')]
        for r in rows:
            if len(r) > 3 and r[0] == '{' and r[1] not in keep: r[2:-1] = [plain_text(x) for x in r[2:-1]]
        open(q, 'wb').write('\r\n'.join('\t'.join(r) for r in rows).encode('utf-16'))

def build_setup_back():
    """Settings: a Back key at the top of the left-hand menu (returns to whatever was on before - radio or Bluetooth).
       The menu has no spare button, so the first group heading is turned into one: a copy of the pull-down's Back button record."""
    global SCR; SCR = 'SetupMenu'; fn = 'SetupMenu.data'
    b = bytearray(open(f'{SRC}/rootfs/apps/Data/{fn}', 'rb').read()); nodes = layout.parse(b); win = nodes[0]
    sb = open(f'{SRC}/rootfs/apps/Data/SystemBar.data', 'rb').read()
    src = [x for x in layout.parse(sb) if x['type'] == 'button' and struct.unpack_from('<I', sb, x['off']+0xF8)[0] == 0x48][0]
    head = [x for x in nodes if x['type'] == 'string' and x['depth'] == 1][0]; assert src['size'] <= head['size']
    b[head['off']:head['off']+src['size']] = sb[src['off']:src['off']+src['size']]
    cnt = struct.unpack_from('<I', b, win['off']+0xF4)[0]
    for k in range(cnt):
        if struct.unpack_from('<I', b, win['off']+0x1d4+k*8+4)[0] == head['off']: struct.pack_into('<I', b, win['off']+0x1d4+k*8, 1)       # child type: string -> button
    W, H = 330, 48; N = len(hu.Screen(bytes(b)).images)
    struct.pack_into('<4i', b, head['off']+0xD4, 10, 6, W, H); struct.pack_into('<4i', b, head['off']+0xE4, N, N+1, -1, -1); struct.pack_into('<I', b, head['off']+0xF8, 0x48)
    sc = hu.Screen(bytes(b)); m = sys_symbol(3, 26)
    set_img(sc, N, icon_key(W, H, m), fmt=3); set_img(sc, N+1, icon_key(W, H, m, True), fmt=3)
    open(f'{OUT}/rootfs/apps/Data/{fn}', 'wb').write(sc.build())

def build_notch():
    global SCR; SCR = 'SystemBar'
    b = bytearray(open(f'{SRC}/rootfs/apps/Data/SystemBar.data', 'rb').read()); nodes = layout.parse(b)
    for n in nodes:
        if n['type'] == 'window' and n['name'] == 'ViewShowWndSystemBar': rect(b, n, 0, 0, 130, 22)
        elif n['parent'] == 'ViewShowWndSystemBar': rect(b, n, n['rect'][0], 300, n['rect'][2], n['rect'][3])
    # pull-down: its own look - a dark display (amber on black) across the top, the volume slider under it, one row of large keys below
    GX, GY, GW, GH = 40, 38, 1200, 120; ink_c = LIT[0] | LIT[1] << 8 | LIT[2] << 16; keys = {}
    PK_X0, PK_W, PK_H, PK_Y = 213, 137, 190, 250; PK_PITCH = (1240-PK_X0-PK_W)/6      # the column under the pull handle stays free of keys: a drag that ends on a key confuses the next touch
    def ink(n, x, y, w, align):
        rect(b, n, x, y, w, FONT_H); struct.pack_into('<4I', b, n['off']+0x1b0, ink_c, ink_c, ink_c, ink_c); struct.pack_into('<I', b, n['off']+0x1c8, align); struct.pack_into('<I', b, n['off']+0x1ac, 0)
    order = {0x11: (0, 1, 52), 0x48: (1, 3, 46), 0x14: (2, 22, 62), 0x43: (3, 24, 60), 0x16: (4, 26, 62), 'mute': (5, 17, 64), 0x58: (6, 20, 62)}      # -> (position, symbol, height)
    for n in nodes:
        if n['parent'] != 'ViewShowWndSystemBarPullDown': continue
        c = struct.unpack_from('<I', b, n['off']+0xF8)[0] if n['type'] == 'button' else None; im4 = struct.unpack_from('<4i', b, n['off']+0xE4)
        if n['type'] == 'button':
            t, co = struct.unpack_from('<II', b, n['off']+0x108)
            if n['off'] < co < n['off']+n['size'] and t == 0: struct.pack_into('<4i', b, co+0x19c, 0, 900, 1, 1)       # caption under the symbol: not shown
        big_mute = n['type'] == 'button' and n['name'] == 'ViewShowButtonMute' and n['size'] > 300
        if (n['type'] == 'button' and n['name'] == '' and c in order) or big_mute:
            k, sym, h = order['mute' if big_mute else c]; rect(b, n, round(PK_X0+k*PK_PITCH), PK_Y, PK_W, PK_H)
            keys[im4[0]] = (sym, h, False); keys[im4[1]] = (sym, h, True)
            if big_mute: keys[im4[2]] = (19, h, 'selected')
            if c == 0x11: struct.pack_into('<I', b, n['off']+0xF8, 0x12)                                              # Home is the radio now
        elif n['name'] == 'ViewShowStrTimeStatic': ink(n, GX+28, GY+16, 150, 0x24)
        elif n['name'] == 'ViewShowStrAmPm':       ink(n, GX+184, GY+16, 90, 0x24)
        elif n['name'] == 'ViewShowStrYMD':        ink(n, GX+GW-28-300, GY+16, 300, 0x26)
        elif n['name'] == 'ViewShowStrTitle':      ink(n, GX+28, GY+70, 480, 0x24)
        elif n['name'] == 'ViewShowStrVolume':     ink(n, GX+GW-28-120, GY+70, 120, 0x26)
        elif n['type'] == 'slider':                rect(b, n, 66, 181, 1148, 40)
        elif n['name'] == 'ViewShowImageBtConnect2': rect(b, n, 84, PK_Y+84, 13, 23)
        elif n['name'] == 'ViewShowImageUsbInstert': rect(b, n, 114, PK_Y+86, 12, 20)
        elif n['name'] == 'ViewShowImageSdInstert':  rect(b, n, 142, PK_Y+86, 16, 20)
        elif n['type'] != 'window': rect(b, n, n['rect'][0], 900, n['rect'][2], n['rect'][3])
    pd = [n for n in nodes if n['name'] == 'ViewShowWndSystemBarPullDown'][0]; PD_BG = struct.unpack_from('<i', b, pd['off']+0xE4)[0]
    sl = [n for n in nodes if n['type'] == 'slider' and n['parent'] == 'ViewShowWndSystemBarPullDown'][0]; sl_img = struct.unpack_from('<3i', b, sl['off']+0xE4)
    sc = hu.Screen(bytes(b)); S = 4; t = Image.new('RGBA', (1280*S, 44*S), (0, 0, 0, 0)); d = ImageDraw.Draw(t)
    d.rounded_rectangle([36*S, 8*S, 96*S, 12*S], 2*S, fill=(74, 74, 78, 255))
    set_img(sc, 0, t.resize((1280, 44), Image.LANCZOS))
    for i, (sym, h, st) in keys.items(): set_img(sc, i, icon_key(PK_W, PK_H, sys_symbol(sym, h), st), fmt=3)
    S = 2; bg = Image.new('RGB', (1280*S, 480*S), BLACK); d = ImageDraw.Draw(bg)
    d.rounded_rectangle([(GX-3)*S, (GY-3)*S, (GX+GW+3)*S, (GY+GH+3)*S], 9*S, fill=(3, 3, 3))
    d.rounded_rectangle([GX*S, GY*S, (GX+GW)*S, (GY+GH)*S], 6*S, fill=(16, 11, 5), outline=(70, 46, 14), width=S)          # dark glass, faint amber rim
    d.line([((GX+20)*S, (GY+60)*S), ((GX+GW-20)*S, (GY+60)*S)], fill=(44, 30, 10), width=S)
    d.rounded_rectangle([56*S, 178*S, 1224*S, 224*S], 4*S, fill=(5, 5, 6), outline=(34, 34, 37), width=S)                  # volume slot
    d.rounded_rectangle([40*S, PK_Y*S, 200*S, (PK_Y+PK_H)*S], 5*S, fill=(10, 10, 11), outline=(46, 46, 49), width=S)          # status plate (Bluetooth / USB / SD indicators)
    set_img(sc, PD_BG, bg.resize((1280, 480), Image.LANCZOS), fmt=2)
    sw, tw = 1148, 9
    def scale(col):                                                          # volume scale: 40 steps
        im = Image.new('RGBA', (sw, 40), (0, 0, 0, 0)); dd = ImageDraw.Draw(im)
        for i in range(0, 41):
            x = tw/2 + i*(sw-tw)/40; h = 20 if i % 10 == 0 else (12 if i % 5 == 0 else 7)
            dd.line([(x, 36-h), (x, 36)], fill=col+(255,), width=2)
        return im
    nd = Image.new('RGBA', (tw, 40), (0, 0, 0, 0)); dd = ImageDraw.Draw(nd); dd.rectangle([3, 0, 5, 39], fill=(255, 72, 32, 255)); dd.polygon([(0, 0), (8, 0), (4, 7)], fill=(255, 72, 32, 255))
    set_img(sc, sl_img[0], scale((92, 62, 20)), fmt=3); set_img(sc, sl_img[1], scale(LIT), fmt=3); set_img(sc, sl_img[2], nd, fmt=3)
    open(f'{OUT}/rootfs/apps/Data/SystemBar.data', 'wb').write(sc.build())

build_radio('RadioRds.data', 50, 61)
build_btmusic()
build_font()
build_language()
build_setup_back()
build_notch()
v = bytearray(open(f'{SRC}/rootfs/apps/Data/VolumeBar.data', 'rb').read())
w = [n for n in layout.parse(v) if n['type'] == 'window'][0]; rect(v, w, 295, 372, 690, 69)      # volume pop-up: under the display
open(f'{OUT}/rootfs/apps/Data/VolumeBar.data', 'wb').write(v)
# plain black wallpaper for every other screen
os.makedirs(f'{OUT}/rootfs/apps/WallPaper', exist_ok=True); Image.new('RGB', (1024, 600), BLACK).save(f'{OUT}/rootfs/apps/WallPaper/1.jpg', quality=90)
print('built minimal radio screen')
