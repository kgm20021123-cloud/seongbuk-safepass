# 깃허브 · Vercel 에 올리기 전 점검 (키 값은 화면에 절대 나오지 않음)
# 실행: team3_project 폴더에서  python tools\배포_점검.py
#  1) .gitignore 가 .env 를 막는지
#  2) 올라갈 파일 목록 · 큰 파일
#  3) 올라갈 파일 안에 .env 의 키 값이 그대로 들어 있지 않은지
#  4) Vercel Environment Variables 에 넣어야 할 이름이 .env 에 다 있는지
import fnmatch
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 서버(api/_safepass.py)가 읽는 이름
NEED = [
    ("javascriptKey", "카카오 지도 (화면)"),
    ("DATA_GO_KR_KEY", "공공데이터포털: 날씨 · 미세먼지 · 관광공사 · 백년가게 · 주민센터 · 봉투 판매소"),
    ("seoulOpenDataKey", "서울 열린데이터광장: 문화행사"),
    ("KRIC_API_KEY", "철도 데이터 포털: 교통 탭 첫차 · 막차 · 우이신설선 (Vercel 두 프로젝트에도)"),
    ("baengnyeonShopApi", "백년가게 서비스 주소"),
    ("sbCommunityCenterApi", "주민센터 서비스 주소"),
    ("sbTrashBagShopApi", "종량제 봉투 판매소 서비스 주소"),
]
NEED_ONE = [("CLAUDE_API_KEY", "GROQ_API_KEYS", "GEMINI_API_KEYS")]   # 셋 중 하나는 있어야 AI (번역 · 챗봇 · 칸 채우기)


def read_env(p):
    out = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                out.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return out


def ignore_rules():
    p = ROOT / ".gitignore"
    if not p.exists():
        return []
    return [l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip() and not l.strip().startswith("#")]


def ignored(rel, rules):
    parts = rel.split("/")
    for r in rules:
        pat = r.rstrip("/")
        if "/" in pat:                       # 경로 규칙 (docs/기획서/ 등)
            if rel == pat or rel.startswith(pat + "/") or fnmatch.fnmatch(rel, pat):
                return True
        else:                                # 이름 규칙 (.env, *.pyc, __pycache__/ 등)
            if any(fnmatch.fnmatch(x, pat) for x in parts):
                return True
    return False


rules = ignore_rules()
envv = read_env(ROOT / ".env")
problems = 0

print("=" * 60)
print(" 세이프패스 배포 전 점검")
print("=" * 60)

# 1) .gitignore
if ignored(".env", rules):
    print("[통과] .gitignore 가 .env 를 막고 있음")
else:
    print("[위험] .gitignore 에 .env 줄이 없습니다 — 올리지 마세요")
    problems += 1

# 2) 올라갈 파일
files = []
for dp, dns, fns in os.walk(ROOT):
    rel_dir = Path(dp).relative_to(ROOT).as_posix()
    if rel_dir == ".git" or rel_dir.startswith(".git/"):
        dns[:] = []
        continue
    for f in fns:
        rel = f"{rel_dir}/{f}" if rel_dir != "." else f
        if not ignored(rel, rules):
            files.append(rel)
files.sort()
total = sum((ROOT / f).stat().st_size for f in files)
print(f"\n올라갈 파일 {len(files)}개 · 모두 {total / 1e6:.1f} MB")
for top in sorted({f.split('/')[0] for f in files}):
    sub = [f for f in files if f.split('/')[0] == top]
    size = sum((ROOT / f).stat().st_size for f in sub)
    print(f"  {top:<28} {len(sub):>4}개  {size / 1e6:6.1f} MB")
big = [f for f in files if (ROOT / f).stat().st_size > 50e6]
for f in big:
    print(f"[주의] 50MB 넘는 파일 (깃허브가 경고 · 100MB 넘으면 거부): {f}")

