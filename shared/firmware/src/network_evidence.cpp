#include "network_evidence.h"
#include "config.h"
#include "network_evidence_model.h"
#include "network_diag_scope.h"
#include <Arduino.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <esp_timer.h>
#include <time.h>
namespace {
RTC_DATA_ATTR NetworkEvidenceModel evidence={};
portMUX_TYPE evidenceMux=portMUX_INITIALIZER_UNLOCKED;
NetworkDiagScope scope;
bool installed=false;
uint32_t started=0;
uint32_t epoch(){time_t n=time(nullptr);return n>=1672502400LL && (uint64_t)n<=4102444800ULL?(uint32_t)n:0;}
void eventObserved(WiFiEvent_t event,WiFiEventInfo_t info){
    if(event!=ARDUINO_EVENT_WIFI_STA_DISCONNECTED && event!=ARDUINO_EVENT_WIFI_STA_CONNECTED && event!=ARDUINO_EVENT_WIFI_STA_GOT_IP)return;
    const uint64_t us=esp_timer_get_time();const uint32_t ms=millis(),at=epoch();
    const uint8_t *ssid=nullptr;size_t len=0;int reason=0;bool leave=false;wifi_ap_record_t ap={};
    if(event==ARDUINO_EVENT_WIFI_STA_DISCONNECTED){ssid=info.wifi_sta_disconnected.ssid;len=info.wifi_sta_disconnected.ssid_len;reason=info.wifi_sta_disconnected.reason;leave=reason==WIFI_REASON_ASSOC_LEAVE;}
    else if(event==ARDUINO_EVENT_WIFI_STA_CONNECTED){ssid=info.wifi_sta_connected.ssid;len=info.wifi_sta_connected.ssid_len;}
    else if(esp_wifi_sta_get_ap_info(&ap)==ESP_OK){ssid=ap.ssid;len=strnlen((const char*)ap.ssid,32);}
    portENTER_CRITICAL(&evidenceMux);
    const bool eligible=scope.eligible(us,ssid,len,leave);
    if(event==ARDUINO_EVENT_WIFI_STA_DISCONNECTED)evidence.disconnect(reason,eligible,leave,ms,at);
    else if(eligible)evidence.add(event==ARDUINO_EVENT_WIFI_STA_CONNECTED?5:6,0,32,ms,at,ms-started);
    portEXIT_CRITICAL(&evidenceMux);
}
}
void networkEvidenceRound(){
    if(!installed){installed=true;portENTER_CRITICAL(&evidenceMux);evidence.beginBoot();portEXIT_CRITICAL(&evidenceMux);WiFi.onEvent(eventObserved);}
    const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);scope.close();evidence.add(1,0,0,ms,at);portEXIT_CRITICAL(&evidenceMux);
}
void networkEvidenceScan(int result,uint32_t elapsed){const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);evidence.add(2,result,0,ms,at,elapsed);portEXIT_CRITICAL(&evidenceMux);}
void networkEvidenceAttempt(int slot,const char *ssid,uint32_t budget,bool known,bool visible){
    const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);scope.close();evidence.startAttempt(slot,budget,(known?1:0)|(visible?2:0),ms,at);scope.open(evidence.attempt,ssid);started=ms;portEXIT_CRITICAL(&evidenceMux);
}
void networkEvidenceBegin(){portENTER_CRITICAL(&evidenceMux);scope.begin(esp_timer_get_time());portEXIT_CRITICAL(&evidenceMux);}
void networkEvidenceResult(bool success,int status,bool associated,bool ip){
    const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);evidence.add(7,status,(success?4:0)|(associated?8:0)|(ip?16:0),ms,at,ms-started);if(!success)scope.close();portEXIT_CRITICAL(&evidenceMux);
}
void networkEvidenceFailure(uint8_t stage){const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);evidence.failure(stage,ms,at);portEXIT_CRITICAL(&evidenceMux);}
void networkEvidenceIo(uint8_t stage,int detail,uint32_t elapsed){const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);evidence.add(11,detail,stage,ms,at,elapsed);portEXIT_CRITICAL(&evidenceMux);}
void networkEvidenceData(){const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);evidence.data(ms,at);scope.close();portEXIT_CRITICAL(&evidenceMux);}
void networkEvidenceRetry(int count,int seconds){const uint32_t ms=millis(),at=epoch();portENTER_CRITICAL(&evidenceMux);scope.close();evidence.retry(count<0?0:count>32?32:count,seconds<0?0:seconds>86400?86400:seconds,ms,at);portEXIT_CRITICAL(&evidenceMux);}
void networkEvidenceSleep(){portENTER_CRITICAL(&evidenceMux);scope.close();portEXIT_CRITICAL(&evidenceMux);}
void networkEvidenceWrite(JsonObject object){
    NetworkEvidenceModel copy;portENTER_CRITICAL(&evidenceMux);evidence.init();copy=evidence;portEXIT_CRITICAL(&evidenceMux);
    object["schema"]=1;object["boot"]=copy.boot;object["current_stage"]=copy.currentStage;object["retries"]=copy.retries;
    object["ignored_leave"]=copy.ignoredLeave;object["ignored_outside"]=copy.ignoredOutside;
    object["retry_seconds"]=copy.retrySeconds;object["origin_generation_known"]=false;
    auto append=[](JsonArray out,const NetworkEvidenceRow &v){JsonArray row=out.add<JsonArray>();row.add(v.seq);row.add(v.boot);row.add(v.ms);row.add(v.at);row.add(v.attempt);row.add(v.slot);row.add(v.kind);row.add(v.detail);row.add(v.flags);row.add(v.elapsed);};
    JsonArray rows=object["rows"].to<JsonArray>();unsigned n=copy.count>12?12:copy.count;for(unsigned i=0;i<n;++i)append(rows,copy.rows[(copy.head+copy.Capacity-n+i)%copy.Capacity]);
    JsonArray failures=object["failures"].to<JsonArray>();for(unsigned i=0;i<copy.failureCount;++i)append(failures,copy.failures[(copy.failureHead+copy.FailureCapacity-copy.failureCount+i)%copy.FailureCapacity]);
}

void networkEvidenceEmitFailureStatus(){
    JsonDocument receipt;receipt["schema"]=1;receipt["build_id"]=INKSIGHT_BUILD_ID;
    receipt["compatibility"]="INKSIGHT_COMPAT_V1_SSD1677_N32R16";receipt["network_json"]=false;
    receipt["diagnostic_only"]=true;receipt["physical_confirmed"]=false;
    receipt["network_failure_at"]=epoch();networkEvidenceWrite(receipt["network_diagnostics"].to<JsonObject>());
    Serial.print("[INKSIGHT_NETWORK] ");serializeJson(receipt,Serial);Serial.println();
}
