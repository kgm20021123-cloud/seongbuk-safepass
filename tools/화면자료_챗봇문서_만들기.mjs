// 화면(public/index.html)에만 있던 자료를 챗봇 문서로 옮긴다 (2026-12-05, 챗봇이 「자료에 없어요」라고 하던 것)
//  ① 관광지: SPOTS 중 성북구청 문화관광 누리집(src gut) · 국립공원공단(src np) 장소 — 출처가 분명한 것만 (ex 는 출처가 섞여 뺌, gu 9곳은 「성북구 관광지 운영 안내」에 이미 있음)
//  ② 구청이 고른 가게: GOOD (착한가격업소 · 성북동 인증가게, 음식점 · 카페만)
//  ③ 무료 해설 도보탐방(TGUIDE.ko) · 구청 관광지도 · VR 링크(TSBL.ko)
// 원본 · 청킹전 · 청킹 에 같은 이름으로 덮어쓴다. 다시 만들기: node tools\화면자료_챗봇문서_만들기.mjs
import fs from "fs";
import path from "path";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), "..");
const H = fs.readFileSync(path.join(ROOT, "public/index.html"), "utf8");
const D = path.join(ROOT, "docs/답변참고문서");
const TODAY = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);

const grab = (start, end, ret, pre = "") => { const a = H.indexOf(start), b = H.indexOf(end, a) + end.length; if (a < 0 || b < end.length) throw new Error(start); return new Function(pre + H.slice(a, b) + ";return " + ret)(); };
const SPOTS = grab("const SBEN", "\n];", "SPOTS");
const GOOD = grab("const GOOD=[", "];", "GOOD");
const TGUIDE = grab("const TGUIDE=", "\"]]}};", "TGUIDE");
const TSBL = grab("const TSBL=", "\"}};", "TSBL");

const DAYN = "일월화수목금토", ORDER = [1, 2, 3, 4, 5, 6, 0];
function hoursText(p) {
  if (!p.hrs) return "운영 시간: 누리집에 적혀 있지 않음 (가기 전에 확인)";
  if (typeof p.hrs === "string") return "운영 시간: 국립공원 입산 시간 지정제 (계절마다 다름, 국립공원공단 누리집 확인)";
  if (ORDER.every(d => p.hrs[d] && p.hrs[d].join("~") === "00:00~24:00")) return "운영 시간: 늘 열려 있음 (24시간, 바깥 공간)";
  const groups = [];
  for (const d of ORDER) {
    const h = p.hrs[d], k = h ? h.join("~") : "";
    const g = groups[groups.length - 1];
    if (g && g.k === k) g.days.push(d); else groups.push({ k, days: [d] });
  }
  const span = ds => ds.length > 2 ? DAYN[ds[0]] + "~" + DAYN[ds[ds.length - 1]] : ds.map(d => DAYN[d]).join(" · ");
  const open = groups.filter(g => g.k).map(g => `${span(g.days)} ${g.k}`).join(", ");
  const off = groups.filter(g => !g.k).flatMap(g => g.days);
  let t = "운영 시간: " + open;
  if (off.length) t += p.closedExplicit ? ` · 쉬는 날: ${off.map(d => DAYN[d]).join(" · ")}요일` : ` · ${off.map(d => DAYN[d]).join(" · ")}요일은 누리집에 적혀 있지 않음`;
  if (p.closedMonths) t += ` · ${p.closedMonths.join(" · ")}월은 문을 닫음`;
  return t;
}
const TAG = { tomb: "왕릉", wall: "한양도성", house: "옛집 · 한옥", museum: "박물관 · 미술관 · 전시" };
const srcOf = p => p.src === "gut" ? `성북구청 문화관광 누리집 (https://www.sb.go.kr/tour/contents.do?key=${p.key})` : `국립공원공단 (${p.srcUrl})`;

