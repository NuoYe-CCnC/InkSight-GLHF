#pragma once
#include <stdint.h>
#ifndef INKSIGHT_WIFI_DIAGNOSTICS
#define INKSIGHT_WIFI_DIAGNOSTICS 0
#endif
enum class NetworkDiagStep : int { Preparing=0, Disconnecting=1, BeforeBegin=2,
                                  AfterBegin=3, Waiting=4, Finished=5 };
#if INKSIGHT_WIFI_DIAGNOSTICS
void networkDiagRound(const char *path);
void networkDiagSnapshot(const char *stage);
void networkDiagAttempt(int slot, const char *ssid, uint32_t budget, bool visible);
void networkDiagStep(NetworkDiagStep step, int detail=0);
void networkDiagTarget(int slot, bool visible, int channel, int rssi, int auth);
void networkDiagResult(bool success, int status, bool associated, bool hasIp);
void networkDiagIo(const char *stage,int detail=0);
#else
inline void networkDiagRound(const char *) {}
inline void networkDiagSnapshot(const char *) {}
inline void networkDiagAttempt(int,const char*,uint32_t,bool) {}
inline void networkDiagStep(NetworkDiagStep,int=0) {}
inline void networkDiagTarget(int,bool,int,int,int) {}
inline void networkDiagResult(bool,int,bool,bool) {}
inline void networkDiagIo(const char*,int=0) {}
#endif
