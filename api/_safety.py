# 안전 집: 약국 · 응급실 · AED · 민방위 대피시설 · 지진 옥외 대피장소(safety)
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


# ---------- 안전 시설 (SOS 패널): 약국 · 응급실 · AED · 민방위 대피시설 ----------
# 공공데이터포털 활용신청이 필요 (승인 전에는 ok:false → 화면이 카카오 장소검색 · 안내로 대신함)
NMC = "https://apis.data.go.kr/B552657"
SAFETY = {
    # 이름: (주소, 기본 파라미터)
    "pharm": (env("nmcPharmacyApi", NMC + "/ErmctInsttInfoInqireService/getParmacyListInfoInqire"), {"Q0": "서울특별시", "Q1": "성북구", "numOfRows": "500"}),
    "er": (env("nmcEmergencyApi", NMC + "/ErmctInfoInqireService/getEgytListInfoInqire"), {"Q0": "서울특별시", "numOfRows": "200"}),
    "aed": (env("nmcAedApi", NMC + "/AEDInfoInqireService/getEgytAedManageInfoInqire"), {"Q0": "서울특별시", "Q1": "성북구", "numOfRows": "1000"}),
    "shelter": (env("civilShelterApi", "https://apis.data.go.kr/1741000/civil_defense_shelter_info/info"), {"cond[ROAD_NM_WHOL_ADDR::LIKE]": "성북구", "numOfRows": "100", "returnType": "json"}),   # 성북구 122곳(2026-11-20). 200줄은 응답이 안 와서 100줄씩 여러 쪽
    # 지진옥외대피장소: 재난안전데이터 공유플랫폼(키 safetyDataKey). 지역 조건이 듣지 않아 전국(6,781곳)을 받아 성북구만 남김 → 61곳(2026-11-26)
    "quake": (env("earthquakeShelterApi", "https://www.safetydata.go.kr/V2/api/DSSP-IF-10943"), {"numOfRows": "1000", "returnType": "json"}),
}
SB_BDONG = "11290"   # 법정동 코드 앞 다섯 자리 = 서울 성북구

# 차에 싣고 다니는 AED(이동형)는 위치가 고정되지 않아 응급 안내에서 뺀다 — 설치 장소(place) 기준
# 보관소 · 사업소 · 차량기지 · 주차장 · 정류장처럼 건물 · 장소 이름에 차량 낱말이 든 것은 고정 위치라 남긴다
_MOBILE_AED = re.compile(r"차량|구급차|순찰차|펌뷸런스|버스|\d{2,3}\s?[가-힣]\s?\d{4}")
_FIXED_PLACE = ("보관소", "사업소", "차량기지", "주차장", "정류장", "정류소", "터미널")


def _mobile_aed(place):
    return bool(_MOBILE_AED.search(place)) and not any(k in place for k in _FIXED_PLACE)