# 2-1) Vercel 서버 함수 개수 (Hobby 플랜은 12개까지 · 이름이 _ 로 시작하면 함수가 아님)
fns = [f for f in files if f.startswith("api/") and f.endswith(".py") and not any(x.startswith("_") for x in f.split("/")[1:])]
if len(fns) > 12:
    problems += 1
    print(f"\n[위험] api 폴더의 함수 파일이 {len(fns)}개 — Hobby 플랜은 12개까지라 배포가 실패합니다: {', '.join(fns)}")
else:
    print(f"\n[통과] api 폴더의 함수 파일 {len(fns)}개 (12개까지)")

# 3) 키 값이 다른 파일에 들어갔는지
# 키 칸만 본다 (이름에 KEY · Key 가 들어간 것). 서비스 이름(culturalEventInfo, LOCALDATA_… 등)은 코드에 원래 들어 있어도 되는 값
# ADMIN_VIEW_KEY(보기 전용 관리자 키)는 홈 화면에 일부러 공개한다 — 2026-11-26 팀 결정. 이 키 하나만 예외
PUBLIC_OK = {"ADMIN_VIEW_KEY"}
secrets = [v for k, v in envv.items() if "key" in k.lower() and k not in PUBLIC_OK and len(v) >= 12 and not v.startswith("http")]
secrets = [s for v in secrets for s in v.split(",") if len(s.strip()) >= 12]
leak = []
for f in files:
    p = ROOT / f
    if p.stat().st_size > 5e6:
        continue
    try:
        txt = p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        continue
    if any(s.strip() in txt for s in secrets):
        leak.append(f)
if leak:
    problems += 1
    print("\n[위험] 아래 파일 안에 .env 의 키 값이 그대로 들어 있습니다 (값은 표시하지 않음):")
    for f in leak:
        print("   ", f)
else:
    print("\n[통과] 올라갈 파일 안에 .env 키 값 없음")

