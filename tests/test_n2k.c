#include "n2k.h"
#include "n2k_storage.h"
#include "n2k_m24c04.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned checks;
#define CHECK(x) do { ++checks; if(!(x)) { fprintf(stderr,"FAIL %s:%d: %s\n",__FILE__,__LINE__,#x); exit(1); } } while(0)
typedef struct { n2k_frame frames[2048]; unsigned count, outputs, attempts; bool blocked, reject, cancel_blocked; } wire;
static bool cancel_tx(void *ctx) { return !((wire *)ctx)->cancel_blocked; }
static bool send_frame(void *ctx, const n2k_frame *f) {
    wire *w=ctx; ++w->attempts; if(w->blocked) return false;
    CHECK(w->count<2048); w->frames[w->count++]=*f; return true;
}
static bool output(void *ctx, uint8_t ch, bool on, uint8_t duty) {
    wire *w=ctx; (void)ch; (void)on; (void)duty; ++w->outputs; return !w->reject;
}
static n2k_identity identity(uint32_t unique) {
    n2k_identity i={0}; i.unique_number=unique; i.manufacturer=2042; i.product_code=1;
    i.device_class=30; i.device_function=140; i.industry=4; i.channels=3;
    i.dimmable_mask=7; i.heartbeat_ms=1000; i.report_ms=4000;
    memcpy(i.model,"Test dimmer",12); memcpy(i.serial,"test-1",7); return i;
}
static n2k_settings defaults(void) {
    n2k_settings s={0}; s.address=14; memcpy(s.description1,"Dimmer",7); return s;
}
static void init(n2k_node *n, wire *w, uint32_t unique) {
    memset(w,0,sizeof *w); n2k_identity i=identity(unique); n2k_settings s=defaults();
    n2k_callbacks cb={w,send_frame,output,NULL,cancel_tx}; CHECK(n2k_init(n,&i,&s,&cb,0));
}
static void ready(n2k_node *n) { n2k_poll(n,0); n2k_poll(n,250); CHECK(n->state==N2K_READY); }
static void little(uint8_t *p, uint64_t value, unsigned count) {
    for(unsigned i=0;i<count;i++) p[i]=(uint8_t)(value>>(8*i));
}
static void single(n2k_node *n, uint32_t pgn, uint8_t src, uint8_t dst,
                   const uint8_t *p, uint8_t len, uint32_t now) {
    n2k_frame f={0}; f.id=n2k_can_id(pgn,6,src,dst); f.dlc=len; memcpy(f.data,p,len); n2k_receive(n,&f,now);
}
static void fp(n2k_node *n, uint32_t pgn, uint8_t src, uint8_t dst,
               const uint8_t *p, unsigned len, uint8_t sequence, uint32_t now) {
    unsigned used=0, idx=0;
    do {
        n2k_frame f={0}; f.id=n2k_can_id(pgn,3,src,dst); f.dlc=8; memset(f.data,255,8);
        f.data[0]=(uint8_t)((sequence<<5)|idx); unsigned begin=idx ? 1 : 2;
        if(!idx) f.data[1]=(uint8_t)len;
        unsigned take=len-used; if(take>8-begin) take=8-begin;
        memcpy(f.data+begin,p+used,take); used+=take; ++idx; n2k_receive(n,&f,now);
    } while(used<len);
}
static void commanded(n2k_node *n, uint64_t name, uint8_t address, uint32_t now) {
    uint8_t cm[8]={32,9,0,2,255,0,0,0}, dt[8]={1}, tail[8]={2};
    little(cm+5,N2K_PGN_COMMANDED_ADDRESS,3); little(dt+1,name,7);
    tail[1]=(uint8_t)(name>>56); tail[2]=address;
    single(n,N2K_PGN_TP_CM,100,255,cm,8,now);
    single(n,N2K_PGN_TP_DT,100,255,dt,8,now+50);
    single(n,N2K_PGN_TP_DT,100,255,tail,8,now+100);
}
static void test_claim(void) {
    n2k_node n; wire w; init(&n,&w,20);
    w.blocked=true; n2k_poll(&n,0); n2k_poll(&n,1000); CHECK(n.state==N2K_CLAIM_PENDING);
    w.blocked=false; n2k_poll(&n,1001); n2k_poll(&n,1250); CHECK(n.state==N2K_CLAIM_WAIT);
    n2k_poll(&n,1251); CHECK(n.state==N2K_READY && n.settings_dirty);
    n2k_settings_saved(&n,n.revision); CHECK(!n.settings_dirty);
    uint8_t name[8]; little(name,n.name-1,8);
    single(&n,N2K_PGN_CLAIM,14,255,name,8,1300);
    CHECK(n.address==15 && n.settings.address==14 && n.state==N2K_CLAIM_PENDING);
    n2k_poll(&n,1300); n2k_poll(&n,1550); CHECK(n.settings.address==15 && n.settings_dirty);
    uint32_t old_revision=n.revision; commanded(&n,n.name,33,1600);
    CHECK(n.address==33 && n.settings.address==15); n2k_poll(&n,1700); n2k_poll(&n,1950);
    CHECK(n.settings.address==33); n2k_settings_saved(&n,old_revision); CHECK(n.settings_dirty);
    commanded(&n,n.name,254,2000); CHECK(n.address==33);
    commanded(&n,n.name+1,40,2200); CHECK(n.address==33);
    uint8_t request[3]; little(request,N2K_PGN_CLAIM,3); unsigned before=w.count;
    single(&n,N2K_PGN_REQUEST,90,255,request,3,2400); n2k_poll(&n,2400);
    CHECK(w.count>before); CHECK((w.frames[before].id&255)==33);
    little(name,n.name,8); single(&n,N2K_PGN_CLAIM,44,255,name,8,2500);
    CHECK(n.state==N2K_DUPLICATE_NAME && n.address==254);
    init(&n,&w,20); n2k_poll(&n,UINT32_MAX-100); n2k_poll(&n,149); CHECK(n.state==N2K_READY);
    /* Winning a contention only re-announces: stay READY, keep queued frames. */
    init(&n,&w,20); ready(&n); w.blocked=true; uint8_t hb[3]; little(hb,N2K_PGN_HEARTBEAT,3);
    single(&n,N2K_PGN_REQUEST,90,14,hb,3,300); uint16_t queued=n.tx_count; CHECK(queued>0);
    little(name,n.name+1,8); single(&n,N2K_PGN_CLAIM,14,255,name,8,301);
    CHECK(n.state==N2K_READY && n.address==14 && n.tx_count==queued && !n.claim_sent && !n.cancel_pending);
    w.blocked=false; w.count=0; n2k_poll(&n,302);
    CHECK(w.count==1u+queued && n2k_can_id(N2K_PGN_CLAIM,6,14,255)==w.frames[0].id && n.tx_count==0);
    /* A transport restart forgets learned occupants. */
    CHECK(n.occupied[14/8]&(1u<<(14%8))); n2k_restart_claim(&n); CHECK(!n.occupied[14/8]);
    init(&n,&w,20); memset(n.occupied,255,sizeof n.occupied); little(name,n.name-1,8);
    single(&n,N2K_PGN_CLAIM,14,255,name,8,0); CHECK(n.state==N2K_CANNOT_CLAIM);
    n2k_poll(&n,0); CHECK((w.frames[0].id&255)==254);
    init(&n,&w,20); ready(&n); w.count=0; w.cancel_blocked=true;
    CHECK(n2k_set_address(&n,30)); n2k_poll(&n,300); n2k_poll(&n,1000);
    CHECK(n.state==N2K_CLAIM_PENDING && w.count==0);
    w.cancel_blocked=false; n2k_poll(&n,1001); n2k_poll(&n,1250); CHECK(n.state==N2K_CLAIM_WAIT);
    n2k_poll(&n,1251); CHECK(n.state==N2K_READY && n.settings.address==30);
}
static void test_requests(void) {
    n2k_node n; wire w; init(&n,&w,1); ready(&n); w.count=0;
    uint8_t request[3]; little(request,N2K_PGN_PRODUCT,3);
    single(&n,N2K_PGN_REQUEST,90,14,request,3,300); n2k_poll(&n,300);
    CHECK(w.count==20 && w.frames[0].data[1]==134);
    { /* fixed text fields: text, then 0xFF up to 32 bytes (no NUL padding) */
        uint8_t p[140]; size_t k=0; for(int f=0;f<20;f++) for(int b=(f?1:2);b<8;b++) p[k++]=w.frames[f].data[b];
        for(int field=0;field<4;field++) { const uint8_t *t=p+4+32*field;
            for(size_t i=0;i<32;i++) CHECK(t[i]!=0); }
        CHECK(p[4+31]==0xFF); CHECK(p[132]==255 && p[133]==255); }
    /* A request padded to 8 bytes is answered as well; shorter than 3 bytes is malformed. */
    uint8_t padded[8]; memset(padded,255,8); little(padded,N2K_PGN_PRODUCT,3); w.count=0;
    single(&n,N2K_PGN_REQUEST,90,14,padded,8,302); n2k_poll(&n,302); CHECK(w.count==20);
    uint32_t bad=n.stats.malformed; single(&n,N2K_PGN_REQUEST,90,14,padded,2,303); CHECK(n.stats.malformed==bad+1);
    w.count=0;
    n2k_message decoded; n2k_decode_id(w.frames[0].id,&decoded); CHECK(decoded.pgn==N2K_PGN_PRODUCT);
    w.count=0; little(request,12345,3);
    single(&n,N2K_PGN_REQUEST,90,255,request,3,310); n2k_poll(&n,310); CHECK(w.count==0);
    single(&n,N2K_PGN_REQUEST,90,14,request,3,320); n2k_poll(&n,320); CHECK(w.count==1);
    n2k_decode_id(w.frames[0].id,&decoded); CHECK(decoded.pgn==N2K_PGN_ACK && decoded.dst==90);
    CHECK(w.frames[0].data[0]==1 && w.frames[0].data[5]==(12345&255));
    w.count=0; n2k_poll(&n,1250); CHECK(w.count==1);
    n2k_decode_id(w.frames[0].id,&decoded); CHECK(decoded.pgn==N2K_PGN_HEARTBEAT);
    CHECK(w.frames[0].data[0]==100 && w.frames[0].data[1]==0);
}
static void test_multiple_nodes(void) {
    n2k_node a,b; wire wa,wb; init(&a,&wa,1); init(&b,&wb,2);
    unsigned ca=0,cb=0;
    for(uint32_t now=0;now<1000;now++) {
        n2k_poll(&a,now); n2k_poll(&b,now);
        while(ca<wa.count) n2k_receive(&b,&wa.frames[ca++],now);
        while(cb<wb.count) n2k_receive(&a,&wb.frames[cb++],now);
    }
    CHECK(a.state==N2K_READY && b.state==N2K_READY); CHECK(a.address==14 && b.address==15);
}
static void test_commands(void) {
    n2k_node n; wire w; init(&n,&w,1); ready(&n);
    uint8_t cmd[]={1,0x0C,0xF2,1,0xF8,3,2,1,3,2,6,55};
    fp(&n,N2K_PGN_GROUP,90,14,cmd,sizeof cmd,0,300);
    CHECK(n.on[1] && n.duty[1]==55 && w.outputs==1);
    cmd[11]=101; fp(&n,N2K_PGN_GROUP,90,14,cmd,sizeof cmd,1,310); CHECK(w.outputs==1);
    cmd[11]=60; fp(&n,N2K_PGN_GROUP,90,15,cmd,sizeof cmd,2,320); CHECK(w.outputs==1);
    fp(&n,N2K_PGN_GROUP,90,14,cmd,sizeof cmd-1,3,330); CHECK(w.outputs==1);
    w.reject=true; fp(&n,N2K_PGN_GROUP,90,14,cmd,sizeof cmd,4,340); CHECK(n.duty[1]==55);
    w.reject=false;
    n.identity.dimmable_mask=0; fp(&n,N2K_PGN_GROUP,90,14,cmd,sizeof cmd,5,350); CHECK(n.duty[1]==55);
    n.identity.dimmable_mask=7;
    uint8_t rename[]={1,0x16,0xF0,1,0xF8,1,1,6,1,'T','e','s','t'};
    fp(&n,N2K_PGN_GROUP,90,14,rename,sizeof rename,6,360); CHECK(!strcmp(n.settings.description1,"Test"));
    rename[7]=7; fp(&n,N2K_PGN_GROUP,90,14,rename,sizeof rename,7,370);
    CHECK(!strcmp(n.settings.description1,"Test"));
    uint8_t bank[8]; memset(bank,255,8); bank[0]=0; bank[1]=0xF1;
    single(&n,N2K_PGN_SWITCH_CONTROL,90,255,bank,8,400); CHECK(n.on[0] && !n.on[1]);
    n2k_settings next=n.settings; next.device_instance=8; CHECK(n2k_configure(&n,&next));
    CHECK(n.state==N2K_CLAIM_PENDING && ((n.name>>32)&255)==8);
}
static void test_transport(void) {
    n2k_node n; wire w; init(&n,&w,1); ready(&n);
    uint8_t cmd[]={1,0x0C,0xF2,1,0xF8,3,2,0,3,2,6,42};
    n2k_frame first={0}; first.id=n2k_can_id(N2K_PGN_GROUP,3,90,14); first.dlc=8;
    first.data[0]=0; first.data[1]=12; memcpy(first.data+2,cmd,6);
    n2k_receive(&n,&first,300);
    n2k_frame last=first; last.data[0]=1; memcpy(last.data+1,cmd+6,6);
    n2k_receive(&n,&last,1050); CHECK(w.outputs==0 && n.stats.rx_timeouts==1);
    n2k_receive(&n,&first,1100); last.data[0]=2; n2k_receive(&n,&last,1101); CHECK(w.outputs==0);
    n2k_receive(&n,&first,1200); last.data[0]=1; last.dlc=3; n2k_receive(&n,&last,1201); CHECK(w.outputs==0);
    /* Different sources/sequences can interleave without sharing reassembly. */
    n2k_receive(&n,&first,1300); n2k_frame other=first; other.id=n2k_can_id(N2K_PGN_GROUP,3,91,14);
    other.data[0]=32; n2k_receive(&n,&other,1301); last.dlc=8; n2k_receive(&n,&last,1302);
    CHECK(w.outputs==1 && n.duty[0]==42);
    last.id=other.id; last.data[0]=33; n2k_receive(&n,&last,1303); CHECK(w.outputs==2);
    /* Reject truncated BAM and packets from a different source. */
    uint8_t cm[]={32,9,0,2,255,0xD8,0xFE,0}, dt[8]={1};
    single(&n,N2K_PGN_TP_CM,100,255,cm,8,1400);
    single(&n,N2K_PGN_TP_DT,101,255,dt,8,1450); CHECK(n.address==14);
    single(&n,N2K_PGN_TP_DT,100,255,dt,4,1450); CHECK(n.address==14);
    w.blocked=true; n2k_message m={0}; m.pgn=N2K_PGN_PRODUCT; m.priority=6; m.dst=255; m.len=134;
    while(n2k_send(&n,&m)) {}
    unsigned count=n.tx_count; CHECK(!n2k_send(&n,&m) && n.tx_count==count);
    CHECK(n2k_set_address(&n,50) && n.tx_count==0);
    /* Malformed input fuzz smoke test; fixed seed, no hardware. */
    uint32_t random=1;
    for(unsigned i=0;i<20000;i++) {
        n2k_frame f={0}; random=random*1664525u+1013904223u;
        f.id=random&0x1FFFFFFFu; f.dlc=(uint8_t)(random%10);
        for(unsigned j=0;j<8;j++) { random=random*1664525u+1013904223u; f.data[j]=(uint8_t)(random>>24); }
        n2k_receive(&n,&f,1500+i);
    }
}
typedef struct { uint8_t bytes[512]; int budget; unsigned writes; bool read_fail; } memory;
static bool rd(void *ctx, uint16_t offset, uint8_t *p, size_t len) {
    memory *m=ctx; CHECK(offset+len<=512); if(m->read_fail) return false; memcpy(p,m->bytes+offset,len); return true;
}
static bool wr(void *ctx, uint16_t offset, const uint8_t *p, size_t len) {
    memory *m=ctx; CHECK(offset+len<=512); ++m->writes;
    for(size_t i=0;i<len;i++) { if(m->budget==0) return false; m->bytes[offset+i]=p[i]; if(m->budget>0) --m->budget; }
    return true;
}
static void test_storage(void) {
    memory mem; memset(&mem,0,sizeof mem); memset(mem.bytes,255,512); mem.budget=-1;
    n2k_storage io={&mem,rd,wr}; n2k_settings a=defaults(),b=a,out={0};
    CHECK(n2k_store_load(&io,&out)==N2K_STORE_EMPTY);
    CHECK(n2k_crc32((const uint8_t *)"123456789",9)==0xCBF43926u);
    CHECK(n2k_store_save(&io,&a)); CHECK(n2k_store_load(&io,&out)==N2K_STORE_OK && out.address==14);
    unsigned writes=mem.writes; CHECK(n2k_store_save(&io,&a) && mem.writes==writes);
    uint8_t original[512]; memcpy(original,mem.bytes,512); b.address=25; strcpy(b.description1,"Cabin");
    /* Interrupt every byte of invalidation, record and final commit. */
    for(int cut=0;cut<=152;cut++) {
        memcpy(mem.bytes,original,512); mem.budget=cut;
        bool saved=n2k_store_save(&io,&b); mem.budget=-1;
        CHECK(n2k_store_load(&io,&out)==N2K_STORE_OK);
        CHECK(out.address==(saved?25:14));
    }
    memcpy(mem.bytes,original,512); mem.budget=-1; CHECK(n2k_store_save(&io,&b));
    mem.bytes[256+20]^=1; CHECK(n2k_store_load(&io,&out)==N2K_STORE_OK && out.address==14);
    /* A saved result is actually used to claim after reboot. */
    CHECK(n2k_store_save(&io,&b)); CHECK(n2k_store_load(&io,&out)==N2K_STORE_OK);
    n2k_node reboot; wire w={0}; n2k_identity i=identity(22);
    n2k_callbacks cb={&w,send_frame,output,NULL,cancel_tx};
    CHECK(n2k_init(&reboot,&i,&out,&cb,0)); ready(&reboot); CHECK(reboot.address==25);
    /* Sequence wrap: sequence 0 must be newer than UINT32_MAX. */
    memcpy(mem.bytes,original,512); little(mem.bytes+8,UINT32_MAX,4);
    little(mem.bytes+146,n2k_crc32(mem.bytes,146),4);
    CHECK(n2k_store_save(&io,&b)); CHECK(n2k_store_load(&io,&out)==N2K_STORE_OK && out.address==25);
    mem.read_fail=true; CHECK(n2k_store_load(&io,&out)==N2K_STORE_IO_ERROR); CHECK(!n2k_store_save(&io,&b));
}
static bool i2c_read(void *ctx, uint8_t dev, uint8_t mem, uint8_t *p, size_t len) {
    CHECK(dev==0x50 || dev==0x51); CHECK((unsigned)mem+len<=256);
    return rd(ctx,(uint16_t)(((dev&1)*256)+mem),p,len);
}
static bool i2c_write(void *ctx, uint8_t dev, uint8_t mem, const uint8_t *p, size_t len) {
    CHECK(dev==0x50 || dev==0x51); CHECK((mem&15)+len<=16);
    return wr(ctx,(uint16_t)(((dev&1)*256)+mem),p,len);
}
static bool i2c_ready(void *ctx, uint8_t dev) { (void)ctx; (void)dev; return true; }
static void test_eeprom(void) {
    memory m={0}; m.budget=-1; n2k_m24c04 e={&m,0x50,i2c_read,i2c_write,i2c_ready};
    n2k_storage io=n2k_m24c04_storage(&e); uint8_t in[270],out[270];
    for(unsigned i=0;i<270;i++) in[i]=(uint8_t)i;
    CHECK(io.write(io.context,13,in,270)); CHECK(io.read(io.context,13,out,270)); CHECK(!memcmp(in,out,270));
    CHECK(!io.write(io.context,500,in,13)); CHECK(!io.read(io.context,513,out,0));
}
static n2k_message seen; static unsigned seen_count;
static void on_message(void *ctx, const n2k_message *m) { (void)ctx; seen=*m; ++seen_count; }
static bool lists_pgn(const wire *w, unsigned from, uint8_t direction, uint32_t pgn) {
    /* Reassemble the fast-packet 126464 reply for one direction from the wire. */
    uint8_t buf[N2K_MAX_DATA]; unsigned len=0, expected=0;
    for(unsigned i=from;i<w->count;i++) {
        n2k_message d; n2k_decode_id(w->frames[i].id,&d); if(d.pgn!=N2K_PGN_LIST) continue;
        const uint8_t *f=w->frames[i].data;
        if((f[0]&31)==0) { len=0; expected=f[1]; memcpy(buf,f+2,6); len=6; }
        else { memcpy(buf+len,f+1,7); len+=7; }
        if(len>=expected && expected && buf[0]==direction) {
            for(unsigned j=1;j+2<expected;j+=3)
                if(((uint32_t)buf[j]|(uint32_t)buf[j+1]<<8|(uint32_t)buf[j+2]<<16)==pgn) return true;
            return false;
        }
    }
    CHECK(0); return false;
}
static void test_protocol_only(void) {
    /* Bootloader profile: no channels, proprietary fast packet handled by the application. */
    n2k_node n; wire w; memset(&w,0,sizeof w);
    n2k_identity i=identity(5); i.channels=0; i.dimmable_mask=0; i.proprietary=true;
    n2k_settings s=defaults(); n2k_callbacks cb={&w,send_frame,output,on_message,cancel_tx};
    CHECK(n2k_init(&n,&i,&s,&cb,0)); ready(&n); n2k_poll(&n,5000);
    for(unsigned k=0;k<w.count;k++) {
        n2k_message d; n2k_decode_id(w.frames[k].id,&d);
        CHECK(d.pgn!=N2K_PGN_LOAD && d.pgn!=N2K_PGN_SWITCH_STATUS);
    }
    uint8_t request[3]; little(request,N2K_PGN_LOAD,3); unsigned before=w.count;
    single(&n,N2K_PGN_REQUEST,90,14,request,3,5010); n2k_poll(&n,5010);
    CHECK(w.count==before+1); n2k_message d; n2k_decode_id(w.frames[before].id,&d); CHECK(d.pgn==N2K_PGN_ACK);
    before=w.count; little(request,N2K_PGN_LIST,3);
    single(&n,N2K_PGN_REQUEST,90,14,request,3,5020); n2k_poll(&n,5020);
    CHECK(lists_pgn(&w,before,0,N2K_PGN_PROPRIETARY_FAST) && lists_pgn(&w,before,1,N2K_PGN_PROPRIETARY_A));
    CHECK(!lists_pgn(&w,before,0,N2K_PGN_LOAD) && !lists_pgn(&w,before,1,N2K_PGN_SWITCH_CONTROL));
    /* 126720 is reassembled and handed to the application, addressed only. */
    uint8_t payload[142]; for(unsigned k=0;k<sizeof payload;k++) payload[k]=(uint8_t)(k*7);
    seen_count=0; fp(&n,N2K_PGN_PROPRIETARY_FAST,90,14,payload,sizeof payload,3,5030);
    CHECK(seen_count==1 && seen.pgn==N2K_PGN_PROPRIETARY_FAST && seen.len==142 && seen.dst==14 && seen.src==90);
    CHECK(!memcmp(seen.data,payload,142));
    fp(&n,N2K_PGN_PROPRIETARY_FAST,90,15,payload,sizeof payload,4,5040); CHECK(seen_count==1);
    single(&n,N2K_PGN_PROPRIETARY_A,90,14,payload,8,5050);
    CHECK(seen_count==2 && seen.pgn==N2K_PGN_PROPRIETARY_A && seen.len==8);
    n2k_message m={0}; m.pgn=N2K_PGN_PROPRIETARY_FAST; m.dst=90; m.priority=6; m.len=26;
    before=w.count; CHECK(n2k_send(&n,&m)); n2k_poll(&n,5060); CHECK(w.count==before+4);
    n2k_decode_id(w.frames[before].id,&d); CHECK(d.pgn==N2K_PGN_PROPRIETARY_FAST && d.dst==90);
    /* Without the flag the application PGNs are not advertised. */
    n2k_node plain; wire pw; init(&plain,&pw,6); ready(&plain); before=pw.count;
    single(&plain,N2K_PGN_REQUEST,90,14,request,3,300); n2k_poll(&plain,300);
    CHECK(!lists_pgn(&pw,before,0,N2K_PGN_PROPRIETARY_FAST) && lists_pgn(&pw,before,0,N2K_PGN_LOAD));
}
/* Last 127501 frame on the wire: data byte 1 (channels 0..3), -1 if none. */
static int switch_bits(const wire *w) {
    int bits=-1;
    for(unsigned j=0;j<w->count;j++) { n2k_message d; n2k_decode_id(w->frames[j].id,&d);
        if(d.pgn==N2K_PGN_SWITCH_STATUS) bits=w->frames[j].data[1]; }
    return bits;
}
static void test_fault(void) {
    n2k_node n; wire w; init(&n,&w,7); ready(&n); n2k_poll(&n,260);
    CHECK(n2k_set_output(&n,1,true,50)); w.count=0; n2k_poll(&n,270);
    CHECK((switch_bits(&w)&15)==4); /* ch0 off, ch1 on */
    w.count=0; CHECK(n2k_observe_fault(&n,0,true)); n2k_poll(&n,280);
    CHECK((switch_bits(&w)&15)==(2|4)); /* ch0 Error, ch1 on */
    w.count=0; CHECK(n2k_observe_fault(&n,0,true)); n2k_poll(&n,290); CHECK(switch_bits(&w)==-1); /* no change */
    CHECK(n2k_observe_fault(&n,0,false)); n2k_poll(&n,300); CHECK((switch_bits(&w)&15)==4);
    CHECK(!n2k_observe_fault(&n,n.identity.channels,true));
}
/* 126208 Command on 60928 (instances); returns the parameter error nibbles of the ACK, or -1. */
static int instance_cmd(n2k_node *n, wire *w, const uint8_t *pairs, uint8_t count, uint32_t now) {
    uint8_t p[6+16]={1,0,0,0,0xF8,0}; little(p+1,N2K_PGN_CLAIM,3); p[5]=count; memcpy(p+6,pairs,2u*count);
    w->count=0; fp(n,N2K_PGN_GROUP,90,n->address,p,6u+2u*count,1,now); n2k_poll(n,now);
    for(unsigned j=0;j<w->count;j++) { n2k_message d; n2k_decode_id(w->frames[j].id,&d);
        /* Fast packet: frame 0 = idx, len, FC 2, PGN, PGN error, count; frame 1 = idx, nibbles. */
        if(d.pgn==N2K_PGN_GROUP && d.dst==90 && (w->frames[j].data[0]&31)==0 && w->frames[j].data[2]==2 &&
           j+1<w->count && w->frames[j].data[6]==0)
            return w->frames[j+1].data[1] | w->frames[j+1].data[2]<<8; }
    return -1;
}
static void test_instance(void) {
    n2k_node n; wire w; init(&n,&w,9); ready(&n); n2k_settings_saved(&n,n.revision);
    uint64_t before=n.name;
    uint8_t set[]={3,5,4,2,8,7}; CHECK(instance_cmd(&n,&w,set,3,300)==0xF000);   /* ACK first, all OK */
    CHECK(n.name==before && n.instance_pending);
    n2k_poll(&n,320); CHECK(n.name==before);                                /* not before 50 ms */
    n2k_poll(&n,350); CHECK(n.settings.device_instance==(5|2<<3) && n.settings.system_instance==7);
    CHECK(n.name!=before && ((n.name>>32)&255)==(5|2<<3) && ((n.name>>56)&15)==7);
    CHECK(n.state==N2K_CLAIM_PENDING && n.settings_dirty);                  /* new NAME claimed, stored */
    n2k_poll(&n,360); n2k_poll(&n,610); CHECK(n.state==N2K_READY && n.address==14);
    uint64_t name=n.name;
    uint8_t bad[]={3,8}; CHECK(instance_cmd(&n,&w,bad,1,700)==0xFFF3); n2k_poll(&n,800);
    CHECK(n.name==name && !n.instance_pending);                             /* out of range: no change */
    uint8_t unknown[]={3,1,5,1}; CHECK(instance_cmd(&n,&w,unknown,2,900)==0xFF12); n2k_poll(&n,1000);
    CHECK(n.name==name);                                                    /* unsupported field: nothing applied */
}
static void test_backpressure(void) {
    n2k_node n; wire w; init(&n,&w,20); ready(&n);
    w.count=w.attempts=0; w.blocked=true;
    uint8_t seq=n.heartbeat_sequence;
    for(unsigned i=0;i<600;i++) {
        CHECK(n2k_observe_output(&n,1,(i&1)!=0,37));
        CHECK(n2k_send_measurement(&n,1,(uint16_t)i,1200));
        for(unsigned j=0;j<20;j++) n2k_poll(&n,1250+i*1000);
    }
    CHECK(w.attempts==600 && !w.count && !n.tx_count && !n.stats.tx_full);
    CHECK(n.heartbeat_sequence==seq && n.measurements_pending==2);
    CHECK(n2k_observe_fault(&n,2,true));
    w.blocked=false; n2k_poll(&n,601250);
    CHECK(w.count==6 && !n.measurements_pending && !n.reports_pending && !n.switch_pending);
    CHECK(w.frames[0].data[2]==seq && n.heartbeat_sequence==seq+1);
    CHECK(w.frames[1].id==n2k_can_id(N2K_PGN_SWITCH_STATUS,3,14,255));
    CHECK(w.frames[1].data[1]==0xe4); /* off, on, fault, unused */
    CHECK(w.frames[3].data[1]==1 && w.frames[3].data[2]==2 && w.frames[3].data[5]==37);
    CHECK(w.frames[4].id==n2k_can_id(N2K_PGN_MEASUREMENT,6,14,255));
    CHECK(w.frames[4].data[3]==(599&255) && w.frames[4].data[4]==(599>>8));
    n2k_poll(&n,601251); CHECK(w.count==6);

    /* A real FIFO overflow remains visible. Replies precede periodic traffic. */
    n2k_message m={0}; m.pgn=N2K_PGN_ACK; m.dst=91; m.len=8;
    for(unsigned i=0;i<N2K_TX_FRAMES;i++) { m.data[0]=(uint8_t)i; CHECK(n2k_send(&n,&m)); }
    CHECK(!n2k_send(&n,&m) && n.stats.tx_full==1);
    w.count=0; w.blocked=true;
    n2k_poll(&n,UINT32_MAX); n2k_poll(&n,UINT32_MAX);
    CHECK(n.stats.tx_full==1 && n.tx_count==N2K_TX_FRAMES);
    w.blocked=false; n2k_poll(&n,0);
    CHECK(!n.tx_count && w.count>=N2K_TX_FRAMES && n.stats.tx_full==1);
    for(unsigned i=0;i<N2K_TX_FRAMES;i++) CHECK(w.frames[i].data[0]==i);
    CHECK(n2k_send_measurement(&n,0,500,1300));
    n2k_restart_claim(&n);
    CHECK(!n.measurements_pending && !n.tx_blocked && !n2k_send_measurement(&n,0,1,1));
}
int main(void) {
    test_backpressure();
    CHECK(n2k_can_id(127500,3,14,255)==0x0DF20C0Eu);
    CHECK(n2k_can_id(59904,6,14,33)==0x18EA210Eu);
    test_claim(); test_multiple_nodes(); test_requests(); test_commands(); test_transport(); test_storage(); test_eeprom(); test_protocol_only(); test_fault(); test_instance();
    printf("PASS: %u checks; sizeof(n2k_node)=%zu\n",checks,sizeof(n2k_node)); return 0;
}
