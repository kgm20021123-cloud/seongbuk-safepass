# Vercel 서버 함수 공통 틀 — 함수는 집마다 하나, api/sp_<집>.py 8개 (2026-12-12 함수 나누기, Hobby 플랜 함수 12개 제한)
# vercel.json 의 rewrites 가 /api/<이름> 을 /api/sp_<집>?fn=<이름> 으로 보낸다. 집은 자기 기능만 받는다 (_safepass.HOUSES)
# 성공한 응답은 Vercel 의 CDN 이 잠시 저장해 두고 다시 쓴다 (공공데이터 API 호출 횟수 · 첫 응답 시간 줄이기)
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _safepass import respond, respond_post, post_max, HOUSE_OF, POST_HOUSE  # noqa: E402

# 기능별 CDN 저장 시간(초) — 서버 안의 cached() 시간과 맞춤
CDN_TTL = {
    "config": 300,          # 키를 바꾸면 5분 안에 반영
    "weather": 1800,
    "dust": 1800,
    "events": 6 * 3600,
    "tour": 12 * 3600,
    "data": 12 * 3600,
    "translate": 7 * 86400,  # 같은 글은 같은 번역
    "walk": 7 * 86400,       # 같은 출발 · 도착은 같은 경로
    "safety": 3 * 3600,      # 약국 영업시간 등
    "wifi": 12 * 3600,
    "toilets": 12 * 3600,
    "offices": 6 * 3600,     # 관공서 탭: 병·의원(진료시간) · 119안전센터 · 우체국 · 대사관
    "lockers": 12 * 3600,     # 지하철 물품보관함 (성북구 역)
    "busstops": 12 * 3600,    # 가까운 버스 정류장 + 지나는 노선 (좌표는 숙소 · 구청 · 챗봇에서 이름으로 고른 장소만)
    "stations": 12 * 3600,    # 챗봇 가까운 지하철역 2곳 + 첫차 · 막차 (좌표는 숙소 · 고른 장소만)
    "trains": 12 * 3600,      # 지하철 첫차 · 막차 (성북구 역) + 역 좌표
    "persona": 300,          # 챗봇 이름 · 첫 인사 (docs/페르소나.md). 고치면 5분 안에 반영
    "course": 60,         # 반나절 코스 (하루 단위로 Upstash 에 저장 — 날씨가 바뀌었는지는 1분마다 다시 봄)
    "stay": 30,           # 승인 숙소 하나 (코드로). 승인 · 수정이 30초 안에 보이게
}
# 저장 시간이 지난 뒤에도 새로 받는 동안 예전 답을 주는 시간(stale-while-revalidate, 2026-12-12 사용자 결정: 최대 1일).
# 여기 없는 기능은 저장 시간과 같음. 근거: docs/API_갱신주기_2026-12-12.md
SWR = {n: 86400 for n in ("events", "offices", "tour", "data", "wifi", "toilets", "lockers", "busstops", "stations", "trains")}


class Base(BaseHTTPRequestHandler):
    HOUSE = ""   # sp_<집>.py 가 정함. 다른 집 기능은 404

    def _route(self):
        """(기능 이름, 쿼리) — ?fn= 이 있으면 그것, 없으면 주소 끝(/api/<이름>). fn 은 쿼리에서 뺀다"""
        u = urlparse(self.path)
        q = parse_qs(u.query)
        name = (q.pop("fn", None) or [""])[0] or u.path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".py")
        return name, q

    def do_GET(self):
        name, q = self._route()
        if name in CDN_TTL and HOUSE_OF.get(name) == self.HOUSE:   # 배포에서 여는 GET 기능은 이 목록뿐 (models 같은 확인용은 내 PC 전용)
            status, body = respond(name, q)
        else:
            status, body = 404, {"ok": False, "reason": "없는 기능입니다"}
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        ttl = CDN_TTL.get(name, 0)
        ok = status == 200 and isinstance(body, dict) and body.get("ok")
        swr = SWR.get(name, ttl)
        if ok and body.get("old"):   # 서버 보관본(원래 서버 실패)은 5분만 → 원래 서버가 살아나면 곧 새 자료로
            ttl = swr = min(ttl, 300)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        # 실패한 응답은 저장하지 않음 → 다음 요청에서 바로 다시 시도
        self.send_header("Cache-Control", f"public, max-age=0, s-maxage={ttl}, stale-while-revalidate={swr}" if ok and ttl else "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        # 챗봇 답 · 신청 결과는 사람마다 다르므로 CDN 에 저장하지 않는다
        n = int(self.headers.get("Content-Length") or 0)
        if POST_HOUSE.get(self._route()[0]) != self.HOUSE:
            status, body = 404, {"ok": False, "reason": "없는 기능입니다"}
        elif n > post_max(self._route()[0]):   # 큰 요청은 읽지 않고 거절
            status, body = 413, {"ok": False, "reason": "보낸 내용이 너무 깁니다"}
        else:
            status, body = respond_post(self._route()[0], self.rfile.read(n))
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        pass
