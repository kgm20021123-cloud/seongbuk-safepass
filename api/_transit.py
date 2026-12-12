# 교통 집: 물품보관함(lockers) · 첫차 · 막차(trains) · 버스 정류장(busstops) · 가까운 역(stations)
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


# ---------- 지하철 물품보관함: 서울교통공사 (서울 열린데이터광장 OA-22489) ----------
LOCKER_STN = {"한성대입구": "4", "성신여대입구": "4", "길음": "4", "보문": "6", "안암": "6", "고려대": "6",
              "월곡": "6", "상월곡": "6", "돌곶이": "6", "석계": "6"}   # 성북구 역 + 석계(성북구 · 노원구 경계)


def lockers(q):
    key, svc = env("seoulOpenDataKey"), "tbTrfcCmdtyLckrPstn"
    if not key:
        return {"ok": False, "reason": ".env 에 seoulOpenDataKey 가 없습니다"}

    def go():
        try:
            rows = get_json(f"http://openapi.seoul.go.kr:8088/{quote(key)}/json/{svc}/1/1000/", timeout=10).get(svc, {}).get("row", [])
        except Exception as e:
            return {"ok": False, "reason": f"물품보관함 호출 실패: {e}"}
        out = []
        for r in rows:
            name = str(r.get("LCKR_NM") or "").strip()
            stn = re.sub(r"[\d~\-\s]+$", "", name)   # 「성신여대입구14~42」 → 성신여대입구 (뒤의 숫자는 보관함 칸 번호)
            if LOCKER_STN.get(stn) == str(r.get("LINE") or "").strip():
                out.append({"stn": stn, "line": LOCKER_STN[stn], "where": str(r.get("PSTN_DTL") or "").strip()})
        out.sort(key=lambda x: (x["line"], list(LOCKER_STN).index(x["stn"])))
        return {"ok": True, "count": len(out), "rows": out,
                "src": f"서울 열린데이터광장 서울교통공사_물품보관함 위치정보 (OA-22489) · {datetime.now(KST):%Y-%m-%d} 받음"}
    return cached("lockers", 12 * 3600, go)



# ---------- 지하철 첫차 · 막차: 서울교통공사 (OA-15492) + 역 좌표: 서울시 역사마스터 (OA-21232) ----------
TRAIN_SVC = "SearchFirstAndLastTrainbyLineServiceNew"


def hm(t):
    """「244630」 → 「00:46」 (철도 시간표는 자정 넘은 막차를 24시 · 25시로 적는다)"""
    t = str(t or "")
    return f"{int(t[:2]) % 24:02d}:{t[2:4]}" if len(t) >= 4 and t[:4].isdigit() else ""


def train_rows(key, line, ud, dow):
    """호선(「4호선」) · 상하행(1 · 2) · 요일(1 평일 · 2 토요일 · 3 휴일) 의 모든 역 줄. tools 의 챗봇 문서 만들기도 쓴다"""
    url = f"http://openapi.seoul.go.kr:8088/{quote(key)}/json/{TRAIN_SVC}/1/1000/{quote(line)}/{ud}/{dow}/"
    return get_json(url, timeout=10).get(TRAIN_SVC, {}).get("row", [])


# 교통 탭 「가까운 역」 후보: 성북구 역 + 석계(경계) + 우이신설선 정릉 · 북한산보국문. 환승역은 노선을 모두 적는다
# (물품보관함은 LOCKER_STN 그대로 — 보관함은 서울교통공사 노선만)
TRAIN_STN = {"한성대입구": ["4"], "성신여대입구": ["4", "우이신설"], "길음": ["4"], "보문": ["6", "우이신설"], "안암": ["6"],
             "고려대": ["6"], "월곡": ["6"], "상월곡": ["6"], "돌곶이": ["6"], "석계": ["6", "1"],
             "정릉": ["우이신설"], "북한산보국문": ["우이신설"]}


