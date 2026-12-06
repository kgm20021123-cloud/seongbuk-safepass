// 반나절 코스(서버 /api/course)가 쓰는 관광지 · 시연 숙소 좌표를 화면(public/index.html)에서 뽑아 api/_data/spots.json 에 쓴다 (2026-12-06)
// 화면의 SPOTS · STAYS(A · B · 구청) 나 vi.js 의 관광지 이름을 고치면 다시 돌린다:  node tools\관광지_서버자료_만들기.mjs
// --check : 파일을 쓰지 않고, 지금 spots.json 이 화면과 같은지만 본다 (배포_점검.py 가 부름, 다르면 끝 코드 1)
import fs from "fs";
import path from "path";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), "..");
const H = fs.readFileSync(path.join(ROOT, "public/index.html"), "utf8");
const OUT = path.join(ROOT, "api/_data/spots.json");

const grab = (start, end, ret, pre = "") => { const a = H.indexOf(start), b = H.indexOf(end, a) + end.length; if (a < 0 || b < end.length) throw new Error(start); return new Function(pre + H.slice(a, b) + ";return " + ret)(); };
const GU = grab("const GU =", ";", "GU");
const STAYS = grab("const STAYS = {", "\n};", "STAYS", `const GU=${JSON.stringify(GU)};`);
const SPOTS = grab("const SBEN", "\n];", "SPOTS");
// 베트남어 이름: 화면처럼 vi.js 의 「영어 → 베트남어」 짝(VI), 짝이 없으면 영어 그대로
const VJ = fs.readFileSync(path.join(ROOT, "public/vi.js"), "utf8");
const VI = new Function(VJ.slice(VJ.indexOf("const VI={"), VJ.indexOf("\n};", VJ.indexOf("const VI={")) + 3) + ";return VI")();

// 코스에 쓰는 칸만 (설명 d · 주소 · 출처 링크는 빼고, 볼거리 why 는 AI 가 이유를 쓸 때 근거로 넘김)
const spots = SPOTS.filter(s => s.lat && !s.nc && !s.noc).map(s => ({
  ko: s.ko, n: { en: s.n.en, zh: s.n.zh, ja: s.n.ja, vi: VI[s.n.en] || s.n.en }, lat: s.lat, lng: s.lng, indoor: !!s.indoor,
  tag: s.tag || "", why: s.why || {}, hrs: s.hrs && typeof s.hrs === "object" ? s.hrs : (s.hrs || null),
  closedMonths: s.closedMonths || [], closedExplicit: !!s.closedExplicit,
}));
const stays = Object.fromEntries(Object.entries(STAYS).map(([k, v]) => [k, { lat: v.lat, lng: v.lng }]));
const text = JSON.stringify({ note: "tools/관광지_서버자료_만들기.mjs 가 public/index.html 에서 만든 파일 — 손으로 고치지 않는다", stays, spots }, null, 1) + "\n";

if (process.argv.includes("--check")) {
  const now = fs.existsSync(OUT) ? fs.readFileSync(OUT, "utf8").replace(/\r\n/g, "\n") : "";
  if (now !== text) { console.log("api/_data/spots.json 이 화면(SPOTS)과 다릅니다 → node tools\\관광지_서버자료_만들기.mjs"); process.exit(1); }
  console.log("spots.json 같음");
} else {
  fs.writeFileSync(OUT, text);
  console.log(`→ api/_data/spots.json (관광지 ${spots.length}곳, 숙소 ${Object.keys(stays).join(" · ")})`);
}
