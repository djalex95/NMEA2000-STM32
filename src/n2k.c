/**
 * @file n2k.c
 * @brief NMEA 2000 node implementation (see n2k.h).
 */
#include "n2k.h"
#include <string.h>

static uint32_t get24(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1]<<8 | (uint32_t)p[2]<<16;
}
static uint64_t get64(const uint8_t *p) {
    uint64_t v=0; for(unsigned i=0;i<8;i++) v|=(uint64_t)p[i]<<(8*i); return v;
}
static void put(uint8_t *p, uint64_t v, unsigned bytes) {
    for(unsigned i=0;i<bytes;i++) p[i]=(uint8_t)(v>>(8*i));
}
static bool pdu1(uint32_t pgn) { return ((pgn>>8)&255)<240; }
static bool fast(uint32_t pgn) {
    return pgn==N2K_PGN_GROUP || pgn==N2K_PGN_PRODUCT ||
           pgn==N2K_PGN_CONFIG || pgn==N2K_PGN_LIST || pgn==N2K_PGN_PROPRIETARY_FAST;
}
uint32_t n2k_can_id(uint32_t pgn, uint8_t priority, uint8_t src, uint8_t dst) {
    uint32_t field=pdu1(pgn) ? (pgn&0x1FF00u)|dst : pgn&0x1FFFFu;
    return ((uint32_t)(priority&7)<<26) | field<<8 | src;
}
void n2k_decode_id(uint32_t id, n2k_message *m) {
    m->priority=(uint8_t)((id>>26)&7); m->src=(uint8_t)id;
    m->pgn=(id>>8)&0x1FFFFu;
    m->dst=pdu1(m->pgn) ? (uint8_t)(id>>8) : N2K_GLOBAL;
    if(pdu1(m->pgn)) m->pgn&=0x1FF00u;
}
uint64_t n2k_name(const n2k_identity *i, const n2k_settings *s) {
    return (uint64_t)i->unique_number | (uint64_t)i->manufacturer<<21 |
        (uint64_t)s->device_instance<<32 | (uint64_t)i->device_function<<40 |
        (uint64_t)i->device_class<<49 | (uint64_t)s->system_instance<<56 |
        (uint64_t)i->industry<<60 | UINT64_C(1)<<63;
}
bool n2k_settings_valid(const n2k_settings *s) {
    return s && s->address<=N2K_MAX_ADDRESS && s->system_instance<16 &&
        memchr(s->description1,0,65) && memchr(s->description2,0,65);
}
static uint32_t channel_mask(const n2k_node *n) { return (1u<<n->identity.channels)-1u; }
static void dirty(n2k_node *n) { n->settings_dirty=true; ++n->revision; }
void n2k_settings_saved(n2k_node *n, uint32_t revision) {
    if(n->revision==revision) n->settings_dirty=false;
}
static void start_claim(n2k_node *n, uint8_t address) {
    n->address=address; n->state=N2K_CLAIM_PENDING; n->claim_sent=false;
    n->cancel_pending=true;
    /* No queued application frame may escape under a superseded address. */
    n->tx_count=0; n->tx_head=0;
    n->measurements_pending=0; n->tx_blocked=false;
    memset(n->rx,0,sizeof n->rx); memset(n->bam,0,sizeof n->bam);
}
bool n2k_init(n2k_node *n, const n2k_identity *i, const n2k_settings *s,
              const n2k_callbacks *cb, uint32_t now) {
    if(!n || !i || !cb || !cb->send || !n2k_settings_valid(s) ||
       i->unique_number>0x1FFFFFu || i->manufacturer>2047 ||
       i->device_class>127 || i->industry>7 || i->channels>N2K_CHANNELS ||
       (i->dimmable_mask>>i->channels)!=0 ||
       (i->heartbeat_ms && (i->heartbeat_ms<1000 || i->heartbeat_ms>60000)) ||
       i->report_ms>60000) return false;
    memset(n,0,sizeof *n); n->identity=*i; n->settings=*s; n->callbacks=*cb;
    n->name=n2k_name(i,s); n->now=now;
    for(unsigned ch=0;ch<i->channels;ch++) n->duty[ch]=100;
    start_claim(n,s->address);
    return true;
}
bool n2k_set_address(n2k_node *n, uint8_t address) {
    if(address>N2K_MAX_ADDRESS) return false;
    if(n->address==address && n->state==N2K_READY) return true;
    start_claim(n,address); return true;
}
bool n2k_configure(n2k_node *n, const n2k_settings *s) {
    if(!n2k_settings_valid(s)) return false;
    bool readdress=s->address!=n->settings.address;
    uint64_t name=n2k_name(&n->identity,s);
    /* Compare fields, not padding or irrelevant bytes after string terminators. */
    if(readdress || name!=n->name || s->bank_instance!=n->settings.bank_instance ||
       strcmp(s->description1,n->settings.description1) || strcmp(s->description2,n->settings.description2)) {
        uint8_t old_address=n->settings.address;
        n->settings=*s; n->settings.address=old_address; dirty(n);
        if(readdress || name!=n->name) { n->name=name; start_claim(n,s->address); }
    }
    return true;
}
static void enqueue(n2k_node *n, const n2k_frame *f) {
    n->tx[(n->tx_head+n->tx_count)%N2K_TX_FRAMES]=*f; ++n->tx_count;
}
bool n2k_send(n2k_node *n, const n2k_message *m) {
    if(n->state!=N2K_READY || !m || m->len>N2K_MAX_DATA || m->priority>7 ||
       m->pgn>0x1FFFFu || (pdu1(m->pgn) && (m->pgn&255)) ||
       (!fast(m->pgn) && m->len>8) || (fast(m->pgn) && m->len==0)) return false;
    bool fp=fast(m->pgn);
    unsigned frames=fp ? (m->len<=6 ? 1 : 1+(m->len-6+6)/7) : 1;
    if(frames>N2K_TX_FRAMES-n->tx_count) { ++n->stats.tx_full; return false; }
    n2k_frame f; memset(&f,0,sizeof f);
    f.id=n2k_can_id(m->pgn,m->priority,n->address,m->dst);
    if(!fp) { f.dlc=(uint8_t)m->len; memcpy(f.data,m->data,m->len); enqueue(n,&f); return true; }
    uint8_t seq=(uint8_t)((n->sequence++&7)<<5); unsigned offset=0;
    for(unsigned idx=0;idx<frames;idx++) {
        memset(f.data,255,8); f.dlc=8; f.data[0]=(uint8_t)(seq|idx);
        unsigned begin=idx==0 ? 2 : 1;
        if(idx==0) f.data[1]=(uint8_t)m->len;
        unsigned take=m->len-offset; if(take>8-begin) take=8-begin;
        memcpy(f.data+begin,m->data+offset,take); offset+=take; enqueue(n,&f);
    }
    return true;
}
static bool claim(n2k_node *n) {
    n2k_frame f={0}; f.id=n2k_can_id(N2K_PGN_CLAIM,6,n->address,N2K_GLOBAL);
    f.dlc=8; put(f.data,n->name,8);
    return n->callbacks.send(n->callbacks.context,&f);
}
static n2k_message message(uint32_t pgn, uint8_t dst, uint16_t len) {
    n2k_message m; memset(&m,0,sizeof m); m.pgn=pgn; m.dst=dst; m.priority=6; m.len=len; return m;
}
/* Automatic single-frame reports stay pending as state until accepted by
 * the driver. Explicit requests still go through the ordered message FIFO. */
