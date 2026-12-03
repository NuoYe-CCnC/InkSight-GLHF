#pragma once
#include <ArduinoJson.h>
#include <stdint.h>
void networkEvidenceRound();
void networkEvidenceScan(int result,uint32_t elapsed);
void networkEvidenceAttempt(int slot,const char *ssid,uint32_t budget,bool known,bool visible);
void networkEvidenceBegin();
void networkEvidenceResult(bool success,int status,bool associated,bool ip);
void networkEvidenceFailure(uint8_t stage);
void networkEvidenceIo(uint8_t stage,int detail,uint32_t elapsed=0);
void networkEvidenceData();
void networkEvidenceRetry(int count,int seconds);
void networkEvidenceSleep();
void networkEvidenceWrite(JsonObject object);
void networkEvidenceEmitFailureStatus();
