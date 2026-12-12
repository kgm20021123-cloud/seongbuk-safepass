# 생활 집: 파일데이터(data) · 와이파이(wifi) · 화장실(toilets) · 관공서(offices)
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
NMC = "https://apis.data.go.kr/B552657"   # 국립중앙의료원 주소 (병·의원) — 안전 집과 같은 값, 집끼리 코드를 나눠 쓰지 않으려고 따로 적음


# ---------- 공공데이터포털 파일데이터 API (odcloud) ----------
SETS = {
    # 이름: (환경변수, 성북구만 고를 칸 이름에 들어간 글자, 남길 칸)
    "baengnyeon": ("baengnyeonShopApi", "주소", ["업체명", "업체주소"]),
    "center": ("sbCommunityCenterApi", None, ["주민센터명", "주소", "전화번호", "위도", "경도", "행정동"]),
    "bagshop": ("sbTrashBagShopApi", None, ["판매소명", "주소", "동이름"]),
    "festival": ("sbFestivalApi", None, ["행사명", "개최 예정일", "시작시간", "종료시간", "행정동명", "행사 주요 내용", "유무료 여부", "사전 신청 필요 여부"]),
}


def data(q):
    name = (q.get("set") or [""])[0]
    if name not in SETS:
        return {"ok": False, "reason": "set 은 " + ", ".join(SETS)}
    env_name, gu_col, keep = SETS[name]
    key, base = data_key(), env(env_name)
    if not key or not base.startswith("http"):
        return {"ok": False, "reason": f".env 에 DATA_GO_KR_KEY 와 {env_name}(서비스 주소)가 필요합니다"}

    def go():
        rows, page = [], 1
        try:
            while page <= 20:
                body = get_json(base + "?" + urlencode({"serviceKey": key, "page": page, "perPage": 1000, "returnType": "JSON"}))
                part = body.get("data", [])
                rows += part
                if not part or len(rows) >= body.get("totalCount", 0):
                    break
                page += 1
        except Exception as e:
            return {"ok": False, "reason": f"공공데이터포털 호출 실패: {e}"}
        if gu_col:
            rows = [r for r in rows if any("성북구" in str(v) for k, v in r.items() if gu_col in k)]
        rows = [{k: r.get(k) for k in keep if k in r} for r in rows]   # 개인정보가 섞일 수 있는 칸은 보내지 않음
        return {"ok": True, "set": name, "count": len(rows), "rows": rows, "src": f"공공데이터포털 {env_name}"}
    return cached("data:" + name, 12 * 3600, go)



# ---------- 공공와이파이 (서울 열린데이터광장 TbPublicWifiInfo · WGS84 · 공공누리 1유형) ----------
# 숙소가 종로구 경계라 성북구 + 종로구를 받는다. 실패하면 화면은 sp_data.json 저장본 그대로
WIFI_GU = ["성북구", "종로구"]