static bool publish(n2k_node *n, const n2k_message *m) {
    n2k_frame f={0};
    f.id=n2k_can_id(m->pgn,m->priority,n->address,N2K_GLOBAL);
    f.dlc=8; memcpy(f.data,m->data,8);
    return n->callbacks.send(n->callbacks.context,&f);
}
static bool load_report(n2k_node *n, uint8_t ch) {
    n2k_message m=message(N2K_PGN_LOAD,N2K_GLOBAL,8); m.priority=3;
    m.data[0]=255; m.data[1]=ch; m.data[2]=n->on[ch] ? 2 : 0;
    m.data[5]=(n->identity.dimmable_mask&(1u<<ch)) ? n->duty[ch] : 255;
    return publish(n,&m);
}
bool n2k_set_output(n2k_node *n, uint8_t ch, bool on, uint8_t duty) {
    if(ch>=n->identity.channels || duty>100 ||
       (!(n->identity.dimmable_mask&(1u<<ch)) && duty!=100)) return false;
    if(n->callbacks.output && !n->callbacks.output(n->callbacks.context,ch,on,duty)) {
        ++n->stats.output_errors; return false;
    }
    n->on[ch]=on; n->duty[ch]=duty; n->reports_pending|=1u<<ch;
    n->switch_pending=true; return true;
}
bool n2k_observe_output(n2k_node *n, uint8_t ch, bool on, uint8_t duty) {
    if(!n || ch>=n->identity.channels || duty>100) return false;
    if(n->on[ch]!=on || n->duty[ch]!=duty) {
        n->on[ch]=on; n->duty[ch]=duty;
        n->reports_pending|=1u<<ch; n->switch_pending=true;
    }
    return true;
}
bool n2k_observe_fault(n2k_node *n, uint8_t ch, bool fault) {
    if(!n || ch>=n->identity.channels) return false;
    uint32_t mask=fault ? n->fault_mask|(1u<<ch) : n->fault_mask&~(1u<<ch);
    if(mask!=n->fault_mask) { n->fault_mask=mask; n->switch_pending=true; }
    return true;
}
void n2k_restart_claim(n2k_node *n) {
    /* Transport restart: forget learned occupants, they are re-learned from claims. */
    if(n) { n->instance_pending=false; memset(n->occupied,0,sizeof n->occupied); start_claim(n,n->settings.address); }
}
bool n2k_send_measurement(n2k_node *n, uint8_t ch, uint16_t ma, uint16_t cv) {
    if(n->state!=N2K_READY || ch>=n->identity.channels) return false;
    n->milliamps[ch]=ma; n->centivolts[ch]=cv;
    n->measurements_pending|=1u<<ch;
    return true;
}
static bool measurement_report(n2k_node *n, uint8_t ch) {
    n2k_message m=message(N2K_PGN_MEASUREMENT,N2K_GLOBAL,8);
    put(m.data,n->identity.manufacturer|0x1800u|((uint16_t)n->identity.industry<<13),2);
    m.data[2]=ch; put(m.data+3,n->milliamps[ch],2); put(m.data+5,n->centivolts[ch],2); m.data[7]=255;
    return publish(n,&m);
}
static void ack(n2k_node *n, uint8_t dst, uint32_t pgn, uint8_t control) {
    n2k_message m=message(N2K_PGN_ACK,dst,8); memset(m.data,255,8);
    m.data[0]=control; m.data[4]=dst; put(m.data+5,pgn,3); (void)n2k_send(n,&m);
}
static void gf_ack(n2k_node *n, uint8_t dst, uint32_t pgn, uint8_t error,
                    uint8_t count, const uint8_t *errors) {
    n2k_message m=message(N2K_PGN_GROUP,dst,(uint16_t)(6+(count+1)/2)); m.priority=3;
    m.data[0]=2; put(m.data+1,pgn,3); m.data[4]=error; m.data[5]=count;
    memset(m.data+6,255,(count+1)/2);
    for(unsigned i=0;i<count;i++) {
        unsigned shift=(i&1)*4; m.data[6+i/2]=(uint8_t)((m.data[6+i/2]&~(15u<<shift))|((errors[i]&15u)<<shift));
    }
    (void)n2k_send(n,&m);
}
static const uint32_t tx_pgns[]={N2K_PGN_ACK,N2K_PGN_CLAIM,N2K_PGN_GROUP,
    N2K_PGN_LIST,N2K_PGN_HEARTBEAT,N2K_PGN_PRODUCT,N2K_PGN_CONFIG,
    N2K_PGN_LOAD,N2K_PGN_SWITCH_STATUS,N2K_PGN_MEASUREMENT,
    N2K_PGN_PROPRIETARY_A,N2K_PGN_PROPRIETARY_FAST};
