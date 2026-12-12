# 관광 집: 서울시 문화행사(events) · 한국관광공사 관광정보(tour)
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


# ---------- 서울시 문화행사 (서울 열린데이터광장) ----------
def events(q):
    key, svc = env("seoulOpenDataKey"), env("seoulCultureEventApi", "culturalEventInfo")
    if not key:
        return {"ok": False, "reason": ".env 에 seoulOpenDataKey 가 없습니다"}

    def page(a):
        url = f"http://openapi.seoul.go.kr:8088/{quote(key)}/json/{svc}/{a}/{a + 999}/"
        return get_json(url, timeout=20).get(svc, {})

    def go():
        try:
            first = page(1)
            total = int(first.get("list_total_count", 0))
            rows = list(first.get("row", []))
            starts = list(range(1001, total + 1, 1000))
            with ThreadPoolExecutor(max_workers=8) as ex:     # 약 2만 건을 1,000건씩 나눠 동시에 받음
                for part in ex.map(page, starts):
                    rows += part.get("row", [])
        except Exception as e:
            return {"ok": False, "reason": f"서울 열린데이터광장 호출 실패: {e}"}
        today = datetime.now(KST).strftime("%Y-%m-%d")
        soon = (datetime.now(KST) + timedelta(days=21)).strftime("%Y-%m-%d")
        out, seoul = [], []
        for r in rows:
            end = str(r.get("END_DATE", ""))[:10]
            start = str(r.get("STRTDATE", ""))[:10]
            # 서울 전체 축제: 분류가 「축제」이고 지금 ~ 3주 안에 열리는 것 (성북구 밖)
            if r.get("GUNAME") != "성북구" and "축제" in str(r.get("CODENAME", "")) and end >= today and start <= soon:
                try:
                    la, lo = float(r.get("LAT") or 0), float(r.get("LOT") or 0)
                except ValueError:
                    la = lo = 0
                seoul.append({"title": r.get("TITLE", ""), "cat": r.get("CODENAME", ""), "gu": r.get("GUNAME", ""), "start": start, "end": end,
                              "time": r.get("PRO_TIME", ""), "place": r.get("PLACE", ""), "fee": r.get("USE_FEE", ""), "free": r.get("IS_FREE", ""),
                              "url": r.get("HMPG_ADDR", ""), "img": r.get("MAIN_IMG", ""),
                              "lat": la if 37 < la < 38 else None, "lng": lo if 126 < lo < 128 else None})
            if r.get("GUNAME") != "성북구" or end < today:
                continue
            try:
                lat, lng = float(r.get("LAT") or 0), float(r.get("LOT") or 0)
            except ValueError:
                lat = lng = 0
            # 출연자 실명(PLAYER) · 문의 연락처(INQUIRY)는 보내지 않음
            out.append({"title": r.get("TITLE", ""), "cat": r.get("CODENAME", ""), "start": str(r.get("STRTDATE", ""))[:10], "end": end,
                        "time": r.get("PRO_TIME", ""), "place": r.get("PLACE", ""), "fee": r.get("USE_FEE", ""),
                        "free": r.get("IS_FREE", ""), "url": r.get("HMPG_ADDR", ""), "img": r.get("MAIN_IMG", ""),
                        "lat": lat if 37 < lat < 38 else None, "lng": lng if 126 < lng < 128 else None})
        out.sort(key=lambda e: e["start"])
        seoul.sort(key=lambda e: (e["start"] > today, e["start"]))   # 진행 중 먼저, 그다음 가까운 날짜
        return {"ok": True, "count": len(out), "events": out, "seoul": seoul[:12], "src": "서울 열린데이터광장 서울시 문화행사 정보 (OA-15486)"}
    return cached("events", 6 * 3600, go)



