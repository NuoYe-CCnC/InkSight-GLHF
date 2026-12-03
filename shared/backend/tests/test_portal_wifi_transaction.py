from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[3]

def test_real_portal_transaction_does_not_mutate_prior_configuration_on_failure(tmp_path):
    code=r'''
#include <string>
#include <vector>
#include <cassert>
#include "portal_wifi_transaction.h"
struct Mock {
 bool room=true,ip=true,saved=true;int connected=0;std::string original="old-server";
 std::vector<std::string> networks={"primary","backup"};
 bool canSave(const std::string&) {return room;}
 bool connect(const std::string&,const std::string&) {++connected;return ip;}
 bool save(const std::string &name,const std::string&) {if(!saved)return false;networks.push_back(name);return true;}
 void saveServer(const std::string &value) {original=value;}
};
int main(){
 for(int scenario=0;scenario<4;++scenario){
  Mock m;m.room=scenario!=0;m.ip=scenario!=1;m.saved=scenario!=2;
  auto result=portalWiFiTransaction(m,std::string("new"),std::string("never-logged"),std::string("new-server"));
  if(scenario<3){assert(result!=PortalWiFiResult::Saved);assert(m.original=="old-server");assert(m.networks.size()==2);}
  else {assert(result==PortalWiFiResult::Saved);assert(m.original=="new-server");assert(m.networks[1]=="backup");}
  if(scenario==0)assert(m.connected==0);
 }
 Mock m;portalWiFiTransaction(m,std::string("new"),std::string("secret"),std::string(""));assert(m.original=="old-server");
}
'''
    src=tmp_path/'portal.cpp';src.write_text(code);exe=tmp_path/'portal'
    subprocess.run(['c++','-std=c++17','-I'+str(ROOT/'shared/firmware/src'),str(src),'-o',str(exe)],check=True,capture_output=True)
    subprocess.run([str(exe)],check=True)
    portal=(ROOT/'shared/firmware/src/portal.cpp').read_text()
    assert portal.count('if (connectAndCommitPortalWiFi(ssid, pass, serverUrl))')==2
    assert 'saveServerUrl(serverUrl)' not in portal