static const uint32_t rx_pgns[]={N2K_PGN_REQUEST,N2K_PGN_CLAIM,N2K_PGN_COMMANDED_ADDRESS,
    N2K_PGN_TP_CM,N2K_PGN_TP_DT,N2K_PGN_GROUP,N2K_PGN_SWITCH_CONTROL,
    N2K_PGN_PROPRIETARY_A,N2K_PGN_PROPRIETARY_FAST};
/* Only PGNs this node really sends/accepts: no channel PGNs without channels,
 * proprietary PGNs only when the application declared that it handles them. */
static bool listed(const n2k_node *n, uint32_t pgn) {
    if(pgn==N2K_PGN_PROPRIETARY_A || pgn==N2K_PGN_PROPRIETARY_FAST) return n->identity.proprietary;
    if(pgn==N2K_PGN_LOAD || pgn==N2K_PGN_SWITCH_STATUS || pgn==N2K_PGN_SWITCH_CONTROL ||
       pgn==N2K_PGN_MEASUREMENT) return n->identity.channels!=0;
    return true;
}
/* 126996 fixed text field (32 bytes): text, rest 0xFF. Zero padding from the identity arrays
 * is not sent, receivers such as Venus OS keep NULs in the string. */
static void fixed_text(uint8_t *out, const char *text) {
    size_t i=0; for(; i<32 && text[i]; i++) out[i]=(uint8_t)text[i];
    for(; i<32; i++) out[i]=0xFF;
}
static bool respond(n2k_node *n, uint32_t pgn, uint8_t dst, bool automatic) {
    n2k_message m=message(pgn,dst,0);
    switch(pgn) {
    case N2K_PGN_CLAIM: return claim(n);
    case N2K_PGN_HEARTBEAT:
        m.len=8; m.priority=7; memset(m.data,255,8);
        put(m.data,n->identity.heartbeat_ms/10,2); m.data[2]=n->heartbeat_sequence;
        if(!(automatic ? publish(n,&m) : n2k_send(n,&m))) return false;
        n->heartbeat_time=n->now; n->heartbeat_sequence=(uint8_t)((n->heartbeat_sequence+1)%253);
        return true;
    case N2K_PGN_PRODUCT:
        m.len=134; put(m.data,2101,2); put(m.data+2,n->identity.product_code,2);
        fixed_text(m.data+4,n->identity.model); fixed_text(m.data+36,n->identity.software);
        fixed_text(m.data+68,n->identity.model_version); fixed_text(m.data+100,n->identity.serial);
        m.data[132]=255; /* not certified */
        m.data[133]=n->identity.load_equivalency ? n->identity.load_equivalency : 255;
        return n2k_send(n,&m);
    case N2K_PGN_CONFIG: {
        const char *texts[]={n->settings.description1,n->settings.description2,"NMEA2000-STM32 experimental"};
        for(unsigned i=0;i<3;i++) {
            size_t len=strlen(texts[i]); m.data[m.len++]=(uint8_t)(len+2); m.data[m.len++]=1;
            memcpy(m.data+m.len,texts[i],len); m.len+=(uint16_t)len;
        }
        return n2k_send(n,&m);
    }
    case N2K_PGN_LIST:
        for(unsigned direction=0;direction<2;direction++) {
            const uint32_t *list=direction ? rx_pgns : tx_pgns;
            size_t count=direction ? sizeof rx_pgns/sizeof *rx_pgns : sizeof tx_pgns/sizeof *tx_pgns;
            m.data[0]=(uint8_t)direction; m.len=1;
            for(size_t j=0;j<count;j++) if(listed(n,list[j])) { put(m.data+m.len,list[j],3); m.len+=3; }
            if(!n2k_send(n,&m)) return false;
        }
        return true;
    case N2K_PGN_LOAD:
        if(!n->identity.channels) return false;
        n->reports_pending|=channel_mask(n); return true;
    case N2K_PGN_SWITCH_STATUS:
        if(!n->identity.channels) return false;
        m.len=8; m.priority=3; memset(m.data,255,8); m.data[0]=n->settings.bank_instance;
        for(unsigned ch=0;ch<n->identity.channels;ch++) {
            unsigned shift=(ch%4)*2; m.data[1+ch/4]&=(uint8_t)~(3u<<shift);
            unsigned value=(n->fault_mask&(1u<<ch)) ? 2u : n->on[ch] ? 1u : 0u; /* 2 = Error */
            m.data[1+ch/4]|=(uint8_t)(value<<shift);
        }
        return automatic ? publish(n,&m) : n2k_send(n,&m);
    default: return false;
    }
}
/* Command validation is transactional: malformed trailing data must never
 * result in a partially executed output command or partially changed name. */
