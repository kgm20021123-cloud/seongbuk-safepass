/**
 * 성북 세이프패스 — 숙소 등록 신청 백업 시트 (관리 담당이 설치)
 *
 * [설치 — 처음 한 번]
 * 1. 구글 시트를 새로 만든다 (이름 예: 세이프패스_숙소등록_백업)
 * 2. 메뉴 「확장 프로그램 → Apps Script」 → 원래 있던 글을 지우고 이 파일 내용을 통째로 붙여 넣기 → 저장
 * 3. 왼쪽 톱니바퀴 「프로젝트 설정」 → 맨 아래 「스크립트 속성 추가」
 *      속성: SHEET_SECRET   값: .env 의 SHEET_SECRET 과 같은 긴 글자
 * 4. 오른쪽 위 「배포 → 새 배포」 → 톱니바퀴에서 「웹 앱」
 *      다음 사용자로 실행: 나 / 액세스 권한이 있는 사용자: 모든 사용자 → 배포 → 권한 허용
 * 5. 나온 「웹 앱 URL」(…/exec 로 끝남)을 .env 의 SHEET_WEBHOOK_URL 에 넣는다
 *    코드를 고치면 「배포 관리 → 수정 → 새 버전」으로 다시 배포해야 반영된다 (주소는 그대로)
 *
 * [서버가 보내는 것] POST, 본문 JSON
 *   { "secret": "...", "event": "submit" | "decide", "app": { id, status, submittedAt, decidedAt, keyKind, code, stay: {...} } }
 * [돌려주는 것] { "ok": true } 또는 { "ok": false, "reason": "..." }
 *   비밀값은 코드에 적지 않는다 — 스크립트 속성에만 둔다
 */
var HEAD = ['받은 시각', '사건', '신청 id', '상태', '숙소 이름(ko)', '숙소 이름(en)', '유형', '주소(ko)',
            '체크인', '체크아웃', '대표 전화', '대표 이메일', '편의시설', '키 종류', '숙소 코드', '신청 시각', '결정 시각', '샘플', '전체 JSON'];

function doPost(e) {
  var body;
  try { body = JSON.parse(e.postData.contents); } catch (err) { return out_({ ok: false, reason: 'JSON 형식이 아님' }); }
  var secret = PropertiesService.getScriptProperties().getProperty('SHEET_SECRET') || '';
  if (!secret || body.secret !== secret) return out_({ ok: false, reason: '비밀값이 맞지 않음' });

  var app = body.app || {}, s = app.stay || {}, name = s.name || {};
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  if (sheet.getLastRow() === 0) { sheet.appendRow(HEAD); sheet.setFrozenRows(1); }
  var lock = LockService.getScriptLock(); lock.waitLock(10000);
  try {
    sheet.appendRow([
      Utilities.formatDate(new Date(), 'Asia/Seoul', 'yyyy-MM-dd HH:mm:ss'),
      String(body.event || ''), String(app.id || ''), String(app.status || ''),
      String(name.ko || ''), String(name.en || ''), String(s.kind || ''), String(s.addrKo || ''),
      String(s.checkIn || ''), String(s.checkOut || ''), String(s.tel || ''), String(s.email || ''),
      (s.amen || []).join(', '), String(app.keyKind || ''), String(app.code || ''),
      String(app.submittedAt || ''), String(app.decidedAt || ''), s.sample ? '샘플' : '',
      JSON.stringify(app).slice(0, 45000)
    ].map(safe_));
  } finally { lock.releaseLock(); }
  return out_({ ok: true });
}

// 시트가 = + - @ 로 시작하는 글을 수식으로 읽지 않게
function safe_(v) { return (typeof v === 'string' && /^[=+\-@]/.test(v)) ? "'" + v : v; }
function out_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
