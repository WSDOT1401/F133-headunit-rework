#!/usr/bin/env python3
"""prep.py - pull the two things the emulator needs out of a flash dump.
   python prep.py dump1.bin      ->  melis.bin (kernel, unpacked)  and  cfg.bin (board config)"""
import sys, lzma, struct
d = open(sys.argv[1], 'rb').read()
P = 0x10000                                   # 'sunxi-package' in partition bootA
assert d[P:P+13] == b'sunxi-package', 'unexpected firmware layout'
items = struct.unpack('<I', d[P+0x24:P+0x28])[0] if False else 2
for i in range(2):
    it = d[P+64+i*368: P+64+(i+1)*368]
    name = it[:64].split(b'\0')[0].decode()
    off, ln = struct.unpack('<II', it[64:72])
    blob = d[P+off: P+off+ln]
    if name == 'melis-lzma':
        open('melis.bin', 'wb').write(lzma.LZMADecompressor(format=lzma.FORMAT_ALONE).decompress(blob))
    elif name == 'melis-config':
        open('cfg.bin', 'wb').write(blob)
    print(name, ln, 'bytes')
