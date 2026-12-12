# 반나절 코스: 코드가 오늘 쉬는 곳을 빼고 후보를 좁히면 → AI 가 그 안에서 고르고 이유를 씀 → 서버가 검사 → 하루 단위로 저장 (2026-12-06)
# GET /api/course?stay=A|B|G|<손님 코드>&in=0|1&far=0|1[&re=1]
#   · 그날 처음 연 사람 때 한 번 만들어 Upstash 에 저장 → 같은 날 · 같은 숙소 · 같은 방식이면 누가 열어도 같은 코스 (밤 12시 KST 에 지워짐)
#   · 날씨 상태(비 · 미세먼지 · 맑음)가 코스를 만들 때와 달라지면 changed:true → 화면이 「다시 추천받을까요?」를 묻고,
#     누르면 re=1 → 그 날씨 상태의 코스를 만들어 저장(같은 상태에서 누른 다른 사람도 같은 코스, 하루 3번까지)
#   · AI 가 실패하거나 검사에서 떨어지면 by:"code" 로 저장 → 화면이 예전 규칙(makeCourse)으로 고른 코스를 보여 줌
# 관광지 · 시연 숙소 좌표: api/_data/spots.json (tools/관광지_서버자료_만들기.mjs 가 화면에서 뽑음)
import json
import math
import re
import time
from datetime import datetime, timedelta

from _common import API_DIR, KST, site_api
from _ai import SONNET, _ask_ai


def weather(q):   # 날씨 · 미세먼지는 날씨 집에 주소로 물음 (2026-12-12 함수 나누기)
    return site_api("weather")


def dust(q):
    return site_api("dust")

SPOTS_FILE = API_DIR / "_data" / "spots.json"
MAX_LEG = 25        # 곳과 곳 사이 걸어서 몇 분까지 (화면 COURSE.maxLegMin 과 같게)
RE_MAX = 3          # 하루에 「다시 추천」으로 새로 만드는 코스 수 (숙소 · 방식마다)
RAIN_ON, RAIN_OFF = 60, 40      # 비: 60% 이상이면 「비」, 이미 「비」면 40% 아래로 내려가야 풀림 (예보가 흔들려도 왔다 갔다 하지 않게)
DUST_ON, DUST_OFF = 80, 60      # 미세먼지 PM10: 81 이상(나쁨)이면 「미세먼지」, 이미 그렇다면 60 이하로 내려가야 풀림
PREFIX = "sp:course"            # 저장 이름 앞부분 (시험할 때만 바꿈)
DAY_END = 21                    # 반나절 코스라 오늘 21시까지 남은 예보만 본다
_spots = None


def _data():
    global _spots
    if _spots is None:
        _spots = json.loads(SPOTS_FILE.read_text(encoding="utf-8"))
    return _spots


def km(a, b):
    r = math.radians
    d1, d2 = r(b["lat"] - a["lat"]), r(b["lng"] - a["lng"])
    h = math.sin(d1 / 2) ** 2 + math.cos(r(a["lat"])) * math.cos(r(b["lat"])) * math.sin(d2 / 2) ** 2
    return 6371 * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def walk_min(d):   # 화면 walkMin 과 같은 식: 직선거리 × 1.5, 분속 80 m
    return max(1, round(d * 1.5 * 1000 / 80))


def _js_day(d):    # 화면의 getDay(): 0 = 일요일
    return (d.weekday() + 1) % 7


def shut(s, d):    # 화면 spotShut 과 같음: 계절 휴관 달 · 쉬는 요일이 분명한 곳의 그 요일
    if d.month in (s.get("closedMonths") or []):
        return True
    h = s.get("hrs")
    return bool(s.get("closedExplicit") and isinstance(h, dict) and not h.get(str(_js_day(d))))


def hours_today(s, d):
    h = s.get("hrs")
    if isinstance(h, dict):
        t = h.get(str(_js_day(d)))
        if not t:
            return "not listed for today"
        return "always open (outdoor)" if t == ["00:00", "24:00"] else f"{t[0]}-{t[1]}"
    if isinstance(h, str):
        return "national park entry hours (vary by season)"
    return "not listed"


