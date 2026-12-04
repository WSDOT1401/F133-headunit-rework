#!/usr/bin/env python3
"""gp_radio.py - 'Grand Prix' style layout for the radio tuning screen + top bar reduced to a pull-down notch.
   python3 gp_radio.py <unpacked folder> <output folder that already holds the redesign_v1 output>"""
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
v1 = open(_find('redesign_v1.py')).read()
exec(v1[v1.index('AMBER   ='):v1.index('done = set()')])          # palette + keycap / seg_char / tint / glyph_mask
AMBER_BGR = 0x1C94FF                                               # text colours are stored as 0x00BBGGRR

def font(size):
    for f in ('google-fonts/BarlowCondensed-SemiBold.ttf', 'google-fonts/Oswald-Medium.ttf', 'google-fonts/RobotoCondensed-Bold.ttf', 'dejavu/DejaVuSansCondensed-Bold.ttf'):
        p = '/usr/share/fonts/truetype/' + f
        if os.path.exists(p): return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def set_img(sc, i, pil, fmt=None):
    while i >= len(sc.images): sc.images.append(dict(w=1, h=1, fmt=fmt or 3, f2=3, extra=b'', comp=zlib.compress(b'\0'*4, 9)))
    im = sc.images[i]
    if fmt: im['fmt'] = fmt
    im['w'], im['h'] = pil.size; im['comp'] = zlib.compress(hu.pil_to_raw(pil, pil.size[0], pil.size[1], im['fmt']), 9)
    p = f'{OUT}/ui/{SCR}/{i:03d}.png'
    if os.path.exists(p): os.remove(p)                             # the v1 PNG has the old size
def get_img(sc, i): return hu.raw_to_pil(sc.images[i]).convert('RGBA')
def rect(b, n, x, y, w, h): struct.pack_into('<4i', b, n['rect_off'], x, y, w, h)

# ------------------------------------------------------------------ fascia backdrop
def recess(d, box, r, glass, rim=(46, 47, 50), S=4):
    x0, y0, x1, y1 = [v*S for v in box]
    d.rounded_rectangle([x0-3*S, y0-3*S, x1+3*S, y1+3*S], (r+3)*S, fill=(4, 4, 4))
    d.rounded_rectangle([x0-2*S, y0-2*S, x1+2*S, y1+2*S], (r+2)*S, outline=rim, width=S)
    d.rounded_rectangle([x0, y0, x1, y1], r*S, fill=glass)
