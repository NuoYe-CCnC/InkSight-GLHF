"""Source-aware product/tier identity; raw quota samples are never rewritten."""
import re
import time

# Official codex-rs/tui/src/subscription.rs, checked 2026-12-17.
RPC_PRO_TIERS = {'prolite': 100, 'pro': 200, 'promax': 500}
_MAX_TIER_DIGITS = 6


def describe(value, *, origin='label'):
    raw = str(value or '').strip()
    if len(raw) > 96 or any(ord(c) < 32 for c in raw) or re.search(r'pro\s+-[0-9]', raw, re.I):
        return None
    text = re.sub(r'[ _-]+', '', raw).lower()
    names = {'go': 'GO', 'chatgptgo': 'GO', 'plus': 'PLUS', 'chatgptplus': 'PLUS',
             'business': 'BUSINESS', 'team': 'BUSINESS', 'chatgptbusiness': 'BUSINESS',
             'chatgptteam': 'BUSINESS', 'enterprise': 'ENTERPRISE', 'edu': 'EDU', 'free': 'FREE'}
    fam = names.get(text)
    tier, basis = None, 'explicit_label'
    if text in {'pro', 'chatgptpro', 'prolite', 'chatgptprolite', 'promax', 'chatgptpromax'}:
        fam = 'PRO'
        if origin == 'codex_rpc' and text in RPC_PRO_TIERS:
            tier, basis = RPC_PRO_TIERS[text], 'official_codex_wire_mapping_2026_12_17'
        elif text.endswith('lite'):
            tier, basis = 100, 'explicit_lite_label'
        elif text.endswith('max'):
            tier, basis = 500, 'explicit_max_label'
        else:
            basis = 'generic_pro_label_no_tier'
    elif re.fullmatch(r'(?:chatgpt)?pro[1-9][0-9]{0,5}', text):
        fam, tier = 'PRO', int(re.search(r'[0-9]+$', text)[0])
    elif re.fullmatch(r'(?:chatgpt\s+)?pro[ _-]+[A-Za-z][A-Za-z0-9 _-]{0,30}', raw, re.I):
        fam, basis = 'PRO', 'unrecognized_variant_no_tier'
    if not fam:
        return None
    label = f'PRO {tier}' if tier is not None else fam
    key = f'pro:{tier}' if tier is not None else 'pro:unknown:' + text if basis == 'unrecognized_variant_no_tier' else fam.lower()
    return dict(family=fam, tier=tier, key=key, label=label, raw=raw,
                basis=basis, tier_known=tier is not None)


def family(value):
    return (describe(value) or {}).get('family')


def product(plan):
    info = describe(plan)
    if not info or info['basis'] == 'unrecognized_variant_no_tier':
        return None
    base = {'GO': 'ChatGPT Go', 'PLUS': 'ChatGPT Plus', 'PRO': 'ChatGPT Pro'}.get(info['family'])
    return base + (f" {info['tier']}" if info['tier'] is not None else '') if base else None


def matches(expected, actual):
    a, b = describe(expected), describe(actual)
    return bool(a and b and product(expected) and product(actual) and a['family'] == b['family']
                and (a['tier'] is None or a['tier'] == b['tier']))


def current_identity(manual=None, *, now=None, allow_last_known=False):
    """Fresh wire identity selects a target; stale wire cannot revive manual Plus."""
    from . import data_cache, freshness_config
    now = time.time() if now is None else now
    g = data_cache.get_group('ai.codex') or {}
    stamp = g.get('last_success')
    ttl = freshness_config.ai_source_policy()['codex']['stale_after_s']
    value = g.get('value') or {}
    if isinstance(value, dict) and value.get('plan') and isinstance(stamp, (int, float)):
        info = describe(value['plan'], origin='codex_rpc')
        if info:
            return info if allow_last_known or (g.get('status') == 'fresh' and 0 <= now - stamp <= ttl) else None
        # Unknown future raw identity remains in the source cache, not PRO 200.
        return None
    return describe((manual or {}).get('plan'))


def current_plan(manual=None, *, now=None, allow_last_known=False):
    return (current_identity(manual, now=now, allow_last_known=allow_last_known) or {}).get('label', '')
