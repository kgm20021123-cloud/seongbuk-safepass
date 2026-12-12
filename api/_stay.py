# 숙소 집: 승인 숙소 하나 열기(stay). 등록(register)은 _register.py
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


# ---------- 승인 숙소 하나 (숙소 코드로) ----------
# 관리자가 승인한 숙소는 Upstash 의 sp:stay:<코드> (api/_register.py 가 승인할 때 저장).
# 손님은 숙박업자가 만든 손님 코드(sp:guest:<코드>)로만 연다 → 그 기록의 숙소 코드(base)로 승인본을 찾고 숙박 날짜(in · out)를 함께 준다.
# 체크아웃 날 밤 12시가 지났거나 숙박업자가 끝낸 코드는 expired. 숙소 코드 자체로는 열리지 않는다.
# api/_data/stays_registered.json 은 예비 — Upstash 에 승인본이 없을 때만 본다 ({"<숙소 코드>": {...숙소 정보..., "lat", "lng"}}).
# 목록 전체는 돌려주지 않는다 — 코드를 아는 사람만 그 숙소 하나를 받는다.
STAYS_FILE = API_DIR / "_data" / "stays_registered.json"


def stay(q):
    code = ((q.get("code") or [""])[0] or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{6}", code):
        return {"ok": False, "reason": "숙소 코드는 영문 · 숫자 6자리입니다"}
    s, g = None, None
    try:
        from _register import store_guest_get, store_stay_get, guest_state
        g = store_guest_get(code)
        if not isinstance(g, dict):   # 손님 코드만 연다 (숙소 코드 자체로는 열리지 않음)
            return {"ok": False, "reason": "없는 숙소 코드"}
        if guest_state(g) != "active":   # 체크아웃 날 밤 12시가 지났거나 숙박업자가 끝냄
            return {"ok": False, "expired": True, "reason": "기간이 끝난 손님 코드"}
        s = store_stay_get(g.get("base", ""))
    except Exception as e:
        print(f"[stay] 저장소 읽기 실패: {type(e).__name__}", flush=True)
    if not isinstance(g, dict):
        return {"ok": False, "reason": "없는 숙소 코드"}
    if not isinstance(s, dict):
        try:
            reg = json.loads(STAYS_FILE.read_text(encoding="utf-8") or "{}")
        except (OSError, ValueError):
            reg = {}
        s = reg.get(g.get("base", "")) if isinstance(reg, dict) else None
    if not isinstance(s, dict):
        return {"ok": False, "reason": "없는 숙소 코드"}
    if s.get("sample"):   # 「샘플」 시연 숙소는 관리자가 시연 코드를 끄면 손님에게 닫는다
        try:
            from _register import demo_on
            if not demo_on():
                return {"ok": False, "reason": "없는 숙소 코드"}
        except Exception:
            pass
    return {"ok": True, "code": code, "stay": s, "in": g.get("in", ""), "out": g.get("out", "")}
