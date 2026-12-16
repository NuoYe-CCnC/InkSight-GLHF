"""Desktop Gmail readonly OAuth. User browser consent, state/PKCE, loopback only.

No browser session reuse; tokens/client secret live only in memory + Keychain.
"""
import base64
import hashlib
import hmac
import json
import secrets
import ssl
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import urlencode,urlsplit,parse_qs
from urllib import request
from .gmail_keychain import Store

SCOPE='https://www.googleapis.com/auth/gmail.readonly'
AUTH='https://accounts.google.com/o/oauth2/v2/auth'
TOKEN='https://oauth2.googleapis.com/token'
REVOKE='https://oauth2.googleapis.com/revoke'
_lock=threading.Lock()
_state={'state':'not_connected'}

class OAuthError(RuntimeError):pass
class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def post(url,fields):
    if url not in {TOKEN,REVOKE}:raise OAuthError('gmail_invalid_endpoint')
    import certifi
    opener=request.build_opener(NoRedirect(),request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
    with opener.open(request.Request(url,data=urlencode(fields).encode(),headers={'Content-Type':'application/x-www-form-urlencoded'}),timeout=15) as response:
        raw=response.read(65537)
    if len(raw)>65536:raise OAuthError('gmail_oauth_response_size')
    return json.loads(raw) if raw.strip() else {}


def import_client(document,*,store=None):
    if _lock.locked():raise OAuthError('gmail_authorization_in_progress')
    if not isinstance(document,dict):raise OAuthError('gmail_desktop_client_required')
    cfg=document.get('installed')
    if (not isinstance(cfg,dict) or not isinstance(cfg.get('client_id'),str)
        or not cfg['client_id'].endswith('.apps.googleusercontent.com')
        or cfg.get('auth_uri') not in {AUTH,'https://accounts.google.com/o/oauth2/auth'} or cfg.get('token_uri')!=TOKEN
        or not isinstance(cfg.get('client_secret'),str) or not 1<=len(cfg['client_secret'])<=1024):
        raise OAuthError('gmail_desktop_client_required')
    vault=store or Store();previous=vault.get('desktop_client')
    if previous and previous.get('client_id')!=cfg['client_id'] and vault.get('oauth_tokens'):
        raise OAuthError('gmail_disconnect_before_client_change')
    vault.put('desktop_client',{k:cfg[k] for k in ('client_id','client_secret')})
    return {'client_configured':True}


def parameters(client,redirect):
    verifier=secrets.token_urlsafe(48);state=secrets.token_urlsafe(32)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    fields=dict(client_id=client['client_id'],redirect_uri=redirect,response_type='code',scope=SCOPE,
        access_type='offline',prompt='consent select_account',state=state,code_challenge=challenge,code_challenge_method='S256')
    return AUTH+'?'+urlencode(fields),verifier,state


def run(*,store=None,opener=webbrowser.open,exchange=post,timeout=180):
    global _state
    if not _lock.acquire(False):return {'state':'authorizing'}
    server=None
    try:
        vault=store or Store();client=vault.get('desktop_client')
        if not client:raise OAuthError('gmail_desktop_client_missing')
        received={};path='/oauth/'+secrets.token_urlsafe(20)
        class Callback(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                parsed=urlsplit(self.path);query=parse_qs(parsed.query)
                state_ok=(parsed.path==path and len(query.get('state',[]))==1
                    and hmac.compare_digest(query['state'][0],expected))
                valid_code=state_ok and len(query.get('code',[]))==1 and len(query['code'][0])<=4096 and 'error' not in query
                valid_error=state_ok and len(query.get('error',[]))==1 and 'code' not in query
                valid=valid_code or valid_error
                if valid_code:received['code']=query['code'][0]
                if valid_error:received['error']='denied' if query['error'][0]=='access_denied' else 'authorization_failed'
                self.send_response(200 if valid else 400);self.send_header('Content-Type','text/plain; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers()
                self.wfile.write(('授权已接收，可以关闭此页。' if valid else '授权未完成，请回到 InkSight。').encode())
        class LoopbackServer(HTTPServer):
            def get_request(self):
                sock,address=super().get_request();sock.settimeout(2);return sock,address
            def handle_error(self,*args):pass
        server=LoopbackServer(('127.0.0.1',0),Callback);server.timeout=0.5
        redirect=f'http://127.0.0.1:{server.server_port}{path}'
        url,verifier,expected=parameters(client,redirect)
        _state={'state':'authorizing','started_at':time.time()}
        if not opener(url):raise OAuthError('gmail_browser_open_failed')
        deadline=time.monotonic()+timeout
        while not received and time.monotonic()<deadline:server.handle_request()
        if not received:raise OAuthError('gmail_authorization_timeout')
        if received.get('error'):raise OAuthError('gmail_user_denied' if received['error']=='denied' else 'gmail_authorization_failed')
        tokens=exchange(TOKEN,dict(client_id=client['client_id'],client_secret=client['client_secret'],
            code=received['code'],grant_type='authorization_code',redirect_uri=redirect,code_verifier=verifier))
        if (not isinstance(tokens.get('access_token'),str) or not isinstance(tokens.get('refresh_token'),str)
            or set(tokens.get('scope','').split())!={SCOPE}):raise OAuthError('gmail_readonly_consent_missing')
        tokens={k:tokens[k] for k in ('access_token','refresh_token','expires_in','scope') if k in tokens}
        tokens['expires_at']=time.time()+min(3600,max(0,int(tokens.get('expires_in',0))))
        vault.put('oauth_tokens',tokens);vault.delete('sender_policy')
        _state={'state':'connected_sender_unverified','checked_at':time.time()}
    except Exception as exc:
        _state={'state':'not_connected','reason':str(exc) if isinstance(exc,OAuthError) else 'gmail_authorization_failed'}
    finally:
        if server:server.server_close()
        _lock.release()
    return dict(_state)


def begin():
    if _lock.locked():return {'state':'authorizing'}
    threading.Thread(target=run,name='gmail-user-consent',daemon=True).start()
    return {'state':'authorizing'}


def disconnect(*,store=None,exchange=post):
    if _lock.locked():raise OAuthError('gmail_authorization_in_progress')
    vault=store or Store();tokens=vault.get('oauth_tokens');revoked=False
    if tokens:
        try:exchange(REVOKE,{'token':tokens.get('refresh_token') or tokens.get('access_token')});revoked=True
        except Exception:pass
    for key in ('oauth_tokens','sender_policy'):vault.delete(key)
    _state.clear();_state.update(state='not_connected')
    return {'state':'not_connected','local_credentials_cleared':True,'remote_revoked':revoked}


def status(*,store=None):
    vault=store or Store()
    verified=bool(vault.get('sender_policy'))
    return dict(state='authorizing' if _lock.locked() else
                ('connected_verified' if verified else 'connected_sender_unverified') if vault.get('oauth_tokens') else 'not_connected',
                client_configured=bool(vault.get('desktop_client')),
                sender_verified=verified,automatic_mail_processing=False,
                scope=SCOPE,permissions_note='Google 只读权限覆盖全部邮件；应用内另行过滤订阅通知。')


def access_token(*,store=None,exchange=post,now=None):
    vault=store or Store();clock=time.time() if now is None else now
    tokens=vault.get('oauth_tokens');client=vault.get('desktop_client')
    if not tokens or not client:raise OAuthError('gmail_reconnect_required')
    if tokens.get('expires_at',0)>clock+60:return tokens['access_token']
    try:
        fresh=exchange(TOKEN,dict(client_id=client['client_id'],client_secret=client['client_secret'],
            refresh_token=tokens['refresh_token'],grant_type='refresh_token'))
        if not isinstance(fresh.get('access_token'),str):raise OAuthError('gmail_reconnect_required')
        if fresh.get('scope') and set(fresh['scope'].split())!={SCOPE}:raise OAuthError('gmail_readonly_consent_missing')
        tokens.update(access_token=fresh['access_token'],expires_at=clock+min(3600,max(0,int(fresh.get('expires_in',0)))))
        vault.put('oauth_tokens',tokens)
        return tokens['access_token']
    except OAuthError:raise
    except Exception:raise OAuthError('gmail_refresh_failed_reconnect_or_retry') from None
