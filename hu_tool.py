#!/usr/bin/env python3
"""
hu_tool.py - unpack / repack tool for the Allwinner F133 (Melis) head-unit firmware
Firmware: JST-WIRED.4-628.18-5605C-UI3, 16 MB SPI NOR dump made with xfel.

  python hu_tool.py unpack dump1.bin unpacked
  python hu_tool.py pack   dump1.bin unpacked modified.bin

unpack writes:
  unpacked/rootfs/...        every file of the ROOTFS (MINFS) partition, as stored
  unpacked/ui/<Screen>/NNN.png   every image inside the DATAV1.0 screen files

pack starts from the ORIGINAL dump and patches in only what you changed:
  - edited PNGs under ui/ (same pixel size as the original) are re-encoded
    into their screen file
  - any other changed file under rootfs/ (jpg, txt, ini ...) replaces the original
With no edits, the output is byte-identical to the input.
Needs Python 3 and Pillow (pip install pillow).
"""
import sys, os, struct, zlib, hashlib

GPT_BASE   = 0xC000
SECTOR     = 512
FMT_ARGB32, FMT_RGB565, FMT_RGB565A = 1, 2, 3

# ---------------------------------------------------------------- partitions
def find_rootfs(d):
    hdr = d[GPT_BASE + SECTOR: GPT_BASE + SECTOR + 92]
    if hdr[:8] != b'EFI PART':
        raise SystemExit('GPT not found at 0xC200 - not the expected firmware layout')
    plba, n, esz = struct.unpack('<QII', hdr[72:88])
    for i in range(n):
        e = d[GPT_BASE + plba * SECTOR + i * esz: GPT_BASE + plba * SECTOR + (i + 1) * esz]
        name = e[56:128].decode('utf-16le').rstrip('\0')
        s, en = struct.unpack('<QQ', e[32:48])
        if name == 'ROOTFS':
            base, size = GPT_BASE + s * SECTOR, (en - s + 1) * SECTOR
            if d[base:base + 5] != b'MINFS':
                raise SystemExit('ROOTFS partition is not MINFS')
            return base, size
    raise SystemExit('ROOTFS partition not found')

# ---------------------------------------------------------------- MINFS
class MinFS:
    """header: 'MINFS\\0' ver(u16) root_off root_size n_entries dentry_len data_len capacity
       file data starts after the dentry tables (512-aligned), each file 4-aligned;
       data_len = end of last file - start of first file
       dentry: off(u32) size(u32) usize(u32) reclen(u16) attr(u16) namelen(u16) ext(u16) name"""
    def __init__(self, d, base, cap):
        self.d, self.base, self.cap = d, base, cap
        (self.root_off, self.root_size, self.n_entries, self.dentry_len,
         self.data_len, self.capacity) = struct.unpack('<6I', d[base + 8: base + 32])
        self.files = {}          # path -> dict(dentry=abs offset, off, size, usize, attr)
        self._walk(self.root_off, self.root_size, '')
        self.data_start = min(f['off'] for f in self.files.values())
        self.end = self.data_start + self.data_len
        real_end = max(f['off'] + f['size'] for f in self.files.values())
        if not real_end <= self.end <= self.capacity or self.end - real_end > 3:
            raise SystemExit('MINFS header does not match the file table - unexpected firmware')

    def _walk(self, off, size, path):
        p, end = self.base + off, self.base + off + size
        while p < end:
            o, s, us, rl, attr, nl, ext = struct.unpack('<IIIHHHH', self.d[p:p + 20])
            if rl == 0:
                break
            name = self.d[p + 20: p + 20 + nl].decode('latin1')
            full = (path + '/' + name) if path else name
            if attr & 1:
                self._walk(o, s, full)
            else:
                self.files[full] = dict(dentry=p, off=o, size=s, usize=us, attr=attr)
            p += rl

    def read(self, path):
        f = self.files[path]
        return bytes(self.d[self.base + f['off']: self.base + f['off'] + f['size']])

    def slot_size(self, path):
        """bytes available in place = distance to the next file's data (or end of used area)"""
        f = self.files[path]
        nxt = [g['off'] for g in self.files.values() if g['off'] > f['off']]
        return (min(nxt) if nxt else self.end) - f['off']

    def replace(self, path, data):
        f = self.files[path]
        if f['size'] != f['usize']:
            raise SystemExit(f'{path}: compressed module, replacing it is not supported')
        if len(data) <= self.slot_size(path):
            off, where = f['off'], 'in place'
            old = f['size']
            self.d[self.base + off: self.base + off + max(old, len(data))] = \
                data + b'\0' * (max(old, len(data)) - len(data))
        else:
            off, size4 = self.end, (len(data) + 3) & ~3
            if off + size4 > self.capacity:
                raise SystemExit(f'{path}: not enough free space in ROOTFS '
                                 f'(need {size4}, {self.capacity - self.end} bytes left)')
            self.d[self.base + off: self.base + off + len(data)] = data
            self.end = off + size4
            self.data_len = self.end - self.data_start
            struct.pack_into('<I', self.d, self.base + 24, self.data_len)
            where = 'appended'
        struct.pack_into('<III', self.d, f['dentry'], off, len(data), len(data))
        f.update(off=off, size=len(data), usize=len(data))
        return where

