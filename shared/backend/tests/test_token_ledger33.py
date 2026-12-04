from datetime import datetime
from zoneinfo import ZoneInfo
import json,sys,asyncio
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import deepseek_token_tracker as t

def stamp(day,hour=10):return datetime.fromisoformat(day+f'T{hour:02}:00:00').replace(tzinfo=ZoneInfo('Asia/Shanghai')).timestamp()

@pytest.fixture
def ledger(tmp_path,monkeypatch):
    p=tmp_path/'tokens.json';monkeypatch.setattr(t,'_FILE',p)
    monkeypatch.setattr(t,'_manual_seed',lambda day:dict(total=0,prompt=0,completion=0,complete=True))
    return p

def test_missing_file_unknown_but_valid_zero_is_zero(ledger):
    at=stamp('2026-12-04')
    assert t.snapshot(at=at)['tokens'] is None
    t.record_usage(dict(prompt_tokens=0,completion_tokens=0,total_tokens=0),at=at,call_id='zero')
    assert t.snapshot(at=at)['tokens']==0 and t.snapshot(at=at)['complete']

def test_three_actual_transport_sends_no_usage_are_unknown(ledger):
    at=stamp('2026-12-04')
    for n in range(1,4):t.start_call(source='news',call_id=f'2026-12-04|morning#{n}',at=at+n)
    s=t.snapshot(at=at+10)
    assert s['tokens'] is None and s['known_tokens']==0 and s['unknown_calls']==3 and not s['complete']

def test_exact_usage_once_cache_not_added_twice_and_missing_partial(ledger):
    at=stamp('2026-12-04');u=dict(prompt_tokens=100,completion_tokens=4,total_tokens=104,prompt_cache_hit_tokens=90,prompt_cache_miss_tokens=10)
    t.start_call(call_id='paid1',at=at);t.record_usage(u,at=at+1,call_id='paid1');t.record_usage(u,at=at+2,call_id='paid1')
    t.start_call(call_id='unknown2',at=at+3)
    s=t.snapshot(at=at+4);assert s['tokens']==104 and not s['complete'] and s['unknown_calls']==1
    t.record_usage(dict(prompt_tokens=1,completion_tokens=0),at=at+5,call_id='unknown2')
    assert t.snapshot(at=at+6)['tokens']==105 and t.snapshot(at=at+6)['complete']

def test_cross_beijing_midnight_late_response_and_history(ledger):
    send=stamp('2026-12-03',23)+3599;after=send+2
    t.start_call(call_id='cross',at=send)
    t.record_usage(dict(prompt_tokens=4,completion_tokens=2),at=after,call_id='cross')
    assert t.snapshot(at=send)['tokens']==6
    # A new day with no sends is a known local zero, not yesterday's value.
    assert t.snapshot(at=after)['tokens']==0
    t.record_usage(dict(prompt_tokens=8,completion_tokens=1),at=after+1,call_id='next')
    t.record_usage(dict(prompt_tokens=4,completion_tokens=2),at=after+2,call_id='cross')
    assert t.snapshot(at=after+3)['tokens']==9
    assert t.snapshot(at=send)['tokens']==6

def test_legacy_totals_survive_migration_backfill_and_duplicate(ledger):
    ledger.write_text(json.dumps(dict(date='2026-12-03',actual_tokens=99,actual_prompt_tokens=90,actual_completion_tokens=9,actual_complete=True)))
    now=stamp('2026-12-04');yesterday=stamp('2026-12-03')
    t.start_call(at=now,call_id='today')
    assert t.snapshot(at=yesterday)['tokens']==99
    t.record_usage(dict(prompt_tokens=1,completion_tokens=1),at=now,call_id='today')
    assert t.snapshot(at=now)['tokens']==2
    assert t.snapshot(at=yesterday)['tokens']==99