def backdrop():
    S = 2; W, H = 1280*S, 480*S
    im = Image.new('RGB', (W, H), (13, 13, 14)); d = ImageDraw.Draw(im)
    # cassette door
    recess(d, (300, 30, 980, 112), 8, (22, 22, 24), S=S)
    d.rounded_rectangle([308*S, 38*S, 972*S, 104*S], 6*S, fill=(17, 17, 19), outline=(38, 38, 41), width=S)
    d.line([(320*S, 71*S), (960*S, 71*S)], fill=(6, 6, 6), width=2*S); d.line([(320*S, 73*S), (960*S, 73*S)], fill=(40, 40, 43), width=S)
    d.rounded_rectangle([540*S, 80*S, 740*S, 98*S], 5*S, fill=(8, 8, 9), outline=(34, 34, 37), width=S)
    for cx in (590, 690):
        d.ellipse([(cx-6)*S, 83*S, (cx+6)*S, 95*S], outline=(52, 52, 56), width=S)
    # LCD glass + dial track
    recess(d, (300, 128, 980, 268), 8, (20, 13, 5), rim=(60, 44, 20), S=S)
    d.rounded_rectangle([304*S, 132*S, 976*S, 264*S], 6*S, outline=(10, 6, 2), width=2*S)
    recess(d, (300, 276, 980, 312), 5, (15, 15, 16), S=S)
    # preset numerals
    f = font(15*S)
    for k in range(6):
        cx = (46 + k*200 + 94)*S
        d.text((cx, 388*S), str(k+1), font=f, fill=WHITE, anchor='mm')
        d.line([(cx-60*S, 388*S), (cx-14*S, 388*S)], fill=(52, 52, 55), width=S); d.line([(cx+14*S, 388*S), (cx+60*S, 388*S)], fill=(52, 52, 55), width=S)
    im = im.resize((1280, 480), Image.LANCZOS)
    noise = Image.effect_noise((1280, 480), 7).point(lambda v: (v-128)//7 + 128)
    return ImageChops.add(im, Image.merge('RGB', (noise,)*3), scale=1, offset=-128).convert('RGBA')

# ------------------------------------------------------------------ radio screen
def build_radio(fn, small0, big0, tb_first, tb_last):
    global SCR; SCR = fn[:-5]
    b = bytearray(open(f'{SRC}/rootfs/apps/Data/{fn}', 'rb').read()); nodes = layout.parse(b)
    wins = [n for n in nodes if n['type'] == 'window']
    w_pre, w_dial, w_freq, w_tool = wins[0], wins[1], wins[2], wins[3]
    def kids(w): 
        nxt = min([x['off'] for x in wins if x['off'] > w['off']] + [len(b)])
        return [n for n in nodes if n['depth'] == 1 and w['off'] < n['off'] < nxt]
    NEWBG = len(hu.Screen(bytes(b)).images)
    # presets: window 0 becomes the full-screen fascia
    rect(b, w_pre, 0, 0, 1280, 480); struct.pack_into('<I', b, w_pre['off']+0xE4, NEWBG)
    for k, n in enumerate(kids(w_pre)):
        rect(b, n, 46+k*200, 398, 188, 72)
        t, co = struct.unpack_from('<II', b, n['off']+0x108)
        if n['off'] < co < n['off']+n['size'] and t == 0: struct.pack_into('<4i', b, co+0x19c, 0, 0, 188, 72)
    # dial strip
    rect(b, w_dial, 300, 272, 680, 42)
    for n in kids(w_dial):
        if n['type'] == 'image':  rect(b, n, 10, 12, 660, 28)
        elif n['type'] == 'slider': rect(b, n, 10, 2, 660, 40)
        else: rect(b, n, n['rect'][0], 300, n['rect'][2], n['rect'][3])           # min / max labels: out of view
    # frequency block = the LCD, with the two tuning keys stacked on its right
    rect(b, w_freq, 300, 128, 840, 140); ox = 0
    place = {'ViewShowStrMainFreq': (ox+150, 52, 380, 74), 'ViewShowImageBand': (ox+18, 10, 81, 38), 'ViewShowImageSt': (ox+20, 62, 36, 28),
             'ViewShowButtonStEn': (ox+20, 100, 36, 28), 'ViewShowImageAS': (ox+624, 62, 36, 28), 'ViewShowImagePS': (ox+624, 100, 36, 28),
             'ViewShowStrLoc': (ox+570, 12, 100, 28), 'ViewShowStrPtyType': (ox+340, 12, 200, 30), 'ViewShowStrRdsPs': (ox+120, 12, 200, 30),
             'ViewShowStrTaInd': (ox+66, 62, 90, 30), 'ViewShowStrTpInd': (ox+66, 100, 90, 30)}
    for n in kids(w_freq):
        if n['name'] in place: rect(b, n, *place[n['name']])
        elif n['type'] == 'button':
            bid = struct.unpack_from('<I', b, n['off']+0xF8)[0]
            rect(b, n, 706, 0 if bid == 0x4008 else 74, 130, 66)                  # 0x4008 = tune up, 0x4009 = tune down
        elif n['type'] == 'image': rect(b, n, ox+538, 104, 54, 20)                 # MHz / kHz
        if n['type'] == 'string' and n['name'] != 'ViewShowStrMainFreq': struct.pack_into('<I', b, n['off']+0x1b0, AMBER_BGR)
    # function keys: four in a row under the dial; two spare keys become "stored station down / up" left of the LCD
    rect(b, w_tool, 150, 128, 830, 250); struct.pack_into('<I', b, w_tool['off']+0xE4, 0xffffffff)
    row = {0x86: 0, 0x89: 1, 0x91: 2, 0x43: 3}; TOOLIMG = {}
    for n in kids(w_tool):
        bid = struct.unpack_from('<I', b, n['off']+0xF8)[0]; imgs = struct.unpack_from('<4I', b, n['off']+0xE4)
        if n['name'] == '' and bid in row:
            rect(b, n, 150 + row[bid]*172, 192, 164, 56); TOOLIMG[imgs[0]] = ('fn', False); TOOLIMG[imgs[1]] = ('fn', True)
        elif n['name'] == '' and bid in (0x8b, 0x8c):
            up = bid == 0x8b
            struct.pack_into('<I', b, n['off']+0xF8, 0x96 if up else 0x95)         # next / previous stored station
            rect(b, n, 0, 0 if up else 74, 130, 66); TOOLIMG[imgs[0]] = ('pre', up, False); TOOLIMG[imgs[1]] = ('pre', up, True)
        else: rect(b, n, n['rect'][0], 600, n['rect'][2], n['rect'][3])            # AF / TA / PTY / RDS: removed from view

    sc = hu.Screen(bytes(b))
    set_img(sc, NEWBG, backdrop(), fmt=2)
    set_img(sc, 0, keycap(188, 72)); set_img(sc, 1, keycap(188, 72, lit=True))
    # tuning scale: ticks span the pointer's travel
    s = Image.new('RGBA', (660, 28), (0, 0, 0, 0)); d = ImageDraw.Draw(s)
    for i in range(0, 206):
        x = 5 + i*(660-11)/205; h = 22 if i % 10 == 0 else (14 if i % 5 == 0 else 8)
        d.line([(x, 27-h), (x, 27)], fill=AMBER+(255 if i % 5 == 0 else 150,))
    set_img(sc, 2, s)
    n = Image.new('RGBA', (11, 40), (0, 0, 0, 0)); d = ImageDraw.Draw(n)
    d.rectangle([4, 0, 6, 39], fill=(255, 70, 30, 255)); d.polygon([(0, 0), (10, 0), (5, 8)], fill=(255, 70, 30, 255)); set_img(sc, 3, n)
    def arrow_key(label, up, pressed):
        k = keycap(130, 66, lit=pressed, pressed=pressed, radius=8); d = ImageDraw.Draw(k); col = (AMBER if pressed else WHITE)+(255,)
        cx = 92; pts = [(cx-15, 41), (cx, 25), (cx+15, 41)] if up else [(cx-15, 25), (cx, 41), (cx+15, 25)]
        d.line(pts, fill=col, width=4, joint='curve'); d.text((46, 33), label, font=font(19), fill=col, anchor='mm'); return k
    set_img(sc, 6, arrow_key('TUNE', True, False));  set_img(sc, 7, arrow_key('TUNE', True, True))
    set_img(sc, 4, arrow_key('TUNE', False, False)); set_img(sc, 5, arrow_key('TUNE', False, True))
    for k, ch in enumerate('0.987654321'):
        set_img(sc, big0+k, seg_char(ch, 24 if ch == '.' else 60, 74))
    for i in range(tb_first, tb_last+1):
        role = TOOLIMG.get(i)
        if not role: continue
        if role[0] == 'pre': set_img(sc, i, arrow_key('STN', role[1], role[2]))
        else:
            a = Image.open(f'{SRC}/ui/{SCR}/{i - (1 if role[1] else 0):03d}.png').convert('RGBA').split()[3]
            a = a.resize((int(a.width*0.80), int(a.height*0.80)), Image.LANCZOS)
            set_img(sc, i, on_key(164, 56, a, AMBER if role[1] else WHITE, lit=role[1], pressed=role[1]))
    os.makedirs(f'{OUT}/rootfs/apps/Data', exist_ok=True); open(f'{OUT}/rootfs/apps/Data/{fn}', 'wb').write(sc.build())

# ------------------------------------------------------------------ top bar -> notch
def build_notch():
    global SCR; SCR = 'SystemBar'
    b = bytearray(open(f'{SRC}/rootfs/apps/Data/SystemBar.data', 'rb').read()); nodes = layout.parse(b)
    for n in nodes:
        if n['type'] == 'window' and n['name'] == 'ViewShowWndSystemBar': rect(b, n, 0, 0, 170, 24)
        elif n['parent'] == 'ViewShowWndSystemBar': rect(b, n, n['rect'][0], 300, n['rect'][2], n['rect'][3])
    sc = hu.Screen(bytes(b))
    S = 4; t = Image.new('RGBA', (1280*S, 44*S), (0, 0, 0, 0)); d = ImageDraw.Draw(t)
    d.rounded_rectangle([-20*S, -20*S, 150*S, 20*S], 12*S, fill=(26, 26, 29, 255), outline=(58, 59, 63, 255), width=S)
    for y in (7, 12):
        d.rounded_rectangle([50*S, y*S, 100*S, (y+2)*S], S, fill=(120, 120, 124, 255))
    set_img(sc, 0, t.resize((1280, 44), Image.LANCZOS))
    open(f'{OUT}/rootfs/apps/Data/SystemBar.data', 'wb').write(sc.build())

build_radio('RadioRds.data', 50, 61, 24, 46)
build_notch()
v = bytearray(open(f'{SRC}/rootfs/apps/Data/VolumeBar.data', 'rb').read())           # volume pop-up: over the cassette door
w = [n for n in layout.parse(v) if n['type'] == 'window'][0]; rect(v, w, 295, 36, 690, 69)
open(f'{OUT}/rootfs/apps/Data/VolumeBar.data', 'wb').write(v)
print('built RadioRds.data and SystemBar.data')
