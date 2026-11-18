# 팀원 B 작업지시서 — 숙소 등록 신청 + 관리자 승인 (2026-11-18)

> **2026-11-18 재설계로 아래 내용 중 일부가 바뀌었다 — 지금 기준은 `api/_register.py` 맨 위 주석과 CLAUDE.md 「숙소 등록」.**
> - 키: 일회용이 아니라 **숙소마다 1개**, 그 숙소의 등록 · 수정에 계속 쓴다. `issue_key` 는 `memo`(숙소 이름) 하나씩, 「키 다시 발급」(`reissue_key`)이 있다. `check_key` · `demo_keys` 는 없어지고 `open` · `demo_key` 로 바뀌었다
> - 승인: JSON 을 붙여 넣고 push 하지 않는다. 승인하면 Upstash `sp:stay:<코드>` 에 바로 저장되고 `/api/stay` 가 거기서 읽는다
> - 사진: `photo` action → 서버가 줄이고 EXIF 를 지워 Vercel Blob(`BLOB_READ_WRITE_TOKEN`)에. Pillow 사용(`requirements.txt`)
> - 숙소 정보 모양: 아래 4절 칸은 그대로 두고 `photos` · `room` · `high` · `quiet` · `noSmoke` · `safe` · `intro` 를 더했다
> - 위치: admin.html 이 카카오 주소 검색으로 채우고 지도 핀으로 확인한다

> 이 파일을 통째로 Claude 에게 주고 「이 지시서대로 작업해 줘」라고 하면 된다.
> 모르는 점은 추측하지 말고 작업을 멈춘 뒤 관리 담당에게 묻는다.

## 0. 서비스 한 줄

성북 세이프패스 — 성북구 숙소에 묵는 외국인 단기 관광객이 숙소 QR 로 여는 4개 언어(en·zh·ja·ko) 생활·안전 안내 웹앱.
배포: https://seongbuk-safepass.vercel.app · 저장소: github.com/kgm20021123-cloud/seongbuk-safepass

## 1. 전체 흐름 (이번에 정한 것)

```
관공서(관리자) ─ 일회용 활성화 키 발급 ─▶ 숙박업자
숙박업자: 키 입력 → 숙박앱 소개글 붙여넣기 → AI 가 칸을 채움 → 미리보기에서 고침 → 신청
          └ 신청 내용은 Upstash(무료 저장소)에 저장 + 구글 시트에 백업
관리자: 관리자 키 입력 → 신청 목록 → 승인/반려
          └ 승인하면 「숙소 6자리 코드 + 붙여 넣을 JSON + QR」이 나온다
          └ 관리자가 그 JSON 을 저장소 파일에 넣고 직접 push → Vercel 자동 배포 → QR 이 열린다
```

- 서버는 깃허브에 직접 쓰지 않는다(토큰을 두지 않는다). 반영은 늘 관리자가 손으로 한다.
- 지금은 **시연판**이다. 나중에 정식 저장소(DB)로 바꾸기 쉽게, 저장하는 코드는 함수 몇 개로 따로 모아 둔다(5절).

## 2. 시작 준비

1. 저장소를 새 폴더에 받는다(clone). **push 는 하지 않는다** — 깃허브에 올리는 것은 관리 담당 노트북에서만 한다.
2. 시험용 Upstash Redis 를 무료로 하나 만든다(upstash.com). 구글 시트는 **관리 담당이 이미 만들어** `SHEET_WEBHOOK_URL` · `SHEET_SECRET` 값을 `.env` 로 준다 — 시트는 만들지 않는다.
3. 폴더 맨 위 `.env` 에 아래 **이름**으로 값을 넣는다. 키 값은 화면에 출력하거나 코드·문서에 적지 않는다(`.env` 는 이미 `.gitignore` 에 있다).