# 3-1) 반나절 코스 서버 자료(api/_data/spots.json)가 화면의 관광지 목록(SPOTS)과 같은지 (2026-12-06)
import subprocess
try:
    r = subprocess.run(["node", "tools/관광지_서버자료_만들기.mjs", "--check"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    same = r.returncode == 0
except Exception as e:
    same, r = False, None
    print(f"\n[확인] node 를 돌리지 못했습니다: {e}")
if same:
    print("\n[통과] 반나절 코스 서버 자료(spots.json)가 화면의 관광지 목록과 같음")
else:
    problems += 1
    print("\n[위험] api/_data/spots.json 이 화면의 관광지 목록과 다릅니다 → node tools\\관광지_서버자료_만들기.mjs 를 돌린 뒤 다시 점검")

# 3-2) 서버 기능 불러 보기 (2026-12-12 함수 나누기 — 공구함 _common.py 를 고치면 8개 집이 다 영향을 받으므로 올리기 전에 모두 불러 봄)
#  · 우리 코드 오류(500 · 불러오기 실패) = [위험]  · 바깥 서버(기상청 등)가 안 됨(ok:false) = [참고]만
#  · vercel.json 이 기능마다 맞는 집으로 보내는지, 집 입구 파일이 다 있는지도 봄
import json
import sys
from concurrent.futures import ThreadPoolExecutor, wait
sys.path.insert(0, str(ROOT / "api"))
print("\n서버 기능 불러 보기 (바깥 서버를 부르므로 1분쯤 걸릴 수 있음)")
try:
    import _safepass as sp
    from _vercel import CDN_TTL
    sp.load_dotenv()
    SAMPLE = {"tour": {"lang": ["en"], "lat": ["37.589"], "lng": ["127.005"]}, "data": {"set": ["center"]}, "offices": {"set": ["fire"]},
              "safety": {"set": ["pharm"]}, "busstops": {"lat": ["37.589"], "lng": ["127.005"]}, "stations": {"lat": ["37.589"], "lng": ["127.005"]},
              "stay": {"code": ["SBDEMA"]}, "walk": {"from": ["37.589,127.005"], "to": ["37.5925,127.0035"]}}
    POSTS = {"chat": {}, "register": {"action": "check"}, "walk": {}}   # 빈 요청 — 파일이 불러와지고 답하는지만 (AI · 저장소는 안 부름)
    pool = ThreadPoolExecutor(8)
    jobs = {pool.submit(sp.respond, n, SAMPLE.get(n, {})): ("GET", n) for n in CDN_TTL}
    jobs.update({pool.submit(sp.respond_post, n, json.dumps(b).encode()): ("POST", n) for n, b in POSTS.items()})
    done, late = wait(jobs, timeout=120)
    for f in sorted(jobs, key=lambda f: jobs[f]):
        kind, n = jobs[f]
        if f not in done:
            print(f"  [참고] {kind} {n:<10} 2분 안에 답이 없음 (바깥 서버가 느림)")
            continue
        try:
            st, body = f.result()
        except Exception as e:
            st, body = 500, {"reason": f"{type(e).__name__}: {e}"}
        reason = str(body.get("reason", ""))[:60] if isinstance(body, dict) else ""
        if st >= 500 or reason.startswith("서버 오류"):
            problems += 1
            print(f"  [위험] {kind} {n:<10} 우리 코드 오류: {reason}")
        elif kind == "GET" and not body.get("ok"):
            print(f"  [참고] {kind} {n:<10} 답은 옴 · ok 아님 (바깥 자료 없음이거나 시험 요청이 비어서): {reason}")
        else:
            print(f"  [통과] {kind} {n:<10} {st}")
    pool.shutdown(wait=False, cancel_futures=True)
    # vercel.json: 기능 → 집, 입구 파일
    vc = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    route = {}
    for r in vc.get("rewrites", []):
        src, dst = r["source"], r["destination"]
        if src.startswith("/api/:fn(") and dst.startswith("/api/sp_"):
            for n in src[len("/api/:fn("):-1].split("|"):
                route[n] = dst[len("/api/sp_"):].split("?")[0]
    bad = [n for n in CDN_TTL if route.get(n) != sp.HOUSE_OF.get(n)] + [n for n, h in sp.POST_HOUSE.items() if route.get(n) != h]
    miss = [h for h in sp.HOUSES if not (ROOT / "api" / f"sp_{h}.py").exists() or f"api/sp_{h}.py" not in vc.get("functions", {})]
    brace = [k for k, v in vc.get("functions", {}).items() if v.get("includeFiles", "").startswith("{") and "," not in v["includeFiles"]]
    if bad or miss or brace:
        problems += 1
        print(f"  [위험] vercel.json 확인: 집이 틀린 기능 {bad} · 입구가 없는 집 {miss} · 항목 하나짜리 중괄호 {brace}")
    else:
        print(f"  [통과] vercel.json: 기능 {len(route)}개가 맞는 집으로 · 집 {len(sp.HOUSES)}개 입구 있음")
except Exception as e:
    problems += 1
    print(f"  [위험] 서버 파일을 불러오지 못했습니다: {type(e).__name__}: {e}")

# 4) Vercel 에 넣을 이름
print("\nVercel Environment Variables (Import .env 로 한 번에 넣으면 됨)")
for name, why in NEED:
    ok = bool(envv.get(name))
    problems += 0 if ok else 1
    print(f"  {'있음' if ok else '없음'}  {name:<22} {why}")
for group in NEED_ONE:
    ok = any(envv.get(n) for n in group)
    problems += 0 if ok else 1
    print(f"  {'있음' if ok else '없음'}  {' 또는 '.join(group)}  AI 번역")

print("\n" + ("문제 없음 — 올려도 됩니다." if problems == 0 else f"확인할 것 {problems}개 — 위의 [위험] · 없음 을 먼저 고치세요."))
input("\n엔터를 누르면 닫힙니다.")
