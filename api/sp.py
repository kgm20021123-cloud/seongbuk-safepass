# Vercel 서버 함수: /api/sp?fn=<이름>  (vercel.json rewrites 가 /api/<이름> 을 여기로 보낸다)
# 실제 기능은 _safepass.py · _chat.py · _register.py, 응답 틀은 _vercel.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _vercel import Base  # noqa: E402


class handler(Base):
    pass