| 이름 | 무엇 |
|---|---|
| `UPSTASH_REDIS_REST_URL` | Upstash REST 주소 |
| `UPSTASH_REDIS_REST_TOKEN` | Upstash REST 토큰 |
| `SHEET_WEBHOOK_URL` | 구글 시트 Apps Script 웹 앱 주소 (관리 담당이 준다) |
| `SHEET_SECRET` | 구글 시트 스크립트가 확인할 비밀값 (관리 담당이 준다) |
| `ADMIN_KEY` | 관리자 키(시험용은 아무 긴 글자) |
| `DEMO_KEY` | 시연 패널 비밀값(시험용은 아무 긴 글자) |
| `GROQ_API_KEYS`, `GEMINI_API_KEYS` | 자동 배치용 AI 키(이미 있는 이름, 쉼표로 여러 개) |

4. 내 PC 실행: `py -3 tools\로컬서버.py` → http://localhost:5173

## 3. 손대도 되는 파일 / 안 되는 파일

**새로 만드는 파일 (이것만 제출한다)**

| 파일 | 내용 |
|---|---|
| `api/_register.py` | 등록·승인 서버 본체. `handle(body)` 함수 하나를 밖에 내놓는다 |
| `api/register.py` | Vercel 연결 파일. 아래 4절 모양 그대로 |
| `public/register.html` | 숙박업자 화면 (키 입력 → 붙여넣기 → 미리보기 → 신청) |
| `public/admin.html` | 관리자 화면 (관리자 키 → 목록 → 승인/반려 → JSON·QR) |

**고치지 않는 파일** — 고쳐야 할 것 같으면 고치지 말고 `변경안내.md` 에 「이 줄을 넣어 주세요」로 적는다.

- `public/index.html`, `public/sw.js`, `public/sp_data.json`
- `api/_safepass.py`, `api/_vercel.py`, `vercel.json`, `tools/` 안의 기존 파일
- `api/_walk_engine3.py` (다른 앱 엔진 복사본 — 절대 손대지 않음)
- `docs/` 안의 문서
- `tools/구글시트_AppsScript.gs` (관리 담당이 시트에 이미 설치함 — 시트로 보내는 모양은 이 파일 맨 위 주석을 따른다)

`api/_safepass.py` 의 함수는 **가져다 쓰기만** 한다: `env(name)`, `_ask_ai(prompt)` (Groq 키를 차례로 쓰고 막히면 Gemini 로 넘어간다. 결과는 JSON 문자열). QR 그림은 이미 있는 `public/qrcode.js` 를 쓴다.
외부 파이썬 라이브러리를 새로 설치하지 않는다 — Upstash·시트 호출은 표준 `urllib` 로 한다.

## 4. 약속 (다른 사람 작업과 맞물리는 부분 — 바꾸지 않는다)

### 서버가 POST 를 받는 방법 (관리 담당이 먼저 준비해 올린다)

- `api/_vercel.py` 의 `Base` 에 `do_POST` 가 생긴다: 요청 JSON 을 읽어 `api/_<NAME>.py` 의 `handle(body)` 를 부르고, 돌려준 `(상태코드, dict)` 를 JSON 으로 보낸다. 캐시하지 않는다(`no-store`).
- `tools/로컬서버.py` 도 같은 방식으로 `POST /api/<이름>` 을 받는다.
- 이 준비가 저장소에 아직 없으면: 내 PC 에서만 임시로 붙여 시험하고, **제출물에는 넣지 않는다**.

`api/register.py` 는 이것만 쓴다:

```python
# Vercel 서버 함수: /api/register  (실제 기능은 _register.py, 응답 틀은 _vercel.py)
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _vercel import Base  # noqa: E402


class handler(Base):
    NAME = "register"
```

### `POST /api/register` — `action` 으로 나눈다

키·비밀값은 **항상 요청 본문(JSON)** 으로 보낸다. 주소(URL)에 넣지 않는다.
실패는 `{ "ok": false, "reason": "..." }` (이용자에게 보여 줄 짧은 이유).