# ---------------------------------------------------------------- DATAV1.0 screens
class Screen:
    """[layout block][u32 n][n x (offset,size)][n x (image header + zlib data)]
       image header: hdr_size w h fmt 3 data_off [extra...]   (offsets absolute in file)
       fmt 1 = 32-bit BGRA, 2 = RGB565, 3 = RGB565 + alpha byte (0..31); rows padded to 4 bytes"""
    def __init__(self, b):
        if b[:16] != 'DATAV1.0'.encode('utf-16le'):
            raise ValueError('not a DATAV1.0 file')
        self.b = b
        self.lay = struct.unpack('<I', b[0x14:0x18])[0]
        self.images = []
        if self.lay + 4 > len(b):
            return
        n = struct.unpack('<I', b[self.lay:self.lay + 4])[0]
        for i in range(n):
            o, s = struct.unpack('<II', b[self.lay + 4 + i * 8: self.lay + 12 + i * 8])
            hs, w, h, fmt, f2, doff = struct.unpack('<6I', b[o:o + 24])
            self.images.append(dict(w=w, h=h, fmt=fmt, f2=f2, extra=b[o + 24:o + hs],
                                    comp=b[doff:doff + s]))
        self.tail = b[self._end():] if n else b[self.lay + 4:]

    def _end(self):
        n = len(self.images)
        return self.lay + 4 + n * 8 + sum(24 + len(i['extra']) + len(i['comp']) for i in self.images)

    def build(self):
        n = len(self.images)
        out = bytearray(self.b[:self.lay]) + struct.pack('<I', n)
        pos = self.lay + 4 + n * 8
        table, body = b'', b''
        for im in self.images:
            hs = 24 + len(im['extra'])
            table += struct.pack('<II', pos, len(im['comp']))
            body += struct.pack('<6I', hs, im['w'], im['h'], im['fmt'], im['f2'], pos + hs) \
                    + im['extra'] + im['comp']
            pos += hs + len(im['comp'])
        return bytes(out + table + body + self.tail)

BPP = {FMT_ARGB32: 4, FMT_RGB565: 2, FMT_RGB565A: 3}
def stride(w, fmt): return (w * BPP[fmt] + 3) & ~3

def _unpack565(lo, hi, size):
    """two 8-bit planes (low byte, high byte of RGB565) -> R, G, B planes"""
    from PIL import Image, ImageChops
    lo, hi = Image.frombytes('L', size, lo), Image.frombytes('L', size, hi)
    r = hi.point(lambda v: ((v >> 3) << 3) | (v >> 6))
    b = lo.point(lambda v: ((v & 31) << 3) | ((v & 31) >> 2))
    g = ImageChops.add(ImageChops.add(hi.point(lambda v: (v & 7) << 5),
                                      lo.point(lambda v: (v >> 5) << 2)),
                       hi.point(lambda v: (v & 7) >> 1))
    return r, g, b

def _pack565(img):
    from PIL import ImageChops
    r, g, b = img.convert('RGB').split()
    lo = ImageChops.add(g.point(lambda v: ((v >> 2) & 7) << 5), b.point(lambda v: v >> 3))
    hi = ImageChops.add(r.point(lambda v: (v >> 3) << 3), g.point(lambda v: v >> 5))
    return lo.tobytes(), hi.tobytes()

def raw_to_pil(im):
    """fmt 1: 32-bit BGRA | fmt 2: RGB565 | fmt 3: RGB565 + one alpha byte (0..31)"""
    from PIL import Image
    w, h, fmt = im['w'], im['h'], im['fmt']
    if fmt not in BPP:
        raise ValueError(f'unknown image format {fmt}')
    raw = pixels_only(zlib.decompress(im['comp']), w, h, fmt)
    if fmt == FMT_ARGB32:
        return Image.frombuffer('RGBA', (w, h), raw, 'raw', 'BGRA', 0, 1)
    n = BPP[fmt]
    rgb = Image.merge('RGB', _unpack565(raw[0::n], raw[1::n], (w, h)))
    if fmt == FMT_RGB565:
        return rgb
    alpha = Image.frombytes('L', (w, h), raw[2::3]).point(
        lambda v: 255 if v >= 31 else (v << 3) | (v >> 2))
    rgb.putalpha(alpha)
    return rgb

