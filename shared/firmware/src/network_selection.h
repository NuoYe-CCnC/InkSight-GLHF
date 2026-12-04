#pragma once
#include <stdint.h>
#include <string.h>

// RTC-only scheduling, not credentials/order mutation. Standalone production
// model also used by replay tests; no SDK calls, flash writes or wallclock need.
struct NetworkSelection {
    uint32_t magic,round,lastFailRound[5],coolUntil[5];
    uint8_t signature[32],failures[5],count;
    int8_t recent;
    bool enabled;
    uint16_t cooldown;
    uint8_t threshold,probeRounds;
    void reset() {*this={};magic=0x4e503333;recent=-1;}
    void configure(const uint8_t *fingerprint,int n,bool on,unsigned seconds,unsigned fails,unsigned probe,bool cold) {
        if(cold || magic!=0x4e503333 || n!=count || memcmp(signature,fingerprint,32)!=0) {
            reset();memcpy(signature,fingerprint,32);count=n<0?0:n>5?5:n;
        }
        enabled=on;cooldown=seconds<30?30:seconds>1800?1800:seconds;
        threshold=fails<1?1:fails>5?5:fails;probeRounds=probe<2?2:probe>20?20:probe;
        ++round;
    }
    bool cooling(int slot,uint32_t now) const {
        return failures[slot]>=threshold && (round-lastFailRound[slot])<probeRounds &&
            (!now || !coolUntil[slot] || now<coolUntil[slot]);
    }
    int order(int *slots,uint32_t now) const {
        int n=0;
        auto push=[&](int slot){if(slot<0 || slot>=count)return;for(int i=0;i<n;++i)if(slots[i]==slot)return;slots[n++]=slot;};
        if(!enabled){for(int i=0;i<count;++i)push(i);return n;}
        // Bounded rediscovery of original preference, including hidden APs.
        // A working recent AP wins between probes. No permanent blacklist.
        if(round%probeRounds==0)for(int i=0;i<count && (recent<0 || i<recent);++i)if(!cooling(i,now))push(i);
        push(recent);
        for(int i=0;i<count;++i)if(!cooling(i,now))push(i);
        // Last resort: after the working AP fails, even cooling alternatives
        // remain available within the original per-wake attempt/time budget.
        for(int i=0;i<count;++i)push(i);
        return n;
    }
    void result(int slot,bool ipOk,uint32_t now) {
        if(slot<0 || slot>=count)return;
        if(ipOk){recent=slot;failures[slot]=0;coolUntil[slot]=0;return;}
        if(failures[slot]<255)++failures[slot];
        lastFailRound[slot]=round;coolUntil[slot]=now?now+cooldown:0;
        if(recent==slot)recent=-1;
    }
    static unsigned attemptBudget(unsigned elapsed,unsigned roundBudget,unsigned cap) {
        if(elapsed>=roundBudget)return 0;
        unsigned left=roundBudget-elapsed;return cap<left?cap:left;
    }
};
static_assert(sizeof(NetworkSelection)<=128,"network selection RTC budget");
