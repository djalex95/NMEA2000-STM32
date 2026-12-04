#include "n2k.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static bool emit;
static bool tx(void *ctx, const n2k_frame *f) {
    (void)ctx; if(emit) {
        printf("%08lX %u",(unsigned long)f->id,f->dlc);
        for(unsigned j=0;j<f->dlc;j++) printf(" %02X",f->data[j]);
        puts("");
    }
    return true;
}
int main(int argc, char **argv) {
    n2k_node n; n2k_identity i={0}; n2k_settings s={0}; n2k_callbacks cb={NULL,tx,NULL,NULL};
    i.unique_number=1; i.manufacturer=2042; i.industry=4; i.device_class=30;
    i.device_function=140; i.channels=3; i.dimmable_mask=7; s.address=14;
    if(!n2k_init(&n,&i,&s,&cb,0)) return 2;
    n2k_poll(&n,0); n2k_poll(&n,250); emit=true;
    if(argc==2 && !strcmp(argv[1],"command")) {
        n2k_frame f={0}; unsigned long id; unsigned dlc;
        while(scanf("%lx %u",&id,&dlc)==2) {
            if(dlc>8) return 3;
            f.id=(uint32_t)id; f.dlc=(uint8_t)dlc;
            for(unsigned j=0;j<dlc;j++) { unsigned b; if(scanf("%x",&b)!=1 || b>255) return 3; f.data[j]=(uint8_t)b; }
            n2k_receive(&n,&f,300);
        }
        n2k_poll(&n,301); return n.on[1] && n.duty[1]==55 ? 0 : 4;
    }
    (void)n2k_set_output(&n,1,true,55); n2k_poll(&n,300);
    (void)n2k_send_measurement(&n,1,1234,1265); n2k_poll(&n,301); return 0;
}