def pil_to_raw(img, w, h, fmt):
    if img.size != (w, h):
        raise ValueError(f'size is {img.size[0]}x{img.size[1]}, must stay {w}x{h}')
    if fmt == FMT_ARGB32:
        return img.convert('RGBA').tobytes('raw', 'BGRA')
    n = BPP[fmt]
    px = bytearray(w * h * n)
    px[0::n], px[1::n] = _pack565(img)
    if fmt == FMT_RGB565A:
        px[2::3] = img.convert('RGBA').getchannel('A').point(lambda v: v >> 3).tobytes()
    pad, row = stride(w, fmt) - w * n, w * n
    if not pad:
        return bytes(px)
    return b''.join(bytes(px[y * row:(y + 1) * row]) + b'\0' * pad for y in range(h))

def pixels_only(raw, w, h, fmt):
    """drop the row padding bytes (the originals contain junk there)"""
    st, row = stride(w, fmt), w * BPP[fmt]
    return raw if st == row else b''.join(raw[y * st: y * st + row] for y in range(h))

def screen_dir(path):          # apps/Data/Radio.data -> Radio ; apps/UI2/Data/Main.data -> UI2_Main
    parts = path.split('/')
    name = parts[-1][:-5]
    return name if parts[-3] == 'apps' else parts[-3] + '_' + name

# ---------------------------------------------------------------- commands
def unpack(dump, out):
    d = bytearray(open(dump, 'rb').read())
    fs = MinFS(d, *find_rootfs(d))
    nimg = 0
    for path in sorted(fs.files):
        data = fs.read(path)
        dst = os.path.join(out, 'rootfs', *path.split('/'))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, 'wb').write(data)
        if path.endswith('.data') and data[:2] == b'D\0':
            sc = Screen(data)
            if sc.images:
                sdir = os.path.join(out, 'ui', screen_dir(path))
                os.makedirs(sdir, exist_ok=True)
                for i, im in enumerate(sc.images):
                    raw_to_pil(im).save(os.path.join(sdir, f'{i:03d}.png'))
                    nimg += 1
    print(f'unpacked {len(fs.files)} files and {nimg} UI images into {out}')

def pack(dump, src, outfile):
    from PIL import Image
    orig = open(dump, 'rb').read()
    d = bytearray(orig)
    fs = MinFS(d, *find_rootfs(d))
    changes = []
    for path in sorted(fs.files):
        old = fs.read(path)
        new = old
        fpath = os.path.join(src, 'rootfs', *path.split('/'))
        if os.path.isfile(fpath):
            cur = open(fpath, 'rb').read()
            if cur != old:
                new = cur
                changes.append(f'file   {path}: {len(old)} -> {len(cur)} bytes')
        if path.endswith('.data') and new[:2] == b'D\0':
            sc = Screen(new)
            sdir = os.path.join(src, 'ui', screen_dir(path))
            touched = False
            for i, im in enumerate(sc.images):
                p = os.path.join(sdir, f'{i:03d}.png')
                if not os.path.isfile(p):
                    continue
                try:
                    raw = pil_to_raw(Image.open(p), im['w'], im['h'], im['fmt'])
                except ValueError as e:
                    raise SystemExit(f'{p}: {e}')
                a = (im['w'], im['h'], im['fmt'])
                if pixels_only(raw, *a) != pixels_only(zlib.decompress(im['comp']), *a):
                    im['comp'] = zlib.compress(raw, 9)
                    touched = True
                    changes.append(f'image  ui/{screen_dir(path)}/{i:03d}.png ({im["w"]}x{im["h"]})')
            if touched:
                new = sc.build()
        if new != old:
            where = fs.replace(path, new)
            changes.append(f'       -> {path} written {where} ({len(old)} -> {len(new)} bytes)')
    open(outfile, 'wb').write(d)
    print('\n'.join(changes) if changes else 'no changes found - output is identical to the original dump')
    print(f'ROOTFS free space: {fs.capacity - fs.end} of {fs.capacity} bytes')
    print(f'wrote {outfile}  ({len(d)} bytes)  sha256 {hashlib.sha256(d).hexdigest()}')

if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == 'unpack': unpack(a[1], a[2])
    elif len(a) == 4 and a[0] == 'pack': pack(a[1], a[2], a[3])
    else: print(__doc__)