# ---------- 교통 탭 첫차 · 막차: 국가철도공단 철도 데이터 포털 「열차별 운행시각표」 (키 KRIC_API_KEY) ----------
# 2026-12-07 서울교통공사 자료(OA-15492)가 3~9호선을 비우거나 한 방향만 주어 교통 탭 역은 모두 이 자료로 받는다. 챗봇 역 카드(서울 전체)는
# OA-15492 + 이 자료가 있는 역(성북구 역 · 우이신설선)은 이 자료로 바꿔 씀. 하루 한 번만 받는다(공단 안내: GET 은 하루 1번 · 일괄 처리 권장).
# 역 코드: 철도 데이터 포털 자료실 「운영기관_역사_코드정보_2026.11.01.xlsx」
KRIC_TT = "https://openapi.kric.go.kr/openapi/trainUseInfo/subwayTimetable"
# (운영기관, 노선 코드, 우리 노선 키, 확인용 이웃 역 (A, B), 홀수 열차 방면, 짝수 열차 방면, {역 코드: 역 이름})
# 자료에 방향 칸이 없다. 열차번호 숫자 부분이 홀수면 A→B, 짝수면 B→A (2026-12-07 네 노선 평일 · 휴일 모두 예외 없음).
# 받을 때마다 A · B 의 시각으로 다시 확인하고, 맞지 않는 노선은 쓰지 않는다
KRIC_LINES = [
    ("S1", "4", "4", ("417", "418"), "오이도", "진접", {"417": "길음", "418": "성신여대입구", "419": "한성대입구"}),
    ("S1", "6", "6", ("2639", "2640"), "신내", "응암", {"2639": "보문", "2640": "안암", "2641": "고려대", "2642": "월곡",
                                                        "2643": "상월곡", "2644": "돌곶이", "2645": "석계"}),
    ("KR", "1", "1", ("119", "120"), "청량리", "광운대", {"120": "석계"}),   # 119 광운대는 방향 확인용
    ("UI", "UI", "우이신설", ("S119", "S120"), "신설동", "북한산우이",
     {"S110": "북한산우이", "S111": "솔밭공원", "S112": "4.19민주묘지", "S113": "가오리", "S114": "화계", "S115": "삼양",
      "S116": "삼양사거리", "S117": "솔샘", "S118": "북한산보국문", "S119": "정릉", "S120": "성신여대입구", "S121": "보문",
      "S122": "신설동"}),
]
KRIC_DAY = {"8": "1", "7": "2", "9": "3"}   # 공단 요일 코드(8 평일 · 7 토 · 9 휴일) → 우리 요일(1 · 2 · 3). 토요일이 빈 노선은 화면이 휴일 시간표를 씀


