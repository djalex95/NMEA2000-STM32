/**
 * @file n2k_sim.c
 * @brief Line-based node simulator for host tests of bus tools (tools/n2k_check.py).
 *
 * Simulates a 4-channel dimmer node with virtual time. Commands on stdin, one per line:
 *   T <ms>                 advance the clock to <ms> and poll
 *   F <id> <dlc> <b0> ...  receive one frame (hex) at the current time, then poll
 * After each command every transmitted frame is printed as "<id> <dlc> <b0> ..." (hex),
 * followed by a line "." so the caller knows the answer is complete.
 * Optional arguments: [address] [unique number] [refuse_on: 0|1].
 */
#include "n2k.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static bool refuse_on;
/** @brief Prints one transmitted frame. */
static bool tx(void *ctx, const n2k_frame *f) {
    (void)ctx;
    printf("%08lX %u",(unsigned long)f->id,f->dlc);
    for(unsigned j=0;j<f->dlc;j++) printf(" %02X",f->data[j]);
    putchar('\n');
    return true;
}
/** @brief Output callback; with refuse_on, ON is refused like a locked output stage. */
static bool output(void *ctx, uint8_t ch, bool on, uint8_t duty) {
    (void)ctx; (void)ch; (void)duty;
    return !(on && refuse_on);
}
int main(int argc, char **argv) {
    n2k_node n; n2k_identity i; n2k_settings s; n2k_callbacks cb={NULL,tx,output,NULL,NULL};
    memset(&i,0,sizeof i); memset(&s,0,sizeof s);
    i.unique_number=argc>2 ? (uint32_t)strtoul(argv[2],NULL,0) : 0x12345u;
    i.manufacturer=2042; i.industry=4; i.device_class=30; i.device_function=140;
    i.product_code=1; i.channels=4; i.dimmable_mask=15; i.heartbeat_ms=60000; i.report_ms=1000;
    i.proprietary=true;
    strcpy(i.model,"CAN LED Dimmer"); strcpy(i.software,"sim"); strcpy(i.model_version,"host");
    strcpy(i.serial,"0012345");
    s.address=argc>1 ? (uint8_t)strtoul(argv[1],NULL,0) : 40;
    strcpy(s.description1,"LED Dimmer sim"); strcpy(s.description2,"4 channels");
    refuse_on=argc>3 && argv[3][0]=='1';
    if(!n2k_init(&n,&i,&s,&cb,0)) return 2;
    uint32_t now=0; char line[256];
    n2k_poll(&n,now); puts("."); fflush(stdout);
    while(fgets(line,sizeof line,stdin)) {
        char *p=line;
        if(line[0]=='T') {
            now=(uint32_t)strtoul(p+1,NULL,10);
        } else if(line[0]=='F') {
            n2k_frame f; memset(&f,0,sizeof f); char *e;
            f.id=(uint32_t)strtoul(p+1,&e,16); p=e;
            f.dlc=(uint8_t)strtoul(p,&e,16); p=e;
            if(f.dlc>8) return 3;
            for(unsigned j=0;j<f.dlc;j++) { f.data[j]=(uint8_t)strtoul(p,&e,16); p=e; }
            n2k_receive(&n,&f,now);
        } else if(line[0]=='Q') {
            return 0;
        }
        n2k_poll(&n,now); puts("."); fflush(stdout);
    }
    return 0;
}
