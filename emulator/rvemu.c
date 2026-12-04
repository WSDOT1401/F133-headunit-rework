// Minimal RV64GC + T-Head C906 extensions system emulator, written to try booting the
// Melis firmware from the head-unit dump. M/S/U modes, Sv39, CLINT timer, UART0 output.
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <setjmp.h>
#include <math.h>
#include <unistd.h>
#include <fcntl.h>
#include <time.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <sys/time.h>
typedef uint64_t u64; typedef int64_t s64; typedef uint32_t u32; typedef int32_t s32;
typedef uint16_t u16; typedef int16_t s16; typedef uint8_t u8; typedef __int128 s128; typedef unsigned __int128 u128;

#define RAM_BASE 0x40000000ULL
#define RAM_SIZE (64u<<20)
static u8 *ram;
static u64 x[32], pc, f[32], csr[4096];
static int priv = 3;
static u64 mtime, mtimecmp = ~0ULL, stimecmp = ~0ULL, icount, max_insn = 400000000ULL;
static u64 resv = ~0ULL;
static char *dumpfile; static u64 dumps[16]; static int ndump; static jmp_buf trap_jmp, done_jmp; static int stop_illegal=1; static u64 trap_cause, trap_tval;
static int verbose, uart_dlab; static u64 last_pcs[64]; static int lp;
static FILE *mmlog, *uartlog; static char conbuf[8192]; static u32 conpos;
static void con_putc(int c){ conbuf[conpos++&8191]=c; putchar(c); if(c=='\n') fflush(stdout); } static int gpio_high=1; static long trace_left, trace_n=60; static u64 trace_at=~0ULL;

enum { MSTATUS=0x300, MISA=0x301, MEDELEG=0x302, MIDELEG=0x303, MIE=0x304, MTVEC=0x305,
  MEPC=0x341, MCAUSE=0x342, MTVAL=0x343, MIP=0x344, SSTATUS=0x100, SIE=0x104, STVEC=0x105,
  SEPC=0x141, SCAUSE=0x142, STVAL=0x143, SIP=0x144, SATP=0x180 };
#define SSTATUS_MASK 0x80000003000DE762ULL

static void raise_trap(u64 cause, u64 tval){ trap_cause=cause; trap_tval=tval; longjmp(trap_jmp,1); }

// ---------------------------------------------------------------- MMIO
#define NPG 4096
static struct { u64 page; u32 *data; u64 rd, wr; } pg[NPG]; static int npg;
static u32 *mmio_page(u64 addr, int wr){
  u64 p = addr>>12;
  for(int i=0;i<npg;i++) if(pg[i].page==p){ if(wr)pg[i].wr++; else pg[i].rd++; return pg[i].data; }
  if(npg==NPG){ fprintf(stderr,"too many mmio pages\n"); exit(1); }
  pg[npg].page=p; pg[npg].data=calloc(1024,4); pg[npg].rd=!wr; pg[npg].wr=wr; return pg[npg++].data;
}

// ---------------------------------------------------------------- PLIC (C906: S-mode context)
static u32 plic_pend[8], plic_ens[8], plic_enm[8], plic_serv[8];
static void vsync_irq_level(void); static void gpio_irq_level(void); static int twi_mmio(u64 a,int wr,u64 *v); static void twi_irq_level(void); static void g2d_irq_level(void); static void lcd_irq_level(void); static void spi_irq_level(void); static void mmc_irq_level(void); static void dev_levels(void); static void spi_pump(void); static u32 *mmio_page(u64 addr, int wr); static int dma_mmio(u64 a,int wr,u64 *v);
static void plic_update(void){
  u32 s=0,m=0; for(int i=0;i<8;i++){ s|=plic_pend[i]&plic_ens[i]&~plic_serv[i]; m|=plic_pend[i]&plic_enm[i]&~plic_serv[i]; }
  if(s) csr[MIP]|=0x200; else csr[MIP]&=~0x200ULL;
  if(m) csr[MIP]|=0x800; else csr[MIP]&=~0x800ULL;
}
static void irq_set(int n,int level){ if(level) plic_pend[n>>5]|=1u<<(n&31); else plic_pend[n>>5]&=~(1u<<(n&31)); plic_update(); }
static int plic_mmio(u64 a, int wr, u64 *v){
  u32 o=a-0x10000000;
  if(o>=0x2000 && o<0x2020){ if(wr) plic_enm[(o-0x2000)>>2]=*v; else *v=plic_enm[(o-0x2000)>>2]; plic_update(); return 1; }
  if(o>=0x2080 && o<0x20a0){ if(wr) plic_ens[(o-0x2080)>>2]=*v; else *v=plic_ens[(o-0x2080)>>2]; plic_update(); return 1; }
  if(o>=0x1000 && o<0x1020){ if(!wr) *v=plic_pend[(o-0x1000)>>2]; return 1; }
  if(o==0x201004 || o==0x200004){ u32 *en = o==0x201004? plic_ens:plic_enm;
    if(!wr){ *v=0; for(int i=1;i<256;i++) if(plic_pend[i>>5]&en[i>>5]&~plic_serv[i>>5]&(1u<<(i&31))){ *v=i; plic_pend[i>>5]&=~(1u<<(i&31)); plic_serv[i>>5]|=1u<<(i&31); break; } }
    else { u32 i=*v&255; plic_serv[i>>5]&=~(1u<<(i&31)); dev_levels(); }
    plic_update(); return 1; }
  return 0;
}
// ---------------------------------------------------------------- SPI NOR flash (25Q128-type) behind SPI0
static u8 *flash; static u32 flash_size=16<<20; static int fl_cmd=-1, fl_n; static u32 fl_addr; static int fl_wel; static u64 fl_reads, fl_writes, fl_erases;
static u8 fl_cmds_seen[256];
static void flash_cs_end(void){ fl_cmd=-1; fl_n=0; }
static u8 flash_byte(u8 b){
  if(fl_cmd<0){ fl_cmd=b; fl_n=0; fl_cmds_seen[b]=1; if(b==0x06) fl_wel=1; if(b==0x04) fl_wel=0; return 0xff; }
  int n=fl_n++; u8 r=0xff;
  switch(fl_cmd){
    case 0x9f: { static const u8 id[3]={0xc8,0x40,0x18}; r=id[n%3]; } break;
    case 0x90: case 0xab: if(n>=3) r = (n&1)? 0xc8:0x17; break;
    case 0x05: r = fl_wel?2:0; break;
    case 0x35: r = 0x02; break;
    case 0x15: r = 0x00; break;
    case 0x4b: r = n>=4? 0x11*(n-3) : 0xff; break;
    case 0x5a: r = 0xff; break;
    case 0x03: case 0x0b: case 0x3b: case 0x6b: case 0xbb: case 0xeb: {
      int skip = fl_cmd==0x03?3: fl_cmd==0xeb?6: 4;
      if(n<3) fl_addr=(fl_addr<<8|b)&0xffffff; else if(n>=skip){ r=flash[fl_addr&(flash_size-1)]; fl_addr++; fl_reads++; } } break;
    case 0x02: case 0x32: if(n<3) fl_addr=(fl_addr<<8|b)&0xffffff; else { flash[fl_addr&(flash_size-1)]&=b; fl_addr++; fl_writes++; } break;
    case 0x20: case 0x52: case 0xd8: if(n<3) fl_addr=(fl_addr<<8|b)&0xffffff;
      if(n==2){ u32 sz= fl_cmd==0x20?4096: fl_cmd==0x52?32768:65536; u32 st=fl_addr&~(sz-1); memset(flash+(st&(flash_size-1)),0xff,sz); fl_erases++; fl_wel=0; } break;
    default: break;
  }
  return r;
}

// ---------------------------------------------------------------- DMA controller (only SPI0 RX/TX requests are serviced)
static u32 dma_en0, dma_pend0; static u64 dma_xfers, dma_bytes;
static struct { int on; u64 mem; u32 left; u32 next; int ch; } dma_rx, dma_tx;
static inline u64 phys_rd(u64 a, int sz); static inline void phys_wr(u64 a, u64 v, int sz);
static void dma_irq_level(void){ irq_set(66, (dma_pend0&dma_en0)!=0); }
static int dma_load(int ch, u32 lli){
  if(lli==0xfffff800u || lli==0) return 0;
  u32 cfg=phys_rd(lli,4), src=phys_rd(lli+4,4), dst=phys_rd(lli+8,4), len=phys_rd(lli+12,4), nxt=phys_rd(lli+20,4);
  if(src==0x04025300){ dma_rx.on=1; dma_rx.mem=dst; dma_rx.left=len; dma_rx.next=nxt; dma_rx.ch=ch; return 1; }
  if(dst==0x04025200){ dma_tx.on=1; dma_tx.mem=src; dma_tx.left=len; dma_tx.next=nxt; dma_tx.ch=ch; return 1; }
  if(verbose) fprintf(stderr,"[dma ch%d ignored: cfg=%x src=%x dst=%x len=%u]\n",ch,cfg,src,dst,len);
  return 0;
}
static void dma_done(int ch){ dma_pend0 |= 7u<<(ch*4); dma_xfers++; dma_irq_level(); }
static u32 spi_gcr, spi_tcr, spi_ier, spi_isr, spi_fcr, spi_mbc, spi_mtc, spi_bcc, spi_done; static int spi_active;
static u8 spi_tx[64], spi_rx[64]; static int spi_txn, spi_rxn, spi_txh, spi_rxh;
static u32 spi_dyn(void){ u32 v=0; u32 rt=spi_fcr&0xff, tt=(spi_fcr>>16)&0xff;
  if(spi_rxn>= (int)(rt?rt:1)) v|=1; if(!spi_rxn) v|=2; if(spi_rxn==64) v|=4; if(spi_txn<=(int)tt) v|=0x10; if(!spi_txn) v|=0x20; if(spi_txn==64) v|=0x40; return v; }