# ---------- 한국관광공사 외국어 관광정보 (숙소 근처) ----------
KTO = {  # 화면 언어: (환경변수, 기본 주소, {콘텐츠 종류: 이름})
    "en": ("ktoEngTourApi", "https://apis.data.go.kr/B551011/EngService2", {"76": "spot", "78": "culture", "85": "festival", "82": "food", "79": "shop"}),
    "ja": ("ktoJpnTourApi", "https://apis.data.go.kr/B551011/JpnService2", {"76": "spot", "78": "culture", "85": "festival", "82": "food", "79": "shop"}),
    "zh": ("ktoChsTourApi", "https://apis.data.go.kr/B551011/ChsService2", {"76": "spot", "78": "culture", "85": "festival", "82": "food", "79": "shop"}),
    "ko": ("ktoKorTourApi", "https://apis.data.go.kr/B551011/KorService2", {"12": "spot", "14": "culture", "15": "festival", "39": "food", "38": "shop"}),
}


NOT_TOUR = re.compile(r"병원|의원|치과|hospital|clinic|dental|医院|诊所|牙科|病院|クリニック|歯科", re.I)


def tour(q):
    lang = (q.get("lang") or ["en"])[0]
    if lang not in KTO:
        lang = "en"
    try:
        lat, lng = float(q["lat"][0]), float(q["lng"][0])
    except Exception:
        return {"ok": False, "reason": "lat, lng 가 필요합니다"}
    key = data_key()
    env_name, default, kinds = KTO[lang]
    base = env(env_name) if env(env_name).startswith("http") else default
    if not key:
        return {"ok": False, "reason": ".env 에 DATA_GO_KR_KEY 가 없습니다"}

    def fetch(radius, rows, ctype=None):
        p = {"serviceKey": key, "MobileOS": "ETC", "MobileApp": "SafePass", "_type": "json",
             "mapX": f"{lng:.6f}", "mapY": f"{lat:.6f}", "radius": radius, "arrange": "E", "numOfRows": rows, "pageNo": 1}
        if ctype:
            p["contentTypeId"] = ctype
        items = get_json(base + "/locationBasedList2?" + urlencode(p))["response"]["body"]["items"]
        items = items.get("item", []) if isinstance(items, dict) else []
        return items if isinstance(items, list) else [items]

    def go():
        try:
            raw = fetch(2000, 40)
        except Exception as e:
            return {"ok": False, "reason": f"한국관광공사 호출 실패: {e}"}
        # 가까운 40곳을 음식점이 다 차지하면(특히 한국어) 관광지 · 문화시설이 0이 된다.
        # 그 둘이 6곳보다 적으면 종류를 정해 반경 5km 로 더 받아 온다. 더 받기가 실패해도 처음 결과는 그대로 쓴다
        want = [c for c, k in kinds.items() if k in ("spot", "culture")]
        if sum(1 for it in raw if kinds.get(str(it.get("contenttypeid"))) in ("spot", "culture")) < 6:
            for c in want:
                try:
                    raw += fetch(5000, 20, c)
                except Exception:
                    pass
        out, seen = [], set()
        for it in raw:
            kind = kinds.get(str(it.get("contenttypeid")))
            if not kind or it.get("contentid") in seen:
                continue
            try:
                ilat, ilng = float(it.get("mapy")), float(it.get("mapx"))
            except (TypeError, ValueError):
                continue
            seen.add(it.get("contentid"))
            if NOT_TOUR.search(it.get("title", "")):   # 관광지 목록에 섞여 오는 병원 · 의원 · 치과는 뺀다
                continue
            out.append({"id": it.get("contentid"), "kind": kind, "title": it.get("title", ""), "addr": it.get("addr1", ""),
                        "lat": ilat, "lng": ilng, "dist": float(it.get("dist") or 0), "img": it.get("firstimage", "")})
        return {"ok": True, "lang": lang, "count": len(out), "items": out, "src": f"한국관광공사 {env_name}"}
    return cached(f"tour:{lang}:{lat:.4f}:{lng:.4f}", 12 * 3600, go)