def kric_times():
    """{(역 이름, 노선 키): {요일: [{dir, first, last, lastTo}]}}. 키가 없거나 실패한 노선은 빠짐 (그 노선은 「자료 없음」)"""
    key = env("KRIC_API_KEY")
    if not key:
        return {}

    def num(n):   # 「K4302」 · 「U101」 → 4302 · 101
        m = re.search(r"(\d+)$", str(n or ""))
        return int(m.group(1)) if m else None

    def hmin(t):   # 「002900」 → 새벽 4시 전은 그날 늦은 밤으로 쳐서 정렬
        h = int(t[:2])
        return (h + 24 if h < 4 else h) * 60 + int(t[2:4])

    def tm(r):
        t = str(r.get("dptTm") or r.get("arvTm") or "")
        return t if len(t) >= 4 and t[:4].isdigit() else ""

    def go():
        jobs = [(op, ln, c, d) for op, ln, _, ab, _, _, stns in KRIC_LINES for c in dict.fromkeys([*stns, *ab]) for d in KRIC_DAY]

        def one(j):
            q = urlencode({"serviceKey": key, "format": "json", "railOprIsttCd": j[0], "lnCd": j[1], "stinCd": j[2], "dayCd": j[3]})
            return get_json(f"{KRIC_TT}?{q}", timeout=10).get("body") or []
        try:
            with ThreadPoolExecutor(8) as ex:
                got = dict(zip(jobs, ex.map(one, jobs)))
        except Exception as e:
            return {"ok": False, "reason": f"철도 데이터 포털 호출 실패: {type(e).__name__}"}
        out, bad = {}, []
        for op, ln, lk, (a, b), odd_to, even_to, stns in KRIC_LINES:
            ok = True
            for d in KRIC_DAY:   # 방향 규칙 확인: 홀수 열차는 A 를 먼저, 짝수 열차는 B 를 먼저 지난다
                A = {r["trnNo"]: tm(r) for r in got[(op, ln, a, d)] if tm(r)}
                B = {r["trnNo"]: tm(r) for r in got[(op, ln, b, d)] if tm(r)}
                both = [n for n in A.keys() & B.keys() if num(n) is not None]
                if (A or B) and (not both or any((hmin(A[n]) < hmin(B[n])) != (num(n) % 2 == 1) for n in both)):
                    ok = False
            if not ok:
                bad.append(lk)
                continue
            for c, stn in stns.items():
                for d, day_key in KRIC_DAY.items():
                    rows, day = got[(op, ln, c, d)], []
                    for par, to in ((1, odd_to), (0, even_to)):
                        ts = sorted((str(r["dptTm"]) for r in rows if num(r.get("trnNo")) is not None and num(r["trnNo"]) % 2 == par
                                     and len(str(r.get("dptTm") or "")) >= 4), key=hmin)   # 끝 역에서 서는 열차는 출발 시각이 비어 있음
                        if ts:
                            day.append({"dir": to, "first": hm(ts[0]), "last": hm(ts[-1]), "lastTo": ""})   # 막차가 어디까지 가는지는 자료에 없음
                    if day:
                        out.setdefault(f"{stn}|{lk}", {})[day_key] = day
        if bad:
            print("[trains] 방향 규칙이 맞지 않아 뺀 노선:", bad)
        return {"ok": bool(out), "t": out, "reason": "철도 데이터 포털 자료 없음" if not out else ""}
    j = cached("kric_times", 24 * 3600, go)
    if not j.get("ok"):
        print("[trains]", j.get("reason"))
        return {}
    return {tuple(k.split("|")): v for k, v in j["t"].items()}


def trains(q):
    key = env("seoulOpenDataKey")   # 역 좌표(역사마스터)만
    if not key:
        return {"ok": False, "reason": ".env 에 seoulOpenDataKey 가 없습니다"}
    if not env("KRIC_API_KEY"):
        return {"ok": False, "reason": ".env 에 KRIC_API_KEY 가 없습니다"}

    def go():
        kt = kric_times()
        out = {(stn, lk): {"stn": stn, "line": f"{lk}호선" if lk.isdigit() else f"{lk}선", "t": kt[(stn, lk)]}
               for stn, ls in TRAIN_STN.items() for lk in ls if (stn, lk) in kt}
        if not out:
            return {"ok": False, "reason": "첫차 · 막차를 받지 못했습니다"}   # ok 가 아니면 저장하지 않음 → 다음 요청에서 다시 시도
        try:
            for r in get_json(f"http://openapi.seoul.go.kr:8088/{quote(key)}/json/subwayStationMaster/1/1000/",
                              timeout=10).get("subwayStationMaster", {}).get("row", []):
                stn = re.sub(r"\(.*\)|역$", "", str(r.get("BLDN_NM") or "").strip())
                route = str(r.get("ROUTE") or "").strip()
                m = re.match(r"([1-9])호선", route)
                k = (stn, "우이신설" if route == "우이신설선" else m.group(1) if m else TRAIN_LINE.get(route, ""))
                if k in out:
                    out[k]["lat"], out[k]["lng"] = float(r["LAT"]), float(r["LOT"])
        except Exception as e:
            return {"ok": False, "reason": f"역 좌표 호출 실패: {e}"}
        rows = [v for k, v in sorted(out.items(), key=lambda kv: (list(TRAIN_STN).index(kv[0][0]), TRAIN_STN[kv[0][0]].index(kv[0][1])))]
        return {"ok": True, "count": len(rows), "rows": rows,
                "src": f"국가철도공단 철도 데이터 포털 열차별 운행시각표 · 서울 열린데이터광장 서울시 역사마스터 정보 (OA-21232) · {datetime.now(KST):%Y-%m-%d} 받음"}
    return cached("trains", 12 * 3600, go)