static void spi_irq_level(void){ irq_set(31, ((spi_isr|spi_dyn())&spi_ier)!=0); }
static int spi_cs(void){ return (spi_tcr&0x40)? !(spi_tcr&0x80) : spi_active; }
static void spi_pump(void){
  while(dma_rx.on && (spi_fcr&0x100) && spi_rxn){          // bytes already in the RX FIFO go to the DMA buffer first
    phys_wr(dma_rx.mem++, spi_rx[spi_rxh], 1); spi_rxh=(spi_rxh+1)&63; spi_rxn--; dma_bytes++;
    if(!--dma_rx.left){ dma_rx.on=0; int ch=dma_rx.ch; if(!dma_load(ch,dma_rx.next)) dma_done(ch); }
  }
  while(spi_active && spi_done<spi_mbc){
    u32 dummy=(spi_bcc>>24)&0xf; int store = (!(spi_tcr&0x100) || spi_done>=spi_mtc) && !(spi_done>=spi_mtc && spi_done<spi_mtc+dummy);
    int rxdma = store && dma_rx.on && (spi_fcr&0x100);
    if(store && !rxdma && spi_rxn==64) break;
    u8 b=0xff;
    if(spi_done<spi_mtc){
      if(spi_txn){ b=spi_tx[spi_txh]; spi_txh=(spi_txh+1)&63; spi_txn--; }
      else if(dma_tx.on && (spi_fcr&0x1000000)){ b=phys_rd(dma_tx.mem++,1); dma_bytes++; if(!--dma_tx.left){ dma_tx.on=0; int ch=dma_tx.ch; if(!dma_load(ch,dma_tx.next)) dma_done(ch); } }
      else break;
    }
    u8 r=flash_byte(b);
    if(rxdma){ phys_wr(dma_rx.mem++,r,1); dma_bytes++; if(!--dma_rx.left){ dma_rx.on=0; int ch=dma_rx.ch; if(!dma_load(ch,dma_rx.next)) dma_done(ch); } }
    else if(store){ spi_rx[(spi_rxh+spi_rxn)&63]=r; spi_rxn++; }
    spi_done++;
  }
  if(spi_active && spi_done>=spi_mbc){ spi_active=0; spi_tcr&=~0x80000000u; spi_isr|=0x1000; if(!(spi_tcr&0x40)) flash_cs_end(); }
  spi_irq_level();
}
static int spi_mmio(u64 a,int wr,u64 *v,int sz){
  u32 o=a&0xfff;
  if(o==0x200){ if(wr){ for(int i=0;i<sz && spi_txn<64;i++){ spi_tx[(spi_txh+spi_txn)&63]=(*v>>(8*i))&0xff; spi_txn++; } spi_pump(); } else *v=0; return 1; }
  if(o==0x300){ if(!wr){ u64 r=0; for(int i=0;i<sz;i++){ u8 b=0; if(spi_rxn){ b=spi_rx[spi_rxh]; spi_rxh=(spi_rxh+1)&63; spi_rxn--; } r|=(u64)b<<(8*i); } *v=r; spi_pump(); } return 1; }
  switch(o&~3u){
    case 0x04: if(wr){ spi_gcr=*v&~0x80000000u; } else *v=spi_gcr; return 1;
    case 0x08: if(wr){ int was=spi_cs(); u32 nv=*v; spi_tcr=nv&~0x80000000u;
                 if(nv&0x80000000u){ spi_active=1; spi_done=0; spi_tcr|=0x80000000u; }
                 if(was && !spi_cs()) flash_cs_end();
                 spi_pump(); } else *v=spi_tcr; return 1;
    case 0x10: if(wr){ spi_ier=*v; spi_irq_level(); } else *v=spi_ier; return 1;
    case 0x14: if(wr){ spi_isr&=~(u32)*v; spi_irq_level(); } else *v=spi_isr|spi_dyn(); return 1;
    case 0x18: if(wr){ spi_fcr=*v&~0x80008000u; if(*v&0x8000){ spi_rxn=0; } if(*v&0x80000000u){ spi_txn=0; } spi_irq_level(); } else *v=spi_fcr; return 1;
    case 0x1c: if(!wr) *v=(u32)spi_rxn|((u32)spi_txn<<16); return 1;
    case 0x30: if(wr) spi_mbc=*v&0xffffff; else *v=spi_mbc; return 1;
    case 0x34: if(wr) spi_mtc=*v&0xffffff; else *v=spi_mtc; return 1;
    case 0x38: if(wr) spi_bcc=*v; else *v=spi_bcc; return 1;
  }
  return 0;
}
// ---------------------------------------------------------------- SD/MMC host stub: no card answers
static u32 mmc_gctl, mmc_rint, mmc_imask, mmc_cmd;
static void mmc_irq_level(void){ irq_set(56, (mmc_rint&mmc_imask) && (mmc_gctl&0x10)); }
static int mmc_mmio(u64 a,int wr,u64 *v){
  u32 o=a&0xfff;
  switch(o){
    case 0x00: if(wr){ mmc_gctl=*v&~7u; } else *v=mmc_gctl; mmc_irq_level(); return 1;
    case 0x18: if(wr){ mmc_cmd=*v&~0x80000000u; if((*v&0x80000000u) && !(*v&0x200000)) mmc_rint|=0x104; mmc_irq_level(); } else *v=mmc_cmd; return 1;
    case 0x30: if(wr) mmc_imask=*v; else *v=mmc_imask; mmc_irq_level(); return 1;
    case 0x34: if(!wr) *v=mmc_rint&mmc_imask; return 1;
    case 0x38: if(wr) mmc_rint&=~(u32)*v; else *v=mmc_rint; mmc_irq_level(); return 1;
  }
  return 0;
}
static int dma_mmio(u64 a,int wr,u64 *v){
  u32 o=a&0xfff;
  if(o==0x00){ if(wr) dma_en0=*v; else *v=dma_en0; dma_irq_level(); return 1; }
  if(o==0x10){ if(wr) dma_pend0&=~(u32)*v; else *v=dma_pend0; dma_irq_level(); return 1; }
  if(o>=0x100 && o<0x500 && ((o-0x100)&0x3f)==0){ int ch=(o-0x100)>>6;
    if(wr){ if(*v&1){ u32 lli=mmio_page(a,0)[(o+8)>>2]; dma_load(ch,lli); spi_pump(); }
            else { if(dma_rx.on&&dma_rx.ch==ch) dma_rx.on=0; if(dma_tx.on&&dma_tx.ch==ch) dma_tx.on=0; } return 1; }
    *v = ((dma_rx.on&&dma_rx.ch==ch)||(dma_tx.on&&dma_tx.ch==ch)); return 1; }
  if(o==0x30 && !wr){ *v=0; if(dma_rx.on) *v|=1u<<dma_rx.ch; if(dma_tx.on) *v|=1u<<dma_tx.ch; return 1; }
  return 0;
}

// ---------------------------------------------------------------- I2C devices + sunxi TWI controllers (engine mode)
static FILE *i2clog; static u64 i2c_events;
static u8 gt[0x400];                       // GT911 registers 0x8000..0x83ff
static int gt_ptr, gt_nb, gt_sel; static int touch_down, touch_x, touch_y; static u64 touch_reports;
static int tmap_mode=2;
static int touch_map(int sx,int sy,int axis){ int tx,ty;
  switch(tmap_mode){ default: tx=sy*452/480; ty=sx; break; case 1: tx=451-sy*452/480; ty=sx; break; case 2: tx=sy*452/480; ty=1279-sx; break; case 3: tx=451-sy*452/480; ty=1279-sx; break; }
  return axis? ty:tx; }
static void gt_init(void){ memcpy(gt+0x140,"911\0",4); gt[0x144]=0x60; gt[0x145]=0x10; gt[0x146]=452&0xff; gt[0x147]=452>>8; gt[0x148]=1280&0xff; gt[0x149]=1280>>8; gt[0x14a]=0;
  gt[0x47]=0x41; gt[0x48]=452&0xff; gt[0x49]=452>>8; gt[0x4a]=1280&0xff; gt[0x4b]=1280>>8; gt[0x4c]=5; }
static void gt_set_touch(void){ gt[0x14e]=0x80|(touch_down?1:0); gt[0x14f]=0; gt[0x150]=touch_x&0xff; gt[0x151]=touch_x>>8; gt[0x152]=touch_y&0xff; gt[0x153]=touch_y>>8; gt[0x154]=20; gt[0x155]=0; }
static int i2c_start(int port,int addr,int rw){
  gt_sel = (port==1 && addr==0x3b); if(!rw) gt_nb=0;
  if(i2clog && i2c_events++<20000) fprintf(i2clog,"\ntwi%d %s 0x%02x %s:",port,rw?"R":"W",addr,gt_sel?"ack":"NACK");
  return gt_sel;
}
static int i2c_write(int port,u8 b){
  if(i2clog && i2c_events<20000) fprintf(i2clog," %02x",b);
  if(!gt_sel) return 0;
  if(gt_nb==0){ if(b<0x80||b>0x83){ gt_sel=0; if(i2clog&&i2c_events<20000) fprintf(i2clog,"(nack)"); return 0; } gt_ptr=b<<8; } else if(gt_nb==1) gt_ptr|=b; else { if(gt_ptr>=0x8000&&gt_ptr<0x8400) gt[gt_ptr-0x8000]=b; gt_ptr++; }
  gt_nb++; return 1;
}
static u8 i2c_read(int port){
  u8 v=0xff; if(gt_sel){ v=(gt_ptr>=0x8000&&gt_ptr<0x8400)?gt[gt_ptr-0x8000]:0; gt_ptr++; }
  if(i2clog && i2c_events<20000) fprintf(i2clog," [%02x]",v);
  return v;
}
static struct { u32 cntr, stat, data, addr, xaddr, ccr, efr; int flag, pstart, pstop, inx; } tw[4];
static void twi_irq_level(void){ for(int p=0;p<4;p++) irq_set(25+p, tw[p].flag && (tw[p].cntr&0x80)); }
static void twi_advance(int p){
  if(tw[p].pstop){ tw[p].pstop=0; tw[p].stat=0xf8; tw[p].inx=0; tw[p].flag=0; if(!tw[p].pstart) return; }
  if(tw[p].pstart){ tw[p].pstart=0; tw[p].stat= tw[p].inx?0x10:0x08; tw[p].inx=1; tw[p].flag=1; return; }
  switch(tw[p].stat){
    case 0x08: case 0x10: { int rw=tw[p].data&1, ack=i2c_start(p,(tw[p].data>>1)&0x7f,rw); tw[p].stat= rw?(ack?0x40:0x48):(ack?0x18:0x20); tw[p].flag=1; } break;
    case 0x18: case 0x28: tw[p].stat= i2c_write(p,tw[p].data)?0x28:0x30; tw[p].flag=1; break;
    case 0x40: case 0x50: tw[p].data=i2c_read(p); tw[p].stat=(tw[p].cntr&4)?0x50:0x58; tw[p].flag=1; break;
    default: break;
  }
}
static int twi_mmio(u64 a,int wr,u64 *v){
  int p=((a-0x02502000)>>10)&3; u32 o=a&0x3ff;
  switch(o){
    case 0x00: if(wr) tw[p].addr=*v; else *v=tw[p].addr; return 1;
    case 0x04: if(wr) tw[p].xaddr=*v; else *v=tw[p].xaddr; return 1;
    case 0x08: if(wr) tw[p].data=*v&0xff; else *v=tw[p].data; return 1;
    case 0x0c: if(wr){ u32 n=*v; tw[p].cntr=n&0xc4; if(n&0x20) tw[p].pstart=1; if(n&0x10) tw[p].pstop=1;
                 if(tw[p].flag){ if(n&0x08){ tw[p].flag=0; twi_advance(p); } }
                 else if(tw[p].pstart||tw[p].pstop) twi_advance(p);
                 twi_irq_level(); }
               else *v=tw[p].cntr|(tw[p].flag?8:0); return 1;
    case 0x10: if(!wr) *v=tw[p].stat; return 1;
    case 0x14: if(wr) tw[p].ccr=*v; else *v=tw[p].ccr; return 1;
    case 0x18: if(wr){ if(*v&1){ tw[p].stat=0xf8; tw[p].flag=0; tw[p].inx=0; tw[p].pstart=tw[p].pstop=0; twi_irq_level(); } } else *v=0; return 1;
    case 0x1c: if(wr) tw[p].efr=*v; else *v=tw[p].efr; return 1;
    case 0x20: if(!wr) *v=0x3a; return 1;
  }
  return 0;
}
// ---------------------------------------------------------------- LCD controller: periodic vblank / line interrupt (irq 106)
static u64 vb_last, vb_count;
static void lcd_irq_level(void){ u32 g=mmio_page(0x05461004,0)[1]; irq_set(106, ((g>>31&1)&&(g>>15&1)) || ((g>>29&1)&&(g>>13&1)) ); }
static void vsync_irq_level(void){
  u32 d=mmio_page(0x05450004,0)[1]; irq_set(108, ((d&0xffff)&(d>>16))!=0);            // DSI: enable bits low, flags high
  u32 t=mmio_page(0x05470004,0)[1]; irq_set(107, ((t>>30&1)&&(t>>14&1)) || ((t>>28&1)&&(t>>12&1)) ); }   // TV encoder timing controller