def safety(q):
    name = (q.get("set") or [""])[0]
    if name not in SAFETY:
        return {"ok": False, "reason": "set = pharm | er | aed | shelter | quake"}
    key = env("safetyDataKey") if name == "quake" else data_key()
    if not key:
        return {"ok": False, "reason": ".env 에 " + ("safetyDataKey" if name == "quake" else "DATA_GO_KR_KEY") + " 가 없습니다"}
    url, params = SAFETY[name]

    def go():
        try:
            items = []
            for page in range(1, {"shelter": 4, "quake": 11}.get(name, 2)):   # 대피시설은 다음 쪽까지 (민방위 최대 300곳 · 지진 전국 최대 1만 곳)
                full = url + "?" + urlencode({"serviceKey": key, "pageNo": str(page), **params})
                # 대피시설 API 는 10번에 4번꼴로 대답 없이 멈춘다(대답하면 0.5초 안) → 3초씩 3번까지 다시
                tries = 3 if name == "shelter" else 1
                for t in range(tries):
                    try:
                        with urlopen(Request(full, headers=UA), timeout=3 if name == "shelter" else 5) as r:   # 안 오면 저장본 · 카카오로
                            raw = r.read().decode("utf-8", "replace")
                        break
                    except TimeoutError:
                        if t == tries - 1:
                            raise
                got = _items(raw)
                items += got
                if len(got) < int(params["numOfRows"]):
                    break
        except Exception as e:
            return {"ok": False, "reason": f"{name} 호출 실패 (활용신청 · 승인 확인): {e}"}
        out = []
        for it in items:
            if name == "quake":   # 성북구만 · 주소가 빈 곳은 지번 주소로
                if not str(it.get("BDONG_CD") or "").startswith(SB_BDONG):
                    continue
                lat, lng = _num(it.get("LA")), _num(it.get("LO"))
                out.append({"name": (it.get("VT_ACMDFCLTY_NM") or "").strip(), "addr": (it.get("RN_DTL_ADRES") or it.get("EQK_ACMDFCLTY_ADRES") or "").strip(),
                            "tel": (it.get("TELNO") or "").strip(), "place": "",
                            "lat": lat if lat and 37 < lat < 38 else None, "lng": lng if lng and 126 < lng < 128 else None})
                continue
            # 대피시설은 LAT_EPSG4326 · LOT_EPST4326(제공 기관 칸 이름 오타 — 고쳐질 때를 대비해 EPSG 도 읽음)
            lat = _num(it.get("wgs84Lat") or it.get("lat") or it.get("LAT") or it.get("LAT_EPSG4326"))
            lng = _num(it.get("wgs84Lon") or it.get("lon") or it.get("LOT") or it.get("lng") or it.get("LOT_EPST4326") or it.get("LOT_EPSG4326"))
            row = {"name": it.get("dutyName") or it.get("org") or it.get("FCLT_NM") or "",
                   "addr": it.get("dutyAddr") or it.get("buildAddress") or it.get("ROAD_NM_WHOL_ADDR") or "",
                   "tel": it.get("dutyTel1") or it.get("clerkTel") or "",
                   "place": it.get("buildPlace") or it.get("FCLT_SE_NM") or "",
                   "lat": lat if lat and 37 < lat < 38 else None, "lng": lng if lng and 126 < lng < 128 else None}
            if name == "pharm":   # 요일별 영업시간 (1=월 … 7=일, 8=공휴일), 「0900」 모양
                row["hours"] = {str(d): [it.get(f"dutyTime{d}s", ""), it.get(f"dutyTime{d}c", "")] for d in range(1, 9) if it.get(f"dutyTime{d}s")}
            if name == "er" and "성북" not in row["addr"] and "종로" not in row["addr"]:
                continue
            if name == "er" and it.get("dutyEmcls") == "G009":   # 응급실 운영 신고기관(치과병원 등)은 빼고 권역 · 지역 응급의료센터 · 기관만
                continue
            if name == "aed" and _mobile_aed(row["place"]):   # 이동형 AED (찾동차량 · 구급차 · 순찰차 등) 제외
                continue
            if name == "shelter" and ((it.get("OPER_STTS") or "사용중") != "사용중" or (it.get("RMV_YMD") or "").strip()):   # 안 쓰는 · 없앤 대피소 제외
                continue
            out.append(row)
        return {"ok": True, "count": len(out), "rows": out, "at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),   # at = 원본 기관에서 받은 시각(KST)
                "src": {"pharm": "국립중앙의료원 전국 약국 정보", "er": "국립중앙의료원 전국 응급의료기관 정보",
                "aed": "국립중앙의료원 전국 자동심장충격기(AED) 정보", "shelter": "행정안전부 민방위대피시설",
                "quake": "행정안전부 지진옥외대피장소 (재난안전데이터 공유플랫폼)"}[name]}

    return cached("safety:" + name, 6 * 3600, go)