# ---------- 날씨 상태 ----------
def wx_now(prev=None):
    """지금 날씨 상태와 AI 에 넘길 사실. prev = 비교할 코스의 상태(있으면 풀리는 문턱을 낮게 → 왔다 갔다 막음)"""
    w, du = weather({}), dust({})
    f = {"forecast": "", "hours": [], "pmax": None, "rain_from": None, "tmin": None, "tmax": None, "pm10": None, "pm10_time": ""}
    if w.get("ok"):
        f["forecast"] = w["base"][9:11] + ":00"
        last = -1
        for x in w["hours"]:
            if x["h"] < last or x["h"] > DAY_END:   # 다음 날로 넘어가면 그만
                break
            last = x["h"]
            f["hours"].append({"h": x["h"], "pop": x["pop"], "tmp": x["tmp"]})
    rem = f["hours"]
    if rem:
        f["pmax"] = max(x["pop"] for x in rem)
        f["tmin"], f["tmax"] = min(x["tmp"] for x in rem), max(x["tmp"] for x in rem)
        rf = [x["h"] for x in rem if x["pop"] >= RAIN_ON]
        f["rain_from"] = rf[0] if rf else None
    if du.get("ok"):
        f["pm10"], f["pm10_time"] = du["latest"]["pm10"], du["latest"]["t"][11:16]
    if not w.get("ok"):
        return "unknown", f
    if not rem:                      # 21시가 지나면 남은 예보가 없음 → 바뀐 것으로 보지 않는다
        return prev or "good", f
    rain = f["pmax"] >= (RAIN_OFF if prev == "rain" else RAIN_ON)
    dusty = f["pm10"] is not None and (f["pm10"] > DUST_OFF if prev == "dust" else f["pm10"] > DUST_ON)
    return ("rain" if rain else "dust" if dusty else "good"), f


# ---------- 숙소 위치 ----------
def stay_point(code):
    """(저장 열쇠, {lat, lng}) — A · B · G 는 화면과 같은 좌표, 그 밖은 손님 코드 → 승인 숙소 좌표. 못 찾으면 (None, None)"""
    st = _data()["stays"]
    if code in st:
        return code, st[code]
    if not re.fullmatch(r"[A-Z0-9]{6}", code or ""):
        return None, None
    try:
        from _register import store_guest_get, store_stay_get, guest_state
        g = store_guest_get(code)
        if not isinstance(g, dict) or guest_state(g) != "active":
            return None, None
        s = store_stay_get(g.get("base", ""))
        if isinstance(s, dict) and s.get("lat") and s.get("lng"):
            return g["base"], {"lat": float(s["lat"]), "lng": float(s["lng"])}
    except Exception as e:
        print(f"[course] 숙소 읽기 실패: {type(e).__name__}", flush=True)
    return None, None


# ---------- 후보 (코드가 고르는 범위) ----------
def candidates(home, indoor, far, d):
    pool = [s for s in _data()["spots"] if not shut(s, d) and (s["indoor"] if indoor else True)]
    wm = lambda a, b: walk_min(km(a, b))
    by = sorted(pool, key=lambda s: km(home, s))
    if far:   # 첫 곳 = 걸어서 25분보다 멀고 그 근처에 걸어서 갈 다음 곳이 있는 곳 (그 구간만 버스 · 지하철)
        firsts = [s for s in by if wm(home, s) > MAX_LEG and any(o is not s and wm(s, o) <= MAX_LEG for o in pool)][:6]
        rest = [o for o in by if o not in firsts and any(wm(f, o) <= MAX_LEG for f in firsts)]
    else:     # 첫 곳 = 숙소에서 걸어서 25분 안, 나머지는 그 첫 곳들에서 25분 안
        firsts = [s for s in by if wm(home, s) <= MAX_LEG][:10]
        rest = [o for o in by if o not in firsts and any(wm(f, o) <= MAX_LEG for f in firsts)]
    return firsts, (firsts + rest)[:18]


def code_only(rec_extra=None):
    return {"by": "code", "picks": [], "why": {}, **(rec_extra or {})}