// ---------- ① 관광지 ----------
const spots = SPOTS.filter(p => p.src === "gut" || p.src === "np");
const spotSec = p => {
  const L = [`## ${p.ko} (${p.n.en})`];
  if (p.addr) L.push(`- 주소: ${p.addr}`);
  if (p.tel) L.push(`- 전화: ${p.tel}`);
  L.push(`- ${hoursText(p)}`);
  L.push(`- 실내 · 실외: ${p.indoor ? "실내" : "실외"}`);
  if (p.tag && TAG[p.tag]) L.push(`- 종류: ${TAG[p.tag]}`);
  L.push(`- 소개: ${p.d.ko}`);
  if (p.why && p.why.ko && p.why.ko !== p.d.ko) L.push(`- 볼거리: ${p.why.ko}`);
  L.push(`- 출처: ${srcOf(p)}`);
  return L.join("\n");
};
const spotTitle = "성북구 가 볼 만한 곳 (성북구청 문화관광 누리집)";
const spotInfo = `## 문서정보
- 출처: 성북구청 문화관광 누리집 (https://www.sb.go.kr/tour/) 의 관광지 · 문화시설 소개, 북한산 정릉 입구는 국립공원공단 누리집. ${TODAY} 세이프패스 화면 자료에서 옮김
- 장소마다 누리집에 적힌 사실(주소 · 전화 · 운영 시간 · 요금)만 우리 말로 정리했다 (문장 복사 아님)
- 운영 시간 · 요금은 바뀔 수 있으니 가기 전에 그 장소의 누리집이나 전화로 확인한다
- 이 문서에 없는 곳: 의릉 · 정릉 · 숙정문 · 혜화문 · 심우장 · 이태준 가옥 · 최순우 옛집 · 한양도성 성북동 구간 · 길상사 (「성북구 관광지 운영 안내」 문서에 있음)`;
const spotDoc = `# ${spotTitle}\n\n${spotInfo}\n\n${spots.map(spotSec).join("\n\n")}\n`;

// ---------- ② 구청이 고른 가게 ----------
const KIND = { meat: "고기", noodle: "국수 · 면", kor: "한식", bake: "빵 · 과자", snack: "분식", chn: "중식", cutlet: "돈가스", cafe: "카페", jpn: "일식" };
const GRP = { price: "착한가격업소", cert: "성북동 인증가게" };
const goodSec = g => [`## ${g.ko}`, `- 구분: ${GRP[g.g]}`, `- 종류: ${KIND[g.k] || g.k}`, `- 주소: ${g.addr}`, g.tel ? `- 전화: ${g.tel}` : "", g.m ? `- 대표 메뉴 · 값 (누리집에 적힌 그대로): ${g.m}` : ""].filter(Boolean).join("\n");
const goodTitle = "성북구청이 고른 가게 (착한가격업소 · 성북동 인증가게)";
const goodInfo = `## 문서정보
- 출처: 성북구청 문화관광 누리집 「착한가격업소」 (https://www.sb.go.kr/tour/contents.do?key=74) · 「성북동 인증가게」 (https://www.sb.go.kr/tour/contents.do?key=72). ${TODAY} 세이프패스 화면 자료에서 옮김
- 음식점 · 카페만 골랐다 (착한가격업소 ${GOOD.filter(g => g.g === "price").length}곳 · 성북동 인증가게 ${GOOD.filter(g => g.g === "cert").length}곳)
- 착한가격업소: 값이 싼 가게로 구청이 지정한 곳. 성북동 인증가게: 성북동의 가게로 구청이 인증한 곳
- 메뉴 이름 · 값은 누리집에 적힌 그대로(한국어)이며 지금과 다를 수 있다. 영업 여부는 가기 전에 확인한다`;
const goodDoc = `# ${goodTitle}\n\n${goodInfo}\n\n${GOOD.map(goodSec).join("\n\n")}\n`;

// ---------- ③ 도보탐방 · 관광지도 ----------
const g = TGUIDE.ko, t = TSBL.ko;
const walkTitle = "성북구 무료 해설 도보탐방 · 관광지도";
const walkDoc = `# ${walkTitle}

## 문서정보
- 출처: 성북구청 문화관광 누리집 「성북도보탐방」 (https://www.sb.go.kr/tour/contents.do?key=76) · 「관광지도」 (https://www.sb.go.kr/tour/contents.do?key=79) · 「성북동 테마여행 VR」 (https://www.sb.go.kr/site/tour/sb_vr/index.html). ${TODAY} 세이프패스 화면 자료에서 옮김

## 무료 해설 도보탐방
- ${g.d}
- 기간 · 요일 · 시간: ${g.when}
- 인원 · 신청 · 문의: ${g.how}
${g.c.map(([n, meet, time]) => `- ${n}: ${time} · ${meet}`).join("\n")}
- 운영하지 않는 달(7~8월, 12~3월)에는 신청할 수 없다

## 관광지도 · VR
- ${t.map}: https://www.sb.go.kr/tour/contents.do?key=79 (한국어 PDF)
- ${t.vr}: https://www.sb.go.kr/site/tour/sb_vr/index.html
`;