def wifi(q):
    key, svc = env("seoulOpenDataKey"), env("seoulWifiApi", "TbPublicWifiInfo")
    if not key:
        return {"ok": False, "reason": ".env 에 seoulOpenDataKey 가 없습니다"}

    def page(gu, a, b):
        url = f"http://openapi.seoul.go.kr:8088/{quote(key)}/json/{svc}/{a}/{b}/{quote(gu)}/"
        return get_json(url, timeout=10).get(svc, {})

    def one_gu(gu):
        first = page(gu, 1, 1000)
        total = int(first.get("list_total_count", 0) or 0)
        rows = list(first.get("row", []))
        with ThreadPoolExecutor(max_workers=6) as ex:
            for part in ex.map(lambda a: page(gu, a, a + 999), range(1001, total + 1, 1000)):
                rows += part.get("row", [])
        return rows

    def go():
        try:
            with ThreadPoolExecutor(max_workers=2) as ex:
                rows = [r for part in ex.map(one_gu, WIFI_GU) for r in part]
        except Exception as e:
            return {"ok": False, "reason": f"서울 공공와이파이 호출 실패: {e}"}
        out, seen = [], set()
        for r in rows:
            lat, lng = _num(r.get("LAT")), _num(r.get("LNT"))
            if lat and lng and lat > 100:      # 위 · 경도가 바뀌어 들어온 줄 대비
                lat, lng = lng, lat
            if not (lat and 37 < lat < 38 and lng and 126 < lng < 128):
                continue
            k = (round(lat, 5), round(lng, 5), r.get("X_SWIFI_MAIN_NM", ""))
            if k in seen:
                continue
            seen.add(k)
            out.append({"name": r.get("X_SWIFI_MAIN_NM", ""), "addr": " ".join(x for x in [r.get("X_SWIFI_ADRES1", ""), r.get("X_SWIFI_ADRES2", "")] if x).strip(),
                        "indoor": "실내" in str(r.get("X_SWIFI_INOUT_DOOR", "")), "gu": r.get("X_SWIFI_WRDOFC", ""), "lat": lat, "lng": lng})
        return {"ok": True, "count": len(out), "rows": out,
                "src": f"서울 열린데이터광장 서울시 공공와이파이 서비스 위치 정보 (OA-20883, 공공누리 1유형) · {datetime.now(KST):%Y-%m-%d} 받음"}

    return cached("wifi", 24 * 3600, go)


# ---------- 공중화장실 (서울 열린데이터광장 mgisToiletPoi · OA-22586 · WGS84 · 공공누리 1유형) ----------
TOILET_GU = {"성북구", "종로구"}


def _clean(v):
    return " · ".join(x.strip() for x in str(v or "").split("|") if x.strip() and x.strip() != "기타")


def toilets(q):
    key, svc = env("seoulOpenDataKey"), env("seoulToiletApi", "mgisToiletPoi")
    if not key:
        return {"ok": False, "reason": ".env 에 seoulOpenDataKey 가 없습니다"}

    def page(a):
        return get_json(f"http://openapi.seoul.go.kr:8088/{quote(key)}/json/{svc}/{a}/{a + 999}/", timeout=10).get(svc, {})

    def go():
        try:
            first = page(1)
            total = int(first.get("list_total_count", 0) or 0)
            rows = list(first.get("row", []))
            with ThreadPoolExecutor(max_workers=6) as ex:
                for part in ex.map(page, range(1001, total + 1, 1000)):
                    rows += part.get("row", [])
        except Exception as e:
            return {"ok": False, "reason": f"서울 공중화장실 호출 실패: {e}"}
        out = []
        for r in rows:
            if r.get("GU_NAME") not in TOILET_GU:
                continue
            lng, lat = _num(r.get("COORD_X")), _num(r.get("COORD_Y"))
            if not (lat and 37 < lat < 38 and lng and 126 < lng < 128):
                continue
            out.append({"name": (r.get("CONTS_NAME") or "").strip(), "addr": (r.get("ADDR_NEW") or r.get("ADDR_OLD") or "").replace("서울특별시 ", ""),
                        "open": _clean(r.get("VALUE_02")), "gu": r.get("GU_NAME", ""), "lat": lat, "lng": lng,
                        "accessible": bool(_clean(r.get("VALUE_05"))), "bell": "비상벨" in str(r.get("VALUE_07", ""))})
        return {"ok": True, "count": len(out), "rows": out,
                "src": f"서울 열린데이터광장 서울시 공중화장실 위치정보 (OA-22586, 공공누리 1유형) · {datetime.now(KST):%Y-%m-%d} 받음"}

    return cached("toilets", 24 * 3600, go)



# ---------- 관공서 탭: 병·의원 · 119안전센터 · 우체국 · 대사관 ----------
# 위치가 없는 자료(소방 · 우체국 · 대사관)는 화면이 카카오 주소 검색으로 좌표를 찾는다. 좌표를 지어내지 않는다
ODC = "https://api.odcloud.kr/api"
OFFICES = {
    "fire": (ODC + "/15065056/v1/uddi:25763362-233f-4fc1-b738-fc93010f752a", "소방청 119안전센터 현황 (2025-07-01 기준)"),
    "post": (ODC + "/15070368/v1/uddi:933fdcfa-7965-42c1-bc1a-89b976b276db", "과학기술정보통신부 우정사업본부 전국 우체국 현황 (2026-08-31 기준)"),
}