# ---------- 숙소에서 가까운 버스 정류장 (2026-12-05) ----------
# 서울특별시 정류소정보조회 서비스(공공데이터포털 15000303, 키 DATA_GO_KR_KEY): 좌표 근처 정류장(getStationByPos) + 정류장을 지나는 노선(getRouteByStation).
# 좌표는 숙소(또는 구청) · 챗봇에서 이름으로 고른 장소 좌표만 받는다 — 이용자 위치는 보내지 않는다. 소수 4자리로 잘라 CDN · 메모리 저장 단위를 맞춤
def _bus(op, **p):   # 서비스 주소는 다른 API 처럼 .env 이름(seoulBusStationApi)으로 바꿀 수 있고, 없으면 아래 기본 주소
    base = env("seoulBusStationApi", "http://ws.bus.go.kr/api/rest/stationinfo/").rstrip("/") + "/"
    j = get_json(base + op + "?" + urlencode({"serviceKey": data_key(), "resultType": "json", **p}), timeout=8)
    return (j.get("msgBody") or {}).get("itemList") or []


def busstops(q):
    try:
        lat, lng = round(float((q.get("lat") or [""])[0]), 4), round(float((q.get("lng") or [""])[0]), 4)
    except ValueError:
        return {"ok": False, "reason": "lat · lng 가 숫자가 아닙니다"}
    if not (37.4 < lat < 37.75 and 126.7 < lng < 127.25):
        return {"ok": False, "reason": "서울 밖 좌표"}
    if not data_key():
        return {"ok": False, "reason": ".env 에 DATA_GO_KR_KEY 가 없습니다"}

    def go():
        try:
            rows = []
            for radius in ("300", "600"):   # 가까이 없으면 한 번 넓혀 본다
                rows = [r for r in _bus("getStationByPos", tmX=str(lng), tmY=str(lat), radius=radius)   # 정류소 번호가 없는 「미정차」 지점은 뺌
                        if str(r.get("arsId") or "").strip("0 ") and "미정차" not in str(r.get("stationNm") or "")]
                if len(rows) >= 2:
                    break
            rows = sorted(rows, key=lambda r: float(r.get("dist") or 1e9))[:3]
            with ThreadPoolExecutor(3) as ex:
                routes = list(ex.map(lambda r: _bus("getRouteByStation", arsId=r.get("arsId", "")) if r.get("arsId") else [], rows))
        except Exception as e:
            return {"ok": False, "reason": f"정류소 호출 실패 (활용신청 확인): {type(e).__name__}"}
        out = []
        for r, rs in zip(rows, routes):
            out.append({"name": (r.get("stationNm") or "").strip(), "ars": (r.get("arsId") or "").strip(),
                        "lat": _num(r.get("gpsY")), "lng": _num(r.get("gpsX")),
                        "routes": sorted({(x.get("busRouteNm") or "").strip() for x in rs if x.get("busRouteNm")})})
        return {"ok": True, "rows": out, "src": "서울특별시 정류소정보조회 서비스 (공공데이터포털)"}

    return cached(f"bus:{lat}:{lng}", 12 * 3600, go)


# 챗봇 「가까운 지하철역」(2026-12-05): 숙소 또는 이용자가 이름으로 고른 서울 안 장소의 좌표 → 가까운 역 2곳 + 오늘 쓸 첫차 · 막차.
# 역 좌표 = 서울시 역사마스터(784줄, 서울 밖 수도권 역도 섞임), 시간 = 서울교통공사 1~9호선(OA-15492). 그 밖 노선은 시간 없음
TRAIN_LINE = {"경부선": "1", "경원선": "1", "경인선": "1", "장항선": "1", "일산선": "3", "안산선": "4", "과천선": "4", "진접선": "4"}