| action | 보내는 것 | 받는 것 | 누가 |
|---|---|---|---|
| `check_key` | `key` | `{ok, valid}` — 있고 아직 안 쓴 키인지 | 숙박업자 |
| `extract` | `key`, `text` (8,000자 이하) | `{ok, draft}` — 숙소 정보 모양(아래)으로 채운 초안 | 숙박업자 |
| `submit` | `key`, `stay` | `{ok, id}` — 키를 「사용함」으로 바꾸고 신청 저장 | 숙박업자 |
| `list` | `adminKey`, `status`(`pending`/`approved`/`rejected`, 없으면 전체) | `{ok, items}` | 관리자 |
| `decide` | `adminKey`, `id`, `decision`(`approve`/`reject`), 승인이면 `lat`, `lng` | 승인: `{ok, code, entry, url}` · 반려: `{ok}` | 관리자 |
| `issue_key` | `adminKey`, `n`(1~20) | `{ok, keys}` — 새 활성화 키 | 관리자 |
| `demo_keys` | `demoKey` | `{ok, keys}` — 아직 안 쓴 시연용 키 5개(모자라면 새로 만들어 채움) | 시연 패널 |

- `extract` 와 `submit` 은 **유효한 키가 있어야만** 동작한다(AI 호출을 아무나 못 쓰게).
- 키 사용은 한 번뿐: 두 사람이 같은 키로 동시에 신청해도 하나만 성공하게 한다(Upstash 의 원자적 명령 사용, 예: `SET ... NX` 로 「사용함」 표시를 먼저 차지한 쪽만 통과).
- 시연용 키는 `DEMO-` 로 시작한다. 시연용 키로 신청한 숙소는 `stay.sample = true` 로 저장한다.
- 활성화 키는 대문자+숫자 12자 이상 무작위(`secrets` 모듈)로 만든다. 시연용은 `DEMO-` 뒤에 같은 규칙.
- 시연 패널은 공개 화면(`index.html`)이라 `DEMO_KEY` 를 코드에 넣지 않는다. 패널에서 입력받아 요청 본문으로만 보내고 저장하지 않는다.
- 키 비교는 `hmac.compare_digest` 로 한다.
- 승인하면 숙소 코드 6자리를 만든다. 헷갈리는 글자(0·O·1·I·L)는 빼고 대문자+숫자로, 이미 쓴 코드와 겹치지 않게.
- `url` 은 `https://seongbuk-safepass.vercel.app/?stay=<코드>` 모양. QR 은 이 주소로 만든다.
- `entry` 는 관리자가 그대로 복사해 붙여 넣을 JSON 한 덩어리: `{"<코드>": { ...숙소 정보... , "lat": ..., "lng": ... }}`
  - 붙여 넣을 파일은 `public/stays_registered.json` (관리 담당이 만들고, `?stay=<코드>` 로 여는 일도 관리 담당이 `index.html` 에서 한다).

### 숙소 정보 모양 (팀원 A 챗봇도 같은 모양을 쓴다 — 이름을 바꾸지 않는다)

이번에 새로 정한 공통 모양이다. 지금 `index.html` 의 `STAYS`·`STAYX` 와는 이름·구조가 다르며, 화면에서 이 모양으로 만들어 보내는 일(`SP_CHAT_CONTEXT`)과 `stays_registered.json` 을 읽는 일은 관리 담당이 한다. `index.html` 을 보고 맞추려 하지 않는다.

```json
{
  "kind": "guesthouse | hanok | minbak | hotel",
  "name": {"en": "...", "zh": "...", "ja": "...", "ko": "..."},
  "addrKo": "...", "addrEn": "...",
  "checkIn": "15:00", "checkOut": "11:00",
  "tel": "...", "email": "...",
  "wifi": "...", "wifiPw": "...",
  "amen": ["wifi", "ac", "heat"],
  "rules": [{"en": "...", "zh": "...", "ja": "...", "ko": "..."}],
  "notes": {"en": "...", "zh": "...", "ja": "...", "ko": "..."},
  "sample": true
}
```