def _seoul_tel(t):   # 대사관 전화는 지역번호 없이 오기도 한다(모두 서울 주소) → 02 를 붙인다
    t = (t or "").strip()
    return "02-" + t if t and t[0] != "0" and t[0].isdigit() else t


def offices(q):
    name = (q.get("set") or [""])[0]
    if name not in ("hosp", "fire", "post", "embassy"):
        return {"ok": False, "reason": "set 은 hosp · fire · post · embassy 중 하나"}
    key = data_key()
    if not key:
        return {"ok": False, "reason": ".env 에 DATA_GO_KR_KEY 가 없습니다"}

    def go():
        try:
            if name == "hosp":
                u = NMC + "/HsptlAsembySearchService/getHsptlMdcncListInfoInqire?" + urlencode(
                    {"serviceKey": key, "Q0": "서울특별시", "Q1": "성북구", "pageNo": 1, "numOfRows": 1000})
                with urlopen(Request(u, headers=UA), timeout=30) as r:
                    items = _items(r.read().decode("utf-8", "replace"))
                rows = []
                for it in items:
                    lat, lng = _num(it.get("wgs84Lat")), _num(it.get("wgs84Lon"))
                    rows.append({"name": it.get("dutyName", ""), "kind": it.get("dutyDivNam", ""), "addr": it.get("dutyAddr", ""),
                                 "tel": it.get("dutyTel1", ""), "lat": lat if lat and 37 < lat < 38 else None, "lng": lng if lng and 126 < lng < 128 else None,
                                 "hours": {str(d): [it.get(f"dutyTime{d}s", ""), it.get(f"dutyTime{d}c", "")] for d in range(1, 9) if it.get(f"dutyTime{d}s")}})
                return {"ok": True, "count": len(rows), "rows": rows, "src": "국립중앙의료원 전국 병·의원 찾기 서비스 (실시간)"}
            if name == "embassy":
                u = "https://apis.data.go.kr/1262000/InkoEmblgbdInfoService/getInkoEmblgbdInfoList?" + urlencode(
                    {"serviceKey": key, "pageNo": 1, "numOfRows": 400, "returnType": "JSON"})
                items = get_json(u, timeout=20)["response"]["body"]["items"]["item"]
                en = {(x.get("embassy_nm") or "").strip(): x.get("addr", "") for x in items if x.get("inko_embassy_ty_cd") == "E"}
                rows = [{"name": (x.get("embassy_nm") or "").strip(), "addr": x.get("addr", ""), "addrEn": en.get((x.get("embassy_nm") or "").strip(), ""),
                         "tel": _seoul_tel(x.get("tel_no")), "updated": x.get("data_update_dt", "")}
                        for x in items if x.get("inko_embassy_ty_cd") == "K" and "서울" in (x.get("addr") or "")]
                return {"ok": True, "count": len(rows), "rows": rows, "src": "외교부 주한 외국공관 정보"}
            url, src = OFFICES[name]
            data = get_json(url + "?" + urlencode({"serviceKey": key, "page": 1, "perPage": 4000}), timeout=30).get("data", [])
            if name == "fire":
                rows = [{"name": r.get("119안전센터명", ""), "station": r.get("소방서명", ""), "addr": r.get("주소", ""), "tel": r.get("전화번호", "")}
                        for r in data if "성북구" in (r.get("주소") or "")]
            else:
                rows = [{"name": r.get("우체국명", ""), "addr": r.get("주소(도로명)", "").strip(), "tel": r.get("전화번호", "")}
                        for r in data if "성북구" in (r.get("주소(도로명)") or "")]
            return {"ok": True, "count": len(rows), "rows": rows, "src": src}
        except Exception as e:
            return {"ok": False, "reason": f"{name} 호출 실패: {e}"}
    return cached("offices:" + name, 6 * 3600, go)
