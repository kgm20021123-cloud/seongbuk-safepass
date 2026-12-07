# 우이신설선 13역 첫차 · 막차(국가철도공단 철도 데이터 포털 「열차별 운행시각표」)를 챗봇 문서로 만든다
# 원본/ · 청킹전/ 에 전체 문서 하나, 청킹/ 에 문서정보 1개 + 역마다 1개.  같은 이름은 덮어쓴다
# 실행: py tools\우이신설선_문서_만들기.py   (키는 .env 의 KRIC_API_KEY — 화면에 찍지 않는다. 서버의 kric_times() 를 그대로 씀)
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
import _safepass as sp  # noqa: E402

KST = timezone(timedelta(hours=9))
DAY = datetime.now(KST)
NAME = f"철도데이터포털_우이신설선_첫차막차_{DAY:%Y_%m}"
TITLE = "우이신설선 첫차 · 막차 (국가철도공단 철도 데이터 포털)"
DOW = {"1": "평일", "2": "토요일", "3": "일요일 · 공휴일"}
DOC = ROOT / "docs" / "답변참고문서"


def main():
    sp.load_dotenv()
    if not sp.env("KRIC_API_KEY"):
        sys.exit(".env 에 KRIC_API_KEY 가 없습니다")
    kt = sp.kric_times()
    order = [n for ln in sp.KRIC_LINES if ln[2] == "우이신설" for n in ln[6].values()]   # 북한산우이 → 신설동
    st = {stn: kt[(stn, "우이신설")] for stn in order if (stn, "우이신설") in kt}
    if len(st) != len(order):
        sys.exit(f"우이신설선 역을 다 받지 못했습니다 ({len(st)}/{len(order)}) — 문서를 바꾸지 않음")

    src = (f"국가철도공단 철도 데이터 포털 「열차별 운행시각표」 (trainUseInfo/subwayTimetable, https://data.kric.go.kr, "
           f"{DAY:%Y-%m-%d} 받음, 이용허락범위 저작권표시)")
    info = [f"# {TITLE}", "", "## 문서정보",
            f"- 출처: {src}",
            "- 우이신설선(우이신설경전철) 13개 역: " + " · ".join(order) + ".",
            "- 방면은 두 가지다: 북한산우이 방면(북쪽 끝)과 신설동 방면(남쪽 끝). 끝 역에서는 한 방면만 있다.",
            "- 시각은 그날 받은 시간표다. 시간표는 바뀔 수 있으니 타기 전에 역 안내 · 승강장 표시를 확인한다.",
            "- 이 자료에는 막차가 어디까지 가는지가 없다. 자정이 지난 막차는 00:30 처럼 적었다.",
            "- 갈아타는 역: 성신여대입구(4호선) · 보문(6호선) · 신설동(1 · 2호선). 다른 노선 시각은 서울교통공사 첫차 · 막차 문서를 본다."]

    def body(stn):
        out = [f"## 우이신설선 {stn}역", f"- {DAY:%Y-%m-%d} 철도 데이터 포털 자료 기준. 바뀔 수 있으니 타기 전에 역 안내를 확인한다."]
        for dow, label in DOW.items():
            rows = st[stn].get(dow) or []
            if rows:
                out.append(f"- 우이신설선 {label}: " + " / ".join(f"{r['dir']} 방면 첫차 {r['first']}, 막차 {r['last']}" for r in rows))
        return out

    full = info + [""] + [x for s in order for x in body(s) + [""]]
    for sub in ("원본", "청킹전"):
        (DOC / sub / f"{NAME}.md").write_text("\n".join(full).rstrip() + "\n", encoding="utf-8")

    ck = DOC / "청킹"
    for old in ck.glob("철도데이터포털_우이신설선_첫차막차_*.md"):
        old.unlink()
    kw_all = "우이신설선, 우이신설경전철, Ui LRT, 牛耳新设线, 牛耳新設線, 첫차, 막차, first train, last train, 首班车, 末班车, 始発, 終電, chuyến tàu cuối"
    (ck / f"{NAME}_000_문서정보.md").write_text(
        f"출처: # {TITLE} · ## 문서정보\n키워드: {kw_all}\n\n" + "\n".join(info) + "\n", encoding="utf-8")
    for i, stn in enumerate(order, 1):
        (ck / f"{NAME}_{i:03d}.md").write_text(
            f"출처: # {TITLE} · ## 우이신설선 {stn}역\n키워드: {stn}, {stn}역, {kw_all}\n\n# {TITLE}\n\n" + "\n".join(body(stn)) + "\n",
            encoding="utf-8")
    print("역", len(order), "· 조각", len(order) + 1, "개 · 문서", NAME)


if __name__ == "__main__":
    main()
