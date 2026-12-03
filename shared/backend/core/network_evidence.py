"""Allowlisted numeric device evidence; no addresses, text or causal inference.

This is only accepted through the existing image-verified USB receipt path.
The SDK has no enqueue-generation metadata. Window-matched reasons remain
observations; a delayed equal-target event cannot be conclusively attributed.
"""
STAGES=('none','wifi-scan','wifi-association','wifi-authentication','ip-dhcp','dns','tls','http','json')
KINDS={1:'round',2:'scan',3:'attempt',4:'disconnect_observed',5:'associated',6:'ip_acquired',7:'attempt_result',8:'failure',9:'data_valid',10:'retry_planned',11:'io_result'}

def integer(value,low,high):return type(value) is int and low<=value<=high

def sanitize(value):
    if not isinstance(value,dict) or type(value.get('schema')) is not int or value['schema']!=1:return None
    limits={'boot':(0,4294967295),'current_stage':(0,8),'retries':(0,32),'ignored_leave':(0,65535),'ignored_outside':(0,65535),'retry_seconds':(0,86400)}
    if any(not integer(value.get(k),*bound) for k,bound in limits.items()):return None
    out={'schema':1,**{k:value[k] for k in limits},'origin_generation_known':False}
    bounds=[(1,4294967295),(0,4294967295),(0,4294967295),(0,4102444800),(0,4294967295),(-1,4),(1,11),(-2147483648,2147483647),(0,63),(0,4294967295)]
    for name,cap in [('rows',12),('failures',6)]:
        rows=value.get(name)
        if not isinstance(rows,list):return None
        safe=[]
        for row in rows[-cap:]:
            if not isinstance(row,list) or len(row)!=10 or any(not integer(v,*b) for v,b in zip(row,bounds)):continue
            # Negative/zero epoch is not interpreted as an actual date.
            if row[3] and row[3]<1672502400:continue
            if row[6]==4 and (row[7]==8 or not 0<=row[7]<=65535):continue
            safe.append(list(row))
        out[name]=safe
    return out


def describe(value,now):
    safe=sanitize(value)
    if safe is None:return None
    rows={r[0]:r for r in safe['failures']+safe['rows']}
    return {'schema':1,'current_stage':STAGES[safe['current_stage']],'retry_count':safe['retries'],
            'ignored_intentional_or_leave':safe['ignored_leave'],'ignored_outside_window':safe['ignored_outside'],
            'origin_generation_known':False,'next_retry_at':None,
            'history':[dict(sequence=r[0],boot=r[1],uptime_ms=r[2],at=r[3] if 1672502400<=r[3]<=now+300 else None,
                attempt=r[4],slot=r[5],kind=KINDS[r[6]],detail=r[7],flags=r[8],elapsed_ms=r[9]) for r in sorted(rows.values(),key=lambda row:row[0])[-18:]],
            'source':'verified_usb_receipt','retention':'RTC bounded ring; power loss/non-deep-sleep reset may clear history',
            'reason_scope':'window_matched_only; delayed equal-target events have unknown origin'}
