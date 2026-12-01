"""Bounded credential-free original-source access with robots and no redirects."""
import hashlib
import json
import re
import urllib.request
import urllib.error
import urllib.robotparser
from html.parser import HTMLParser
from datetime import datetime,timezone
from .codex_announcement_sources import NoRedirect,AGENT

OFFICIAL='https://learn.chatgpt.com/docs/changelog'
LIMIT=8*1024*1024


def safe_official(url):
    return isinstance(url,str) and bool(re.fullmatch(re.escape(OFFICIAL)+r'#[A-Za-z0-9_-]{1,120}',url))


def get(url,timeout):
    req=urllib.request.Request(url,headers={'User-Agent':AGENT+'/3','Accept':'text/html,text/plain,application/json'})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=timeout) as r:
        data=r.read(LIMIT+1)
        if len(data)>LIMIT:raise ValueError('response_too_large')
        return data.decode('utf8',errors='strict')


def allowed(origin,path,timeout,requester=get):
    try:text=requester(origin+'/robots.txt',timeout)
    except urllib.error.HTTPError as e:
        if e.code!=404:raise
        text='User-agent: *\nAllow: /'
    robots=urllib.robotparser.RobotFileParser();robots.parse(text.splitlines())
    if not robots.can_fetch(AGENT,origin+path):raise ValueError('robots_disallowed')
    return robots.crawl_delay(AGENT) or robots.crawl_delay('*') or 0


def original(post,timeout,*,requester=get):
    """X public originals are attempted only when permitted, never an auth bypass.

    Current X robots denies this agent; diagnostic reports pending rather than
    inventing original text from a mirror or pretending oEmbed is allowed.
    """
    from .codex_announcement_parser import canonical_source_url,normalize_posts
    url=canonical_source_url(post.get('url'),post.get('author'),post.get('id'))
    if not url:raise ValueError('unsafe_original_url')
    path=url.removeprefix('https://x.com')
    if allowed('https://x.com',path,timeout,requester)>0:raise ValueError('robots_cooldown')
    text=requester(url,timeout)
    class Structured(HTMLParser):
        def __init__(self):super().__init__();self.active=False;self.items=[]
        def handle_starttag(self,t,a):self.active=t=='script' and dict(a).get('type')=='application/ld+json'
        def handle_endtag(self,t):
            if t=='script':self.active=False
        def handle_data(self,d):
            if self.active:
                try:self.items.append(json.loads(d))
                except ValueError:pass
    parser=Structured();parser.feed(text)
    for item in parser.items:
        if not isinstance(item,dict) or item.get('@type')!='SocialMediaPosting' or item.get('url')!=url:continue
        author=item.get('author') or {}
        if not isinstance(author,dict) or str(author.get('identifier'))!=post.get('author_id'):continue
        if author.get('url')!='https://x.com/'+post['author']:continue
        date=datetime.fromisoformat(item['datePublished'].replace('Z','+00:00'))
        if date.tzinfo is None or not isinstance(item.get('articleBody'),str) or not 0<len(item['articleBody'].encode())<=16000:continue
        stamp=date.timestamp()
        return dict(post,text=item['articleBody'],published_at=stamp,verification_provider='public-original-jsonld')
    raise ValueError('author_text_time_not_verifiable')


class Changelog(HTMLParser):
    """Extract anchored dated changelog entries, not navigation or predictions."""
    def __init__(self):
        super().__init__();self.current=None;self.rows=[];self.skip=0;self.heading=None;self.in_time=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in {'script','style'}:self.skip+=1
        if (tag=='li' and a.get('data-product') in {'codex','chatgpt'} and a.get('id')) or (tag in {'h2','h3'} and a.get('id') and not a['id'].startswith(('month-','header-'))):
            if self.current:self.rows.append(self.current)
            self.current={'anchor':a['id'],'text':'','date':None};self.heading=tag
        if self.current and tag=='time':
            self.in_time=True
            if a.get('datetime'):self.current['date']=a['datetime']
    def handle_endtag(self,tag):
        if tag in {'script','style'}:self.skip=max(0,self.skip-1)
        if tag==self.heading:self.heading=None
        if tag=='time':self.in_time=False
    def handle_data(self,data):
        if self.current and self.in_time and re.fullmatch(r'\s*\d{4}-\d{2}-\d{2}\s*',data):self.current['date']=data.strip()
        if self.current and not self.skip and len(self.current['text'])<16000:self.current['text']+=' '+data


def official(now,timeout,*,requester=get):
    if allowed('https://learn.chatgpt.com','/docs/changelog',timeout,requester)>0:raise ValueError('robots_cooldown')
    html=requester(OFFICIAL,timeout);parser=Changelog();parser.feed(html)
    if parser.current:parser.rows.append(parser.current)
    posts=[]
    for row in parser.rows:
        text=' '.join(row['text'].split());url=OFFICIAL+'#'+row['anchor']
        if not safe_official(url) or not re.search(r'\bCodex\b',text,re.I) or not re.search(r'\b(?:banked reset|reset.{0,30}(?:usage|quota|limit)|(?:usage|quota|limit).{0,30}reset)\b',text,re.I):continue
        raw=row['date'] or next(iter(re.findall(r'\b\d{4}-\d{2}-\d{2}\b',row['anchor'])),None)
        if not raw:continue
        try:
            date=datetime.fromisoformat(raw.replace('Z','+00:00'))
            if len(raw)==10:date=date.replace(tzinfo=timezone.utc)
            if date.tzinfo is None:continue
            stamp=date.timestamp()
        except ValueError:continue
        if not 0<=now-stamp<=14*86400:continue
        ident=str(int(hashlib.sha256(url.encode()).hexdigest()[:16],16))
        posts.append(dict(id=ident,text=text,published_at=stamp,url=url,author='openai',author_id='official_codex',
                          publication_precision='date' if len(raw)==10 else 'exact',parent_id=None,source_type='official_changelog',verified_origin=OFFICIAL,first_seen_at=now))
    return posts
