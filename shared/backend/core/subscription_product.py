"""Product identity only; quota plan is not a billing channel or renewal date."""
import re
import time


def family(value):
    text = re.sub(r"[ _-]+", "", str(value or "")).lower()
    if text in {"go", "chatgptgo"}:
        return "GO"
    if text in {"business", "team", "chatgptbusiness", "chatgptteam"}:
        return "BUSINESS"
    if text in {"enterprise", "edu", "free"}:
        return text.upper()
    if text in {"plus", "chatgptplus"}:
        return "PLUS"
    if text in {"pro", "prolite", "pro100", "pro200", "pro500", "chatgptpro",
                "chatgptprolite", "chatgptpro100", "chatgptpro200", "chatgptpro500"}:
        return "PRO"
    return None


def product(plan):
    return {"GO": "ChatGPT Go", "PLUS": "ChatGPT Plus", "PRO": "ChatGPT Pro"}.get(family(plan))


def current_plan(manual=None, *, now=None, allow_last_known=False):
    """Use fresh account evidence; never fall back to an older manual tier after it.

    No remote query, quota-derived date, account ID or silent config rewrite.
    """
    from . import data_cache, freshness_config
    now = time.time() if now is None else now
    g = data_cache.get_group("ai.codex") or {}
    stamp = g.get("last_success")
    ttl = freshness_config.ai_source_policy()["codex"]["stale_after_s"]
    value = g.get("value") or {}
    if isinstance(value, dict) and value.get("plan") and isinstance(stamp, (int, float)):
        raw = str(value.get("plan") or "").upper()
        known = family(raw)
        if known:
            if allow_last_known or (g.get("status") == "fresh" and 0 <= now - stamp <= ttl):
                return known
            return ""  # stale/failed account evidence cannot resurrect manual Plus
    return str((manual or {}).get("plan") or "").upper()
