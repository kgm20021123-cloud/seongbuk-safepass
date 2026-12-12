# 도보 집: 틈길 엔진 도보 경로(walk GET · POST)
# 2026-12-12 함수 나누기: 예전 _safepass.py 에서 그대로 옮김. 공통 도구는 _common.py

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
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import API_DIR, ROOT, KST, UA, load_dotenv, env, data_key, cached, get_json, _items, _num  # noqa: E402,F401


# ---------- 도보 경로: 틈길 엔진 → OpenStreetMap ----------
_engine = {"obj": None, "msg": "아직 불러오지 않음"}
_engine_lock = threading.Lock()
_routes = {}
FOOT_URL = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/"


def engine():
    with _engine_lock:
        if _engine["obj"] is None and _engine["msg"] == "아직 불러오지 않음":
            graph = API_DIR / "_data" / "walk_graph_v10_2.json.gz"
            try:
                import sys
                sys.path.insert(0, str(API_DIR))
                from _walk_engine3 import WalkEngine
                _engine["obj"] = WalkEngine(graph)
                _engine["msg"] = "로드됨"
            except Exception as e:
                _engine["msg"] = f"없음 ({e})"
        return _engine["obj"]


WALK_MAX = 40   # 한 번에 물을 수 있는 도착지 수 (장소 카드 거리용)


def _pt(v):
    """'lat,lng' 또는 [lat, lng] → (lat, lng). 서울 밖이면 ValueError"""
    lat, lng = [float(x) for x in (v.split(",") if isinstance(v, str) else v)]
    if not (37.3 < lat < 37.8 and 126.7 < lng < 127.3):
        raise ValueError("서울 밖 좌표")
    return lat, lng


def _walk_one(a, b, osm=True, keep=True):
    """출발 a → 도착 b 도보 경로. 틈길 '편한 길(최소시간)', 안 되면 OpenStreetMap (osm=False 면 쓰지 않음)
    keep=False 면 서버 메모리에도 남기지 않는다 (내 위치 출발)"""
    ck = tuple(round(v, 5) for v in a + b)
    if keep and ck in _routes:
        return _routes[ck]
    out = None
    eng = engine()
    if eng is not None:
        try:
            with _engine_lock:
                r = eng.compare4(a[1], a[0], b[1], b[0])
            if "error" not in r and max(r.get("snap_m") or [0]) < 300:
                rt = r.get("accessible") or r.get("shortest")
                out = {"ok": True, "src": "teumgil", "dist": round(rt["distance_m"]), "min": rt.get("minutes"),
                       "path": [[p[1], p[0]] for p in rt["path"]]}
        except Exception:
            pass
    if out is None and osm:
        try:
            body = get_json(f"{FOOT_URL}{a[1]:.6f},{a[0]:.6f};{b[1]:.6f},{b[0]:.6f}?overview=full&geometries=geojson", timeout=8)
            rt = body["routes"][0]
            out = {"ok": True, "src": "osm", "dist": round(rt["distance"]), "path": [[c[1], c[0]] for c in rt["geometry"]["coordinates"]]}
        except Exception as e:
            return {"ok": False, "reason": f"도보 경로 호출 실패: {type(e).__name__}"}
    if out is None:
        return {"ok": False, "reason": "틈길 경로를 찾지 못했습니다"}
    if keep:
        if len(_routes) > 300:
            _routes.clear()
        _routes[ck] = out
    return out


def _walk_many(a, bs, keep=True):
    """도착지가 하나면 경로 전체, 여럿이면 거리 · 분만 (여럿일 때는 느린 외부 길찾기를 쓰지 않는다)"""
    if len(bs) == 1:
        return _walk_one(a, bs[0], osm=keep, keep=keep)
    items = []
    for b in bs:
        r = _walk_one(a, b, osm=False, keep=keep)
        items.append({"dist": r["dist"], "min": r.get("min")} if r.get("ok") else None)
    return {"ok": True, "items": items}


def walk(q):
    """GET /api/walk?from=lat,lng&to=lat,lng[;lat,lng…] — 숙소처럼 고정된 출발점만 (CDN 이 7일 저장)"""
    try:
        a = _pt(q["from"][0])
        bs = [_pt(x) for x in q["to"][0].split(";") if x]
    except Exception:
        return {"ok": False, "reason": "좌표 형식이 잘못되었거나 서울 밖입니다"}
    if not bs or len(bs) > WALK_MAX:
        return {"ok": False, "reason": f"도착지는 1~{WALK_MAX}곳입니다"}
    return _walk_many(a, bs)


def walk_post(body):
    """POST /api/walk {from:[lat,lng], to:[[lat,lng]…]} — 이용자의 현재 위치 출발.
    위치는 요청 본문으로만 받고, 주소 · 기록 · CDN · 서버 메모리에 남기지 않으며 외부 길찾기로 넘기지 않는다"""
    try:
        a = _pt(body.get("from"))
        bs = [_pt(x) for x in body.get("to") or []]
    except Exception:
        return 200, {"ok": False, "reason": "좌표 형식이 잘못되었거나 서울 밖입니다"}
    if not bs or len(bs) > WALK_MAX:
        return 200, {"ok": False, "reason": f"도착지는 1~{WALK_MAX}곳입니다"}
    return 200, _walk_many(a, bs, keep=False)
