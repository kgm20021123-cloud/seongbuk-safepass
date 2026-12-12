# 공구함: 모든 함수(집)가 같이 쓰는 작은 도구 — 키 읽기 · 저장 · 자료 받기 (2026-12-12 함수 나누기)
# 여기를 고치면 8개 집이 모두 영향을 받는다 → 작게 유지하고, 올리기 전 tools/배포_점검.py 의 기능 불러 보기로 확인

import json
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, quote, unquote
from urllib.request import Request, urlopen

API_DIR = Path(__file__).resolve().parent
ROOT = API_DIR.parent
KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "SafePass-team3 (Hansung Univ. capstone)"}


def load_dotenv():
    """내 PC에서만: team3_project/.env 를 환경변수로 (이미 있는 값은 그대로)"""
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def env(name, default=""):
    return os.environ.get(name, default).strip()


def data_key():
    """공공데이터포털 키: Decoding 키는 그대로, Encoding 키(%2B 같은 글자)는 한 번 풀어서 쓴다
    (보낼 때 urlencode 가 다시 인코딩하므로, Encoding 키를 그대로 쓰면 두 번 인코딩되어 실패한다)"""
    return unquote(env("DATA_GO_KR_KEY"))


# ---------- 작은 저장소 (같은 요청을 다시 부르지 않게) ----------
_cache = {}
_lock = threading.Lock()


# 서버 보관본 (2026-12-12, 강사님 조언 「공공데이터는 실패 시 이전 값」): 공공데이터 목록은 성공할 때마다 Upstash sp:keep:<이름> 에도
# 1일(KEEP_TTL) 남겨 두고, 원래 서버가 실패하면 그것을 old · at(받은 시각)을 붙여 돌려준다. 1일이 지나면 저절로 지워져 예전처럼 실패.
# 날씨 · 미세먼지는 「지금 값」이라 넣지 않음(사용자 결정). 저장소가 안 되면 조용히 넘어감 — 보관본 때문에 기능이 멈추지 않게
KEEP = ("events", "tour:", "data:", "wifi", "toilets", "offices:", "safety:", "lockers", "trains", "bus:", "stationbook")
KEEP_TTL = 86400


def upstash(*cmd, timeout=5):
    url, token = env("UPSTASH_REDIS_REST_URL"), env("UPSTASH_REDIS_REST_TOKEN")
    if not url or not token:
        return None
    req = Request(url, data=json.dumps([str(c) for c in cmd]).encode("utf-8"),
                  headers={**UA, "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8")).get("result")


def _keep_put(key, val):
    try:
        at = val.get("at") or datetime.now(KST).strftime("%Y-%m-%d %H:%M")
        upstash("SET", "sp:keep:" + key, json.dumps({"at": at, "val": val}, ensure_ascii=False), "EX", KEEP_TTL)
    except Exception as e:
        print(f"[keep] {key} 보관 실패: {type(e).__name__}", flush=True)


def _keep_get(key):
    try:
        raw = upstash("GET", "sp:keep:" + key, timeout=3)
        rec = json.loads(raw) if raw else None
        if isinstance(rec, dict) and isinstance(rec.get("val"), dict) and rec["val"].get("ok"):
            print(f"[keep] {key} 원래 서버 실패 → {rec['at']} 보관본", flush=True)
            return {**rec["val"], "old": True, "at": rec["at"]}
    except Exception as e:
        print(f"[keep] {key} 보관본 읽기 실패: {type(e).__name__}", flush=True)
    return None


def cached(key, ttl, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    keep = key.startswith(KEEP)
    try:
        val = fn()
    except Exception:
        if keep and (old := _keep_get(key)):
            return old
        raise
    if isinstance(val, dict) and val.get("ok"):
        with _lock:
            _cache[key] = (now, val)
        if keep:
            _keep_put(key, val)
    elif keep and (old := _keep_get(key)):
        return old   # 메모리에는 안 둠 → 다음 요청에서 원래 서버를 다시 시도
    return val


def get_json(url, timeout=12):
    with urlopen(Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))



def _items(body):
    """XML/JSON 어느 쪽이 와도 item 목록으로"""
    import xml.etree.ElementTree as ET
    body = body.strip()
    if body.startswith("{"):
        j = json.loads(body)
        hdr = j.get("header") if isinstance(j, dict) else None   # 재난안전데이터: {"header":{resultCode}, "body":[...]}
        if isinstance(hdr, dict) and hdr.get("resultCode") not in (None, "00", "0", "0000"):
            raise RuntimeError(hdr.get("errorMsg") or hdr.get("resultMsg") or hdr.get("resultCode"))
        if isinstance(j, dict) and isinstance(j.get("body"), list):
            return j["body"]
        # 흔한 모양: response.body.items.item / body.items / items
        for path in (("response", "body", "items", "item"), ("response", "body", "items"), ("body", "items", "item"), ("body", "items"), ("items",)):
            cur = j
            for k in path:
                cur = cur.get(k) if isinstance(cur, dict) else None
                if cur is None:
                    break
            if cur is not None:
                return cur if isinstance(cur, list) else [cur]
        return []
    root = ET.fromstring(body)
    code = root.findtext(".//resultCode") or root.findtext(".//returnReasonCode")
    if code and code not in ("00", "0", "0000"):
        raise RuntimeError(root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg") or code)
    return [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def site_api(name):
    """다른 집(함수)의 GET 기능을 우리 사이트 주소로 부른다 (예: AI 집이 날씨를 물을 때).
    배포에서는 CDN 저장본을 받으므로 원본(기상청 등) 호출이 늘지 않는다. 주소를 모르거나(내 PC) 실패하면 그 파일을 직접 부른다"""
    host = env("VERCEL_PROJECT_PRODUCTION_URL")
    if host:
        try:
            j = get_json(f"https://{host}/api/{name}", timeout=8)
            if isinstance(j, dict):
                return j
        except Exception:
            pass
    import _safepass
    return _safepass.respond(name, {})[1]
