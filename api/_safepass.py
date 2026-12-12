# 성북 세이프패스 서버 — 기능 이름 → 집(파일) 안내표 (2026-12-12 함수 나누기)
# 기능 본체는 집마다 따로: _safety(안전) · _ai(AI) · _tour(관광) · _life(생활) · _transit(교통) · _base(날씨 · 설정) · _stay(숙소) · _walk(도보)
# 공통 도구는 _common.py. 기능을 부를 때 그 집 파일만 불러오므로 한 파일이 고장 나도 그 집 기능만 멈춘다
# - 내 PC: tools/로컬서버.py 가 이 파일의 respond() 를 부른다
# - Vercel: api/sp_<집>.py 8개가 _vercel.py 를 거쳐 같은 respond() 를 부른다 (vercel.json rewrites 가 /api/<이름> 을 그 집으로)
# 키는 환경변수(.env / Vercel Environment Variables)에서만 읽는다. 브라우저로는 카카오 · 네이버 지도 키만 보낸다.
import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import load_dotenv, env  # noqa: E402,F401  (도구 스크립트가 sp.load_dotenv · sp.env 로 씀)

# 집 → GET 기능 (기준: 같은 이유로 고장 나는 것끼리 한 집)
HOUSES = {
    "safety":  {"safety": "safety"},
    "ai":      {"translate": "translate", "persona": "persona", "course": "course", "models": "ai_models"},
    "tour":    {"tour": "tour", "events": "events"},
    "life":    {"data": "data", "wifi": "wifi", "toilets": "toilets", "offices": "offices"},
    "transit": {"trains": "trains", "stations": "stations", "busstops": "busstops", "lockers": "lockers"},
    "base":    {"weather": "weather", "dust": "dust", "config": "config"},
    "stay":    {"stay": "stay"},
    "walk":    {"walk": "walk"},
}
HOUSE_OF = {name: house for house, fns in HOUSES.items() for name in fns}
POST_HOUSE = {"chat": "ai", "register": "stay", "walk": "walk"}   # POST 기능 → 집
POST_NAMES = set(POST_HOUSE)   # walk = 내 위치 출발 도보 경로 (위치를 주소에 싣지 않으려고 POST)
POST_MAX = 64 * 1024
POST_MAX_BY = {"register": 4_300_000}   # 숙소 사진 한 장(3MB → base64 약 4MB). Vercel 요청 상한은 4.5MB


def respond(name, q):
    house = HOUSE_OF.get(name)
    if not house:
        return 404, {"ok": False, "reason": "없는 기능입니다"}
    try:
        fn = getattr(importlib.import_module("_" + house), HOUSES[house][name])
        return 200, fn(q)
    except Exception as e:
        return 500, {"ok": False, "reason": f"서버 오류: {e}"}


def post_max(name):
    return POST_MAX_BY.get(name, POST_MAX)


# POST 기능: chat · register 는 api/_<이름>.py 의 handle(body) -> (상태코드, dict), walk 는 _walk.walk_post
def respond_post(name, raw):
    if name not in POST_NAMES:
        return 404, {"ok": False, "reason": "없는 기능입니다"}
    if len(raw) > post_max(name):
        return 413, {"ok": False, "reason": "보낸 내용이 너무 깁니다"}
    try:
        body = json.loads(raw.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return 400, {"ok": False, "reason": "JSON 형식이 아닙니다"}
    if not isinstance(body, dict):
        return 400, {"ok": False, "reason": "JSON 객체로 보내 주세요"}
    try:
        if name == "walk":
            return importlib.import_module("_walk").walk_post(body)
        return importlib.import_module("_" + name).handle(body)
    except Exception as e:
        return 500, {"ok": False, "reason": f"서버 오류: {e}"}


def __getattr__(attr):
    """도구 스크립트(로컬서버 · 첫차막차 문서 만들기 등)가 예전처럼 sp.events · sp.kric_times 로 쓰게 집 파일에서 찾아 줌"""
    for house in HOUSES:
        mod = importlib.import_module("_" + house)
        if hasattr(mod, attr):
            return getattr(mod, attr)
    raise AttributeError(attr)
