# 성북 세이프패스 서버 기능 모음 (공용)
# - 내 PC: tools/로컬서버.py 가 이 파일의 respond() 를 부른다
# - Vercel: api/<이름>.py 가 같은 respond() 를 부른다
# 키는 환경변수(.env / Vercel Environment Variables)에서만 읽는다. 브라우저로는 카카오 JavaScript 키만 보낸다.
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


def cached(key, ttl, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    if isinstance(val, dict) and val.get("ok"):
        with _lock:
            _cache[key] = (now, val)
    return val


def get_json(url, timeout=12):
    with urlopen(Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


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


# ---------- AI 짧은 번역 (행사 이름 · 가게 이름 → 영 · 중 · 일 · 베트남어) ----------
# kind=stay: 승인 숙소 글의 베트남어 칸이 비었을 때 영어판 → 베트남어 (글 하나 500자까지)
# 기획서 원칙: 이름 · 주소 · 날짜는 원래 데이터 그대로 두고, AI 번역은 옆에 「AI translation」으로만 붙인다.
_tr = {}   # (언어, 종류, 원문) → (저장 시각, 번역)
TR_TTL = 86400
LANG_NAME = {"en": "English", "zh": "Simplified Chinese", "ja": "Japanese", "vi": "Vietnamese"}


def _post_json(url, payload, headers, timeout=20):
    req = Request(url, data=json.dumps(payload).encode("utf-8"), headers={**UA, "Content-Type": "application/json", **headers})
    with urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


_models = {}


def _pick_groq(k):
    """이 키로 쓸 수 있는 Groq 모델 중 하나 (모델 이름이 자주 바뀌어서 목록에서 고른다)"""
    if env("GROQ_MODEL"):
        return env("GROQ_MODEL")
    if "groq" not in _models:
        ids = [m["id"] for m in get_json_auth("https://api.groq.com/openai/v1/models", k).get("data", []) if m.get("active", True)]
        ids = [i for i in ids if not any(x in i for x in ("whisper", "tts", "guard", "embed", "playai", "orpheus"))]
        pref = ["llama-3.3-70b", "gpt-oss-120b", "llama-4", "qwen", "gpt-oss-20b", "llama"]
        _models["groq"] = next((i for p in pref for i in ids if p in i), ids[0] if ids else "")
    return _models["groq"]


def _gemini_ver(i):
    m = re.match(r"gemini-(\d+(?:\.\d+)?)", i)
    return float(m.group(1)) if m else 0.0


def _pick_gemini(k):
    """Gemini 후보 모델 목록 (generateContent 되는 flash, 버전 높은 순). 성공했던 모델이 맨 앞"""
    if env("GEMINI_MODEL"):
        return [env("GEMINI_MODEL")]
    if "gemini_list" not in _models:
        ms = get_json(f"https://generativelanguage.googleapis.com/v1beta/models?key={quote(k)}&pageSize=200").get("models", [])
        ids = [m["name"].split("/")[-1] for m in ms if "generateContent" in m.get("supportedGenerationMethods", [])]
        flash = [i for i in ids if "flash" in i and not any(x in i for x in ("lite", "image", "tts", "preview"))]
        _models["gemini_list"] = sorted(flash, key=_gemini_ver, reverse=True)
    good = _models.get("gemini")
    return ([good] if good else []) + [i for i in _models["gemini_list"] if i != good]


def get_json_auth(url, k, timeout=12):
    with urlopen(Request(url, headers={**UA, "Authorization": f"Bearer {k}"}), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# Claude 모델은 이 둘만 쓴다 (2026-11-27 팀 결정): 짧고 형식이 정해진 일은 Haiku, 긴 문서를 읽고 판단하는 일은 Sonnet
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
CLAUDE_TIMEOUT = {HAIKU: 45.0, SONNET: 90.0}   # Sonnet 은 느려서 더 기다린다 (vercel.json maxDuration 보다 짧게)


def _ask_claude(prompt, model):
    """Claude(공식 SDK). 답은 JSON 문자열만 돌려준다. 실패하면 예외 → 다음 AI 로"""
    import anthropic   # requirements.txt. 설치 안 됐으면 ImportError → Groq 로 넘어감
    if model not in CLAUDE_TIMEOUT:
        raise ValueError(f"쓰지 않기로 한 Claude 모델: {model}")
    client = anthropic.Anthropic(api_key=env("CLAUDE_API_KEY"), timeout=CLAUDE_TIMEOUT[model], max_retries=0)   # 재시도 대신 다음 AI 로
    msg = client.messages.create(
        model=model, max_tokens=16000, output_config={"effort": "low"},
        system="Reply with one JSON object only. No code fences, no text before or after it.",
        messages=[{"role": "user", "content": prompt}])
    if msg.stop_reason in ("max_tokens", "refusal"):
        raise RuntimeError(f"답을 끝내지 못함 ({msg.stop_reason})")
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    i, j = text.find("{"), text.rfind("}")   # 혹시 앞뒤에 글이 붙어도 JSON 만
    if i < 0 or j < i:
        raise RuntimeError("JSON 답이 아님")
    return text[i:j + 1], model


def _ask_ai(prompt, model=HAIKU):
    """Claude(model: HAIKU 또는 SONNET) → Groq(여러 키 차례로) → Gemini. 결과는 JSON 문자열.
    어느 AI 가 답했는지는 서버 로그에 한 줄 남긴다([ai] …). 키 값은 남기지 않는다"""
    errs = []
    if env("CLAUDE_API_KEY"):
        try:
            out, used = _ask_claude(prompt, model)
            print(f"[ai] claude {used}", flush=True)
            return out
        except Exception as e:
            errs.append(f"claude: {type(e).__name__}: {str(e)[:120]}")
    for k in [x.strip() for x in env("GROQ_API_KEYS").split(",") if x.strip()]:
        try:
            model = _pick_groq(k)
            req = {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                   "max_completion_tokens": 8192, "messages": [{"role": "user", "content": prompt}]}
            if "gpt-oss" in model:   # 생각을 먼저 하는 모델: 생각이 답 자리를 다 쓰면 JSON 이 잘린다 → 생각을 줄인다
                req["reasoning_effort"] = "low"
            body = _post_json("https://api.groq.com/openai/v1/chat/completions", req, {"Authorization": f"Bearer {k}"}, timeout=45)
            if body["choices"][0].get("finish_reason") == "length":   # 잘린 답은 쓰지 않고 다음으로
                raise RuntimeError("답이 길이 제한에서 잘림")
            print(f"[ai] groq {model}", flush=True)
            return body["choices"][0]["message"]["content"]
        except Exception as e:
            _models.pop("groq", None)
            errs.append(f"groq({_models.get('groq', '?')}): {e}")
    # Gemini: 404 → 모델 이름 문제라 그 모델을 빼고 같은 키로 다음 후보(최대 3개) / 429 · 그 밖 → 다음 키
    for k in [x.strip() for x in env("GEMINI_API_KEYS").split(",") if x.strip()]:
        try:
            cands = _pick_gemini(k)[:3]
        except Exception as e:
            errs.append(f"gemini 목록: {e}")
            continue
        for model in cands:
            try:
                for again in (True, False):   # 503(잠시 붐빔)이면 2초 쉬고 한 번만 다시
                    try:
                        body = _post_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={quote(k)}", {
                            "contents": [{"parts": [{"text": prompt}]}],
                            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}, {}, timeout=30)
                        break
                    except HTTPError as e:
                        if e.code != 503 or not again:
                            raise
                        time.sleep(2)
                _models["gemini"] = model
                if body["candidates"][0].get("finishReason") == "MAX_TOKENS":   # 잘린 답은 쓰지 않는다
                    raise RuntimeError("답이 길이 제한에서 잘림")
                print(f"[ai] gemini {model}", flush=True)
                return body["candidates"][0]["content"]["parts"][0]["text"]
            except HTTPError as e:
                errs.append(f"gemini({model}): HTTP {e.code}")
                if e.code != 404:
                    break
                if _models.get("gemini") == model:
                    _models.pop("gemini", None)
                if model in _models.get("gemini_list", []):
                    _models["gemini_list"].remove(model)
            except Exception as e:
                errs.append(f"gemini({model}): {e}")
                break
    raise RuntimeError("; ".join(errs) or "CLAUDE_API_KEY · GROQ_API_KEYS · GEMINI_API_KEYS 가 없습니다")


def ai_models(q):
    """확인용: 지금 고른 모델 이름"""
    out = {"ok": True}
    out["claude"] = f"{HAIKU} · {SONNET}" if env("CLAUDE_API_KEY") else "(키 없음)"
    g = [x.strip() for x in env("GROQ_API_KEYS").split(",") if x.strip()]
    m = [x.strip() for x in env("GEMINI_API_KEYS").split(",") if x.strip()]
    try:
        out["groq"] = _pick_groq(g[0]) if g else "(키 없음)"
    except Exception as e:
        out["groq"] = f"목록 실패: {e}"
    try:
        out["gemini"] = _pick_gemini(m[0])[:3] if m else "(키 없음)"
    except Exception as e:
        out["gemini"] = f"목록 실패: {e}"
    return out


def translate(q):
    lang = (q.get("lang") or ["en"])[0]
    kind = (q.get("kind") or ["event"])[0]
    long = kind in ("stay", "stayko")   # stay = 영어 원문, stayko = 한국어 원문 (숙박업자가 한국어로만 쓴 글)
    texts = [t[:500 if long else 150] for t in (q.get("t") or [])][:30]
    if lang not in LANG_NAME or not texts:
        return {"ok": False, "reason": "lang(en/zh/ja/vi) 와 t 가 필요합니다"}
    now = time.time()   # 번역은 24시간 기억한다 (같은 글 · 같은 언어는 AI 를 다시 부르지 않음)
    for key in [x for x, (at, _) in list(_tr.items()) if now - at >= TR_TTL]:
        _tr.pop(key, None)
    todo = [t for t in dict.fromkeys(texts) if (lang, kind, t) not in _tr]
    if todo:
        what = ("names of long-running local shops and restaurants; give the romanized name followed by what it is in "
                "parentheses only when the Korean name clearly says it (e.g. 보리밥 = barley rice); never invent facts"
                if kind == "shop" else
                "names of hospitals, pharmacies and public facilities; translate the generic parts (병원 hospital, 의원 clinic, "
                "약국 pharmacy, 센터 center) and write proper names by sound in the target language's usual script; never invent facts"
                if kind == "place" else
                "spots inside subway stations (출입구 exit, 게이트 fare gate, 환승통로 transfer passage, 화장실 restroom, "
                "B1층 basement level 1, 방면 toward); keep every number exactly; never invent facts"
                if kind == "where" else
                "titles, places, times and fees of cultural events in Seoul (₩ amounts stay as they are). Translate every part, including organizer names in square "
                "brackets (e.g. [서울문화재단] = Seoul Foundation for Arts and Culture); a name with no common translation "
                "is written by sound in the target language's usual script (katakana for Japanese, Chinese characters "
                "for Chinese, Latin letters for English and Vietnamese). Weekdays must be exact and written in the target language "
                "(월 Monday, 화 Tuesday, 수 Wednesday, 목 Thursday, 금 Friday, 토 Saturday, 일 Sunday; so 수요 공연 is a "
                "Wednesday performance: 水曜公演 in Japanese, 周三演出 in Chinese); write the whole result in the target "
                "language only; keep numbers, dates and times unchanged; never invent facts")
        head = (f"Translate the {'Korean' if kind == 'stayko' else 'English'} texts below into {LANG_NAME[lang]} for foreign guests. They are a guest house's own "
                "descriptions, house rules and notices for its guests. Translate faithfully and completely; keep line breaks, "
                "URLs, numbers, times, prices and phone numbers exactly; keep names as they are; never add or drop facts. "
                if long else
                f"Translate the Korean texts below into {LANG_NAME[lang]} for foreign tourists. They are {what}. "
                "Keep each under 18 words. ")
        prompt = (head + "Return JSON: {\"items\": [ ...same order, same count... ]}.\n"
                  + json.dumps(todo, ensure_ascii=False))
        try:
            items = json.loads(_ask_ai(prompt)).get("items", [])
        except Exception as e:
            return {"ok": False, "reason": f"AI 번역 실패: {e}"}
        if len(items) != len(todo):
            return {"ok": False, "reason": "AI 번역 개수가 맞지 않습니다"}
        for t, v in zip(todo, items):
            _tr[(lang, kind, t)] = (now, str(v)[:800 if long else 200])
    return {"ok": True, "lang": lang, "items": {t: _tr.get((lang, kind, t), (0, ""))[1] for t in texts}, "note": "AI translation"}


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


def persona(q):
    import _chat   # _chat 이 이 파일을 불러오므로 여기서 늦게 불러온다
    return _chat.persona_public()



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


def course(q):   # 반나절 코스 (AI 가 고르고 하루 단위로 저장) — 본체는 api/_course.py
    from _course import course as make
    return make(q)


ROUTES = {
    "course": course,
    "offices": offices, "persona": persona, "lockers": lockers, "trains": trains, "busstops": busstops, "stations": stations,
    "stay": stay, "safety": safety, "wifi": wifi, "toilets": toilets,"config": config, "weather": weather, "dust": dust, "translate": translate, "models": ai_models, "data": data, "events": events, "tour": tour, "walk": walk}


def respond(name, q):
    fn = ROUTES.get(name)
    if not fn:
        return 404, {"ok": False, "reason": "없는 기능입니다"}
    try:
        return 200, fn(q)
    except Exception as e:
        return 500, {"ok": False, "reason": f"서버 오류: {e}"}


# POST 기능: api/_<이름>.py 의 handle(body) -> (상태코드, dict) 를 부른다
# 아무 _ 파일이나 실행되지 않게 허용 목록에 있는 이름만 받는다 (새 기능을 합칠 때 이름을 더한다)
POST_NAMES = {"chat", "register", "walk"}   # walk = 내 위치 출발 도보 경로 (위치를 주소에 싣지 않으려고 POST)
POST_MAX = 64 * 1024
POST_MAX_BY = {"register": 4_300_000}   # 숙소 사진 한 장(3MB → base64 약 4MB). Vercel 요청 상한은 4.5MB


def post_max(name):
    return POST_MAX_BY.get(name, POST_MAX)


def respond_post(name, raw):
    import importlib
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
    if name == "walk":
        return walk_post(body)
    try:
        mod = importlib.import_module("_" + name)
    except ModuleNotFoundError as e:
        if e.name != "_" + name:
            return 500, {"ok": False, "reason": f"서버 오류: {e}"}
        return 404, {"ok": False, "reason": "아직 없는 기능입니다"}
    try:
        return mod.handle(body)
    except Exception as e:
        return 500, {"ok": False, "reason": f"서버 오류: {e}"}