static void lcd_tick(void){
  if(mtime-vb_last < 400000) return; vb_last=mtime;
  { u32 *d=mmio_page(0x05450004,0); u32 en=d[1]&0xc; if(en){ d[1]|=en<<16; vb_count++; }
    u32 *t=mmio_page(0x05470004,0); if(t[1]&0x40000000u) t[1]|=1u<<14; if(t[1]&0x10000000u) t[1]|=1u<<12;
    vsync_irq_level(); }
  u32 *p=mmio_page(0x05461004,0); u32 g=p[1];
  if(g&0x80000000u) g|=1u<<15; if(g&0x20000000u) g|=1u<<13;
  if(g!=p[1]){ p[1]=g; vb_count++; lcd_irq_level(); }
}
// ---------------------------------------------------------------- G2D rotate block: report "finished" at once (no pixels are rotated)
static u64 g2d_jobs, ui_seq; static FILE *g2dlog; static u32 ui_fb; static char *shotfile="screen.bmp";
static void g2d_irq_level(void){ u32 r=mmio_page(0x05438004,0)[1]; irq_set(105, (r&1)&&(r&0x10000)); }
static void g2d_start(void){ u32 *p=mmio_page(0x05438000,0); g2d_jobs++;
  if(verbose && !g2dlog) g2dlog=fopen("g2d.log","w");
  if(g2dlog && g2d_jobs<4000){ fprintf(g2dlog,"job %llu ic=%llu ctl=%08x fmt=%x insize=%08x pitch=%x,%x in=%08x,%08x outsize=%08x opitch=%x,%x out=%08x,%08x,%08x\n",(unsigned long long)g2d_jobs,(unsigned long long)icount,p[0],p[8],p[9],p[12],p[13],p[16],p[18],p[33],p[36],p[37],p[40],p[42],p[44]); fflush(g2dlog); }
  if(p[8]==8 && p[9]==0x01df04ff){ ui_fb=p[16]; ui_seq++; }            // 1280x480 RGB888 source = the UI frame buffer
  p[0]&=~0x80000000u; p[1]|=1; g2d_irq_level(); }

// ---------------------------------------------------------------- touch injection (GT911 INT on PE10) + live view over local HTTP
static void gpio_irq_level(void){ u32 *p=mmio_page(0x02000290,0); irq_set(91, (p[0x290>>2]&p[0x294>>2])!=0); }
static int touch_pending; static u64 touch_last;
static void touch_report(void){ gt_set_touch(); touch_reports++; touch_last=mtime; touch_pending=0;
  u32 *p=mmio_page(0x02000290,0); p[0x294>>2]|=1u<<10; gpio_irq_level(); }
