"""Bounded, readonly Gmail access, gated on explicitly verified sender policy.

No messages are queried until the real subscription identity is confirmed.
Only exact sender/subject candidates are fetched. No external links or images
are visited, no read flags changed, and no body is sent to models or uploads.
"""
import base64
import hashlib
import json
import re
import ssl
from email.utils import parseaddr
from urllib import request
from urllib.parse import urlencode
from . import gmail_oauth
from .gmail_keychain import Store

MAX_BYTES=256*1024
BASE='https://gmail.googleapis.com/gmail/v1/users/me/'


def interval(mode,active_event=False):
    return 300 if active_event or mode=='active' else 600 if mode=='light' else 1800


def api(path,token,query=None):
    if path not in {'profile','messages'} and not re.fullmatch(r'messages/[A-Za-z0-9_-]{1,100}',path):raise ValueError('gmail_path_rejected')
    import certifi
    opener=request.build_opener(gmail_oauth.NoRedirect(),request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
    url=BASE+path+('?' + urlencode(query,doseq=True) if query else '')
    with opener.open(request.Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/json'}),timeout=10) as response:raw=response.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('gmail_response_too_large')
    return json.loads(raw)


def trusted_policy(policy):
    return (isinstance(policy,dict) and policy.get('confirmation')=='user_verified_subscription_notice'
        and isinstance(policy.get('sender'),str) and re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+',policy['sender'])
        and isinstance(policy.get('subject'),str) and 1<=len(policy['subject'])<=160
        and not re.search(r'[\r\n"]',policy['subject']))


def authenticated_headers(message,policy):
    headers=message.get('payload',{}).get('headers',[])
    def values(name):return [r.get('value','') for r in headers if str(r.get('name','')).lower()==name]
    senders=values('from');subjects=values('subject')
    if len(senders)!=1 or parseaddr(senders[0])[1].lower()!=policy['sender'].lower() or subjects!=[policy['subject']]:return False
    # First Authentication-Results must be Gmail's receiving verdict. Additional
    # attacker-supplied copies cannot substitute for a failing outer verdict.
    auth=values('authentication-results')
    if not auth or not re.match(r'^mx\.google\.com\s*;',auth[0],re.I):return False
    domain=policy['sender'].rsplit('@',1)[1].lower()
    return bool(re.search(r'\bdkim=pass\b[^;]*\bheader\.d='+re.escape(domain)+r'(?:\s|;|$)',auth[0],re.I))


def plain_text(payload):
    if payload.get('mimeType')=='text/plain':
        data=payload.get('body',{}).get('data','')
        if len(data)>MAX_BYTES:raise ValueError('gmail_body_too_large')
        return base64.urlsafe_b64decode(data+'='*(-len(data)%4)).decode('utf-8')[:32000]
    # HTML-only mail is unsupported until its real template is verified. Never
    # load external content to compensate for a missing plaintext part.
    return '\n'.join(plain_text(p) for p in payload.get('parts',[])[:20])[:32000]


def extract(text):
    links=sorted(set(re.findall(r'https://(?:x\.com|twitter\.com)/thsottiaux/status/(\d{5,24})(?!\d)',text)))
    result=[]
    for ident in links[:4]:
        # Date and execution role must be explicit in the SAME short line.
        # Mail Date/internalDate are receipt/publication metadata only.
        target=None
        for line in text.splitlines():
            match=re.fullmatch(r'\s*(?:预计重置|计划重置|预计发放)[：: ]+(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})\s*(?:北京时间|UTC\+0?8(?::00)?)\s*',line)
            if match:
                from datetime import datetime,timezone,timedelta
                value=int(datetime.strptime(match[1]+' '+match[2],'%Y-%m-%d %H:%M').replace(tzinfo=timezone(timedelta(hours=8))).timestamp())
                if target is not None and value!=target:target=None;break
                target=value
        if len(links)!=1:target=None
        result.append(dict(post_id=ident,target_at=target,source_url=f'https://x.com/thsottiaux/status/{ident}',
                           time_basis='explicit_mail_execution_line' if target else 'mail_time_unconfirmed'))
    return result


def check(previous,now,*,store=None,requester=api,token_provider=gmail_oauth.access_token):
    out=dict(previous or {});out['new_notices']=0;vault=store or Store();policy=vault.get('sender_policy')
    if not trusted_policy(policy):
        return dict(out,state='sender_unverified',automatic_mail_processing=False,last_attempt_at=now,next_allowed_at=now+1800)
    if now<out.get('next_allowed_at',0):return out
    out['last_attempt_at']=now
    try:
        token=token_provider(store=vault)
        profile=requester('profile',token)
        # Stored privately and never included in diagnostics. Distinct accounts
        # cannot consume each other's message IDs or verified sender policy.
        account=hashlib.sha256(profile['emailAddress'].lower().encode()).hexdigest()
        if policy.get('account')!=account:return dict(out,state='account_policy_mismatch',automatic_mail_processing=False)
        query='from:"'+policy['sender']+'" subject:"'+policy['subject']+'" newer_than:3d'
        page=requester('messages',token,{'q':query,'maxResults':20})
        seen=dict(out.get('seen',{}));notices=list(out.get('notices',[]));accepted=0
        for hit in page.get('messages',[])[:20]:
            ident=hit.get('id','')
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',ident):continue
            key=account+':'+ident
            if key in seen:continue
            message=requester('messages/'+ident,token,{'format':'full'})
            if not authenticated_headers(message,policy):seen[key]='rejected_authentication';continue
            text=plain_text(message.get('payload',{}))
            rows=extract(text)
            # Mail body is consumed in memory; persist only bounded semantic
            # fields. No unsubscribe URL, private text or arbitrary links.
            for row in rows:notices.append(dict(row,received_at=int(message['internalDate'])/1000,checked_at=now,message_key=key))
            seen[key]='processed';accepted+=bool(rows)
        out.update(state='current',last_success_at=now,failures=0,last_error=None,
                   seen=dict(list(seen.items())[-500:]),notices=notices[-100:],new_notices=accepted,
                   next_allowed_at=now+interval(out.get('mode','light'),out.get('active_event',False)))
    except Exception as exc:
        failures=min(8,int(out.get('failures',0))+1);code=getattr(exc,'code',None)
        from .codex_announcement_network import retry_seconds
        retry=retry_seconds((getattr(exc,'headers',None) or {}).get('Retry-After'),now) if code==429 else 0
        out.update(state='reconnect_required' if code==401 else 'failed',failures=failures,
                   last_error='http_'+str(code) if code else 'gmail_check_failed',
                   next_allowed_at=now+max(retry,86400 if code in {401,403} else min(10800,300*2**(failures-1))))
    return out


def verify_subscription(sender,subject,*,confirmed=False,store=None,requester=api,token_provider=gmail_oauth.access_token):
    """Explicit user action: confirm the exact subscribed sender and subject.

    No guessed contact address or broad mailbox discovery. The matching actual
    message must pass Gmail receiving authentication and contain original links.
    """
    vault=store or Store()
    policy=dict(sender=sender,subject=subject,confirmation='user_verified_subscription_notice')
    if confirmed is not True or not trusted_policy(policy):raise ValueError('gmail_subscription_confirmation_required')
    token=token_provider(store=vault)
    profile=requester('profile',token)
    page=requester('messages',token,{'q':'from:"'+sender+'" subject:"'+subject+'" newer_than:14d','maxResults':5})
    for hit in page.get('messages',[])[:5]:
        ident=hit.get('id','')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',ident):continue
        message=requester('messages/'+ident,token,{'format':'metadata','metadataHeaders':['From','Subject','Authentication-Results']})
        if not authenticated_headers(message,policy):continue
        full=requester('messages/'+ident,token,{'format':'full'})
        if not authenticated_headers(full,policy) or not extract(plain_text(full.get('payload',{}))):continue
        policy['account']=hashlib.sha256(profile['emailAddress'].lower().encode()).hexdigest()
        vault.put('sender_policy',policy)
        return {'sender_verified':True,'sample_verified':True}
    raise ValueError('gmail_verified_subscription_sample_missing')