- `amen` 은 이 이름들 중에서만: `wifi ac heat wash kitchen fridge dryer towel bag bed tea yard bath`
- **연락처는 숙소 대표 전화·이메일만** 받는다. 업주 개인 이름·개인 휴대전화 칸은 만들지 않는다.

## 5. 저장 (나중에 DB 로 바꾸기 쉽게)

`_register.py` 안에 저장 함수를 따로 모은다. 나머지 코드는 이 함수만 부른다.

```
store_key_new(key)            store_key_take(key) -> bool   (한 번만 True)
store_key_valid(key) -> bool
store_app_save(app)           store_app_list(status)        store_app_get(id)
store_app_update(id, fields)  store_code_exists(code) -> bool
```

- 지금은 Upstash REST(`urllib`)로 구현한다. 나중에 Supabase 등으로 바꿀 때 이 함수들만 고치면 되게 한다.
- 신청(`app`) 한 건: `{id, status, submittedAt(한국 시간), stay, keyKind: "demo"|"real", code, decidedAt}`
- `submit` 이 성공하면 같은 내용을 `SHEET_WEBHOOK_URL` 로 보낸다(구글 시트 백업). **시트 전송이 실패해도 신청은 성공**으로 처리하고, 실패 사실만 서버 로그에 남긴다. 승인·반려 결과도 시트에 한 줄 더 보낸다.
- `SHEET_WEBHOOK_URL` 이 비어 있으면 시트 전송을 건너뛴다.
- Apps Script 웹 앱은 주소만 알면 누구나 쓸 수 있으므로, 요청 본문에 `SHEET_SECRET` 을 함께 보내고 스크립트가 맞을 때만 저장한다.
- 시트로 보내는 본문(바꾸지 않는다): `{"secret": SHEET_SECRET, "event": "submit" 또는 "decide", "app": 신청 한 건}` — POST, `Content-Type: application/json`. 응답 `{ok: true}` 면 성공. 구글이 302 로 다른 주소로 넘기므로 넘어간 곳의 응답을 읽는다(`urllib` 기본 동작으로 된다).

## 6. 자동 배치 (`extract`)

- 숙박업자가 숙박앱 소개글·정리한 메모를 **글로 붙여 넣으면**, AI 가 4절 「숙소 정보 모양」 칸을 채운다. (파일·사진 올리기는 이번에 하지 않는다)
- **글에 없는 내용은 빈칸**으로 둔다. AI 가 지어내지 않게 지시문에 분명히 적는다. 빈칸은 미리보기에서 숙박업자가 채운다.
- 이름·규칙·안내(`name`, `rules`, `notes`)는 4개 언어로 채운다. 원문에 있는 언어는 그대로 두고 나머지만 번역한다.
- 미리보기 화면: 모든 칸을 고칠 수 있고, 투숙객 화면에서 어떻게 보일지 간단히 보여 준다. 「이상 없음 → 신청」을 눌러야 저장된다.
- 숙박앱 글을 통째로 저장하지 않는다(그 회사 이용약관 문제). 저장하는 것은 칸에 담긴 정보뿐이다. 화면에 「본인이 작성한 숙소 정보만 올려 주세요」를 적는다.

## 7. 화면 규칙 (디자인)