static void group(n2k_node *n, const n2k_message *m) {
    if(m->len<4) { ++n->stats.malformed; return; }
    uint32_t pgn=get24(m->data+1);
    if(m->data[0]==0) {
        if(m->len!=11 || m->data[10]!=0) { gf_ack(n,m->src,pgn,4,0,NULL); return; }
        /* One-shot requests only; interval changes/selection are not implemented. */
        if((get24(m->data+4)!=0xFFFFFFu || m->data[7]!=255) &&
           (get24(m->data+4)!=0 || m->data[7]!=0)) { gf_ack(n,m->src,pgn,0x10,0,NULL); return; }
        if(!respond(n,pgn,m->src,false)) gf_ack(n,m->src,pgn,1,0,NULL);
        return;
    }
    if(m->data[0]==2) return; /* ACK is not a request */
    if(m->data[0]!=1 || m->len<6) { gf_ack(n,m->src,pgn,4,0,NULL); return; }
    uint8_t count=m->data[5], errors[32]={0};
    if(count==0 || count>32) { ++n->stats.malformed; return; }
    if((m->data[4]&15)!=8 && (m->data[4]&15)!=15) { gf_ack(n,m->src,pgn,0x20,0,NULL); return; }
    bool okay=true;
    if(pgn==N2K_PGN_LOAD) {
        if(m->len!=6u+2u*count) { ++n->stats.malformed; return; }
        int ch=-1, state=-1, duty=-1; unsigned seen=0;
        for(unsigned j=0;j<count;j++) {
            uint8_t field=m->data[6+2*j], value=m->data[7+2*j];
            unsigned bit=field==2 ? 1 : field==3 ? 2 : field==6 ? 4 : 0;
            if(!bit || (seen&bit)) { errors[j]=1; okay=false; continue; }
            seen|=bit;
            if(field==2) { ch=value; if(value>=n->identity.channels) errors[j]=3; }
            if(field==3) { state=value; if(value!=0 && value!=2) errors[j]=3; }
            if(field==6) { duty=value; if(value>100) errors[j]=3; }
            if(errors[j]) okay=false;
        }
        if(ch<0 || ch>=n->identity.channels || !(seen&6)) okay=false;
        if(duty>=0 && ch>=0 && ch<n->identity.channels && !(n->identity.dimmable_mask&(1u<<ch))) okay=false;
        if(okay) okay=n2k_set_output(n,(uint8_t)ch,state<0 ? n->on[ch] : state==2,
                                     duty<0 ? n->duty[ch] : (uint8_t)duty);
    } else if(pgn==N2K_PGN_CONFIG) {
        n2k_settings next=n->settings; unsigned pos=6, seen=0;
        for(unsigned j=0;j<count;j++) {
            if(pos+3>m->len) { ++n->stats.malformed; return; }
            uint8_t field=m->data[pos++], len=m->data[pos], encoding=m->data[pos+1];
            if(len<2 || pos+len>m->len) { ++n->stats.malformed; return; }
            unsigned bit=field==1 ? 1 : field==2 ? 2 : 0;
            if(!bit || (seen&bit)) errors[j]=1;
            else if(encoding!=1 || len>66 || memchr(m->data+pos+2,0,len-2)) errors[j]=3;
            else {
                char *out=field==1 ? next.description1 : next.description2;
                memset(out,0,65); memcpy(out,m->data+pos+2,len-2);
            }
            seen|=bit; if(errors[j]) okay=false; pos+=len;
        }
        if(pos!=m->len) { ++n->stats.malformed; return; }
        if(okay) okay=n2k_configure(n,&next);
    } else if(pgn==N2K_PGN_CLAIM) {
        /* NAME fields 3 (device instance lower, 3 bit), 4 (upper, 5 bit) and
         * 8 (system instance, 4 bit), one byte each, as MFDs and the GX send them. */
        if(m->len!=6u+2u*count) { ++n->stats.malformed; return; }
        uint8_t device=n->settings.device_instance, system=n->settings.system_instance; unsigned seen=0;
        for(unsigned j=0;j<count;j++) {
            uint8_t field=m->data[6+2*j], value=m->data[7+2*j];
            unsigned bit=field==3 ? 1 : field==4 ? 2 : field==8 ? 4 : 0;
            if(!bit || (seen&bit)) { errors[j]=1; okay=false; continue; }
            seen|=bit;
            if(field==3) { if(value>7) errors[j]=3; else device=(uint8_t)((device&~7u)|value); }
            if(field==4) { if(value>31) errors[j]=3; else device=(uint8_t)((device&7u)|(uint8_t)(value<<3)); }
            if(field==8) { if(value>15) errors[j]=3; else system=value; }
            if(errors[j]) okay=false;
        }
        if(okay && (device!=n->settings.device_instance || system!=n->settings.system_instance)) {
            /* The new NAME restarts the claim, which drops queued frames: send the ACK first. */
            n->instance_pending=true; n->instance_time=n->now;
            n->instance_device=device; n->instance_system=system;
        }
    } else { gf_ack(n,m->src,pgn,1,0,NULL); return; }
    if(!okay) for(unsigned j=0;j<count;j++) if(!errors[j]) errors[j]=2;
    gf_ack(n,m->src,pgn,0,count,errors);
}
static void dispatch(n2k_node *n, const n2k_message *m) {
    if(m->pgn==N2K_PGN_CLAIM) {
        if(m->len!=8 || m->src==255) { ++n->stats.malformed; return; }
        if(m->src<=N2K_MAX_ADDRESS) n->occupied[m->src/8]|=(uint8_t)(1u<<(m->src%8));
        uint64_t other=get64(m->data);
        if(other==n->name) {
            /* Receive adapter must exclude local TX echo. Never silently merge
             * two physical nodes provisioned with the same NAME. */
            n->state=N2K_DUPLICATE_NAME; n->address=N2K_NULL; n->tx_count=0; n->claim_sent=false;
            n->cancel_pending=true; return;
        }
        if(m->src!=n->address || n->address>N2K_MAX_ADDRESS) return;
        ++n->stats.conflicts;
        /* We win: only re-announce our claim. Stay READY and keep queued frames. */
        if(other>n->name) { n->claim_sent=false; return; }
        for(unsigned step=1;step<=252;step++) {
            uint8_t candidate=(uint8_t)((n->address+step)%252);
            if(!(n->occupied[candidate/8]&(1u<<(candidate%8)))) { start_claim(n,candidate); return; }
        }
        n->state=N2K_CANNOT_CLAIM; n->address=N2K_NULL; n->tx_count=0; n->claim_sent=false;
        n->cancel_pending=true; return;
    }
    if(m->pgn==N2K_PGN_COMMANDED_ADDRESS) {
        if(m->len!=9) { ++n->stats.malformed; return; }
        if(n->state!=N2K_DUPLICATE_NAME && get64(m->data)==n->name)
            (void)n2k_set_address(n,m->data[8]);
        return;
    }
    if(m->pgn==N2K_PGN_REQUEST) {
        /* DLC 3 per ISO 11783-3; some devices pad the request to 8 bytes with 0xFF. */
        if(m->len<3) { ++n->stats.malformed; return; }
        uint32_t pgn=get24(m->data);
        if(pgn==N2K_PGN_CLAIM) { n->claim_sent=false; return; }
        if(n->state==N2K_READY && !respond(n,pgn,m->src,false) && m->dst!=N2K_GLOBAL)
            ack(n,m->src,pgn,1);
        return;
    }
    if(n->state!=N2K_READY) return;
    if(m->pgn==N2K_PGN_GROUP) { group(n,m); return; }
    if(m->pgn==N2K_PGN_SWITCH_CONTROL) {
        if(m->len!=8) { ++n->stats.malformed; return; }
        if(m->data[0]!=n->settings.bank_instance) return;
        for(unsigned ch=0;ch<n->identity.channels;ch++) {
            unsigned state=(m->data[1+ch/4]>>((ch%4)*2))&3;
            if(state<2) (void)n2k_set_output(n,(uint8_t)ch,state==1,n->duty[ch]);
        }
        return;
    }
    if(n->callbacks.message) n->callbacks.message(n->callbacks.context,m);
}
static n2k_reassembly *slot(n2k_reassembly *slots, uint8_t src, uint8_t dst,
                             uint32_t pgn, uint8_t sequence, bool allocate) {
    n2k_reassembly *empty=NULL;
    for(unsigned i=0;i<N2K_RX_SESSIONS;i++) {
        n2k_reassembly *s=&slots[i];
        if(s->active && s->src==src && s->dst==dst && s->pgn==pgn && s->sequence==sequence) return s;
        if(!s->active && !empty) empty=s;
    }
    return allocate ? empty : NULL;
}
static void expire(n2k_node *n, n2k_reassembly *slots) {
    for(unsigned i=0;i<N2K_RX_SESSIONS;i++) if(slots[i].active && (uint32_t)(n->now-slots[i].time)>=750) {
        slots[i].active=false; ++n->stats.rx_timeouts;
    }
}
void n2k_receive(n2k_node *n, const n2k_frame *f, uint32_t now) {
    n->now=now; expire(n,n->rx); expire(n,n->bam);
    if(!f || f->dlc>8 || f->id>0x1FFFFFFFu || (f->id&(1u<<25))) { ++n->stats.malformed; return; }
    n2k_message m; memset(&m,0,sizeof m); n2k_decode_id(f->id,&m);
    if(m.src>N2K_MAX_ADDRESS && !(m.src==N2K_NULL && (m.pgn==N2K_PGN_CLAIM || m.pgn==N2K_PGN_REQUEST))) return;
    if(m.dst!=N2K_GLOBAL && m.dst!=n->address) return;
    if(m.pgn==N2K_PGN_TP_CM) {
        /* Commanded Address is a global 9-byte BAM: exactly two DT packets.
         * RTS/CTS and arbitrary ISO-TP application messages are not advertised. */
        n2k_reassembly *s=slot(n->bam,m.src,N2K_GLOBAL,N2K_PGN_COMMANDED_ADDRESS,0,true);
        if(s) s->active=false;
        if(m.dst!=N2K_GLOBAL || f->dlc!=8 || f->data[0]!=32 || f->data[1]!=9 ||
           f->data[2]!=0 || f->data[3]!=2 || f->data[4]!=255 || get24(f->data+5)!=N2K_PGN_COMMANDED_ADDRESS || !s) {
            ++n->stats.malformed; return;
        }
        memset(s,0,sizeof *s); s->active=true; s->src=m.src; s->dst=N2K_GLOBAL;
        s->pgn=N2K_PGN_COMMANDED_ADDRESS; s->expected=9; s->next=1; s->time=now; return;
    }
    if(m.pgn==N2K_PGN_TP_DT) {
        n2k_reassembly *s=slot(n->bam,m.src,m.dst,N2K_PGN_COMMANDED_ADDRESS,0,false);
        if(!s) return;
        if(f->dlc!=8 || f->data[0]!=s->next) { s->active=false; ++n->stats.malformed; return; }
        unsigned take=s->expected-s->used; if(take>7) take=7;
        memcpy(s->data+s->used,f->data+1,take); s->used+=(uint16_t)take; ++s->next; s->time=now;
        if(s->used==s->expected) {
            m.pgn=s->pgn; m.len=s->used; memcpy(m.data,s->data,m.len); s->active=false; dispatch(n,&m);
        }
        return;
    }
    if(fast(m.pgn)) {
        if(f->dlc<2) { ++n->stats.malformed; return; }
        uint8_t sequence=f->data[0]>>5, idx=f->data[0]&31;
        n2k_reassembly *s=slot(n->rx,m.src,m.dst,m.pgn,sequence,idx==0);
        if(!s) { ++n->stats.malformed; return; }
        unsigned begin=idx==0 ? 2 : 1;
        if(idx==0) {
            memset(s,0,sizeof *s);
            if(f->data[1]==0 || f->data[1]>N2K_MAX_DATA) { ++n->stats.malformed; return; }
            s->active=true; s->src=m.src; s->dst=m.dst; s->pgn=m.pgn; s->sequence=sequence;
            s->expected=f->data[1]; s->priority=m.priority;
        }
        if(idx!=s->next || m.priority!=s->priority) { s->active=false; ++n->stats.malformed; return; }
        unsigned take=s->expected-s->used; if(take>8-begin) take=8-begin;
        if(f->dlc<begin+take) { s->active=false; ++n->stats.malformed; return; }
        memcpy(s->data+s->used,f->data+begin,take); s->used+=(uint16_t)take; ++s->next; s->time=now;
        if(s->used==s->expected) {
            m.len=s->used; memcpy(m.data,s->data,m.len); s->active=false; dispatch(n,&m);
        }
        return;
    }
    m.len=f->dlc; memcpy(m.data,f->data,f->dlc); dispatch(n,&m);
}
void n2k_poll(n2k_node *n, uint32_t now) {
    n->now=now; expire(n,n->rx); expire(n,n->bam);
    if(n->cancel_pending) {
        if(n->callbacks.cancel_tx && !n->callbacks.cancel_tx(n->callbacks.context)) return;
        n->cancel_pending=false;
    }
    if(!n->claim_sent) {
        if(!claim(n)) return;
        n->claim_sent=true;
        if(n->state==N2K_CLAIM_PENDING) { n->state=N2K_CLAIM_WAIT; n->claim_time=now; }
    }
    if(n->state==N2K_CLAIM_WAIT && (uint32_t)(now-n->claim_time)>=250) {
        n->state=N2K_READY; n->heartbeat_time=now; n->report_time=now;
        n->reports_pending=channel_mask(n);
        n->switch_pending=n->identity.channels!=0;
        if(n->settings.address!=n->address) { n->settings.address=n->address; dirty(n); }
        /* Persist the initial defaults too, once a valid address is established. */
        if(n->revision==0) dirty(n);
    }
    if(n->state!=N2K_READY) return;
    if(n->identity.report_ms && (uint32_t)(now-n->report_time)>=n->identity.report_ms) {
        n->reports_pending|=channel_mask(n); n->report_time=now;
    }
    /* A busy driver is retried on the next millisecond, including tick wrap.
     * Drain replies and complete fast packets before publishing live values. */
    if(n->tx_blocked && now==n->blocked_at) return;
    n->tx_blocked=false;
    while(n->tx_count) {
        if(!n->callbacks.send(n->callbacks.context,&n->tx[n->tx_head])) goto busy;
        n->tx_head=(uint16_t)((n->tx_head+1)%N2K_TX_FRAMES); --n->tx_count;
    }
    /* Remote instance change: once the ACK left the queue and had 50 ms on the bus. */
    if(n->instance_pending && n->tx_count==0 && (uint32_t)(now-n->instance_time)>=50) {
        n2k_settings next=n->settings;
        next.device_instance=n->instance_device; next.system_instance=n->instance_system;
        n->instance_pending=false; (void)n2k_configure(n,&next);
    }
    if(n->state!=N2K_READY) return;
    if(n->identity.heartbeat_ms && (uint32_t)(now-n->heartbeat_time)>=n->identity.heartbeat_ms)
        if(!respond(n,N2K_PGN_HEARTBEAT,N2K_GLOBAL,true)) goto busy;
    if(n->switch_pending) {
        if(!respond(n,N2K_PGN_SWITCH_STATUS,N2K_GLOBAL,true)) goto busy;
        n->switch_pending=false;
    }
    for(unsigned ch=0;ch<n->identity.channels;ch++) {
        uint32_t bit=1u<<ch;
        if(n->reports_pending&bit) {
            if(!load_report(n,(uint8_t)ch)) goto busy;
            n->reports_pending&=~bit;
        }
        if(n->measurements_pending&bit) {
            if(!measurement_report(n,(uint8_t)ch)) goto busy;
            n->measurements_pending&=~bit;
        }
    }
    return;
busy:
    n->tx_blocked=true;
    n->blocked_at=now;
}
