#!/usr/bin/env python3
"""bootlogo.py - use one picture as the boot logo.

   python bootlogo.py prepare <picture> <unpacked folder> <build folder>   picture -> 1280x480 JPEG; replaces the default logo and every stock logo choice
   python bootlogo.py patch   <image.bin> <build folder>                   writes it as e:\\stalogo.jpg (the logo actually shown at power-on)

The power-on logo lives in the small UDISK area: two mirrored FAT copies (12-bit, although labelled FAT16), each followed by a CRC32 of its 0x37000 bytes.
build.py runs both steps when a file named bootlogo.jpg / bootlogo.png sits next to it.
"""
import glob, io, os, struct, sys, zlib
UDISK, LEN = (0xF90000, 0xFC8000), 0x37000

def prepare(pic, unpacked, build):
    from PIL import Image
    im = Image.open(pic).convert('RGB'); s = 480/im.height; im = im.resize((round(im.width*s), 480), Image.LANCZOS)
    cv = Image.new('RGB', (1280, 480), im.getpixel((2, 2))); cv.paste(im, ((1280-im.width)//2, 0))        # fitted to the screen height, centred on its own background colour
    buf = io.BytesIO(); cv.save(buf, 'JPEG', quality=92, subsampling=0); data = buf.getvalue()
    for rel in ['res/stalogo1.jpg'] + ['apps/Logo/' + os.path.basename(p) for p in glob.glob(f'{unpacked}/rootfs/apps/Logo/*.jpg')]:
        p = f'{build}/rootfs/{rel}'; os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(data)
    print(f'boot logo: {len(data)} bytes')

def patch(image, build):
    data = open(f'{build}/rootfs/res/stalogo1.jpg', 'rb').read(); b = bytearray(open(image, 'rb').read())
    for base in UDISK:
        v = bytearray(b[base:base+LEN]); assert v[54:59] == b'FAT16' and zlib.crc32(v) == struct.unpack_from('<I', b, base+LEN)[0], 'unexpected UDISK layout'
        bps, spc, rs, nf, nroot, _, _, spf = struct.unpack_from('<HBHBHHBH', v, 11); root = (rs+nf*spf)*bps; first = root + nroot*32; csz = bps*spc
        for i in range(nroot):
            e = root + i*32
            if v[e:e+11] == b'STALOGO JPG': break
        else: raise SystemExit('stalogo.jpg not found in UDISK')
        clus, size = struct.unpack_from('<H', v, e+26)[0], struct.unpack_from('<I', v, e+28)[0]
        room = -(-size//csz)*csz
        if len(data) > room: raise SystemExit(f'boot logo too large for its slot ({len(data)} > {room} bytes): lower the JPEG quality')
        pad = data + bytes(room-len(data)); k = 0
        while k < room:                                                      # same cluster chain, new contents
            o = first + (clus-2)*csz; assert 2 <= clus < 0xFF0 and o+csz <= LEN, 'broken cluster chain'
            if k == 0: assert v[o:o+2] == b'\xff\xd8', 'stalogo.jpg is not where the directory says'
            v[o:o+csz] = pad[k:k+csz]; k += csz
            e12 = struct.unpack_from('<H', v, rs*bps + clus*3//2)[0]; clus = e12 >> 4 if clus & 1 else e12 & 0xFFF      # 12-bit FAT, whatever the label says
        struct.pack_into('<I', v, e+28, len(data))
        b[base:base+LEN] = v; struct.pack_into('<I', b, base+LEN, zlib.crc32(v))
    open(image, 'wb').write(b); print('boot logo written to UDISK (both copies)')

if __name__ == '__main__':
    {'prepare': prepare, 'patch': patch}[sys.argv[1]](*sys.argv[2:])
