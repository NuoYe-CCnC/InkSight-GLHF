import base64
import hashlib
import threading
import socket
_ORIGINAL_CONNECT=socket.socket.connect
from urllib.parse import urlsplit,parse_qs,urlencode
from urllib.request import urlopen
import pytest
from core import gmail_oauth as oauth

class Vault:
    def __init__(self):self.records={}
    def get(self,key):return self.records.get(key)
    def put(self,key,value):self.records[key]=value
    def delete(self,key):self.records.pop(key,None)


def client():return {'installed':dict(client_id='unit.apps.googleusercontent.com',client_secret='unit-private',auth_uri=oauth.AUTH,token_uri=oauth.TOKEN)}


def test_client_import_rejects_web_or_remote_endpoints():
    vault=Vault()
    for value in ({'web':client()['installed']}, {'installed':dict(client()['installed'],token_uri='https://evil.invalid/token')}):
        with pytest.raises(oauth.OAuthError):oauth.import_client(value,store=vault)
    assert not vault.records
    assert oauth.import_client(client(),store=vault)=={'client_configured':True}
    assert 'unit-private' not in str(oauth._state)


def test_real_loopback_state_pkce_and_tokens_not_in_result(monkeypatch):
    def isolated_connect(sock,address):
        assert address[0]=="127.0.0.1"
        return _ORIGINAL_CONNECT(sock,address)
    monkeypatch.setattr(socket.socket,"connect",isolated_connect)
    vault=Vault();oauth.import_client(client(),store=vault);pending=[];seen={}
    def browser(url):
        params=parse_qs(urlsplit(url).query);seen.update(params)
        assert params['scope']==[oauth.SCOPE] and params['prompt']==['consent select_account']
        def callback():
            with urlopen(params['redirect_uri'][0]+'?'+urlencode({'state':params['state'][0],'code':'unit-code'}),timeout=2) as response:assert response.status==200
        thread=threading.Thread(target=callback);pending.append(thread);thread.start();return True
    def exchange(url,fields):
        assert url==oauth.TOKEN and fields['code']=='unit-code'
        challenge=base64.urlsafe_b64encode(hashlib.sha256(fields['code_verifier'].encode()).digest()).rstrip(b'=').decode()
        assert challenge==seen['code_challenge'][0]
        return dict(access_token='unit-access',refresh_token='unit-refresh',scope=oauth.SCOPE,expires_in=3600)
    result=oauth.run(store=vault,opener=browser,exchange=exchange,timeout=3)
    for thread in pending:thread.join()
    assert result['state']=='connected_sender_unverified'
    assert vault.get('oauth_tokens')['refresh_token']=='unit-refresh'
    assert 'unit-' not in str(result)


def test_disconnect_clears_local_even_if_remote_fails():
    vault=Vault();vault.put('oauth_tokens',{'refresh_token':'unit-refresh'});vault.put('sender_policy',{'private':'unit'})
    def fail(*args):raise TimeoutError('do not expose unit-refresh')
    result=oauth.disconnect(store=vault,exchange=fail)
    assert result['local_credentials_cleared'] and not result['remote_revoked']
    assert not vault.records and 'unit-' not in str(result)


def test_actual_google_desktop_export_legacy_auth_url_is_supported():
    vault=Vault();document=client();document['installed']['auth_uri']='https://accounts.google.com/o/oauth2/auth'
    assert oauth.import_client(document,store=vault)['client_configured']
    url,verifier,state=oauth.parameters(vault.get('desktop_client'),'http://127.0.0.1:12345/oauth/unit')
    assert url.startswith(oauth.AUTH+'?')
    # A file can never change the actual authorization destination.
    document['installed']['auth_uri']='https://accounts.google.com.evil.invalid/o/oauth2/auth'
    with pytest.raises(oauth.OAuthError):oauth.import_client(document,store=vault)


def test_matching_state_denial_finishes_without_token_exchange(monkeypatch):
    vault=Vault();oauth.import_client(client(),store=vault);threads=[]
    def isolated_connect(sock,address):
        assert address[0]=='127.0.0.1'
        return _ORIGINAL_CONNECT(sock,address)
    monkeypatch.setattr(socket.socket,'connect',isolated_connect)
    def browser(url):
        params=parse_qs(urlsplit(url).query)
        def callback():
            with urlopen(params['redirect_uri'][0]+'?'+urlencode({'state':params['state'][0],'error':'access_denied','error_description':'not retained'}),timeout=2) as response:
                assert response.status==200
        thread=threading.Thread(target=callback);threads.append(thread);thread.start();return True
    def forbidden(*args):raise AssertionError('denial must not exchange tokens')
    result=oauth.run(store=vault,opener=browser,exchange=forbidden,timeout=3)
    for thread in threads:thread.join()
    assert result['reason']=='gmail_user_denied' and vault.get('oauth_tokens') is None
    assert 'not retained' not in str(result)
