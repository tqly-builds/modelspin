"""Tiny stdlib HTTP helpers with retry."""
import json
import time
import urllib.error
import urllib.request

USER_AGENT = "ai-model-radar/1.0"


def request_json(url, headers=None, body=None, retries=3, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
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
        except urllib.error.URLError as e:
            last = e
        time.sleep(2 ** attempt)
    raise last
