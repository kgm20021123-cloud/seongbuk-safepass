# 서울교통공사 1~9호선 첫차 · 막차(서울 열린데이터광장 OA-15492)를 챗봇 문서로 만든다
# 원본/ · 청킹전/ 에 전체 문서 하나, 청킹/ 에 문서정보 1개 + 역마다 1개.  같은 이름은 덮어쓴다
# 실행: py tools\첫차막차_문서_만들기.py   (키는 .env 의 seoulOpenDataKey — 화면에 찍지 않는다)
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
import _safepass as sp  # noqa: E402  (.env 를 읽는 것은 서버 코드 그대로)

KST = timezone(timedelta(hours=9))
DAY = datetime.now(KST)
NAME = f"서울교통공사_첫차막차_1-9호선_{DAY:%Y_%m}"
TITLE = "서울 지하철 1~9호선 첫차 · 막차 (서울교통공사)"
DOW = {"1": "평일", "2": "토요일", "3": "일요일 · 공휴일"}
DOC = ROOT / "docs" / "답변참고문서"


def main():
    sp.load_dotenv()   # 로컬서버.py 와 같은 방식
    key = sp.env("seoulOpenDataKey")
    if not key:
        sys.exit(".env 에 seoulOpenDataKey 가 없습니다")
    st = {}   # 역 → 호선 → 요일 → [(방면, 첫차, 막차, 막차 끝 역)]
    for n in range(1, 10):
        line = f"{n}호선"
        for dow in DOW:
            for ud in ("1", "2"):
                for r in sp.train_rows(key, line, ud, dow):
                    stn = str(r.get("STTN") or "").strip()
                    first, last = sp.hm(r.get("FSTT_HRM")), sp.hm(r.get("LSTTM_HRM"))
                    if not stn or not (first or last):
                        continue
                    st.setdefault(stn, {}).setdefault(line, {}).setdefault(dow, []).append(
                        (str(r.get("FSTT_ARVL_STTN") or "").strip(), first, last, str(r.get("LSTTM_ARVL_STTN") or "").strip()))
        print(line, "역", sum(1 for s in st.values() if line in s))

    src = (f"서울 열린데이터광장 「서울교통공사_지하철 호선별 첫차와 막차 정보」 (OA-15492, "
           f"https://data.seoul.go.kr/dataList/OA-15492/S/1/datasetView.do, {DAY:%Y-%m-%d} 받음, 이용허락범위 제한 없음)")
    info = [f"# {TITLE}", "", "## 문서정보",
            f"- 출처: {src}",
            "- 서울교통공사가 내는 자료라서, 이 자료에 없는 노선 · 역(예: 신림선, 공항철도, 신분당선, 경의중앙선 등)의 시간은 모른다. 우이신설선은 「우이신설선 첫차 · 막차 (국가철도공단 철도 데이터 포털)」 문서에 있다.",
            "- 시각은 그날 받은 시간표다. 시간표는 바뀔 수 있으니 타기 전에 역 안내 · 승강장 표시를 확인한다.",
            "- 막차는 끝 역까지 가지 않고 중간 역에서 끝나는 경우가 있어, 막차가 어디까지 가는지 함께 적었다.",
            "- 방면은 그 방향 첫차가 가는 끝 역 이름이다. 자정이 지난 막차는 00:30 처럼 적었다.",
            "- 일요일 · 공휴일은 같은 시간표다."]

    def body(stn):
        out = [f"## {stn}역", f"- {DAY:%Y-%m-%d} 서울교통공사 자료 기준. 바뀔 수 있으니 타기 전에 역 안내를 확인한다."]
        for line in sorted(st[stn], key=lambda x: int(x[0])):
            for dow, label in DOW.items():
                rows = st[stn][line].get(dow) or []
                if rows:
                    out.append(f"- {line} {label}: " + " / ".join(
                        f"{d} 방면 첫차 {f or '없음'}, 막차 {l or '없음'}" + (f"({t}까지)" if t and t != d else "")
                        for d, f, l, t in rows))
        return out

    names = sorted(st)
    full = info + [""] + [x for s in names for x in body(s) + [""]]
    for sub in ("원본", "청킹전"):
        (DOC / sub / f"{NAME}.md").write_text("\n".join(full).rstrip() + "\n", encoding="utf-8")

    ck = DOC / "청킹"
    for old in ck.glob("서울교통공사_첫차막차_1-9호선_*.md"):
        old.unlink()   # 지난번 조각(역 수가 바뀌었을 수 있음)
    kw_all = "첫차, 막차, 첫 열차, 마지막 열차, first train, last train, 首班车, 末班车, 始発, 終電, chuyến tàu cuối"   # 「지하철」 같은 흔한 낱말은 넣지 않음(다른 교통 문서 검색을 흐림)
    (ck / f"{NAME}_000_문서정보.md").write_text(
        f"출처: # {TITLE} · ## 문서정보\n키워드: {kw_all}, 서울교통공사, 신림선\n\n" + "\n".join(info) + "\n", encoding="utf-8")
    for i, stn in enumerate(names, 1):
        lines = ", ".join(sorted(st[stn], key=lambda x: int(x[0])))
        (ck / f"{NAME}_{i:03d}.md").write_text(
            f"출처: # {TITLE} · ## {stn}역\n키워드: {stn}, {stn}역, {lines}, {kw_all}\n\n# {TITLE}\n\n" + "\n".join(body(stn)) + "\n",
            encoding="utf-8")
    print("역", len(names), "· 조각", len(names) + 1, "개 · 문서", NAME)


if __name__ == "__main__":
    main()
