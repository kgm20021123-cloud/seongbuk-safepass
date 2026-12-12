# Vercel 서버 함수 「transit」 집 — 기능 목록은 _safepass.py 의 HOUSES["transit"] (2026-12-12 함수 나누기)
# vercel.json rewrites 가 이 집 기능의 /api/<이름> 을 /api/sp_transit?fn=<이름> 으로 보낸다. 응답 틀은 _vercel.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _vercel import Base  # noqa: E402


class handler(Base):
    HOUSE = "transit"
