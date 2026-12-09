"""Exact presentation, real publisher projection and unchanged old firmware frames."""
import asyncio, copy, importlib.util, json, os, subprocess
from decimal import localcontext
from pathlib import Path
import pytest
from core.codex_points import credit_display_text
from core import activity_signals, json_content, data_cache, codex_usage_store
from test_codex_announcement_views import document, NOW, preview, fonts
ROOT=Path(__file__).resolve().parents[3]

@pytest.mark.parametrize('raw,expected',[
 ('125.0000000','125'),('125.5000000','125.5'),('125.0500000','125.05'),('0.0000000','0'),
 ('1000','1000'),('1000.00000','1000'),('0.0000012300','0.00000123'),
 ('12345678901234567890.123456789012345678900','12345678901234567890.1234567890123456789'),
 ('125.05000000000000000000001','125.05000000000000000000001'),('1.25000e+003','1.25e+003')])
def test_exact_fraction_only_no_context_rounding(raw,expected):
 with localcontext() as ctx:
  ctx.prec=3
  assert credit_display_text(raw)==expected
 assert preview._credit_value(raw)==expected

@pytest.mark.parametrize('raw',[None,'','NaN','Infinity','-1.000','bad',True,'1_000.00','١٢٥.00'])
def test_invalid_stays_unknown(raw):
 assert credit_display_text(raw) is None
 assert preview._credit_value(raw)=='--'

@pytest.fixture
def publisher(monkeypatch):
 cache={'credit_balance':'125.0000000','windows':[{'duration_minutes':10080,'used_percent':37,'resets_at':NOW+86400}], 'plan':'plus'}
 async def read(**_):return copy.deepcopy(cache)
 monkeypatch.setattr(codex_usage_store,'get_codex_usage_any',read)
 original=data_cache.get_group
 monkeypatch.setattr(data_cache,'get_group',lambda k: {'value':copy.deepcopy(cache),'status':'fresh','fresh_at':NOW} if k=='ai.codex' else original(k))
 from core import deepseek_token_tracker
 monkeypatch.setattr(deepseek_token_tracker,'snapshot',lambda **_:dict(tokens=0,complete=True,source='actual'))
 records=[]
 monkeypatch.setattr(data_cache,'record_success',lambda name,value,**_:records.append((name,copy.deepcopy(value))))
 return cache,records

@pytest.mark.parametrize('raw,expected',[('125.0000000','125'),('125.5000000','125.5'),('125.0500000','125.05'),('0.0000000','0'),(None,None),('NaN',None)])
def test_real_publisher_keeps_raw_api_value(publisher,raw,expected):
 cache,records=publisher
 cache['credit_balance']=raw
 result=asyncio.run(json_content._generate_ai_usage_content({},cache_only=True))
 assert result['feed_ai']['codex_credit_balance']==expected
 assert next(value for name,value in records if name=='ai.codex')['credit_balance']==raw
 assert cache['credit_balance']==raw


def test_format_only_is_neither_activity_nor_visual_balance_change():
 from test_phase20_token_activity import _ai
 ai=_ai(NOW+86400);ai.update(codex_credit_balance='125.0000000',display_preferences={'show_codex_credits':True})
 other=copy.deepcopy(ai);other['codex_credit_balance']='125'
 assert activity_signals.activity_key(ai) is not None
 assert activity_signals.activity_key(ai)==activity_signals.activity_key(other)
 assert activity_signals.ai_visual_key(ai,now=NOW)==activity_signals.ai_visual_key(other,now=NOW)
 other['codex_credit_balance']='125.5'
 assert activity_signals.ai_visual_key(ai,now=NOW)!=activity_signals.ai_visual_key(other,now=NOW)
 assert activity_signals.activity_key(ai)==activity_signals.activity_key(other)

@pytest.fixture(scope='module')
def old_firmware_host(tmp_path_factory):
 includes=os.environ.get('INKSIGHT_TEST_ARDUINOJSON_INCLUDE');directory=os.environ.get('INKSIGHT_TEST_FONT_DIR')
 if not includes or not directory:pytest.skip('local non-distributed firmware/font headers required')
 binary=tmp_path_factory.mktemp('points35')/'old-panel'
 subprocess.run(['c++','-std=c++17','-DENABLE_STRUCTURED=1','-DINKSIGHT_CONFIG_H','-DINKSIGHT_DISPLAY_H','-I'+str(ROOT/'shared/backend/tests/footer_host'),'-I'+includes,'-I'+str(ROOT/'shared/firmware/src'),'-I'+str(Path(directory).parent),str(ROOT/'shared/backend/tests/news_footer_panel_host.cpp'),str(ROOT/'shared/firmware/src/panel_ui.cpp'),str(ROOT/'shared/firmware/src/panel_pages.cpp'),'-o',str(binary)],check=True,capture_output=True)
 return binary

@pytest.mark.parametrize('raw,expected',[('125.0000000','125'),('125.5000000','125.5'),('125.0500000','125.05'),('0.0000000','0'),(None,'--')])
@pytest.mark.parametrize('lower',[False,True])
def test_both_account_entries_match_unchanged_device(old_firmware_host,fonts,raw,expected,lower):
 doc=document();ai=doc['screen']['pages']['ai'];ai['codex_credit_balance']=credit_display_text(raw)
 ai.update(reset_credits_available=0 if lower else 2,reset_credits_confirmed=True)
 prefs={'show_codex_credits':not lower,'show_openai_api_info':False,'show_reset_opportunities':True}
 doc['screen']['display_preferences']=prefs;ai['display_preferences']=prefs
 panel=preview.Panel();preview.render_ai_panel(panel,fonts,doc,NOW)
 assert not panel.missing and expected in [op['text'] for op in panel.ops]
 raw_frame=subprocess.run([str(old_firmware_host)],input=json.dumps(dict(document=doc,now=NOW,page=0)).encode(),capture_output=True,check=True,env={**os.environ,'TZ':'Asia/Shanghai'}).stdout
 assert raw_frame==panel.fb
 assert preview._balance_number('125.5000',currency='USD')=='125.50 USD'
