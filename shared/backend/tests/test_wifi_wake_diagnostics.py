"""Replay the actual bounded association function without radio side effects."""
from pathlib import Path
import subprocess
import pytest

FW=Path(__file__).resolve().parents[2]/'firmware/src'

HARNESS=r'''
#include <string>
#include <cstring>
#include <cassert>
#include <cstdint>
#include "network_diag.h"
#include "network_diag_scope.h"
using String=std::string;
enum {WIFI_STA=1,ESP_OK=0,WL_IDLE_STATUS=0,WL_NO_SSID_AVAIL=1,
      WL_CONNECTED=3,WL_CONNECT_FAILED=4,WL_DISCONNECTED=6};
using wl_status_t=int;
unsigned long clockMs=0,beginAt=0,connectedAt=0,associatedAt=0;
int failStatus=WL_NO_SSID_AVAIL;bool abortNow=false,canConnect=false,associate=false;
bool abortedResult=false;int resultCalls=0,lastStage=-1;bool resultSuccess=false;
String currentTarget="home-net";
unsigned long millis(){return clockMs;}
void delay(unsigned long ms){clockMs+=ms;}
bool checkAbort(){return abortNow;}
struct IPAddress {uint32_t value;operator uint32_t()const{return value;}
 String toString()const{return value?"private-ip":"0";}};
struct SerialMock {template<class... T>void printf(const char*,T...){ }void print(const char*){ }}Serial;
struct WiFiMock {
 bool mode(int){return true;} bool disconnect(){return true;}
 int begin(const char*,const char*){beginAt=clockMs;return failStatus;}
 int status(){return canConnect&&clockMs-beginAt>=connectedAt?WL_CONNECTED:failStatus;}
 IPAddress localIP(){return {status()==WL_CONNECTED?1u:0u};}
 int RSSI(){return -42;} int channel(){return 13;}
} WiFi;
struct wifi_ap_record_t {uint8_t ssid[33];};
int esp_wifi_sta_get_ap_info(wifi_ap_record_t*p){
 if(!(associate&&clockMs-beginAt>=associatedAt))return 1;
 std::memcpy(p->ssid,currentTarget.c_str(),currentTarget.size()+1);return ESP_OK;
}
enum class NetworkFailureStage {None,Scan,Association,Authentication,IP};
void markNetworkFailure(NetworkFailureStage s,const char*){lastStage=(int)s;}
void networkEvidenceAttempt(int,const char*,uint32_t,bool,bool){}
void networkEvidenceBegin(){}
void networkEvidenceResult(bool,int,bool,bool){}
void networkDiagRound(const char*){} void networkDiagSnapshot(const char*){}
void networkDiagAttempt(int,const char*,uint32_t,bool){}
void networkDiagStep(NetworkDiagStep,int){} void networkDiagTarget(int,bool,int,int,int){}
void networkDiagResult(bool ok,int,bool,bool){++resultCalls;resultSuccess=ok;}
'''

@pytest.fixture(scope='module')
def executable(tmp_path_factory):
    folder=tmp_path_factory.mktemp('wifi-association-replay')
    source=(FW/'network.cpp').read_text()
    actual=source[source.index('static bool associatedWithTarget('):source.index('bool connectWiFi()')]
    tests=r'''
int main(int argc,char**argv){
 const int scenario=argc>1?std::stoi(argv[1]):0;
 if(scenario==0||scenario==1){
  canConnect=true;associate=true;associatedAt=300;connectedAt=1200;
  // Initial NO_SSID is transient: neither visibility flag may end the attempt.
  const bool ok=tryAssociate("home-net","never-logged-test-secret",9000,true,scenario==1,0);
  assert(ok&&clockMs>=1200&&resultCalls==1&&resultSuccess);
 } else if(scenario==2){
  associate=true;associatedAt=300;failStatus=WL_IDLE_STATUS;
  assert(!tryAssociate("home-net","test",9000,true,true,0));
  assert(lastStage==(int)NetworkFailureStage::IP&&clockMs>=9000&&clockMs<=9300);
 } else if(scenario==3){
  associate=true;associatedAt=0;currentTarget="old-other-network";
  assert(!tryAssociate("home-net","test",9000,false,false,0));
  assert(lastStage==(int)NetworkFailureStage::Scan);
 } else if(scenario==4){
  abortNow=true;assert(!tryAssociate("home-net","test",9000,true,false,0));
  assert(clockMs==0&&resultCalls==1&&!resultSuccess);
 } else if(scenario==5){
  assert(!tryAssociate("missing","test",9000,true,false,0));
  assert(clockMs>=9000&&clockMs<=9300);
  canConnect=true;associate=true;currentTarget="home-net";connectedAt=600;
  assert(tryAssociate("home-net","test",8000,true,true,1));
  assert(resultCalls==2&&resultSuccess);
 } else {
  NetworkDiagScope s;s.open(1,"home-net");s.begin(100);
  const auto* current=(const uint8_t*)"home-net";
  assert(s.eligible(101,current,8,false));
  assert(!s.eligible(99,current,8,false));
  assert(!s.eligible(101,current,8,true));
  assert(!s.eligible(101,(const uint8_t*)"office-net2g",12,false));
  assert(!s.eligible(101,nullptr,0,false));s.close();
  assert(!s.eligible(102,current,8,false));
  s.open(2,"office-net2g");s.begin(103);
  assert(!s.eligible(104,current,8,false));
 }
}
'''
    path=folder/'replay.cpp';path.write_text(HARNESS+actual+tests)
    binary=folder/'replay'
    subprocess.run(['clang++','-std=c++17','-DINKSIGHT_WIFI_DIAGNOSTICS=1','-I',str(FW),str(path),'-o',str(binary)],check=True,capture_output=True,text=True)
    return binary

@pytest.mark.parametrize('scenario',range(7))
def test_real_association_timeout_transient_status_dhcp_fallback_and_scope(executable,scenario):
    subprocess.run([str(executable),str(scenario)],check=True,capture_output=True,text=True)

def test_diagnostics_never_change_country_or_log_target_identifiers():
    diag=(FW/'network_diag.cpp').read_text()
    assert 'esp_wifi_set_country' not in diag and 'esp_wifi_set_channel' not in diag
    for line in diag.splitlines():
        if 'Serial.printf' in line:
            assert 'ssid=' not in line.lower() and 'bssid=' not in line.lower() and 'password' not in line.lower()
    assert 'origin_generation=unavailable' in diag
