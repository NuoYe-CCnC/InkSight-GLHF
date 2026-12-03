#pragma once
#include <stdint.h>
#include <stddef.h>

// RTC-only bounded evidence. No network names, addresses, identifiers or text.
// Raw disconnects are window-matched observations, never attributed causes.
struct NetworkEvidenceRow {
    uint32_t seq, boot, ms, at, attempt, elapsed;
    int32_t detail;
    int8_t slot;
    uint8_t kind, flags;
};
struct NetworkEvidenceModel {
    static constexpr uint32_t Magic=0x4e453032;
    static constexpr unsigned Capacity=24, FailureCapacity=6;
    uint32_t magic, seq, boot, attempt;
    uint16_t ignoredLeave, ignoredOutside;
    uint8_t count, head, failureCount, failureHead, currentStage, retries;
    uint32_t retrySeconds;
    int8_t slot;
    uint8_t disconnects;
    NetworkEvidenceRow rows[Capacity], failures[FailureCapacity];
    void init() {
        if (magic!=Magic || count>Capacity || head>=Capacity || failureCount>FailureCapacity || failureHead>=FailureCapacity) {
            *this={};magic=Magic;slot=-1;
        }
    }
    void beginBoot() {init();++boot;attempt=0;slot=-1;disconnects=0;}
    void add(uint8_t kind,int32_t detail,uint8_t flags,uint32_t ms,uint32_t at,uint32_t elapsed=0,bool failure=false) {
        init();NetworkEvidenceRow r={++seq,boot,ms,at,attempt,elapsed,detail,slot,kind,flags};
        rows[head]=r;head=(head+1)%Capacity;if(count<Capacity)++count;
        if(failure){failures[failureHead]=r;failureHead=(failureHead+1)%FailureCapacity;if(failureCount<FailureCapacity)++failureCount;}
    }
    void startAttempt(int8_t target,int32_t budget,uint8_t flags,uint32_t ms,uint32_t at) {
        init();++attempt;slot=target;disconnects=0;add(3,budget,flags,ms,at);
    }
    void disconnect(int reason,bool eligible,bool intentional,uint32_t ms,uint32_t at) {
        init();
        if(intentional || reason==8){if(ignoredLeave<65535)++ignoredLeave;return;}
        if(!eligible){if(ignoredOutside<65535)++ignoredOutside;return;}
        if(disconnects<3 && reason>=0 && reason<=65535){++disconnects;add(4,reason,32,ms,at,0,true);}
    }
    void failure(uint8_t stage,uint32_t ms,uint32_t at) {init();currentStage=stage;add(8,stage,0,ms,at,0,true);}
    void retry(uint8_t n,uint32_t seconds,uint32_t ms,uint32_t at) {init();retries=n;retrySeconds=seconds;add(10,seconds,n,ms,at,0,true);}
    void data(uint32_t ms,uint32_t at) {init();currentStage=0;retries=0;retrySeconds=0;add(9,0,4,ms,at);}
};
static_assert(sizeof(NetworkEvidenceModel)<=1200,"network evidence RTC budget");
