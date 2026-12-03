#include "network_diag.h"
#if INKSIGHT_WIFI_DIAGNOSTICS
#include "network_diag_scope.h"
#include <Arduino.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <esp_timer.h>
#include <esp_sleep.h>
#include <esp_system.h>

namespace {
portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
NetworkDiagScope scope;
uint32_t roundId=0, attemptId=0, eventCount=0;
int slot=-1;
NetworkDiagStep phase=NetworkDiagStep::Preparing;
uint64_t attemptStart=0;
RTC_DATA_ATTR uint32_t bootSequence=0;
bool installed=false;
unsigned long long stamp() { return (unsigned long long)esp_timer_get_time(); }

void eventObserved(WiFiEvent_t event, WiFiEventInfo_t info) {
    const uint64_t now=esp_timer_get_time();
    const uint8_t *ssid=nullptr; size_t length=0;
    int reason=-1, channel=0, auth=-1, scanStatus=-1, scanCount=-1;
    wifi_ap_record_t ap = {};
    bool leave=false;
    switch(event) {
        case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
            ssid=info.wifi_sta_disconnected.ssid;
            length=info.wifi_sta_disconnected.ssid_len;
            reason=info.wifi_sta_disconnected.reason;
            leave=reason==WIFI_REASON_ASSOC_LEAVE;
            break;
        case ARDUINO_EVENT_WIFI_STA_CONNECTED:
            ssid=info.wifi_sta_connected.ssid;
            length=info.wifi_sta_connected.ssid_len;
            channel=info.wifi_sta_connected.channel;
            auth=info.wifi_sta_connected.authmode;
            break;
        case ARDUINO_EVENT_WIFI_STA_GOT_IP:
            if (esp_wifi_sta_get_ap_info(&ap)==ESP_OK) {
                ssid=ap.ssid;length=strnlen((const char*)ap.ssid,32);
                channel=ap.primary;auth=ap.authmode;
            }
            break;
        case ARDUINO_EVENT_WIFI_SCAN_DONE:
            scanStatus=info.wifi_scan_done.status;
            scanCount=info.wifi_scan_done.number;
            break;
        case ARDUINO_EVENT_WIFI_STA_START:
        case ARDUINO_EVENT_WIFI_STA_STOP:
        case ARDUINO_EVENT_WIFI_STA_LOST_IP:break;
        default:return;
    }
    uint32_t rid, aid;int targetSlot, step;bool matching, eligible, emit;
    portENTER_CRITICAL(&mux);
    rid=roundId;aid=attemptId;targetSlot=slot;step=(int)phase;
    matching=scope.matches(ssid,length);
    eligible=scope.eligible(now,ssid,length,leave);
    emit=eventCount++<64;
    portEXIT_CRITICAL(&mux);
    if (!emit)return;
    Serial.printf("[ND][EVENT] boot=%u round=%u attempt=%u slot=%d us=%llu event=%d phase=%d target_match=%d window_eligible=%d local_leave=%d reason=%d channel=%d auth=%d scan_status=%d scan_count=%d status=%d origin_generation=unavailable\n",
        bootSequence,rid,aid,targetSlot,(unsigned long long)now,(int)event,step,
        matching,eligible,leave,reason,channel,auth,scanStatus,scanCount,(int)WiFi.status());
}
}

void networkDiagRound(const char *path) {
    if (!installed) {
        installed=true;++bootSequence;
        WiFi.onEvent(eventObserved);
    }
    portENTER_CRITICAL(&mux);
    ++roundId;attemptId=0;slot=-1;eventCount=0;scope.close();phase=NetworkDiagStep::Preparing;
    portEXIT_CRITICAL(&mux);
    Serial.printf("[ND][ROUND] boot=%u round=%u us=%llu path=%s wake=%d reset=%d auto_reconnect=%d\n",
        bootSequence,roundId,stamp(),path,(int)esp_sleep_get_wakeup_cause(),
        (int)esp_reset_reason(),WiFi.getAutoReconnect());
    networkDiagSnapshot("round-start");
}

void networkDiagSnapshot(const char *stage) {
    wifi_country_t country={};uint8_t channel=0;wifi_second_chan_t second=WIFI_SECOND_CHAN_NONE;
    const int ce=(int)esp_wifi_get_country(&country),ch=(int)esp_wifi_get_channel(&channel,&second);
    const int bits=WiFiGenericClass::getStatusBits();
    Serial.printf("[ND][STATE] boot=%u round=%u attempt=%u us=%llu stage=%s mode=%d status=%d bits=%d scanning=%d country_rc=%d cc=%.2s schan=%u nchan=%u policy=%d channel_rc=%d channel=%u second=%d auto_reconnect=%d\n",
        bootSequence,roundId,attemptId,stamp(),stage,(int)WiFi.getMode(),(int)WiFi.status(),
        bits,(bits & WIFI_SCANNING_BIT)!=0,ce,ce==ESP_OK?country.cc:"??",
        country.schan,country.nchan,(int)country.policy,ch,channel,(int)second,WiFi.getAutoReconnect());
}

void networkDiagAttempt(int target, const char *ssid, uint32_t budget, bool visible) {
    portENTER_CRITICAL(&mux);
    ++attemptId;slot=target;scope.open(attemptId,ssid);phase=NetworkDiagStep::Preparing;
    attemptStart=esp_timer_get_time();
    portEXIT_CRITICAL(&mux);
    Serial.printf("[ND][ATTEMPT] boot=%u round=%u attempt=%u slot=%d us=%llu budget_ms=%u scan_visible=%d channel_hint=0 bssid_hint=none\n",
        bootSequence,roundId,attemptId,target,stamp(),budget,visible);
}

void networkDiagStep(NetworkDiagStep next, int detail) {
    portENTER_CRITICAL(&mux);
    phase=next;
    if (next==NetworkDiagStep::BeforeBegin)scope.begin(esp_timer_get_time());
    if (next==NetworkDiagStep::Finished)scope.close();
    portEXIT_CRITICAL(&mux);
    Serial.printf("[ND][STEP] boot=%u round=%u attempt=%u slot=%d us=%llu phase=%d detail=%d\n",
        bootSequence,roundId,attemptId,slot,stamp(),(int)next,detail);
}

void networkDiagTarget(int target,bool visible,int channel,int rssi,int auth) {
    Serial.printf("[ND][TARGET] boot=%u round=%u us=%llu slot=%d visible=%d channel=%d rssi=%d auth=%d source=this-scan\n",
        bootSequence,roundId,stamp(),target,visible,channel,rssi,auth);
}

void networkDiagResult(bool success,int status,bool associated,bool hasIp) {
    const uint64_t now=esp_timer_get_time();
    networkDiagStep(NetworkDiagStep::Finished);
    Serial.printf("[ND][RESULT] boot=%u round=%u attempt=%u slot=%d us=%llu elapsed_us=%llu success=%d status=%d associated_current_target=%d has_ip=%d\n",
        bootSequence,roundId,attemptId,slot,(unsigned long long)now,
        (unsigned long long)(now-attemptStart),success,status,associated,hasIp);
    networkDiagSnapshot("attempt-end");
}
void networkDiagIo(const char *stage,int detail) {
    Serial.printf("[ND][IO] boot=%u round=%u attempt=%u us=%llu stage=%s detail=%d\n",
        bootSequence,roundId,attemptId,stamp(),stage,detail);
}
#endif