def _station_book(key):
    def go():
        times = {}   # (역, 호선 숫자) → 요일 → [방면 줄]
        jobs = [(str(n), ud, dow) for n in range(1, 10) for dow in ("1", "2", "3") for ud in ("1", "2")]
        def one(j):   # 한 노선이 실패해도(빈 응답 · 이상한 응답) 나머지는 쓴다 — 그 노선은 철도 데이터 포털 자료가 있으면 그것, 없으면 「자료 없음」
            try:
                return train_rows(key, j[0] + "호선", j[1], j[2])
            except Exception:
                return []
        with ThreadPoolExecutor(8) as ex:
            got = list(ex.map(one, jobs))
        for (n, ud, dow), rows in zip(jobs, got):
            for r in rows:
                stn = re.sub(r"\(.*\)|역$", "", str(r.get("STTN") or "").strip()) or str(r.get("STTN") or "").strip()
                times.setdefault((stn, n), {}).setdefault(dow, []).append({
                    "dir": str(r.get("FSTT_ARVL_STTN") or "").strip(),
                    "first": hm(r.get("FSTT_HRM")), "last": hm(r.get("LSTTM_HRM")),
                    "lastTo": str(r.get("LSTTM_ARVL_STTN") or "").strip()})
        times.update(kric_times())   # 성북구 역 · 우이신설선은 철도 데이터 포털 자료로 (교통 탭과 같은 값, 서울교통공사 자료는 가끔 한 방향만 옴)
        book = []
        for r in get_json(f"http://openapi.seoul.go.kr:8088/{quote(key)}/json/subwayStationMaster/1/1000/",
                          timeout=10).get("subwayStationMaster", {}).get("row", []):
            raw = str(r.get("BLDN_NM") or "").strip()
            stn = re.sub(r"\(.*\)|역$", "", raw) or raw
            route = str(r.get("ROUTE") or "").strip()
            m = re.match(r"([1-9])호선", route)
            n = "우이신설" if route == "우이신설선" else m.group(1) if m else TRAIN_LINE.get(route, "")
            lat, lng = _num(r.get("LAT")), _num(r.get("LOT"))
            if lat and lng:
                t = times.get((stn, n)) if n else None   # 시간이 맞춰진 역만 「N호선」, 아니면 역사마스터 노선 이름 그대로
                book.append({"stn": stn, "name": raw, "line": f"{n}호선" if t and n.isdigit() else route, "lat": lat, "lng": lng, "t": t})
        return {"ok": True, "book": book}   # cached() 는 ok 가 있는 dict 만 저장
    return cached("stationbook", 12 * 3600, go)["book"]


def stations(q):
    try:
        lat, lng = round(float((q.get("lat") or [""])[0]), 4), round(float((q.get("lng") or [""])[0]), 4)
    except ValueError:
        return {"ok": False, "reason": "lat · lng 가 숫자가 아닙니다"}
    if not (37.4 < lat < 37.75 and 126.7 < lng < 127.25):
        return {"ok": False, "reason": "서울 밖 좌표"}
    key = env("seoulOpenDataKey")
    if not key:
        return {"ok": False, "reason": ".env 에 seoulOpenDataKey 가 없습니다"}
    try:
        book = _station_book(key)
    except Exception as e:
        return {"ok": False, "reason": f"역 자료 호출 실패: {type(e).__name__}"}
    rad = math.radians
    def dist(s):   # km, 짧은 거리라 평면 근사
        return math.hypot(rad(s["lat"] - lat) * 6371, rad(s["lng"] - lng) * 6371 * math.cos(rad(lat)))
    names, out = [], []
    for s in sorted(book, key=dist):   # 가까운 역 이름 2개, 환승역은 노선마다 한 줄
        if s["stn"] not in names:
            if len(names) == 2:
                continue
            names.append(s["stn"])
        out.append({**s, "km": round(dist(s), 3)})
    return {"ok": True, "rows": out,
            "src": "서울 열린데이터광장 서울시 역사마스터 정보 (OA-21232) · 서울교통공사_지하철 호선별 첫차와 막차 정보 (OA-15492) · 국가철도공단 철도 데이터 포털 열차별 운행시각표(우이신설선)"}
