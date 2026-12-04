#include "network_selection.h"
#include <cassert>
#include <cstdio>
static uint8_t signature[32]={1};
static void setup(NetworkSelection &p,bool on,int n=2,bool cold=false,uint32_t tick=1) {
    (void)tick;p.configure(signature,n,on,300,2,5,cold);
}
int main() {
    NetworkSelection p={};int order[5];setup(p,true);p.order(order,1000);assert(order[0]==0 && order[1]==1);
    p.result(0,false,1000);p.result(1,true,1001);setup(p,true);p.order(order,1060);assert(order[0]==1);
    // Turning the independent strategy off restores original preference.
    setup(p,false);p.order(order,1120);assert(order[0]==0 && order[1]==1);
    setup(p,true);p.order(order,1180);assert(order[0]==1);
    // A failed recent AP permits fallback in the same unchanged two-attempt budget.
    p.result(1,false,1180);p.result(0,true,1181);setup(p,true);p.order(order,1240);assert(order[0]==0);
    // Credentials/list identity changes and cold boots invalidate old ranking.
    signature[5]=2;setup(p,true);assert(p.recent==-1);p.result(1,true,1241);setup(p,true,2,true);assert(p.recent==-1);
    // Repeated failures cool a slot, but expiration/round bound still permit rediscovery.
    setup(p,true);p.result(0,false,1300);setup(p,true);p.result(0,false,1360);assert(p.cooling(0,1361));
    assert(!p.cooling(0,1661));
    for(int i=0;i<5;++i)setup(p,true);assert(!p.cooling(0,0));
    // No last-success AP: cooling candidates remain last-resort alternatives.
    p.recent=1;p.failures[0]=2;p.lastFailRound[0]=p.round;p.coolUntil[0]=9999;
    p.order(order,1400);assert(order[0]==1 && order[1]==0);
    // Cloud failure never calls the L2 result(false) branch; no credential penalty.
    p.result(1,true,1400);auto previous=p.failures[1];setup(p,true);assert(p.recent==1 && p.failures[1]==previous);
    assert(NetworkSelection::attemptBudget(24000,25000,9000)==1000);
    assert(NetworkSelection::attemptBudget(25000,25000,9000)==0);
    // Replay same measured slot outcome/elapsed sample through production planner.
    // Each round retains one ordinary scan, <=2 attempts and 25s budget.
    unsigned costs[2]={9327,635};
    for(bool on:{false,true}) {
        NetworkSelection model={};unsigned attempts=0,total=0,probes=0;
        for(unsigned round=0;round<10;++round) {
            setup(model,on);model.order(order,2000+60*round);unsigned elapsed=10000;
            for(int index=0;index<2;++index) {
                unsigned budget=NetworkSelection::attemptBudget(elapsed,25000,9000);if(!budget)break;
                int slot=order[index];++attempts;elapsed+=costs[slot];model.result(slot,slot==1,2000+60*round);
                if(slot==0)++probes;else break;
            }
            assert(elapsed<=25300);total+=elapsed;
        }
        if(on){assert(attempts==13);assert(probes==3);}else{assert(attempts==20);assert(probes==10);}
        printf("enabled=%d rounds=10 attempts=%u failed_slot_probes=%u replay_elapsed_ms=%u\n",on,attempts,probes,total);
    }
}
