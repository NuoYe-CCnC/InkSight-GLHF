"""Daily DeepSeek token accounting for the two InkSight panels.

Exact ``usage`` returned by InkSight calls is accumulated directly.  Balance
drops are converted to a conservative token estimate only after the configured
threshold is reached.  The panel displays the larger of both values.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import time
import uuid

from . import manual_settings
from . import state_store


_BJ = timezone(timedelta(hours=8))
_FILE = state_store.state_path("deepseek_token_usage.json")


def configure_file(path) -> None:
    global _FILE
    _FILE = Path(path)


def _day(at: float) -> str:
    return datetime.fromtimestamp(at, tz=_BJ).strftime("%Y-%m-%d")


def _valid_day(data):
    if not isinstance(data,dict) or type(data.get('actual_tokens')) is not int or data['actual_tokens']<0:return False
    try:return datetime.strptime(data.get('date',''),'%Y-%m-%d').strftime('%Y-%m-%d')==data.get('date')
    except (ValueError,TypeError):return False


def _manual_seed(day: str) -> dict:
    cfg = manual_settings.token_tracking()
    if str(cfg.get("initial_date") or "") != day:
        return {"total": 0, "prompt": 0, "completion": 0, "complete": True}
    return {
        "total": max(0, int(cfg.get("initial_tokens") or 0)),
        "prompt": max(0, int(cfg.get("initial_prompt_tokens") or 0)),
        "completion": max(0, int(cfg.get("initial_completion_tokens") or 0)),
        "complete": bool(cfg.get("initial_complete", False)),
    }


def _new_day(day: str) -> dict:
    seed = _manual_seed(day)
    return {
        "date": day,
        "actual_tokens": seed["total"],
        "actual_prompt_tokens": seed["prompt"],
        "actual_completion_tokens": seed["completion"],
        "actual_complete": seed["complete"],
        "inferred_tokens": 0,
        "pending_balance_cost_cny": 0.0,
        "last_balance_cny": None,
        "last_source": "manual-seed" if seed["total"] else "none",
    }


def _roll(data: dict, day: str) -> None:
    if data.get("date") != day:
        history = data.get("history", {})
        if data.get("date"):
            history[data["date"]] = {k:v for k,v in data.items() if k not in {"history","v","updated_at"}}
        data.clear()
        data.update(_new_day(day))
        data["history"] = history


def _for_day(data, day):
    """Keep earlier day totals; a late reply must not roll today's ledger back."""
    if not data.get('date') or day > data['date']:_roll(data, day)
    if data['date']==day:return data
    return data.setdefault('history',{}).setdefault(day,_new_day(day))


def _find_call(data, call_id):
    for row in [data,*data.get('history',{}).values()]:
        if call_id in row.get('calls',{}):return row,row['calls'][call_id]
    return None,None


def start_call(*, source='inksight', call_id=None, at=None):
    """Persist an actual send before I/O. Day = send time in Beijing.

    Only exact response usage resolves it. A transport failure remains unknown,
    since an absent response cannot prove zero provider consumption.
    """
    stamp=float(time.time() if at is None else at);day=_day(stamp)
    key=str(call_id or uuid.uuid4().hex)
    if not 1<=len(key)<=180:raise ValueError('invalid accounting call identity')
    def update(data):
        previous,_=_find_call(data,key)
        if previous is not None:return
        row=_for_day(data,day);calls=row.setdefault('calls',{})
        if len(calls)>=4096:
            row['actual_complete']=False;row['accounting_limit_reached']=True;return
        calls[key]=dict(source=str(source)[:40],started_at=stamp,state='usage_unknown')
    state_store.update_json(_FILE,update,default=_new_day(day))
    return key


