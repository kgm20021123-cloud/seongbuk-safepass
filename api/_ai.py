# AI 집: AI 부르기(Claude → Groq → Gemini) · 번역(translate) · 확인용 모델 목록(models) · 챗봇 이름(persona) · 반나절 코스(course)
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



def persona(q):
    import _chat   # _chat 이 이 파일을 불러오므로 여기서 늦게 불러온다
    return _chat.persona_public()




def course(q):   # 반나절 코스 (AI 가 고르고 하루 단위로 저장) — 본체는 api/_course.py
    from _course import course as make
    return make(q)