def ai_course(home, indoor, far, d, state, f, prev=None, start="the guest's stay"):
    """AI 가 고르고 이유를 씀 → 검사를 통과하면 {by:"ai", picks:[관광지 한국어 이름…], why:{언어: 글}}, 아니면 code_only()"""
    firsts, cands = candidates(home, indoor, far, d)
    if not firsts or len(cands) < 2:
        return code_only()
    ids = {f"p{i + 1}": s for i, s in enumerate(cands)}
    rid = {id(s): k for k, s in ids.items()}
    places = []
    for k, s in ids.items():
        p = {"id": k, "name": {"ko": s["ko"], **s["n"]}, "indoor": s["indoor"], "theme": s["tag"] or None,
             "hours_today": hours_today(s, d), "about_en": (s.get("why") or {}).get("en", ""), "about_ko": (s.get("why") or {}).get("ko", ""),
             "can_be_first": s in firsts}
        if s in firsts:
            if far:
                p["from_start_km_by_bus_or_subway"] = round(km(home, s), 1)
            else:
                p["from_start_walk_min"] = walk_min(km(home, s))
        if d.month % 12 + 1 in (s.get("closedMonths") or []):
            p["closed_from_next_month"] = True
        places.append(p)
    legs = []
    for i, a in enumerate(cands):
        for b in cands[i + 1:]:
            m = walk_min(km(a, b))
            if m <= MAX_LEG:
                legs.append([rid[id(a)], rid[id(b)], m])
    facts = {"date": d.strftime("%Y-%m-%d"), "weekday": d.strftime("%A"), "time_now": d.strftime("%H:%M"), "start": start,
             "mode": ("indoor places only" if indoor else "indoor and outdoor places") + ("; first place by bus/subway, then on foot" if far else "; all on foot"),
             "weather_state": state, "forecast_issued": f["forecast"],
             "hourly_forecast_today": [{"hour": x["h"], "rain_chance_pct": x["pop"], "temp_c": x["tmp"]} for x in f["hours"]],
             "max_rain_chance_pct": f["pmax"], "rain_from_hour": f["rain_from"], "temp_min_c": f["tmin"], "temp_max_c": f["tmax"],
             "fine_dust_pm10": f["pm10"], "fine_dust_measured_at": f["pm10_time"],
             "places": places, "walk_min_between": legs}
    if prev:
        facts["previous_course"] = {"picked_at": prev.get("at"), "weather_state": prev.get("state"), "forecast_issued": (prev.get("wx") or {}).get("forecast"),
                                    "max_rain_chance_pct": (prev.get("wx") or {}).get("pmax"), "rain_from_hour": (prev.get("wx") or {}).get("rain_from"),
                                    "fine_dust_pm10": (prev.get("wx") or {}).get("pm10"), "places": prev.get("picks") or []}
    n = 3 if len(cands) >= 3 else 2
    prompt = f"""You plan today's half-day sightseeing course in Seongbuk-gu, Seoul for a foreign tourist.
Choose {n} places (2 only if 3 is impossible) from FACTS.places and put them in visiting order.
Hard rules:
- Use only ids from FACTS.places. The first place must have can_be_first = true.
- Each next place must be joined to the previous one in FACTS.walk_min_between (walk {MAX_LEG} min or less).
- Prefer indoor places when weather_state is "rain" or "dust"; when it is "good", mixing outdoor places is fine.
- Avoid places whose hours_today say they are not open today. The tourist starts at time_now: prefer places still open for at least 1.5 hours after it.
- Prefer a short total walk and places that suit each other (theme).
Then write "why": why this course fits today, in 2-3 short sentences, in five languages (en, zh, ja, ko, vi).
Writing rules:
- Use ONLY facts given in FACTS (weather numbers, opening hours, place descriptions). Never add facts, numbers, opening status, prices or praise that FACTS does not give.
- Copy numbers exactly as given. Do not write walking minutes, distances or km (the app lists them next to each place), and never bus or subway travel times.
- The rain chances cover only the rest of today until {DAY_END}:00; if you mention one, say it is "until {DAY_END}:00".
- Name places with the name given for that language.
- ko: polite 해요체. ja: です/ます. zh: Simplified Chinese.
- Do not mention ids, "FACTS", "data" or "AI".
{"- A previous course was picked earlier today (FACTS.previous_course) and the weather has changed since. Start by saying briefly what changed in the weather (using the given numbers) and which places you changed or kept, and why." if prev else ""}
Reply as JSON: {{"picks": ["p..", ...], "why": {{"en": "...", "zh": "...", "ja": "...", "ko": "...", "vi": "..."}}}}

FACTS:
{json.dumps(facts, ensure_ascii=False)}"""
    try:
        out = json.loads(_ask_ai(prompt, SONNET))
    except Exception as e:
        print(f"[course] AI 실패: {type(e).__name__}: {str(e)[:150]}", flush=True)
        return code_only()
    bad = check(out, ids, firsts, home, far, json.dumps(facts, ensure_ascii=False))
    if bad:
        print(f"[course] 검사에서 떨어짐: {bad}", flush=True)
        return code_only()
    return {"by": "ai", "picks": [ids[k]["ko"] for k in out["picks"]], "why": {l: out["why"][l].strip() for l in ("en", "zh", "ja", "ko", "vi")}}