def _usage_value(usage, key: str) -> int:
    if isinstance(usage, dict):
        value = usage.get(key)
    else:
        value = getattr(usage, key, None)
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def record_usage(usage, *, source: str = "inksight", at: float | None = None, call_id=None) -> dict:
    """Add one API response's exact token counts and return today's snapshot."""
    stamp = float(time.time() if at is None else at)
    day = _day(stamp)
    def value(k):return usage.get(k) if isinstance(usage,dict) else getattr(usage,k,None)
    prompt,completion=value('prompt_tokens'),value('completion_tokens')
    total=value('total_tokens')
    valid=all(type(v) is int and v>=0 for v in (prompt,completion))
    if total is None and valid:total=prompt+completion
    valid=valid and type(total) is int and total==prompt+completion
    key=str(call_id or uuid.uuid4().hex)
    if not 1<=len(key)<=180:raise ValueError('invalid accounting call identity')
    if not valid:
        start_call(source=source,call_id=key,at=stamp)
        return snapshot(at=stamp)

    def update(data: dict) -> None:
        row,old=_find_call(data,key)
        if old and old.get('state')=='exact':
            if old.get('total')!=total or old.get('prompt')!=prompt or old.get('completion')!=completion:
                row['actual_complete']=False;old['conflicting_duplicate']=True
            return
        row=row if row is not None else _for_day(data,day)
        calls=row.setdefault('calls',{})
        if key not in calls and len(calls)>=4096:
            row['actual_complete']=False;row['accounting_limit_reached']=True;return
        calls[key]=dict(source=str(source)[:40],started_at=(old or {}).get('started_at',stamp),observed_at=stamp,state='exact',total=total,prompt=prompt,completion=completion)
        row["actual_tokens"] = int(row.get("actual_tokens") or 0) + total
        row["actual_prompt_tokens"] = int(row.get("actual_prompt_tokens") or 0) + prompt
        row["actual_completion_tokens"] = int(row.get("actual_completion_tokens") or 0) + completion
        row["last_source"] = source

    state_store.update_json(_FILE, update, default=_new_day(day))
    return snapshot(at=stamp)


def _is_peak(at: float) -> bool:
    now = datetime.fromtimestamp(at, tz=_BJ)
    if now.weekday() >= 5:
        return False
    minute = now.hour * 60 + now.minute
    return 9 * 60 <= minute < 12 * 60 or 14 * 60 <= minute < 18 * 60


def _blended_rate(data: dict, at: float) -> float:
    cfg = manual_settings.token_tracking()
    prompt = int(data.get("actual_prompt_tokens") or 0)
    completion = int(data.get("actual_completion_tokens") or 0)
    measured = prompt + completion
    if measured > 0:
        output_ratio = completion / measured
    else:
        output_ratio = float(cfg.get("balance_estimate_output_ratio") or 0.10)
    output_ratio = min(1.0, max(0.0, output_ratio))
    if _is_peak(at):
        input_rate, output_rate = 3.0, 9.0
    else:
        input_rate, output_rate = 1.5, 4.5
    return input_rate * (1.0 - output_ratio) + output_rate * output_ratio


def observe_balance(balance_cny, *, at: float | None = None) -> dict:
    """Observe a confirmed CNY balance and update the thresholded estimate."""
    try:
        current = float(balance_cny)
    except (TypeError, ValueError):
        return snapshot(at=at)
    if current < 0:
        return snapshot(at=at)
    stamp = float(time.time() if at is None else at)
    day = _day(stamp)
    cfg = manual_settings.token_tracking()
    threshold = max(0.01, float(cfg.get("balance_refresh_threshold_cny") or 0.10))

    def update(data: dict) -> None:
        data = _for_day(data, day)
        previous = data.get("last_balance_cny")
        data["last_balance_cny"] = round(current, 6)
        if previous is None:
            return
        delta = float(previous) - current
        if delta < 0:
            data["pending_balance_cost_cny"] = 0.0
            data["last_source"] = "balance-recharge"
            return
        if delta == 0:
            return
        pending = float(data.get("pending_balance_cost_cny") or 0.0) + delta
        data["pending_balance_cost_cny"] = round(pending, 6)
        if pending + 1e-9 < threshold:
            return
        rate = _blended_rate(data, stamp)
        inferred = int(round(pending * 1_000_000.0 / rate)) if rate > 0 else 0
        data["inferred_tokens"] = int(data.get("inferred_tokens") or 0) + max(0, inferred)
        data["pending_balance_cost_cny"] = 0.0
        data["last_source"] = "balance-estimate"

    state_store.update_json(_FILE, update, default=_new_day(day))
    return snapshot(at=stamp)


