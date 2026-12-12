# 날씨 · 설정 집: 화면 설정(config) · 날씨(weather) · 미세먼지(dust)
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


# ---------- 화면 설정 ----------
def config(q):
    from _register import demo_on   # _register 가 이 파일을 불러오므로 여기서만 (CDN 5분이라 끈 뒤 5분 안에 화면에 반영)
    return {"ok": True, "kakaoJsKey": env("javascriptKey"), "naverMapKeyId": env("NAVER_MAP_KEY_ID"),
            "hasDataKey": bool(data_key()),
            "hasSeoulKey": bool(env("seoulOpenDataKey")), "demoOn": demo_on()}



# ---------- 날씨: 기상청 단기예보 ----------
NX, NY = 60, 127   # 성북구 한성대입구역 · 성북동 일대 격자


def _kma_base(now):
    t = now - timedelta(minutes=15)
    for h in (23, 20, 17, 14, 11, 8, 5, 2):
        if t.hour >= h:
            return t.strftime("%Y%m%d"), f"{h:02d}00"
    return (t - timedelta(days=1)).strftime("%Y%m%d"), "2300"


def weather(q):
    key = data_key()
    if not key:
        return {"ok": False, "reason": ".env 에 DATA_GO_KR_KEY 가 없습니다"}

    def go():
        now = datetime.now(KST)
        bd, bt = _kma_base(now)
        base = env("kmaShortForecastApi", "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst")
        url = base + "?" + urlencode({"serviceKey": key, "pageNo": 1, "numOfRows": 1000, "dataType": "JSON",
                                       "base_date": bd, "base_time": bt, "nx": NX, "ny": NY})
        try:
            items = get_json(url)["response"]["body"]["items"]["item"]
        except Exception as e:
            return {"ok": False, "reason": f"기상청 호출 실패: {e}"}
        cur, hours = now.strftime("%Y%m%d%H"), {}
        for it in items:
            k = it["fcstDate"] + it["fcstTime"][:2]
            if k >= cur:
                hours.setdefault(k, {"h": int(it["fcstTime"][:2])})[it["category"]] = it["fcstValue"]
        out = []
        for k in sorted(hours)[:18]:
            v = hours[k]
            if "TMP" not in v:
                continue
            pcp = str(v.get("PCP", "강수없음"))
            out.append({"h": v["h"], "tmp": float(v["TMP"]), "sky": int(v.get("SKY", 1)), "pty": int(v.get("PTY", 0)),
                        "pop": int(v.get("POP", 0)), "pcp": 0 if "없음" in pcp else pcp})
        if not out:
            return {"ok": False, "reason": "예보 자료가 비어 있습니다"}
        return {"ok": True, "base": f"{bd} {bt}", "nx": NX, "ny": NY, "hours": out}
    return cached("weather", 1800, go)


# ---------- 미세먼지: 에어코리아 측정소별 실시간 측정정보 (측정소 「성북구」, 길음2동) ----------
def dust(q):
    key = data_key()
    if not key:
        return {"ok": False, "reason": ".env 에 DATA_GO_KR_KEY 가 없습니다"}

    def go():
        base = env("airKoreaApi", "https://apis.data.go.kr/B552584/ArpltnInforInqireSvc/getMsrstnAcctoRltmMesureDnsty")
        url = base + "?" + urlencode({"serviceKey": key, "returnType": "json", "numOfRows": 24, "pageNo": 1,
                                       "stationName": "성북구", "dataTerm": "DAILY", "ver": "1.0"})
        try:
            items = get_json(url)["response"]["body"]["items"]
        except Exception as e:
            return {"ok": False, "reason": f"에어코리아 호출 실패 (활용신청 승인 여부 확인): {e}"}
        num = lambda v: int(float(v)) if str(v).replace(".", "", 1).isdigit() else None
        hours = []
        for it in reversed(items):          # 오래된 것 → 최근
            t = str(it.get("dataTime", ""))
            p10, p25 = num(it.get("pm10Value")), num(it.get("pm25Value"))
            if p10 is None:
                continue
            hours.append({"t": t, "h": int(t[11:13]) if len(t) >= 13 else 0, "pm10": p10, "pm25": p25 if p25 is not None else 0})
        if not hours:
            return {"ok": False, "reason": "측정값이 비어 있습니다 (점검 중일 수 있음)"}
        return {"ok": True, "station": "성북구", "latest": hours[-1], "hours": hours[-18:], "src": "에어코리아 실시간 측정 (성북구 측정소)"}
    return cached("dust", 1800, go)