- `register.html` 은 숙박업자(한국인)용이라 **한국어 + 영어** 두 개로 충분하다. `admin.html` 은 한국어만.
- 색: 바탕 `#F1F2EC`, 면 `#FBFBF8`, 글자 `#1F2B36`, 보조 글자 `#56677A`, 구분선 `#E6E4DC`, 포인트 청자 `#2F6B5C`, 경고 호박색 `#8A5A00`. **빨간색은 쓰지 않는다**(SOS 전용).
- 글꼴: 제목 Gowun Dodum(굵기 400), 본문 IBM Plex Sans KR. 구글 글꼴 주소는 `index.html` 의 `<link>` 와 같은 것을 쓴다.
- 이모지 대신 선 아이콘(인라인 SVG, `currentColor`). 외부 아이콘·이미지를 내려받지 않는다.
- 정부 누리집처럼 보이지 않게(관청식 파란 머리줄·정부 표식 없음).
- 휴대전화 **360px** 에서 가로 넘침 없음. 긴 와이파이 이름은 `overflow-wrap: anywhere`.
- 키보드 초점 테두리는 보이게, 입력 칸마다 이름표(`<label>`).
- `localStorage` 를 쓰면 반드시 try/catch. **관리자 키는 저장하지 않는다**(페이지를 닫으면 다시 입력).
- 시연용으로 넣은 정보는 화면에 「샘플」로 표시한다.

## 8. 성공 기준

- [ ] 관리자: `issue_key` 로 키 3개 발급
- [ ] 숙박업자: 그 키로 소개글(직접 쓴 예시 글) 붙여넣기 → 초안이 채워지고, 글에 없던 칸은 비어 있음
- [ ] 미리보기에서 고치고 신청 → 목록에 `pending` 으로 보이고, 시트 전송 응답이 `{ok: true}` (시트 화면은 관리 담당이 확인)
- [ ] 같은 키로 다시 신청 → 「이미 사용한 키」
- [ ] `SHEET_WEBHOOK_URL` 을 일부러 틀리게 해도 신청은 성공
- [ ] 관리자 승인(좌표 입력) → 6자리 코드, 붙여 넣을 JSON, QR 이 나옴
- [ ] 반려 → 목록에서 `rejected`
- [ ] 관리자 키가 틀리면 목록이 보이지 않음
- [ ] `demo_keys` 가 `DEMO-` 키 5개를 돌려주고, 그 키로 낸 신청은 `sample: true`
- [ ] 두 화면 모두 360px 가로 넘침 없음

## 9. 제출

`제출_B_숙소등록` 폴더 하나를 압축해서 관리 담당에게 보낸다.

```
제출_B_숙소등록/
  api/_register.py
  api/register.py
  public/register.html
  public/admin.html
  변경안내.md
```

**만들기 · 시험이 끝나면 Claude 가 직접 한다**
1. 작업 폴더 맨 위에 위 모양의 제출 폴더를 만들고, 만든 파일을 **복사**해 넣는다(원래 자리의 파일은 그대로 둔다).
2. `변경안내.md` 를 아래 항목대로 쓴다.
3. 제출 폴더 안에 `.env` · 키 값 · `__pycache__` 가 없는지 확인한다.
4. PowerShell `Compress-Archive` 로 같은 이름의 `.zip` 을 만든다.
5. zip 위치를 알려 준다. 보내는 것은 사람이 한다.

**사람이 해야 하는 것** — 이때는 Claude 가 멈추고 무엇을 할지 알려 준다
- 권한 질문(파일 고치기 · 명령 실행) 허용
- `.env` 에 키 넣기(Claude 는 키 값을 입력하지 않는다)
- 파이썬이 없으면 설치 허용
- Upstash 가입과 데이터베이스 만들기(계정은 사람이 직접 만든다)

`변경안내.md` 에 적을 것:
1. 무엇을 만들었는지 (한 단락)
2. 새 환경변수 **이름** 목록(값은 절대 적지 않는다)과 Vercel 에 넣는 순서
3. Upstash 준비 방법 — 처음 하는 사람이 따라 할 수 있게
4. `index.html` · `sw.js` · `vercel.json` 에 넣어야 할 줄이 있으면 정확히
5. 8절 성공 기준을 어떻게 확인했는지
6. 못 한 것 · 걱정되는 점