static int srv=-1, live_port, bind_all; static u64 wall0_us, frames_served;
static u64 now_us(void){ struct timeval tv; gettimeofday(&tv,0); return (u64)tv.tv_sec*1000000+tv.tv_usec; }
static const char *PAGE =
"<!doctype html><html><head><meta charset=utf-8><title>Head unit emulator</title><style>"
"body{margin:0;background:#16181c;color:#cfd3da;font:14px system-ui,sans-serif;display:flex;flex-direction:column;align-items:center}"
"#s{width:min(100vw,1280px);aspect-ratio:1280/480;background:#000;cursor:pointer;touch-action:none;user-select:none}"
"p{margin:8px 12px}pre{width:min(96vw,1260px);height:28vh;overflow:auto;background:#0d0e11;padding:8px;margin:0;font:12px ui-monospace,monospace;white-space:pre-wrap}"
"</style></head><body><p id=t>connecting...</p><img id=s draggable=false alt='head unit screen'>"
"<p>Click or drag on the screen to touch. The log below is the firmware's serial console.</p><pre id=l></pre><script>"
"const s=document.getElementById('s'),t=document.getElementById('t'),l=document.getElementById('l');let down=false,last=0;"
"function pos(e){const r=s.getBoundingClientRect();return [Math.max(0,Math.min(1279,Math.round((e.clientX-r.left)*1280/r.width))),Math.max(0,Math.min(479,Math.round((e.clientY-r.top)*480/r.height)))]}"
"function send(e,st){const [x,y]=pos(e);fetch('/touch?x='+x+'&y='+y+'&s='+st).catch(()=>{})}"
"s.addEventListener('pointerdown',e=>{down=true;s.setPointerCapture(e.pointerId);send(e,1);e.preventDefault()});"
"s.addEventListener('pointermove',e=>{if(down&&Date.now()-last>40){last=Date.now();send(e,1)}});"
"s.addEventListener('pointerup',e=>{if(down){down=false;send(e,0)}});"
"let seq=-1;async function frame(){try{const r=await fetch('/seq');const n=await r.text();if(n!==seq){const b=await (await fetch('/frame.bmp')).blob();const u=URL.createObjectURL(b);const o=s.src;s.src=u;if(o&&o.startsWith('blob:'))setTimeout(()=>URL.revokeObjectURL(o),500);seq=n}}catch(e){}setTimeout(frame,40)}"
"async function stat(){try{const r=await fetch('/status');t.textContent=await r.text();const g=await fetch('/log');const x=await g.text();const b=l.scrollTop+l.clientHeight>=l.scrollHeight-20;l.textContent=x;if(b)l.scrollTop=l.scrollHeight}catch(e){t.textContent='emulator not reachable'}setTimeout(stat,1000)}"
"frame();stat();</script></body></html>";
static void send_all(int c,const void*b,size_t n){ const char*p=b; while(n){ ssize_t k=send(c,p,n,MSG_NOSIGNAL); if(k<=0) return; p+=k; n-=k; } }
static void http_reply(int c,const char*type,const void*body,size_t n){ char h[256]; int m=snprintf(h,sizeof h,"HTTP/1.0 200 OK\r\nContent-Type: %s\r\nContent-Length: %zu\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n",type,n); send_all(c,h,m); send_all(c,body,n); }
static void srv_start(int port){
  srv=socket(AF_INET,SOCK_STREAM,0); int one=1; setsockopt(srv,SOL_SOCKET,SO_REUSEADDR,&one,sizeof one);
  struct sockaddr_in sa; memset(&sa,0,sizeof sa); sa.sin_family=AF_INET; sa.sin_port=htons(port); sa.sin_addr.s_addr=htonl(bind_all?INADDR_ANY:INADDR_LOOPBACK);
  if(bind(srv,(struct sockaddr*)&sa,sizeof sa)<0 || listen(srv,16)<0){ perror("[emu] cannot open live-view port"); exit(1); }
  fcntl(srv,F_SETFL,O_NONBLOCK); live_port=port; wall0_us=now_us();
  fprintf(stderr,"[emu] live view: open http://localhost:%d in a browser (Ctrl+C here to quit)\n",port);
}
static void srv_poll(void){
  for(int k=0;k<8;k++){
    int c=accept(srv,0,0); if(c<0) return;
    struct timeval tv={0,200000}; setsockopt(c,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof tv);
    char rq[1024]; int n=recv(c,rq,sizeof rq-1,0); if(n<=0){ close(c); continue; } rq[n]=0;
    if(!strncmp(rq,"GET /frame.bmp",14)){
      static u8 *bmp; u32 sz=1280*480*3; if(!bmp){ bmp=calloc(54+sz,1); bmp[0]='B'; bmp[1]='M'; u32 v=54+sz; memcpy(bmp+2,&v,4); v=54; memcpy(bmp+10,&v,4); v=40; memcpy(bmp+14,&v,4); v=1280; memcpy(bmp+18,&v,4); s32 h=-480; memcpy(bmp+22,&h,4); bmp[26]=1; bmp[28]=24; memcpy(bmp+34,&sz,4); }
      if(ui_fb>=RAM_BASE && ui_fb+sz<=RAM_BASE+RAM_SIZE) memcpy(bmp+54,ram+(ui_fb-RAM_BASE),sz);
      http_reply(c,"image/bmp",bmp,54+sz); frames_served++;
    } else if(!strncmp(rq,"GET /touch?",11)){
      int x=0,y=0,st=0; sscanf(rq+11,"x=%d&y=%d&s=%d",&x,&y,&st);
      if(x<0)x=0; if(x>1279)x=1279; if(y<0)y=0; if(y>479)y=479;
      touch_x = touch_map(x,y,0); touch_y = touch_map(x,y,1); touch_down=st?1:0; touch_pending=1;
      http_reply(c,"text/plain","ok",2);
    } else if(!strncmp(rq,"GET /seq",8)){
      char b[32]; int m=snprintf(b,sizeof b,"%llu",(unsigned long long)ui_seq); http_reply(c,"text/plain",b,m);
    } else if(!strncmp(rq,"GET /status",11)){
      char b[256]; double es=mtime/24e6, ws=(now_us()-wall0_us)/1e6; int m=snprintf(b,sizeof b,"%s  |  emulated time %.0f s  |  running %.0f s  |  %.0f million instructions/s",ui_fb?"screen active":"booting (about a minute)...",es,ws,ws>0?icount/ws/1e6:0.0);
      http_reply(c,"text/plain; charset=utf-8",b,m);
    } else if(!strncmp(rq,"GET /log",8)){
      static char b[8192*2]; int m=0; u32 st=conpos>8192?conpos-8192:0; int esc=0;
      for(u32 i=st;i<conpos;i++){ char ch=conbuf[i&8191]; if(esc){ if((ch>='A'&&ch<='Z')||(ch>='a'&&ch<='z')) esc=0; continue; } if(ch==27){ esc=1; continue; } if(ch=='\r') continue; if((unsigned char)ch>=32||ch=='\n') b[m++]=ch; }
      http_reply(c,"text/plain; charset=utf-8",b,m);
    } else if(!strncmp(rq,"GET / ",6)) http_reply(c,"text/html; charset=utf-8",PAGE,strlen(PAGE));
    else { const char*e="HTTP/1.0 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"; send_all(c,e,strlen(e)); }
    close(c);
  }
}
static void live_tick(void){
  if(touch_pending || (touch_down && mtime-touch_last>480000)) touch_report();
  if(srv<0) return;
  srv_poll();
  s64 ahead = (s64)(mtime/24) - (s64)(now_us()-wall0_us);          // emulated clock must not outrun the wall clock
  if(ahead>2000) usleep(ahead>20000?20000:ahead);
}
static void dev_levels(void){ spi_irq_level(); mmc_irq_level(); dma_irq_level(); lcd_irq_level(); g2d_irq_level(); twi_irq_level(); gpio_irq_level(); vsync_irq_level(); }
static u64 mmio_read(u64 a, int sz){
  { u64 v=0; if(a>=0x10000000 && a<0x10400000 && plic_mmio(a,0,&v)) return v;
    if((a&~0xfffULL)==0x04025000 && spi_mmio(a,0,&v,sz)) return v;
    if((a&~0xfffULL)==0x04020000 && mmc_mmio(a,0,&v)) return v;
    if((a&~0xfffULL)==0x03002000 && dma_mmio(a,0,&v)) return v;
    if((a&~0xfffULL)==0x02502000 && twi_mmio(a,0,&v)) return v; }
  if((a>=0x02500000 && a<0x02501800) || (a&~0x3ffULL)==0x024ffc00){ u32 o=a&0x3ff;   // UART0-5 (16550-like, no RX data)
    if(o==0x14) return 0x60; if(o==0x7c) return 0x06; if(o==0x08) return 0x01; if(o==0xa4) return 0;
    return mmio_page(a,0)[(a&0xfff)>>2]; }
  if(a>=0x14000000 && a<0x14010000){ u32 o=a-0x14000000;  // CLINT
    if(o==0x4000) return (u32)mtimecmp; if(o==0x4004) return mtimecmp>>32;
    if(o==0xD000) return (u32)stimecmp; if(o==0xD004) return stimecmp>>32;
    if(o==0xBFF8) return (u32)mtime; if(o==0xBFFC) return mtime>>32; }
  u32 *p = mmio_page(a,0); u32 v = p[(a&0xfff)>>2];
  if((a&~0xfffULL)==0x02000000 && gpio_high){ u32 o=a&0xfff;        // GPIO data: pins not driven as outputs read high
    if(o>=0x30 && o<0x150 && ((o-0x30)%0x30)==0x10){ u32 b=(o-0x10)>>2, in=0; for(int k=0;k<32;k++){ u32 cfg=(p[b+(k>>3)]>>((k&7)*4))&0xf; if(cfg!=1) in|=1u<<k; } v|=in; } }
  if((a&~0xfffULL)==0x02001000 && (a&0xfff)<0x100) v |= 1u<<28;   // CCU: PLLs report "locked"
  if(sz==8) return v | ((u64)p[((a&0xfff)>>2)+1 & 1023]<<32);
  return (v >> ((a&3)*8)) & (sz==1?0xff: sz==2?0xffff:0xffffffffu);
}
static void mmio_write(u64 a, u64 v, int sz){
  { if(a>=0x10000000 && a<0x10400000 && plic_mmio(a,1,&v)) return;
    if((a&~0xfffULL)==0x04025000 && spi_mmio(a,1,&v,sz)) return;
    if((a&~0xfffULL)==0x04020000 && mmc_mmio(a,1,&v)) return;
    if((a&~0xfffULL)==0x03002000 && dma_mmio(a,1,&v)) return;
    if((a&~0xfffULL)==0x02502000 && twi_mmio(a,1,&v)) return; }
  if((a>=0x02500000 && a<0x02501800) || (a&~0x3ffULL)==0x024ffc00){ u32 o=a&0x3ff; int port=(a-0x02500000)>>10; if(a<0x02500000) port=0;
    static int dlab[8];
    if(o==0x0c) dlab[port&7]=(v>>7)&1;
    if(o==0 && !dlab[port&7]){
      if(port==0||port==3){ con_putc((int)(v&0xff)); }
      else { if(!uartlog) uartlog=fopen("uart_other.log","w"); fprintf(uartlog,"u%d %02x ic=%llu\n",port,(unsigned)(v&0xff),(unsigned long long)icount); fflush(uartlog); } }
    else if(o) mmio_page(a,1)[(a&0xfff)>>2]=(u32)v;
    return; }
  if(a>=0x14000000 && a<0x14010000){ u32 o=a-0x14000000;
    if(verbose) fprintf(stderr,"[clint wr %x <= %llx sz%d pc=%llx ic=%llu mtime=%llu]\n",o,(unsigned long long)v,sz,(unsigned long long)pc,(unsigned long long)icount,(unsigned long long)mtime);
    if(o==0x0){ if(v&1) csr[MIP]|=8; else csr[MIP]&=~8ULL; return; }
    if(o==0xC000){ if(v&1) csr[MIP]|=2; else csr[MIP]&=~2ULL; return; }
    if(o==0x4000){ mtimecmp=(mtimecmp&~0xffffffffULL)|(u32)v; if(sz==8) mtimecmp=v; return; }
    if(o==0x4004){ mtimecmp=(mtimecmp&0xffffffffULL)|(v<<32); return; }
    if(o==0xD000){ stimecmp=(stimecmp&~0xffffffffULL)|(u32)v; if(sz==8) stimecmp=v; return; }
    if(o==0xD004){ stimecmp=(stimecmp&0xffffffffULL)|(v<<32); return; } }
  u32 *p = mmio_page(a,1); u32 i=(a&0xfff)>>2; u32 mmio_g2d_old=p[i];
  if(sz>=4){ p[i]=(u32)v; if(sz==8) p[(i+1)&1023]=v>>32; if((a&~3ULL)==0x05461004) lcd_irq_level();
    if((a&~3ULL)==0x05450004){ p[i]=((u32)v&0xffff) | ((mmio_g2d_old>>16) & ~((u32)v>>16))<<16; vsync_irq_level(); }
    if((a&~3ULL)==0x05470004) vsync_irq_level();
    if((a&~3ULL)==0x02000294){ p[i]=mmio_g2d_old&~(u32)v; gpio_irq_level(); }
    if((a&~3ULL)==0x02000290) gpio_irq_level();
    if((a&~3ULL)==0x05438004){ p[i]=(p[i]&~1u) | ((mmio_g2d_old&1) && !(v&1) ? 1:0); g2d_irq_level(); }
    if((a&~3ULL)==0x05438000 && (v&0x80000000u)) g2d_start(); }
  else { u32 sh=(a&3)*8, m=(sz==1?0xffu:0xffffu)<<sh, wv=((u32)v<<sh)&m; p[i]=(p[i]&~m)|wv;
    if((a&~3ULL)==0x05450004){ p[i]=(mmio_g2d_old&0xffff&~m)|(wv&0xffff)|((mmio_g2d_old>>16)&~(wv>>16))<<16; vsync_irq_level(); }   // flags: write 1 to clear
    if((a&~3ULL)==0x05470004||(a&~3ULL)==0x05461004){ vsync_irq_level(); lcd_irq_level(); }
    if((a&~3ULL)==0x02000294){ p[i]=mmio_g2d_old&~wv; gpio_irq_level(); }
    if((a&~3ULL)==0x05438004){ p[i]=((mmio_g2d_old&~m)|wv)&~1u; if((mmio_g2d_old&1)&&!(wv&1)&&(m&1)==0) p[i]|=1; g2d_irq_level(); } }
}
static u64 mb_first_pc[64], mb_first_addr[64], mb_first_ic[64], mb_reads[64];
static inline u64 phys_rd(u64 a, int sz){
  if(a-RAM_BASE <= RAM_SIZE-sz){ int mb=(a-RAM_BASE)>>20; if(!mb_reads[mb]++){ mb_first_pc[mb]=pc; mb_first_addr[mb]=a; mb_first_ic[mb]=icount; } u64 v=0; memcpy(&v, ram+(a-RAM_BASE), sz); return v; }
  return mmio_read(a,sz);
}
static inline void phys_wr(u64 a, u64 v, int sz){
  if(a-RAM_BASE <= RAM_SIZE-sz){ memcpy(ram+(a-RAM_BASE), &v, sz); return; }
  mmio_write(a,v,sz);
}
// ---------------------------------------------------------------- MMU (Sv39)
#define TLBN 1024
static struct { u64 vpn, ppn; u8 perm, valid; } tlb[TLBN];
static u64 fpc_vpn=~0ULL; static u8 *fpc_host;
static void tlb_flush(void){ memset(tlb,0,sizeof tlb); fpc_vpn=~0ULL; }
enum { ACC_R=1, ACC_W=2, ACC_X=4 };
static u64 translate(u64 va, int acc){
  int p = priv;
  if(acc!=ACC_X && (csr[MSTATUS]>>17&1)) p = csr[MSTATUS]>>11&3;     // MPRV
  if(p==3 || (csr[SATP]>>60)!=8) return va;
  u64 vpn = va>>12; int ti = vpn & (TLBN-1);
  u64 cause = acc==ACC_X?12: acc==ACC_R?13:15;
  if(!(tlb[ti].valid && tlb[ti].vpn==vpn)){
    u64 a = (csr[SATP]&0xfffffffffffULL)<<12, pte=0; int lvl;
    for(lvl=2; lvl>=0; lvl--){
      pte = phys_rd(a + ((va>>(12+9*lvl))&0x1ff)*8, 8);
      if(!(pte&1)) raise_trap(cause, va);
      if(pte&0xa) break;                                             // leaf (R or X)
      a = ((pte>>10)&0xfffffffffffULL)<<12;
    }
    if(lvl<0) raise_trap(cause, va);
    u64 ppn = (pte>>10)&0xfffffffffffULL;                            // T-Head flag bits 63:59 dropped
    if(lvl) ppn = (ppn & ~((1ULL<<(9*lvl))-1)) | (vpn & ((1ULL<<(9*lvl))-1));
    tlb[ti].vpn=vpn; tlb[ti].ppn=ppn; tlb[ti].perm=pte&0xff; tlb[ti].valid=1;
  }
  u8 pm = tlb[ti].perm; int ok;
  if(acc==ACC_X) ok = pm&8; else if(acc==ACC_W) ok = pm&4; else ok = (pm&2) || ((csr[MSTATUS]>>19&1)&&(pm&8));
  if(p==0 && !(pm&0x10)) ok=0;
  if(p==1 && (pm&0x10) && (acc==ACC_X || !(csr[MSTATUS]>>18&1))) ok=0;
  if(!ok){ tlb[ti].valid=0; raise_trap(cause, va); }
  return (tlb[ti].ppn<<12)|(va&0xfff);
}
static inline u64 vread(u64 va, int sz){
  if(((va&0xfff)+sz) > 0x1000){ u64 v=0; for(int i=0;i<sz;i++) v |= phys_rd(translate(va+i,ACC_R),1)<<(8*i); return v; }
  return phys_rd(translate(va,ACC_R),sz);
}
static inline void vwrite(u64 va, u64 v, int sz){
  if(((va&0xfff)+sz) > 0x1000){ for(int i=0;i<sz;i++) phys_wr(translate(va+i,ACC_W),(v>>(8*i))&0xff,1); return; }
  phys_wr(translate(va,ACC_W),v,sz);
}
// ---------------------------------------------------------------- CSRs
static u64 csr_read(u32 n){
  switch(n){
    case SSTATUS: return csr[MSTATUS]&SSTATUS_MASK;
    case SIE: return csr[MIE]&csr[MIDELEG];
    case SIP: return csr[MIP]&csr[MIDELEG];
    case 0xC00: case 0xB00: case 0xC02: case 0xB02: return icount;
    case 0xC01: return mtime;
    case 0x001: return csr[3]&0x1f; case 0x002: return (csr[3]>>5)&7;
    case MISA: return (2ULL<<62)|0x14112D;                          // rv64 imafdc su
    case 0xF11: return 0x5B7; case 0xF12: return 0x910090d; case 0xF13: case 0xF14: return 0;
    case 0xFC1: return 0x10000000;                                  // mapbaddr: PLIC base (CLINT = +0x4000000)
    case 0xFC0: return 0x0910090d;                                  // mcpuid (C906-like)
  }
  return csr[n];
}
static void csr_write(u32 n, u64 v){
  switch(n){
    case SSTATUS: csr[MSTATUS]=(csr[MSTATUS]&~SSTATUS_MASK)|(v&SSTATUS_MASK); return;
    case SIE: csr[MIE]=(csr[MIE]&~csr[MIDELEG])|(v&csr[MIDELEG]); return;
    case SIP: csr[MIP]=(csr[MIP]&~(csr[MIDELEG]&2))|(v&csr[MIDELEG]&2); return;
    case SATP: if((v>>60)==0||(v>>60)==8){ csr[SATP]=v; } tlb_flush(); return;
    case MSTATUS: csr[MSTATUS]=v; return;
    case 0x001: csr[3]=(csr[3]&~0x1fULL)|(v&0x1f); return;
    case 0x002: csr[3]=(csr[3]&~0xe0ULL)|((v&7)<<5); return;
    case MISA: case 0xF11: case 0xF12: case 0xF13: case 0xF14: return;
  }
  csr[n]=v;
}
static void take_trap(u64 cause, u64 tval, u64 epc){
  int intr = cause>>63; u64 code = cause&0xff;
  u64 deleg = intr? csr[MIDELEG] : csr[MEDELEG];
  if(priv<=1 && (deleg>>code&1)){
    csr[SEPC]=epc; csr[SCAUSE]=cause; csr[STVAL]=tval;
    u64 s=csr[MSTATUS]; s=(s&~0x120ULL)|((s>>1&1)<<5)|((u64)priv<<8); s&=~2ULL; csr[MSTATUS]=s;
    priv=1; pc = (csr[STVEC]&~3ULL) + ((intr&&(csr[STVEC]&1))? 4*code:0);
  } else {
    csr[MEPC]=epc; csr[MCAUSE]=cause; csr[MTVAL]=tval;
    u64 s=csr[MSTATUS]; s=(s&~0x1880ULL)|((s>>3&1)<<7)|((u64)priv<<11); s&=~8ULL; csr[MSTATUS]=s;
    priv=3; pc = (csr[MTVEC]&~3ULL) + ((intr&&(csr[MTVEC]&1))? 4*code:0);
  }
  fpc_vpn=~0ULL;
}
static void check_irq(void){
  if(mtime>=mtimecmp) csr[MIP]|=0x80; else csr[MIP]&=~0x80ULL;
  if(stimecmp!=~0ULL){ if(mtime>=stimecmp) csr[MIP]|=0x20; else csr[MIP]&=~0x20ULL; }
  u64 pend = csr[MIP]&csr[MIE]; if(!pend) return;
  u64 m = pend&~csr[MIDELEG], s = pend&csr[MIDELEG], take=0;
  if(m && (priv<3 || (csr[MSTATUS]&8))) take=m;
  else if(s && (priv<1 || (priv==1 && (csr[MSTATUS]&2)))) take=s;
  if(!take) return;
  static const int order[]={11,3,7,9,1,5};
  for(int i=0;i<6;i++) if(take>>order[i]&1){ take_trap((1ULL<<63)|order[i],0,pc); return; }
}
// ---------------------------------------------------------------- RVC expansion
#define SX(v,b) ((s64)((u64)(v)<<(64-(b)))>>(64-(b)))
static u32 eI(s32 imm,u32 rs1,u32 f3,u32 rd,u32 op){ return ((u32)imm<<20)|(rs1<<15)|(f3<<12)|(rd<<7)|op; }
static u32 eS(s32 imm,u32 rs2,u32 rs1,u32 f3,u32 op){ return (((u32)imm>>5&0x7f)<<25)|(rs2<<20)|(rs1<<15)|(f3<<12)|(((u32)imm&0x1f)<<7)|op; }
static u32 eR(u32 f7,u32 rs2,u32 rs1,u32 f3,u32 rd,u32 op){ return (f7<<25)|(rs2<<20)|(rs1<<15)|(f3<<12)|(rd<<7)|op; }
static u32 eB(s32 imm,u32 rs2,u32 rs1,u32 f3){ u32 i=imm; return ((i>>12&1)<<31)|((i>>5&0x3f)<<25)|(rs2<<20)|(rs1<<15)|(f3<<12)|((i>>1&0xf)<<8)|((i>>11&1)<<7)|0x63; }
static u32 eJ(s32 imm,u32 rd){ u32 i=imm; return ((i>>20&1)<<31)|((i>>1&0x3ff)<<21)|((i>>11&1)<<20)|((i>>12&0xff)<<12)|(rd<<7)|0x6f; }
static u32 expand(u16 i){
  u32 op=i&3, f3=i>>13, r1=8+((i>>7)&7), r2=8+((i>>2)&7), rd=(i>>7)&31, rs2=(i>>2)&31;
  s32 imm6 = SX(((i>>7)&0x20)|((i>>2)&0x1f),6); u32 sh=((i>>7)&0x20)|((i>>2)&0x1f);
  if(op==0){
    u32 o8=((i>>7)&0x38)|((i<<1)&0xc0), o4=((i>>7)&0x38)|((i>>4)&4)|((i<<1)&0x40);
    switch(f3){
      case 0: { u32 im=((i>>7)&0x30)|((i>>1)&0x3c0)|((i>>4)&4)|((i>>2)&8); if(!im) return 0; return eI(im,2,0,r2,0x13); }
      case 1: return eI(o8,r1,3,r2,0x07); case 2: return eI(o4,r1,2,r2,0x03); case 3: return eI(o8,r1,3,r2,0x03);
      case 5: return eS(o8,r2,r1,3,0x27); case 6: return eS(o4,r2,r1,2,0x23); case 7: return eS(o8,r2,r1,3,0x23);
    } return 0;
  }
  if(op==1){
    switch(f3){
      case 0: return eI(imm6,rd,0,rd,0x13);
      case 1: return eI(imm6,rd,0,rd,0x1b);
      case 2: return eI(imm6,0,0,rd,0x13);
      case 3: if(rd==2){ s32 im=SX(((i>>3)&0x200)|((i>>2)&0x10)|((i<<1)&0x40)|((i<<4)&0x180)|((i<<3)&0x20),10); return eI(im,2,0,2,0x13); }
              return ((u32)imm6<<12)|(rd<<7)|0x37;
      case 4: switch((i>>10)&3){
          case 0: return eI(sh,r1,5,r1,0x13);
          case 1: return eI(sh|0x400,r1,5,r1,0x13);
          case 2: return eI(imm6,r1,7,r1,0x13);
          default: if(!(i&0x1000)) switch((i>>5)&3){ case 0: return eR(0x20,r2,r1,0,r1,0x33); case 1: return eR(0,r2,r1,4,r1,0x33);
                                                     case 2: return eR(0,r2,r1,6,r1,0x33); default: return eR(0,r2,r1,7,r1,0x33); }
                   else switch((i>>5)&3){ case 0: return eR(0x20,r2,r1,0,r1,0x3b); case 1: return eR(0,r2,r1,0,r1,0x3b); default: return 0; } }
      case 5: { s32 o=SX(((i>>1)&0x800)|((i>>7)&0x10)|((i>>1)&0x300)|((i<<2)&0x400)|((i>>1)&0x40)|((i<<1)&0x80)|((i>>2)&0xe)|((i<<3)&0x20),12); return eJ(o,0); }
      default: { s32 o=SX(((i>>4)&0x100)|((i>>7)&0x18)|((i<<1)&0xc0)|((i>>2)&6)|((i<<3)&0x20),9); return eB(o,0,r1,f3==6?0:1); }
    }
  }
  switch(f3){
    case 0: return eI(sh,rd,1,rd,0x13);
    case 1: return eI(((i>>7)&0x20)|((i>>2)&0x18)|((i<<4)&0x1c0),2,3,rd,0x07);
    case 2: return eI(((i>>7)&0x20)|((i>>2)&0x1c)|((i<<4)&0xc0),2,2,rd,0x03);
    case 3: return eI(((i>>7)&0x20)|((i>>2)&0x18)|((i<<4)&0x1c0),2,3,rd,0x03);
    case 4: if(!(i&0x1000)){ if(!rs2) return eI(0,rd,0,0,0x67); return eR(0,rs2,0,0,rd,0x33); }
            if(!rs2){ if(!rd) return 0x00100073; return eI(0,rd,0,1,0x67); } return eR(0,rs2,rd,0,rd,0x33);
    case 5: return eS(((i>>7)&0x38)|((i>>1)&0x1c0),rs2,2,3,0x27);
    case 6: return eS(((i>>7)&0x3c)|((i>>1)&0xc0),rs2,2,2,0x23);
    default: return eS(((i>>7)&0x38)|((i>>1)&0x1c0),rs2,2,3,0x23);
  }
}
// ---------------------------------------------------------------- FP helpers
static inline float  getf(int r){ float v; u32 b=(u32)f[r]; if((f[r]>>32)!=0xffffffffu) b=0x7fc00000; memcpy(&v,&b,4); return v; }
static inline void   setf(int r,float v){ u32 b; memcpy(&b,&v,4); f[r]=0xffffffff00000000ULL|b; }
static inline double getd(int r){ double v; memcpy(&v,&f[r],8); return v; }
static inline void   setd(int r,double v){ memcpy(&f[r],&v,8); }
static u64 fclass_d(double v){ u64 b; memcpy(&b,&v,8); int s=b>>63; int e=(b>>52)&0x7ff; u64 m=b&0xfffffffffffffULL;
  if(e==0x7ff) return m? ((m>>51)?0x200:0x100) : (s?1:0x80);
  if(e==0) return m? (s?4:0x20) : (s?8:0x10); return s?2:0x40; }