def snapshot(*, at: float | None = None) -> dict:
    stamp = float(time.time() if at is None else at)
    day = _day(stamp)
    reconcile_legacy_unknown_sends()
    raw, error = state_store.read_json(_FILE)
    data = raw if not error and isinstance(raw, dict) else _new_day(day)
    if not error and not _valid_day(data):data=_new_day(day);error='invalid-ledger'
    if not isinstance(data.get('history',{}),dict):
        data=_new_day(day);error='invalid-history'
    if data.get("date") != day:data=data.get('history',{}).get(day,_new_day(day))
    if not isinstance(data,dict):data=_new_day(day);error='invalid-day'
    if not _valid_day(data):data=_new_day(day);error='invalid-day'
    counts=[data.get('actual_tokens',0),data.get('inferred_tokens',0)]
    if (any(type(v) is not int or v<0 for v in counts) or not isinstance(data.get('calls',{}),dict)
        or any(not isinstance(v,dict) for v in data.get('calls',{}).values())):
        return dict(date=day,tokens=None,known_tokens=0,actual_tokens=None,inferred_tokens=None,complete=False,unknown_calls=None,source='ledger-invalid',pending_balance_cost_cny=0)
    actual,inferred=counts
    total = max(actual, inferred)
    unknown=sum(v.get('state')!='exact' for v in data.get('calls',{}).values())
    complete=not error and data.get('actual_complete',True) is True and unknown==0
    return {
        "date": day,
        "tokens": total if total or complete else None,
        "actual_tokens": actual,
        "inferred_tokens": inferred,
        "complete": complete,
        "unknown_calls":unknown,
        "known_tokens":total,
        "date_basis":"Asia/Shanghai request send day; legacy aggregates retain their original date",
        "source": ("actual" if actual >= inferred else "balance-estimate") if total or complete else "usage-unknown",
        "pending_balance_cost_cny": float(data.get("pending_balance_cost_cny") or 0.0),
    }


def reconcile_legacy_unknown_sends():
    """Import only proven sends without usage from pre-v33 retained evidence.

    Never turn cost settlements into tokens or re-add raw usage over an
    unattributed legacy aggregate. Exact historical totals remain untouched.
    """
    data,error=state_store.read_json(_FILE)
    if error or not _valid_day(data) or data.get('call_evidence_migration')==1:return
    if any(type(data.get(k,0)) is not int or data.get(k,0)<0 for k in ['actual_tokens','inferred_tokens']):return
    if not isinstance(data.get('calls',{}),dict) or not isinstance(data.get('history',{}),dict):return
    activity,error=state_store.read_json(_FILE.parent/'deepseek_activity.json')
    rows=(activity or {}).get('log',[]) if not error and isinstance(activity,dict) else []
    settled={r.get('call_id') for r in rows if isinstance(r,dict) and r.get('kind')=='settle'}
    reserves={r.get('call_id'):r for r in rows if isinstance(r,dict) and r.get('kind')=='reserve' and isinstance(r.get('call_id'),str) and isinstance(r.get('at'),(int,float))}
    schedule,error=state_store.read_json(_FILE.parent/'news_schedule_state.json')
    rejections=(schedule or {}).get('rejections',[]) if not error and isinstance(schedule,dict) else []
    failed={str(v.get('issue_key'))+'#'+str(v.get('attempt')) for v in rejections if isinstance(v,dict) and v.get('rules') in {'URLError','TimeoutError','ConnectionError'} }
    def update(data):
        if data.get('call_evidence_migration')==1:return
        imported=0
        for key,row in reserves.items():
            if key in settled or key not in failed or not 1<=len(key)<=180:continue
            if _find_call(data,key)[0] is not None:continue
            day=_day(row['at']);target=_for_day(data,day)
            if len(target.get('calls',{}))>=4096:target['actual_complete']=False;continue
            target.setdefault('calls',{})[key]=dict(source='news-retained-send-evidence',started_at=row['at'],state='usage_unknown',migration_basis='actual_reservation_and_retained_failure')
            imported+=1
        data['call_evidence_migration']=1;data['legacy_unknown_sends_imported']=imported
    state_store.update_json(_FILE,update)



async def sdk_request_hook(request):
    # One identity per actual SDK transport send, including internal retries.
    # No request body, address, headers or credential is retained.
    if request.method=='POST' and request.url.path.endswith('/chat/completions'):
        request.extensions['_inksight_usage_call_id']=start_call(source='deepseek-sdk')

async def sdk_response_hook(response):
    key=response.request.extensions.get('_inksight_usage_call_id')
    if not key:return
    try:
        await response.aread()
        value=response.json()
    except (ValueError, UnicodeError):return
    if isinstance(value,dict):record_usage(value.get('usage'),source='deepseek-sdk',call_id=key)
