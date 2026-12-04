#!/usr/bin/env python3
"""layout.py - read / edit element positions inside DATAV1.0 screen files (in place, sizes unchanged)."""
import struct, sys, json
def u32(b,o): return struct.unpack_from('<I',b,o)[0]
def s32(b,o): return struct.unpack_from('<i',b,o)[0]
TYPES={0:'string',1:'button',2:'slider',3:'type3',4:'image',5:'window',6:'list',7:'type7',8:'type8',9:'type9'}
def name_at(b,o):
    e=o
    while e+1<len(b) and (b[e] or b[e+1]) and e-o<200: e+=2
    try: return b[o:e].decode('utf-16le')
    except Exception: return '?'
def rect_off(typ): return 0x19c if typ==0 else 0xD4
def parse_node(b,o,typ,depth,out,parent):
    size,hdr=u32(b,o),u32(b,o+4)
    nm=name_at(b,o+8) if typ!=0 else name_at(b,o+8)
    ro=o+rect_off(typ)
    node=dict(off=o,type=TYPES.get(typ,str(typ)),name=nm,size=size,hdr=hdr,rect_off=ro,
              rect=[s32(b,ro),s32(b,ro+4),s32(b,ro+8),s32(b,ro+12)],depth=depth,parent=parent)
    out.append(node)
    # children table: follows the fixed header (o+8+hdr) for windows and buttons: count at o+0xF4 (windows) ...
    if typ in (5,1):
        cnt_off = o+0xF4 if typ==5 else o+0x104
        cnt=u32(b,cnt_off); tab=o+8+hdr if typ==5 else cnt_off+4
        if typ==5: tab=o+8+hdr-4+4
        if 0<cnt<200:
            t0 = (o+0x1d4) if typ==5 else (cnt_off+4)
            for k in range(cnt):
                ct,co=u32(b,t0+k*8),u32(b,t0+k*8+4)
                if co<=o or co>=len(b) or ct>9: break
                parse_node(b,co,ct,depth+1,out,nm)
    return node
def parse(b):
    lay=u32(b,0x14); out=[]; p=0x3c
    while True:
        t,o=u32(b,p),u32(b,p+4)
        if t not in (5,6) or o>=lay or o<p: break
        if t==5: parse_node(b,o,5,0,out,None)
        p+=8
    return out
if __name__=='__main__':
    b=open(sys.argv[1],'rb').read()
    for n in parse(b):
        print('%s%-7s %-34s x=%-5d y=%-5d w=%-5d h=%-5d @%#x size=%#x hdr=%#x'%('   '*n['depth'],n['type'],n['name'],*n['rect'],n['off'],n['size'],n['hdr']))