static s64 f2i(double v,int sgn,int w){ if(v!=v) return sgn? (w==32?0x7fffffff:0x7fffffffffffffffLL) : (w==32?(s64)(s32)0xffffffff:-1);
  if(sgn){ if(w==32){ if(v>=2147483648.0) return 0x7fffffff; if(v<-2147483648.0) return (s32)0x80000000; return (s32)v; }
           if(v>=9223372036854775808.0) return 0x7fffffffffffffffLL; if(v<-9223372036854775808.0) return (s64)0x8000000000000000ULL; return (s64)v; }
  if(v<=-1.0) return 0; if(w==32){ if(v>=4294967296.0) return -1; return (s64)(s32)(u32)v; }
  if(v>=18446744073709551616.0) return -1; return (s64)(u64)v; }
static double rmode(double v,int rm){ switch(rm){ case 1: return v; case 2: return floor(v); case 3: return ceil(v); case 4: return round(v); default: return nearbyint(v);} }

static void illegal(u32 insn, const char*why){
  fprintf(stderr,"\n[emu] unimplemented instruction %08x at pc=%llx (%s) priv=%d icount=%llu\n",insn,(unsigned long long)pc,why,priv,(unsigned long long)icount);
  if(stop_illegal){ fprintf(stderr,"[emu] last pcs:"); for(int i=40;i>0;i--) fprintf(stderr," %llx",(unsigned long long)last_pcs[(lp-i)&63]); fprintf(stderr,"\n"); longjmp(done_jmp,1); }
  raise_trap(2,insn);
}
// ---------------------------------------------------------------- T-Head extensions (opcode 0x0b)
static void exec_thead(u32 in){
  u32 rd=(in>>7)&31, rs1=(in>>15)&31, rs2=(in>>20)&31, f3=(in>>12)&7, f7=in>>25, f5=in>>27, i2=(in>>25)&3;
  u64 r=0; int wr=1;
  if(f3==0){ if(f7<=2) return; illegal(in,"thead f3=0"); }               // cache / sync / tlb ops: no-ops here
  if(f3==1){
    u32 f6=in>>26, sh6=(in>>20)&63;
    if(f5==0) r = x[rs1] + (x[rs2]<<i2);                                   // addsl
    else if(f6==0x04) r = sh6? (x[rs1]>>sh6)|(x[rs1]<<(64-sh6)) : x[rs1];  // srri
    else if(f7==0x0a){ u32 v=x[rs1], s=rs2; r=(s64)(s32)(s? (v>>s)|(v<<(32-s)) : v); } // srriw
    else if(f5==0x04){ switch(i2){ case 0: r=x[rd]+x[rs1]*x[rs2]; break; case 1: r=x[rd]-x[rs1]*x[rs2]; break;
                                   case 2: r=(s64)(s32)(x[rd]+x[rs1]*x[rs2]); break; default: r=(s64)(s32)(x[rd]-x[rs1]*x[rs2]); } }
    else if(f5==0x05){ s64 p=(s64)(s16)x[rs1]*(s64)(s16)x[rs2]; r=(s64)(s32)(i2==0? x[rd]+p : x[rd]-p); }
    else if(f5==0x08){ if(i2==0){ if(x[rs2]==0) r=x[rs1]; else wr=0; } else if(i2==1){ if(x[rs2]!=0) r=x[rs1]; else wr=0; } else illegal(in,"thead mv"); }
    else if(f6==0x22) r = (x[rs1]>>sh6)&1;                                 // tst
    else if(f7==0x40 && rs2==0){ for(int i=0;i<8;i++) if(!((x[rs1]>>(8*i))&0xff)) r|=0xffULL<<(8*i); }      // tstnbz
    else if(f7==0x41 && rs2==0) r=__builtin_bswap64(x[rs1]);               // rev
    else if(f7==0x42 && rs2==0) r= ~x[rs1]? __builtin_clzll(~x[rs1]) : 64; // ff0
    else if(f7==0x43 && rs2==0) r= x[rs1]? __builtin_clzll(x[rs1]) : 64;   // ff1
    else if(f7==0x48 && rs2==0) r=(s64)(s32)__builtin_bswap32((u32)x[rs1]);// revw
    else illegal(in,"thead f3=1");
  } else if(f3==2||f3==3){
    u32 msb=in>>26, lsb=(in>>20)&63; if(msb<lsb){ r=0; } else { u32 w=msb-lsb+1; u64 v=x[rs1]>>lsb; if(w<64){ v&=(1ULL<<w)-1; if(f3==2) v=SX(v,w);} r=v; }
  } else if(f3==4||f3==5){
    static const int szt[8]={1,2,4,8,1,2,4,4}; int kind=f5&3, grp=f5>>2;
    if(f5>=28){                                                           // load/store pair
      int sz=(f5==31)?8:4; u64 a=x[rs1]+((u64)i2<<(sz==8?4:3));
      if(f3==4){ u64 a0=vread(a,sz), a1=vread(a+sz,sz);
        if(sz==4){ if(f5==30){a0=(u32)a0;a1=(u32)a1;} else {a0=(s64)(s32)a0;a1=(s64)(s32)a1;} }
        if(rd) x[rd]=a0; if(rs2) x[rs2]=a1; }
      else { vwrite(a,x[rd],sz); vwrite(a+sz,x[rs2],sz); }
      return;
    }
    int sz=szt[grp&7]; int uns=grp>=4; u64 a; s64 imm=SX(rs2,5);
    if(f3==5 && grp>=4) illegal(in,"thead store");
    if(kind==0) a=x[rs1]+(x[rs2]<<i2); else if(kind==2) a=x[rs1]+((u64)(u32)x[rs2]<<i2);
    else if(kind==1){ a=x[rs1]+((u64)imm<<i2); } else a=x[rs1];
    if(f3==4){ u64 v=vread(a,sz); if(!uns){ if(sz==1)v=(s64)(int8_t)v; else if(sz==2)v=(s64)(s16)v; else if(sz==4)v=(s64)(s32)v; }
      if(kind==1) x[rs1]=a; else if(kind==3) x[rs1]=a+((u64)imm<<i2);
      if(rd) x[rd]=v; }
    else { vwrite(a,x[rd],sz); if(kind==1) x[rs1]=a; else if(kind==3) x[rs1]=a+((u64)imm<<i2); }
    return;
  } else {                                                                // f3 6/7: FP indexed load/store
    int kind=f5&3, grp=f5>>2; if(grp!=2&&grp!=3) illegal(in,"thead fmem"); int sz=grp==2?4:8;
    u64 a = kind==0? x[rs1]+(x[rs2]<<i2) : kind==2? x[rs1]+((u64)(u32)x[rs2]<<i2) : (illegal(in,"thead fmem kind"),0);
    if(f3==6){ u64 v=vread(a,sz); f[rd]= sz==4? 0xffffffff00000000ULL|v : v; } else vwrite(a,f[rd],sz);
    return;
  }
  if(wr && rd) x[rd]=r;
}
// ---------------------------------------------------------------- main interpreter
static void step(void){
  u32 in; int len=4; u16 lo; u32 po=pc&0xfff;
  if((pc>>12)!=fpc_vpn){ u64 pa=translate(pc,ACC_X); if(pa-RAM_BASE<RAM_SIZE){ fpc_vpn=pc>>12; fpc_host=ram+((pa&~0xfffULL)-RAM_BASE); } else { fpc_vpn=~0ULL; raise_trap(1,pc); } }
  memcpy(&lo,fpc_host+po,2);
  if((lo&3)!=3){ in=expand(lo); len=2; if(!in) illegal(lo,"rvc"); }
  else if(po==0xffe) in = lo | ((u32)phys_rd(translate(pc+2,ACC_X),2)<<16);
  else memcpy(&in,fpc_host+po,4);
  last_pcs[lp++&63]=pc;
  if(trace_left>0){ trace_left--; fprintf(stderr,"T %llx: %08x (len %d) a0=%llx a1=%llx a2=%llx a3=%llx a4=%llx a5=%llx s0=%llx s1=%llx ra=%llx\n",(unsigned long long)pc,in,len,
     (unsigned long long)x[10],(unsigned long long)x[11],(unsigned long long)x[12],(unsigned long long)x[13],(unsigned long long)x[14],(unsigned long long)x[15],(unsigned long long)x[8],(unsigned long long)x[9],(unsigned long long)x[1]); }
  u32 op=in&0x7f, rd=(in>>7)&31, f3=(in>>12)&7, rs1=(in>>15)&31, rs2=(in>>20)&31, f7=in>>25;
  s64 immI=(s32)in>>20, immS=((s64)((s32)in>>25)<<5)|(s64)rd;
  u64 npc=pc+len, a=x[rs1], b=x[rs2], r=0; int wr=0;
  switch(op){
  case 0x37: r=(s64)(s32)(in&0xfffff000); wr=1; break;
  case 0x17: r=pc+(s64)(s32)(in&0xfffff000); wr=1; break;
  case 0x6f: { s64 o=SX(((in>>31)<<20)|(((in>>12)&0xff)<<12)|(((in>>20)&1)<<11)|(((in>>21)&0x3ff)<<1),21); r=npc; wr=1; npc=pc+o; } break;
  case 0x67: r=npc; wr=1; npc=(a+immI)&~1ULL; break;
  case 0x63: { s64 o=SX(((in>>31)<<12)|(((in>>7)&1)<<11)|(((in>>25)&0x3f)<<5)|(((in>>8)&0xf)<<1),13); int t;
      switch(f3){ case 0:t=a==b;break; case 1:t=a!=b;break; case 4:t=(s64)a<(s64)b;break; case 5:t=(s64)a>=(s64)b;break; case 6:t=a<b;break; case 7:t=a>=b;break; default: t=0; illegal(in,"branch"); }
      if(t) npc=pc+o; } break;
  case 0x03: { u64 ad=a+immI; wr=1; switch(f3){ case 0:r=(s64)(int8_t)vread(ad,1);break; case 1:r=(s64)(s16)vread(ad,2);break; case 2:r=(s64)(s32)vread(ad,4);break;
      case 3:r=vread(ad,8);break; case 4:r=vread(ad,1);break; case 5:r=vread(ad,2);break; case 6:r=vread(ad,4);break; default: illegal(in,"load"); } } break;
  case 0x23: { u64 ad=a+immS; if(f3>3) illegal(in,"store"); vwrite(ad,b,1<<f3); } break;
  case 0x13: wr=1; switch(f3){ case 0:r=a+immI;break; case 1:r=a<<(in>>20&63);break; case 2:r=(s64)a<immI;break; case 3:r=a<(u64)immI;break; case 4:r=a^immI;break;
      case 5:r=(in>>30&1)?(u64)((s64)a>>(in>>20&63)):a>>(in>>20&63);break; case 6:r=a|immI;break; default:r=a&immI; } break;
  case 0x1b: wr=1; switch(f3){ case 0:r=(s64)(s32)(a+immI);break; case 1:r=(s64)(s32)((u32)a<<rs2);break;
      case 5:r=(in>>30&1)?(s64)((s32)a>>rs2):(s64)(s32)((u32)a>>rs2);break; default: illegal(in,"op-imm-32"); } break;
  case 0x33: wr=1; if(f7==1){ switch(f3){ case 0:r=a*b;break; case 1:r=(u64)(((s128)(s64)a*(s128)(s64)b)>>64);break; case 2:r=(u64)(((s128)(s64)a*(u128)b)>>64);break;
        case 3:r=(u64)(((u128)a*(u128)b)>>64);break; case 4:r= b==0?~0ULL: ((s64)a==INT64_MIN&&(s64)b==-1)?a:(u64)((s64)a/(s64)b);break; case 5:r=b?a/b:~0ULL;break;
        case 6:r= b==0?a: ((s64)a==INT64_MIN&&(s64)b==-1)?0:(u64)((s64)a%(s64)b);break; default:r=b?a%b:a; } }
      else switch(f3){ case 0:r=f7==0x20?a-b:a+b;break; case 1:r=a<<(b&63);break; case 2:r=(s64)a<(s64)b;break; case 3:r=a<b;break; case 4:r=a^b;break;
        case 5:r=f7==0x20?(u64)((s64)a>>(b&63)):a>>(b&63);break; case 6:r=a|b;break; default:r=a&b; } break;
  case 0x3b: wr=1; { s32 aw=a,bw=b; if(f7==1){ switch(f3){ case 0:r=(s64)(s32)(aw*bw);break; case 4:r= bw==0?~0ULL:(aw==INT32_MIN&&bw==-1)?(s64)aw:(s64)(aw/bw);break;
        case 5:r=(u32)bw?(s64)(s32)((u32)aw/(u32)bw):~0ULL;break; case 6:r= bw==0?(s64)aw:(aw==INT32_MIN&&bw==-1)?0:(s64)(aw%bw);break;
        case 7:r=(u32)bw?(s64)(s32)((u32)aw%(u32)bw):(s64)aw;break; default: illegal(in,"mulw"); } }
      else switch(f3){ case 0:r=(s64)(s32)(f7==0x20?(u32)aw-(u32)bw:(u32)aw+(u32)bw);break; case 1:r=(s64)(s32)((u32)aw<<(bw&31));break;
        case 5:r=f7==0x20?(s64)(aw>>(bw&31)):(s64)(s32)((u32)aw>>(bw&31));break; default: illegal(in,"op-32"); } } break;
  case 0x0f: break;                                                       // fence
  case 0x0b: exec_thead(in); break;
  case 0x2f: { int sz=f3==2?4:8; u32 f5=in>>27; if(f3!=2&&f3!=3) illegal(in,"amo size");
      if(f5==2){ r=sz==4?(s64)(s32)vread(a,4):vread(a,8); resv=a; wr=1; }
      else if(f5==3){ if(resv==a){ vwrite(a,b,sz); r=0; } else r=1; resv=~0ULL; wr=1; }
      else { u64 o=sz==4?(u64)(s64)(s32)vread(a,4):vread(a,8), n; u64 bb=sz==4?(u64)(s64)(s32)b:b;
        switch(f5){ case 1:n=bb;break; case 0:n=o+bb;break; case 4:n=o^bb;break; case 12:n=o&bb;break; case 8:n=o|bb;break;
          case 16:n=(s64)o<(s64)bb?o:bb;break; case 20:n=(s64)o>(s64)bb?o:bb;break;
          case 24:n=(sz==4?(u32)o<(u32)bb:o<bb)?o:bb;break; case 28:n=(sz==4?(u32)o>(u32)bb:o>bb)?o:bb;break; default:n=0; illegal(in,"amo"); }
        vwrite(a,n,sz); r=o; wr=1; } } break;
  case 0x07: { u64 ad=a+immI; if(f3==2) f[rd]=0xffffffff00000000ULL|vread(ad,4); else if(f3==3) f[rd]=vread(ad,8); else illegal(in,"fp load (vector?)"); } break;
  case 0x27: { u64 ad=a+immS; if(f3==2) vwrite(ad,(u32)f[rs2],4); else if(f3==3) vwrite(ad,f[rs2],8); else illegal(in,"fp store (vector?)"); } break;
  case 0x43: case 0x47: case 0x4b: case 0x4f: { u32 rs3=in>>27; int dbl=(in>>25)&3;
      if(dbl==1){ double p=getd(rs1)*getd(rs2), c=getd(rs3); setd(rd, op==0x43?p+c: op==0x47?p-c: op==0x4b?-p+c:-p-c); }
      else { float p=getf(rs1)*getf(rs2), c=getf(rs3); setf(rd, op==0x43?p+c: op==0x47?p-c: op==0x4b?-p+c:-p-c); } } break;
  case 0x53: { int d=f7&1; u32 fn=f7>>2; int rm=f3;
      switch(fn){
        case 0: d?setd(rd,getd(rs1)+getd(rs2)):setf(rd,getf(rs1)+getf(rs2)); break;
        case 1: d?setd(rd,getd(rs1)-getd(rs2)):setf(rd,getf(rs1)-getf(rs2)); break;
        case 2: d?setd(rd,getd(rs1)*getd(rs2)):setf(rd,getf(rs1)*getf(rs2)); break;
        case 3: d?setd(rd,getd(rs1)/getd(rs2)):setf(rd,getf(rs1)/getf(rs2)); break;
        case 11: d?setd(rd,sqrt(getd(rs1))):setf(rd,sqrtf(getf(rs1))); break;
        case 4: if(d){ u64 s=f[rs2]>>63, v=f[rs1]&~(1ULL<<63); f[rd]= v | ((f3==0?s: f3==1?!s: (f[rs1]>>63)^s)<<63); }
                else { u32 A=(u32)f[rs1],B=(u32)f[rs2]; u32 s=B>>31; if((f[rs1]>>32)!=0xffffffffu) A=0x7fc00000;
                       f[rd]=0xffffffff00000000ULL|(A&0x7fffffff)|((f3==0?s: f3==1?!s:(A>>31)^s)<<31); } break;
        case 5: if(d){ double A=getd(rs1),B=getd(rs2); setd(rd, A!=A?B: B!=B?A: f3==0?fmin(A,B):fmax(A,B)); }
                else { float A=getf(rs1),B=getf(rs2); setf(rd, A!=A?B: B!=B?A: f3==0?fminf(A,B):fmaxf(A,B)); } break;
        case 8: if(d) setd(rd,(double)getf(rs1)); else setf(rd,(float)getd(rs1)); break;
        case 20: { double A=d?getd(rs1):getf(rs1), B=d?getd(rs2):getf(rs2); r= f3==2?A==B: f3==1?A<B:A<=B; wr=1; } break;
        case 24: { double v=rmode(d?getd(rs1):(double)getf(rs1),rm); r=f2i(v,!(rs2&1),(rs2&2)?64:32); wr=1; } break;
        case 26: { double v = rs2==0?(double)(s32)a: rs2==1?(double)(u32)a: rs2==2?(double)(s64)a:(double)a; if(d) setd(rd,v);
                   else setf(rd, rs2==2?(float)(s64)a: rs2==3?(float)a:(float)v); } break;
        case 28: if(f3==0){ r= d? f[rs1] : (u64)(s64)(s32)(u32)f[rs1]; } else r=fclass_d(d?getd(rs1):(double)getf(rs1)); wr=1; break;
        case 30: f[rd]= d? a : 0xffffffff00000000ULL|(u32)a; break;
        default: illegal(in,"fp op");
      } csr[MSTATUS]|=0x6000; } break;
  case 0x73: {
      if(f3==0){
        if(in==0x00000073) raise_trap(8+priv,0);
        else if(in==0x00100073) raise_trap(3,pc);
        else if(in==0x30200073){ u64 s=csr[MSTATUS]; int pp=(s>>11)&3; s=(s&~8ULL)|((s>>7&1)<<3); s|=0x80; s&=~0x1800ULL; if(pp!=3) s&=~(1ULL<<17);
                                 csr[MSTATUS]=s; priv=pp; npc=csr[MEPC]; fpc_vpn=~0ULL; }
        else if(in==0x10200073){ u64 s=csr[MSTATUS]; int pp=(s>>8)&1; s=(s&~2ULL)|((s>>5&1)<<1); s|=0x20; s&=~0x100ULL; s&=~(1ULL<<17);
                                 csr[MSTATUS]=s; priv=pp; npc=csr[SEPC]; fpc_vpn=~0ULL; }
        else if(in==0x10500073){ u64 t = mtimecmp<stimecmp?mtimecmp:stimecmp;                                      // wfi
          if(srv>=0){ if(!(csr[MIP]&csr[MIE])){ u64 stp=(t!=~0ULL&&t>mtime)?t-mtime:24000; if(stp>24000) stp=24000; mtime+=stp; live_tick(); } }
          else if(t!=~0ULL && t>mtime) mtime=t; else mtime+=1000; }
        else if(f7==0x09) tlb_flush();                                    // sfence.vma
        else illegal(in,"system");
      } else {
        u32 n=in>>20; u64 old=csr_read(n), src=(f3&4)?rs1:a; int w=1;
        switch(f3&3){ case 1: break; case 2: w=rs1!=0; src=old|src; break; case 3: w=rs1!=0; src=old&~src; break; }
        if(w) csr_write(n,src);
        r=old; wr=1;
        if(verbose && n>=0x5c0 && n<0xa00 && n!=0x7c0) fprintf(stderr,"[csr %03x %s %llx pc=%llx]\n",n,w?"<=":"rd",(unsigned long long)src,(unsigned long long)pc);
      } } break;
  default: illegal(in,"opcode");
  }
  if(wr && rd) x[rd]=r;
  pc=npc;
}
int main(int argc,char**argv){
  if(argc<2){ fprintf(stderr,"usage: rvemu melis.bin <max_insn|0> cfg.bin@43000200 -f<flash dump> [-p<port> live view] [-a] [-o<screenshot.bmp>]\n"); return 1; }
  ram=calloc(RAM_SIZE,1); gt_init(); for(int p=0;p<4;p++) tw[p].stat=0xf8;  flash=malloc(16<<20); memset(flash,0xff,16<<20);
  FILE*fp=fopen(argv[1],"rb"); if(!fp){perror("open");return 1;} size_t n=fread(ram,1,RAM_SIZE,fp); fclose(fp);
  for(int i=2;i<argc;i++){ char*at;
    if(!strcmp(argv[i],"-v")) verbose=1;
    else if(!strncmp(argv[i],"-t",2)){ trace_at=strtoull(argv[i]+2,0,0); }
    else if(!strncmp(argv[i],"-f",2)){ FILE*g=fopen(argv[i]+2,"rb"); if(!g){perror("flash");return 1;} fread(flash,1,flash_size,g); fclose(g); }
    else if(!strncmp(argv[i],"-d",2)){ dumpfile=argv[i]+2; }
    else if(!strcmp(argv[i],"-g0")){ gpio_high=0; }
    else if(!strncmp(argv[i],"-o",2)){ shotfile=argv[i]+2; }
    else if(!strcmp(argv[i],"-a")){ bind_all=1; }
    else if(!strncmp(argv[i],"-p",2)){ srv_start(atoi(argv[i]+2)); max_insn=~0ULL; }
    else if(!strncmp(argv[i],"-m",2)){ tmap_mode=atoi(argv[i]+2); }
    else if(!strncmp(argv[i],"-s",2)){ dumps[ndump++]=strtoull(argv[i]+2,0,16); }
    else if(!strncmp(argv[i],"-n",2)){ trace_n=strtol(argv[i]+2,0,0); }
    else if((at=strchr(argv[i],'@'))){ *at=0; u64 ad=strtoull(at+1,0,16); FILE*g=fopen(argv[i],"rb"); if(!g){perror(argv[i]);return 1;}
        size_t m=fread(ram+(ad-RAM_BASE),1,RAM_SIZE-(ad-RAM_BASE),g); fclose(g); fprintf(stderr,"[emu] loaded %s (%zu bytes) at %llx\n",argv[i],m,(unsigned long long)ad); }
    else max_insn=strtoull(argv[i],0,0); }
  fprintf(stderr,"[emu] loaded %zu bytes at %llx, starting in M-mode\n",n,(unsigned long long)RAM_BASE);
  pc=RAM_BASE; csr[MSTATUS]=0; u64 same=0, lastpc=0; int traps=0; u64 lasttrap_ic=0;
  if(setjmp(done_jmp)) goto done;
  for(;;){
    if(setjmp(trap_jmp)){
      if(verbose||trap_cause==2) fprintf(stderr,"[emu] trap cause=%llu tval=%llx pc=%llx priv=%d ic=%llu a7=%llx a0=%llx\n",(unsigned long long)trap_cause,(unsigned long long)trap_tval,(unsigned long long)pc,priv,(unsigned long long)icount,(unsigned long long)x[17],(unsigned long long)x[10]);
      if(icount-lasttrap_ic<8){ if(++traps>20){ fprintf(stderr,"[emu] trap storm, stopping\n"); break; } } else traps=0; lasttrap_ic=icount;
      take_trap(trap_cause,trap_tval,pc);
    }
    while(icount<max_insn){
      if((icount&0xff)==0){ mtime+=96; lcd_tick(); if((icount&0xffff)==0) live_tick(); check_irq(); }
      if(icount==trace_at) trace_left=trace_n;
      u64 before=pc; step(); icount++; x[0]=0;
      if(pc==before){ if(++same>3 && !(csr[MIP]&csr[MIE]) && mtimecmp==~0ULL && stimecmp==~0ULL){ fprintf(stderr,"\n[emu] CPU parked in a jump-to-self loop\n"); goto done; }
                      if(same>2000000){ fprintf(stderr,"\n[emu] stuck at one pc for 2M steps\n"); goto done; } } else same=0;
      (void)lastpc;
    }
    break;
  }
done:
  fprintf(stderr,"\n[emu] stopped: icount=%llu pc=%llx priv=%d mtime=%llu satp=%llx\n",(unsigned long long)icount,(unsigned long long)pc,priv,(unsigned long long)mtime,(unsigned long long)csr[SATP]);
  fprintf(stderr,"[emu] ra=%llx sp=%llx a0=%llx a1=%llx a7=%llx mcause=%llx mepc=%llx mtval=%llx scause=%llx sepc=%llx stval=%llx\n",
    (unsigned long long)x[1],(unsigned long long)x[2],(unsigned long long)x[10],(unsigned long long)x[11],(unsigned long long)x[17],
    (unsigned long long)csr[MCAUSE],(unsigned long long)csr[MEPC],(unsigned long long)csr[MTVAL],(unsigned long long)csr[SCAUSE],(unsigned long long)csr[SEPC],(unsigned long long)csr[STVAL]);
  fprintf(stderr,"[emu] mstatus=%llx mie=%llx mip=%llx mideleg=%llx medeleg=%llx stvec=%llx mtimecmp=%llx stimecmp=%llx sxstatus=%llx mxstatus=%llx\n",(unsigned long long)csr[MSTATUS],(unsigned long long)csr[MIE],(unsigned long long)csr[MIP],(unsigned long long)csr[MIDELEG],(unsigned long long)csr[MEDELEG],(unsigned long long)csr[STVEC],(unsigned long long)mtimecmp,(unsigned long long)stimecmp,(unsigned long long)csr[0x5c0],(unsigned long long)csr[0x7c0]);
  for(int i=0;i<ndump;i++){ fprintf(stderr,"[mem %llx] ",(unsigned long long)dumps[i]); u64 o=dumps[i]-RAM_BASE; for(int k=0;k<300 && o+k<RAM_SIZE;k++){ u8 c=ram[o+k]; fputc(c>=32&&c<127?c:(c==10?'|':'.'),stderr);} fputc('\n',stderr); }
  if(verbose) for(int i=0;i<64;i++) if(mb_reads[i]) fprintf(stderr,"[ram MB %02d] reads=%llu first addr=%llx pc=%llx ic=%llu\n",i,(unsigned long long)mb_reads[i],(unsigned long long)mb_first_addr[i],(unsigned long long)mb_first_pc[i],(unsigned long long)mb_first_ic[i]);
  fprintf(stderr,"[emu] spi: gcr=%x tcr=%x ier=%x isr=%x fcr=%x mbc=%u mtc=%u bcc=%x done=%u active=%d rxn=%d txn=%d\n",spi_gcr,spi_tcr,spi_ier,spi_isr|spi_dyn(),spi_fcr,spi_mbc,spi_mtc,spi_bcc,spi_done,spi_active,spi_rxn,spi_txn);
  if(ui_fb && ui_fb>=RAM_BASE && ui_fb+1280*480*3<=RAM_BASE+RAM_SIZE){
    FILE*g=fopen(shotfile,"wb"); u32 sz=1280*480*3; u8 h[54]={'B','M'}; u32 v;
    v=54+sz; memcpy(h+2,&v,4); v=54; memcpy(h+10,&v,4); v=40; memcpy(h+14,&v,4); v=1280; memcpy(h+18,&v,4); v=480; memcpy(h+22,&v,4);
    h[26]=1; h[28]=24; memcpy(h+34,&sz,4); fwrite(h,1,54,g);
    for(int y=479;y>=0;y--) fwrite(ram+(ui_fb-RAM_BASE)+y*3840,1,3840,g); fclose(g);
    fprintf(stderr,"[emu] UI frame buffer at %08x saved to %s\n",ui_fb,shotfile);
  } else fprintf(stderr,"[emu] no UI frame buffer seen yet\n");
  fprintf(stderr,"[emu] g2d rotate jobs: %llu\n",(unsigned long long)g2d_jobs);
  fprintf(stderr,"[emu] lcd vblank irqs raised: %llu\n",(unsigned long long)vb_count);
  fprintf(stderr,"[emu] dma: %llu transfers, %llu bytes\n",(unsigned long long)dma_xfers,(unsigned long long)dma_bytes);
  fprintf(stderr,"[emu] flash: %llu bytes read, %llu written, %llu erases; commands seen:",(unsigned long long)fl_reads,(unsigned long long)fl_writes,(unsigned long long)fl_erases);
  for(int i=0;i<256;i++) if(fl_cmds_seen[i]) fprintf(stderr," %02x",i); fprintf(stderr,"\n");
  if(dumpfile){ FILE*g=fopen(dumpfile,"wb"); fwrite(ram,1,RAM_SIZE,g); fclose(g); g=fopen("mmio.txt","w"); for(int i=0;i<npg;i++){ for(int k=0;k<1024;k++) if(pg[i].data[k]) fprintf(g,"%08llx %08x\n",(unsigned long long)(pg[i].page<<12)+k*4,pg[i].data[k]); } fclose(g); }
  fprintf(stderr,"[emu] hardware register pages touched (addr reads writes):\n");
  for(int i=0;i<npg;i++) fprintf(stderr,"   %08llx %llu %llu\n",(unsigned long long)pg[i].page<<12,(unsigned long long)pg[i].rd,(unsigned long long)pg[i].wr);
  return 0;
}
