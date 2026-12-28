"""Tiny stdlib HTTP helpers with retry."""
import gzip
import http.client
import json
import time
import urllib.error
import urllib.request

USER_AGENT = "ai-model-radar/1.0"


def _request_bytes(url, headers=None, body=None, retries=3, timeout=60, accept="*/*"):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Encoding": "gzip", **(headers or {})}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return raw
        except urllib.error.HTTPError as e:
            try:
                detail = e.read()[:300].decode("utf-8", "replace")
            except Exception:
                detail = ""
            # Name the endpoint and the server's reason in tracebacks.
            e.msg = f"{e.msg} ({url.split('?')[0]}) {detail}".strip()
            last = e
            if e.code < 500 and e.code != 429:
                raise
        except (urllib.error.URLError, http.client.IncompleteRead) as e:
            last = e
        time.sleep(2 ** attempt)
    raise last


def request_json(url, headers=None, body=None, retries=3, timeout=60):
    raw = _request_bytes(url, headers=headers, body=body, retries=retries,
                         timeout=timeout, accept="application/json")
    return json.loads(raw.decode("utf-8"))


def request_text(url, headers=None, retries=3, timeout=60):
    raw = _request_bytes(url, headers=headers, retries=retries, timeout=timeout,
                         accept="text/plain, text/csv, text/markdown, */*")
    return raw.decode("utf-8", "replace")