def check(out, ids, firsts, home, far, facts_text):
    """AI 답 검사. 문제가 없으면 빈 문자열, 있으면 이유"""
    picks = out.get("picks") if isinstance(out, dict) else None
    why = out.get("why") if isinstance(out, dict) else None
    if not isinstance(picks, list) or not 2 <= len(picks) <= 3 or len(set(picks)) != len(picks):
        return "고른 수가 2~3곳이 아니거나 겹침"
    if any(p not in ids for p in picks):
        return "후보 밖의 곳"
    route = [ids[p] for p in picks]
    if route[0] not in firsts:
        return "첫 곳이 후보 밖"
    if any(walk_min(km(a, b)) > MAX_LEG for a, b in zip(route, route[1:])):
        return f"걸어서 {MAX_LEG}분 넘는 구간"
    if not far and walk_min(km(home, route[0])) > MAX_LEG:
        return "숙소에서 첫 곳이 너무 멂"
    if not isinstance(why, dict):
        return "이유 없음"
    nums = set(re.findall(r"\d+", facts_text))
    for l in ("en", "zh", "ja", "ko", "vi"):
        t = why.get(l)
        if not isinstance(t, str) or not 10 <= len(t.strip()) <= 600:
            return f"{l} 이유가 비었거나 너무 김"
        extra = [x for x in re.findall(r"\d+", t) if x not in nums]
        if extra:
            return f"{l} 이유에 사실에 없는 숫자 {extra[:3]}"
    return ""


# ---------- 저장 (Upstash) ----------
def _ttl_today():   # 오늘 밤 12시(KST)까지 남은 초 + 1시간 여유
    now = datetime.now(KST)
    end = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((end - now).total_seconds()) + 3600


def _get_or_make(name, make):
    """저장된 코스가 있으면 그것, 없으면 한 사람만 만들어 저장(동시에 열어도 하나만). 저장소를 못 쓰면 None"""
    from _register import _redis, _jget
    rec = _jget(name)
    if rec:
        return rec
    if _redis("SET", name + ":lock", "1", "NX", "EX", 150) == "OK":
        try:
            rec = make()
            _redis("SET", name, json.dumps(rec, ensure_ascii=False), "NX", "EX", _ttl_today())
            return _jget(name) or rec
        finally:
            _redis("DEL", name + ":lock")
    for _ in range(60):   # 다른 사람이 만드는 중 → 끝날 때까지 기다림
        time.sleep(2)
        rec = _jget(name)
        if rec:
            return rec
    return None


def course(q):
    g = lambda k: ((q.get(k) or [""])[0] or "").strip()
    key, home = stay_point(g("stay").upper())
    if not key:
        return {"ok": False, "reason": "숙소를 찾지 못했습니다"}
    indoor, far, want_re = g("in") == "1", g("far") == "1", g("re") == "1"
    now = datetime.now(KST)
    day = now.strftime("%Y-%m-%d")
    mode = ("i" if indoor else "o") + ("f" if far else "w")
    name = f"{PREFIX}:{day}:{key}:{mode}"

    def make(prev=None, state=None, f=None):
        if state is None:
            state, f = wx_now()
        rec = ai_course(home, indoor, far, now, state, f, prev, "Seongbuk-gu Office" if key == "G" else "the guest's stay") if state != "unknown" else code_only()
        return {**rec, "date": day, "mode": mode, "state": state, "at": datetime.now(KST).strftime("%H:%M"),
                "wx": {"forecast": f["forecast"], "pmax": f["pmax"], "rain_from": f["rain_from"], "pm10": f["pm10"]}}

    try:
        base = _get_or_make(name, make)
    except Exception as e:
        print(f"[course] 저장소 오류: {type(e).__name__}: {str(e)[:120]}", flush=True)
        base = None
    if not base:
        return {"ok": False, "reason": "코스를 만들지 못했습니다"}
    state, f = wx_now(base.get("state"))
    nowx = {"state": state, "forecast": f["forecast"], "pmax": f["pmax"], "rain_from": f["rain_from"], "pm10": f["pm10"]}
    changed = state not in ("unknown", base.get("state"))
    out = {"ok": True, "date": day, "mode": mode, "base": base, "now": nowx, "changed": changed}
    if changed:
        vname = f"{name}:{state}"
        from _register import _redis, _jget
        v = _jget(vname)
        if not v and want_re:
            cnt = f"{PREFIX}re:{day}:{key}:{mode}"
            n = int(_redis("INCR", cnt) or 0)
            _redis("EXPIRE", cnt, _ttl_today())
            if n > RE_MAX:
                out["limit"] = True
            else:
                v = _get_or_make(vname, lambda: make(prev=base, state=state, f=f))
        if v:
            out["re"] = v
    return out
