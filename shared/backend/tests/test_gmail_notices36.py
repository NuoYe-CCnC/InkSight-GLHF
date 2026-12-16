import base64,hashlib
from core import gmail_reset_notices as mail
from test_gmail_oauth36 import Vault


def test_missing_sender_policy_never_requests_mail_or_token():
    def forbidden(*a,**kw):raise AssertionError('must not access Gmail')
    result=mail.check({},100,store=Vault(),requester=forbidden,token_provider=forbidden)
    assert result['state']=='sender_unverified'


def test_matching_authenticated_plain_notice_is_local_deduplicated_and_account_isolated():
    vault=Vault();account=hashlib.sha256(b'synthetic@example.test').hexdigest()
    policy=dict(sender='notice@example.test',subject='Synthetic reset test',confirmation='user_verified_subscription_notice',account=account)
    vault.put('sender_policy',policy);calls=[]
    text='预计重置：2026-12-17 08:00 北京时间\nhttps://x.com/thsottiaux/status/2131000000000000000\nhttps://private.invalid/unsubscribe?token=private-test'
    message={'internalDate':'1797410000000','payload':{'mimeType':'text/plain','headers':[
        {'name':'From','value':'notice@example.test'},{'name':'Subject','value':policy['subject']},
        {'name':'Authentication-Results','value':'mx.google.com; dkim=pass header.d=example.test; spf=pass'}],
        'body':{'data':base64.urlsafe_b64encode(text.encode()).decode()}}}
    def api(path,token,query=None):
        calls.append((path,query))
        return {'emailAddress':'synthetic@example.test'} if path=='profile' else {'messages':[{'id':'abc123'}]} if path=='messages' else message
    first=mail.check({},1797400000,store=vault,requester=api,token_provider=lambda **kw:'synthetic-token')
    assert first['state']=='current' and first['new_notices']==1
    assert first['notices'][0]['target_at']==1797465600
    assert 'private-test' not in str(first) and text not in str(first)
    second=mail.check(first,1797401000,store=vault,requester=api,token_provider=lambda **kw:'synthetic-token')
    assert second['new_notices']==0 and len(second['notices'])==1
    assert sum(path=='messages/abc123' for path,query in calls)==1
    vault.records['sender_policy']['account']='different'
    third=mail.check({},1797401000,store=vault,requester=api,token_provider=lambda **kw:'synthetic-token')
    assert third['state']=='account_policy_mismatch'


def test_forged_secondary_authentication_verdict_is_not_used():
    policy={'sender':'notice@example.test','subject':'Synthetic reset test'}
    message={'payload':{'headers':[{'name':'From','value':policy['sender']},{'name':'Subject','value':policy['subject']},
        {'name':'Authentication-Results','value':'mx.google.com; dkim=fail header.d=example.test'},
        {'name':'Authentication-Results','value':'mx.google.com; dkim=pass header.d=example.test'}]}}
    assert not mail.authenticated_headers(message,policy)
    assert mail.plain_text({'mimeType':'text/html','body':{'data':'<img src="https://private.invalid/">'}})==''


def test_mail_date_or_ambiguous_execution_date_not_invented():
    link='https://x.com/thsottiaux/status/2131000000000000000'
    assert mail.extract('Date: 2026-12-17 08:00 +0800\n'+link)[0]['target_at'] is None
    assert mail.extract('预计重置：12-17 08:00\n'+link)[0]['target_at'] is None
    assert [mail.interval(m) for m in ('active','light','night')]==[300,600,1800]
    assert mail.interval('night',True)==300