@pytest.mark.parametrize('usage',[None,{},dict(prompt_tokens=True,completion_tokens=1),dict(prompt_tokens=2,completion_tokens=3,total_tokens=99)])
def test_bad_usage_cannot_be_confirmed_zero(ledger,usage):
    at=stamp('2026-12-04');t.record_usage(usage,at=at,call_id='bad')
    assert t.snapshot(at=at)['tokens'] is None and not t.snapshot(at=at)['complete']

def test_corrupt_count_is_unknown_without_rewriting_original(ledger):
    text=json.dumps(dict(date='2026-12-04',actual_tokens='broken',actual_complete=True));ledger.write_text(text)
    s=t.snapshot(at=stamp('2026-12-04'));assert s['tokens'] is None and not s['complete']
    assert ledger.read_text()==text

@pytest.mark.parametrize('value',[{},dict(date='2026-12-04'),dict(date='not-a-date',actual_tokens=0)])
def test_missing_fields_are_not_confirmed_zero(ledger,value):
    ledger.write_text(json.dumps(value));s=t.snapshot(at=stamp('2026-12-04'))
    assert s['tokens'] is None and not s['complete']

def test_sdk_hooks_count_each_actual_retry_no_paid_network(ledger,monkeypatch):
    import httpx
    monkeypatch.setattr(t.time,'time',lambda:stamp('2026-12-04'))
    async def run():
        responses=[httpx.Response(503,json={'error':'temporary'}),httpx.Response(200,json={'usage':dict(prompt_tokens=3,completion_tokens=2,total_tokens=5)})]
        async def handler(request):return responses.pop(0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler),event_hooks={'request':[t.sdk_request_hook],'response':[t.sdk_response_hook]}) as client:
            for _ in range(2):await client.post('https://example.invalid/chat/completions',json={})
    asyncio.run(run());s=t.snapshot();assert s['tokens']==5 and s['unknown_calls']==1 and not s['complete']

def test_actual_formatter_unknown_zero_and_small_count(ledger):
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
    import misans_panel_render as render
    at=stamp('2026-12-04');t.start_call(at=at,call_id='missing')
    s=t.snapshot(at=at)
    assert render.fmt_compact_tokens(s['tokens'],s['complete'])=='--'
    assert render.fmt_full_tokens(s['tokens'],s['complete'])=='--'
    t.record_usage(dict(prompt_tokens=1,completion_tokens=0),at=at,call_id='known')
    s=t.snapshot(at=at);assert render.fmt_compact_tokens(s['tokens'],s['complete'])=='1+'
    assert render.fmt_full_tokens(s['tokens'],s['complete'])=='1+'

def test_old_actual_failed_news_sends_migrate_once_without_guessed_tokens(ledger):
    at=stamp('2026-12-04');ledger.write_text(json.dumps(dict(date='2026-12-04',actual_tokens=0,actual_complete=True)))
    rows=[dict(kind='reserve',at=at+n,call_id=f'2026-12-04|morning#{n}') for n in range(1,4)]
    ledger.with_name('deepseek_activity.json').write_text(json.dumps(dict(log=rows)))
    ledger.with_name('news_schedule_state.json').write_text(json.dumps(dict(rejections=[dict(issue_key='2026-12-04|morning',attempt=n,rules='URLError') for n in range(1,4)])))
    for _ in range(2):
        s=t.snapshot(at=at+10);assert s['tokens'] is None and s['unknown_calls']==3
    saved=json.loads(ledger.read_text());assert saved['actual_tokens']==0 and saved['legacy_unknown_sends_imported']==3

def test_token_refresh_changes_pixels_but_not_page_activity(ledger):
    from core.activity_signals import activity_key,ai_visual_key,news_gold_visual_key
    old=dict(deepseek_today_tokens=None,deepseek_today_tokens_complete=False)
    new=dict(deepseek_today_tokens=104,deepseek_today_tokens_complete=True)
    assert activity_key(old)==activity_key(new)
    assert ai_visual_key(old)!=ai_visual_key(new)
    assert news_gold_visual_key(old,{})!=news_gold_visual_key(new,{})