// ---------- 쓰기 ----------
const KWBASE = { spot: "관광지, 가 볼 만한 곳, 볼거리, 박물관, 미술관, sightseeing, attraction, museum", good: "구청이 고른 가게, 맛집, 식당, 음식점, 카페, restaurant, cafe, 餐厅, レストラン, nhà hàng" };
function write(name, title, doc, parts) {
  for (const sub of ["원본", "청킹전"]) fs.writeFileSync(path.join(D, sub, name + ".md"), doc);
  const ck = path.join(D, "청킹");
  for (const f of fs.readdirSync(ck)) if (f.startsWith(name + "_")) fs.unlinkSync(path.join(ck, f));
  parts.forEach(([head, kw, body], i) => {
    const safe = head.replace(/[\\/:*?"<>|()]/g, "").replace(/\s+/g, "").slice(0, 40);
    fs.writeFileSync(path.join(ck, `${name}_${String(i + 1).padStart(2, "0")}_${safe}.md`), `출처: # ${title} · ## ${head}\n키워드: ${kw}\n\n# ${title}\n\n${body}\n`);
  });
  console.log(name, "조각", parts.length);
}
const first = s => s.split("\n")[0].replace(/^## /, "");
write("성북구청_문화관광누리집_가볼만한곳_2026_12", spotTitle, spotDoc,
  [["문서정보", KWBASE.spot + ", 성북구청 문화관광 누리집", spotInfo],
   ...spots.map(p => [first(spotSec(p)), [p.ko, p.n.en, p.n.zh, p.n.ja, TAG[p.tag] || "", p.indoor ? "실내, indoor" : "실외, outdoor", "운영 시간, 입장료, 관람료, 요금, 주소, opening hours, admission", KWBASE.spot].filter(Boolean).join(", "), spotSec(p)])]);
write("성북구청_구청이고른가게_2026_12", goodTitle, goodDoc,
  [["문서정보", "착한가격업소, 성북동 인증가게, " + KWBASE.good, goodInfo],
   // 「착한가격업소 알려줘」처럼 목록을 묻는 질문용: 묶음마다 이름 · 종류 · 주소 한 줄씩
   ...Object.entries(GRP).map(([k, n]) => [`${n} 목록`, `${n} 목록, 전체, 어디, 모두, list, all, ${KWBASE.good}`,
     `## ${n} 목록\n` + GOOD.filter(x => x.g === k).map(x => `- ${x.ko} (${KIND[x.k] || x.k}) · ${x.addr.replace(/^서울(특별시)? 성북구 /, "")}`).join("\n")]),
   ...GOOD.map(x => [x.ko, [x.ko, KIND[x.k] || "", x.m ? x.m.replace(/[\d,()원g]+/g, " ").trim() : "", KWBASE.good].filter(Boolean).join(", "), goodSec(x)])]);
write("성북구청_무료해설도보탐방_관광지도_2026_12", walkTitle, walkDoc,
  [["무료 해설 도보탐방", "도보탐방, 해설, 무료 투어, 가이드 투어, 걷기, 산책, walking tour, guided tour, free tour, 徒步游, 讲解, ガイドツアー, 街歩き, tour đi bộ, 성북동, 정릉, 석관동, 한양도성", walkDoc.split("## 무료 해설 도보탐방")[1].split("## 관광지도")[0].replace(/^/, "## 무료 해설 도보탐방")],
   ["관광지도 · VR", "관광지도, 지도, PDF, 성북100경, VR, 360, tourist map, map, 观光地图, 観光マップ, bản đồ du lịch", "## 관광지도 · VR" + walkDoc.split("## 관광지도 · VR")[1]]]);
