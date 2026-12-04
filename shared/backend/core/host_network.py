"""Authenticated OS path hints, not an internet probe or provider health claim.

An explicitly unsatisfied path defers sends for at most 90s after the latest
native report. Missing/stale reports allow normal bounded service requests.
No SSID, address, endpoint or credential is stored.
"""
import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from . import state_store
TTL = 90
FILE = state_store.state_path("host_network.json")

def report(value, *, now=None):
    if not isinstance(value, str) or value not in {"satisfied", "unsatisfied", "requires_connection", "unknown"}:
        return False
    current=time.time() if now is None else now
    previous,error=state_store.read_json(FILE)
    if not error and isinstance(previous,dict) and previous.get("path")==value and type(previous.get("at")) in (int,float) and 0<=current-previous["at"]<30:return True
    state_store.write_json(FILE, {"schema": 1, "path": value, "at": current})
    return True

def snapshot(*, now=None):
    now = time.time() if now is None else now
    row, error = state_store.read_json(FILE)
    if error or not isinstance(row, dict): return {"state": "unknown", "at": None}
    at = row.get("at")
    fresh = type(at) in (int, float) and 0 <= now-at <= TTL
    path = row.get("path") if fresh else "unknown"
    return {"state": path, "at": at, "offline": path == "unsatisfied", "source": "native_os_path"}

def offline():
    return snapshot().get("offline") is True

def error_class(error):
    if isinstance(error, HTTPError): return "http_" + str(error.code)
    if isinstance(error, URLError): error = error.reason
    if isinstance(error, socket.gaierror): return "dns"
    if isinstance(error, ssl.SSLError): return "tls"
    if isinstance(error, (TimeoutError, socket.timeout)): return "timeout"
    if isinstance(error, ConnectionError): return "transport"
    return "transport_unknown"
