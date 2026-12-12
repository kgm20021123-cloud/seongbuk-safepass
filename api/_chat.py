# 세이프패스 챗봇 본체 — POST /api/chat 의 handle(body)
# 근거: docs/답변참고문서/청킹/ 의 조각 + 요청에 담긴 stay 뿐 (지시서 5절 답변 규칙 1~11)
import html
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import cached, site_api  # noqa: E402
from _ai import _ask_ai, HAIKU, SONNET  # noqa: E402


def _wx_data(q):   # 날씨 · 미세먼지는 날씨 집에 주소(/api/weather · /api/dust)로 물음 (2026-12-12 함수 나누기)
    return site_api("weather")


def _dust_data(q):
    return site_api("dust")

CHUNK_DIR = Path(__file__).resolve().parent / ".." / "docs" / "답변참고문서" / "청킹"
PERSONA_FILE = Path(__file__).resolve().parent / ".." / "docs" / "페르소나.md"   # 답의 근거가 아니다 (청킹 밖)
LANGS = ("en", "zh", "ja", "ko", "vi")
LANG_NAME = {"en": "English", "zh": "Simplified Chinese", "ja": "Japanese", "ko": "Korean", "vi": "Vietnamese"}
STAY_SRC = "숙소 등록 정보"
HANYANG_DOC = "서울시 한양도성 관심지점정보(영문)"
# 성북구 20개 행정동 (영어: 국어의 로마자 표기법 · 중국어: 간체 한자 · 일본어: 한자(가타카나 읽기) · 베트남어: 영어와 같은 로마자)
# 챗봇이 동 이름을 제멋대로 옮기지 않도록, 답 언어의 이 글자를 그대로 쓰게 한다
DONG_NAMES = {
    "성북동": ("Seongbuk-dong", "城北洞", "城北洞(ソンブクドン)"),
    "삼선동": ("Samseon-dong", "三仙洞", "三仙洞(サムソンドン)"),
    "동선동": ("Dongseon-dong", "东仙洞", "東仙洞(トンソンドン)"),
    "돈암1동": ("Donam 1-dong", "敦岩第1洞", "敦岩第1洞(トナムチェイルドン)"),
    "돈암2동": ("Donam 2-dong", "敦岩第2洞", "敦岩第2洞(トナムチェイドン)"),
    "안암동": ("Anam-dong", "安岩洞", "安岩洞(アナムドン)"),
    "보문동": ("Bomun-dong", "普门洞", "普門洞(ポムンドン)"),
    "정릉1동": ("Jeongneung 1-dong", "贞陵第1洞", "貞陵第1洞(チョンヌンチェイルドン)"),
    "정릉2동": ("Jeongneung 2-dong", "贞陵第2洞", "貞陵第2洞(チョンヌンチェイドン)"),
    "정릉3동": ("Jeongneung 3-dong", "贞陵第3洞", "貞陵第3洞(チョンヌンチェサムドン)"),
    "정릉4동": ("Jeongneung 4-dong", "贞陵第4洞", "貞陵第4洞(チョンヌンチェサドン)"),
    "길음1동": ("Gireum 1-dong", "吉音第1洞", "吉音第1洞(キルムチェイルドン)"),
    "길음2동": ("Gireum 2-dong", "吉音第2洞", "吉音第2洞(キルムチェイドン)"),
    "종암동": ("Jongam-dong", "钟岩洞", "鍾岩洞(チョンアムドン)"),
    "월곡1동": ("Wolgok 1-dong", "月谷第1洞", "月谷第1洞(ウォルゴクチェイルドン)"),
    "월곡2동": ("Wolgok 2-dong", "月谷第2洞", "月谷第2洞(ウォルゴクチェイドン)"),
    "장위1동": ("Jangwi 1-dong", "长位第1洞", "長位第1洞(チャンウィチェイルドン)"),
    "장위2동": ("Jangwi 2-dong", "长位第2洞", "長位第2洞(チャンウィチェイドン)"),
    "장위3동": ("Jangwi 3-dong", "长位第3洞", "長位第3洞(チャンウィチェサムドン)"),
    "석관동": ("Seokgwan-dong", "石串洞", "石串洞(ソックァンドン)"),
}


def dong_key(name):
    """'돈암제1동' · '돈암 1동' · '서울 성북구 삼선동' → 표의 이름. 표에 없으면 '' """
    if not isinstance(name, str):
        return ""
    k = re.sub(r"\s+", "", name)[-12:]
    k = re.sub(r"제(\d)동$", r"\1동", k)
    for d in DONG_NAMES:
        if k.endswith(d):
            return d
    return ""


def dong_label(key, lang):
    if key not in DONG_NAMES:
        return ""
    return key if lang == "ko" else DONG_NAMES[key][("en", "zh", "ja").index("en" if lang == "vi" else lang)]


# 한국어 질문은 첫 검색의 최고 점수가 이보다 낮을 때만 비슷한 말을 더하는 AI 를 부른다.
# 키워드 줄에서 드문 낱말이 하나 맞으면 약 60점, 본문에만 맞으면 2점 아래 (724조각 기준으로 재 봄)
EXPAND_MIN = 55
CTX_MAX = 6000      # AI 에게 주는 조각 글자 수 합계
CHUNK_MAX = 2500    # 조각 하나에서 쓰는 글자 수

# ---------- 고정 문장 (AI 가 바꾸지 못한다) ----------
EMERGENCY = {
    "en": "Emergency numbers: 119 (fire · ambulance), 112 (police), 1330 (tourist interpretation, 24 h). Calls are free and interpreters are available.",
    "zh": "紧急电话：119（火灾·急救），112（警察），1330（旅游翻译，24小时）。免费拨打，可提供翻译。",
    "ja": "緊急電話：119（火災・救急）、112（警察）、1330（観光通訳、24時間）。無料で、通訳を利用できます。",
    "ko": "긴급 전화: 119(화재·구급), 112(경찰), 1330(관광 통역, 24시간). 무료이며 통역을 받을 수 있습니다.",
    "vi": "Số khẩn cấp: 119 (cứu hỏa · cấp cứu), 112 (cảnh sát), 1330 (phiên dịch du lịch, 24 giờ). Gọi miễn phí và có phiên dịch.",
}
# 날씨 · 미세먼지 질문 (2026-12-05): 서버가 받은 기상청 · 에어코리아 값으로 만든 고정 문장. AI 는 숫자를 말하지 않는다
WX = {
    "en": {"now": "Now in Seongbuk-gu: {c}, {t}°C.", "next": "Next {n} hours: {lo}–{hi}°C, {r}.", "dry": "no rain or snow expected",
           "till": "{k} until about {h}:00", "all": "{k} through the period", "wet": "{k} from {h}:00", "dust": "Fine dust (PM10): {g} (PM10 {a} · PM2.5 {b} µg/m³, measured {h}:00).",
           "wxFail": "I couldn't get the weather forecast right now (KMA).", "dustFail": "I couldn't get fine dust data right now (AirKorea).",
           "src": "Source: KMA short-term forecast · AirKorea Seongbuk-gu station",
           "sky": {1: "clear", 3: "mostly cloudy", 4: "cloudy"}, "pty": {1: "rain", 2: "rain/snow", 3: "snow", 4: "showers"},
           "grade": ["good", "moderate", "bad", "very bad"]},
    "zh": {"now": "城北区现在：{c}，{t}°C。", "next": "接下来{n}小时：{lo}–{hi}°C，{r}。", "dry": "预计无雨雪",
           "till": "{k}到{h}点左右", "all": "{k}持续", "wet": "{h}点起有{k}", "dust": "细颗粒物（PM10）：{g}（PM10 {a} · PM2.5 {b} µg/m³，{h}点测量）。",
           "wxFail": "现在无法获取天气预报（气象厅）。", "dustFail": "现在无法获取细颗粒物数据（AirKorea）。",
           "src": "出处：气象厅短期预报 · AirKorea 城北区测量站",
           "sky": {1: "晴", 3: "多云", 4: "阴"}, "pty": {1: "雨", 2: "雨夹雪", 3: "雪", 4: "阵雨"},
           "grade": ["良好", "一般", "差", "很差"]},
    "ja": {"now": "城北区の今：{c}、{t}°C。", "next": "この先{n}時間：{lo}〜{hi}°C、{r}。", "dry": "雨や雪の予報はありません",
           "till": "{h}時ごろまで{k}", "all": "ずっと{k}", "wet": "{h}時から{k}", "dust": "微細粉じん（PM10）：{g}（PM10 {a} ・ PM2.5 {b} µg/m³、{h}時の測定）。",
           "wxFail": "今は天気予報を取得できませんでした（気象庁）。", "dustFail": "今は微細粉じんのデータを取得できませんでした（エアコリア）。",
           "src": "出典：気象庁 短期予報 ・ エアコリア 城北区測定所",
           "sky": {1: "晴れ", 3: "くもりがち", 4: "くもり"}, "pty": {1: "雨", 2: "雨か雪", 3: "雪", 4: "にわか雨"},
           "grade": ["良い", "普通", "悪い", "とても悪い"]},
    "ko": {"now": "지금 성북구: {c}, {t}°C.", "next": "앞으로 {n}시간: {lo}~{hi}°C, {r}.", "dry": "비 · 눈 소식 없음",
           "till": "{h}시쯤까지 {k}", "all": "계속 {k}", "wet": "{h}시부터 {k}", "dust": "미세먼지(PM10): {g} (PM10 {a} · PM2.5 {b} µg/m³, {h}시 측정).",
           "wxFail": "지금 날씨 예보를 받지 못했어요 (기상청).", "dustFail": "지금 미세먼지 자료를 받지 못했어요 (에어코리아).",
           "src": "출처: 기상청 단기예보 · 에어코리아 성북구 측정소",
           "sky": {1: "맑음", 3: "구름 많음", 4: "흐림"}, "pty": {1: "비", 2: "비 또는 눈", 3: "눈", 4: "소나기"},
           "grade": ["좋음", "보통", "나쁨", "매우 나쁨"]},
    "vi": {"now": "Seongbuk-gu bây giờ: {c}, {t}°C.", "next": "{n} giờ tới: {lo}–{hi}°C, {r}.", "dry": "không có mưa hay tuyết",
           "till": "{k} đến khoảng {h}:00", "all": "{k} suốt thời gian này", "wet": "{k} từ {h}:00", "dust": "Bụi mịn (PM10): {g} (PM10 {a} · PM2.5 {b} µg/m³, đo lúc {h}:00).",
           "wxFail": "Hiện không lấy được dự báo thời tiết (KMA).", "dustFail": "Hiện không lấy được dữ liệu bụi mịn (AirKorea).",
           "src": "Nguồn: Dự báo ngắn hạn KMA · Trạm đo Seongbuk-gu của AirKorea",
           "sky": {1: "trời quang", 3: "nhiều mây", 4: "u ám"}, "pty": {1: "mưa", 2: "mưa hoặc tuyết", 3: "tuyết", 4: "mưa rào"},
           "grade": ["tốt", "trung bình", "xấu", "rất xấu"]},
}


def weather_text(lang):
    L, out = WX[lang], []
    try:
        w = _wx_data({})
    except Exception:
        w = {}
    if w.get("ok") and w.get("hours"):
        hs, h0 = w["hours"], w["hours"][0]
        c = L["pty"].get(h0["pty"]) or L["sky"].get(h0["sky"], L["sky"][1])
        t = lambda v: f"{v:g}"
        kind = lambda x: L["pty"].get(x["pty"], L["pty"][1])
        if h0["pty"]:   # 지금 비 · 눈이면 언제 그치는지
            dry = next((x for x in hs[1:] if not x["pty"]), None)
            r = L["till"].format(k=kind(h0), h=dry["h"]) if dry else L["all"].format(k=kind(h0))
        else:
            wet = next((x for x in hs[1:] if x["pty"]), None)
            r = L["wet"].format(k=kind(wet), h=wet["h"]) if wet else L["dry"]
        out.append(L["now"].format(c=c, t=t(h0["tmp"])))
        out.append(L["next"].format(n=len(hs), lo=t(min(x["tmp"] for x in hs)), hi=t(max(x["tmp"] for x in hs)), r=r))
    else:
        out.append(L["wxFail"])
    try:
        d = _dust_data({})
    except Exception:
        d = {}
    if d.get("ok") and d.get("latest"):
        a, b = d["latest"]["pm10"], d["latest"]["pm25"]
        g10 = 1 if a <= 30 else 2 if a <= 80 else 3 if a <= 150 else 4   # 화면(index.html dustG)과 같이 PM10 등급
        out.append(L["dust"].format(g=L["grade"][g10 - 1], a=a, b=b, h=d["latest"]["h"]))
    else:
        out.append(L["dustFail"])
    out.append(L["src"])
    return " ".join(out[:-1]) + "\n" + out[-1]


CONTACT = {
    "en": "For more help, call 1330 (tourist interpretation, 24 h) or 120 (Seoul Dasan Call Center).",
    "zh": "如需更多帮助，请拨打1330（旅游翻译，24小时）或120（首尔茶山呼叫中心）。",
    "ja": "詳しくは1330（観光通訳、24時間）または120（ソウル茶山コールセンター）にお問い合わせください。",
    "ko": "자세한 내용은 1330(관광 통역, 24시간) 또는 120(서울 다산콜센터)에 문의해 주세요.",
    "vi": "Cần thêm trợ giúp, hãy gọi 1330 (phiên dịch du lịch, 24 giờ) hoặc 120 (Tổng đài Dasan Seoul).",
}
JUDGE = {   # 법 · 허가 · 처벌을 묻는 질문: AI 답 뒤에 붙인다 (AI 는 판정을 단정하지 않는다)
    "en": "I can't make legal, licensing or penalty judgments. Please ask the responsible authority (1330 tourist interpretation, 24 h · 120 Seoul Dasan Call Center).",
    "zh": "我无法对法律、许可或处罚作出判断。请向相关机关咨询（1330旅游翻译，24小时 · 120首尔茶山呼叫中心）。",
    "ja": "法律・許可・処罰についての判断はできません。担当機関にお問い合わせください（1330 観光通訳、24時間 ・ 120 ソウル茶山コールセンター）。",
    "ko": "법 · 허가 · 처벌에 대한 판단은 할 수 없어요. 담당 기관에 문의해 주세요(1330 관광 통역, 24시간 · 120 서울 다산콜센터).",
    "vi": "Tôi không thể đưa ra phán định về pháp luật, giấy phép hay xử phạt. Hãy hỏi cơ quan phụ trách (1330 phiên dịch du lịch, 24 giờ · 120 Tổng đài Dasan Seoul).",
}
SAMPLE = {"en": "(Sample stay information)", "zh": "（示例住宿信息）", "ja": "（サンプル宿泊情報）", "ko": "(샘플 숙소 정보)", "vi": "(Thông tin chỗ ở mẫu)"}
WIFI_PW = {
    "en": "Wi-Fi name: {wifi} · Password: {pw}",
    "zh": "Wi-Fi 名称：{wifi} · 密码：{pw}",
    "ja": "Wi-Fi 名：{wifi} ・ パスワード：{pw}",
    "ko": "와이파이 이름: {wifi} · 비밀번호: {pw}",
    "vi": "Tên Wi-Fi: {wifi} · Mật khẩu: {pw}",
}
TEL = {"en": "Stay phone: {v}", "zh": "住宿电话：{v}", "ja": "宿泊先の電話：{v}", "ko": "숙소 전화: {v}", "vi": "Điện thoại chỗ ở: {v}"}
EMAIL = {"en": "Stay email: {v}", "zh": "住宿邮箱：{v}", "ja": "宿泊先のメール：{v}", "ko": "숙소 이메일: {v}", "vi": "Email chỗ ở: {v}"}
NOT_SET = {
    "en": "This information is not registered for your stay.",
    "zh": "您的住宿未登记此信息。",
    "ja": "この情報は宿泊先に登録されていません。",
    "ko": "이 정보는 숙소에 등록되어 있지 않습니다.",
    "vi": "Thông tin này chưa được đăng ký cho chỗ ở của bạn.",
}
HANYANG_NOTE = "출처: 서울역사박물관 (Seoul Museum of History)"
# 오래된 자료: 문서 이름 → 기준 연도
OLD_DOCS = {"서울 오래가게 (성북구)": "2020", "성북구 문화재": "2021", "성북구 동주민센터": "2023", "성북구 종량제 봉투 판매소": "2023"}
OLD_NOTE = {
    "en": "Data as of {y} ({doc}); it may have changed.",
    "zh": "资料基准：{y}年（{doc}），可能已有变化。",
    "ja": "資料の基準日：{y}年（{doc}）。現在と異なる場合があります。",
    "ko": "자료 기준일: {y}년 ({doc}). 지금과 다를 수 있습니다.",
    "vi": "Dữ liệu tính đến năm {y} ({doc}); có thể đã thay đổi.",
}

# ---------- 질문 종류 알아내기 (낱말) ----------
RE_EMERGENCY = re.compile(
    r"hurt|injur|bleed|blood|\bcut\b|\bpain|sick|fever|ambulance|\bfire\b|burn|thief|stolen|steal|robbed|"
    r"\blost\b|emergency|accident|attack|faint|can'?t breathe|unconscious|"
    r"breath|seizure|chok|collaps|passed out|"
    r"아파|아프|다쳤|다치|피가|피 나|불이|불났|화재|연기|도둑|도난|훔쳐|잃어버|길을 잃|길 잃|응급|구급|사고|쓰러|숨을 못|"
    r"숨을 안|숨 안|숨이|호흡|의식|기절|심장|경련|발작|질식|목에 걸|"
    r"疼|痛|受伤|流血|着火|火灾|失火|小偷|被偷|被盗|偷了|迷路|急救|救护车|事故|生病|发烧|晕倒|"
    r"呼吸|昏迷|意识|心脏|抽搐|窒息|噎|"
    r"痛い|怪我|けが|ケガ|出血|火事|火災|泥棒|盗まれ|迷子|道に迷|救急|事故|病気|熱が|倒れ|"
    r"息が|呼吸|意識|気絶|心臓|けいれん|痙攣|発作|窒息|喉に詰ま|"
    r"cấp cứu|bị thương|chảy máu|\bcháy\b|bỏng|trộm|bị mất|lạc đường|bị lạc|tai nạn|ngất|bất tỉnh|khó thở|"
    r"không thở|co giật|nghẹn|\bđau\b|\bsốt\b|bị ốm|xe cứu thương",
    re.I)
RE_WEATHER = re.compile(
    r"weather|\brain|snow|temperature|forecast|umbrella|fine dust|air quality|\bpm ?(2\.5|10)\b|\bdust\b|"
    r"날씨|비 ?와|비가|비 올|눈 ?와|눈이|기온|미세먼지|우산|추워|더워|"
    r"天气|下雨|下雪|气温|雾霾|空气质量|雨伞|"
    r"天気|雨|雪|気温|黄砂|微細粉|PM2\.5|傘|"
    r"thời tiết|\bmưa\b|tuyết|nhiệt độ|bụi mịn|chất lượng không khí",
    re.I)
# 날씨 말고 다른 것도 묻는 질문 (「비 오는 날 실내 갈 곳」): 날씨 고정 문장은 그대로 두고 AI 답도 붙인다 (2026-12-06)
RE_WEATHER_MORE = re.compile(
    r"indoor|visit|places?|recommend|things to do|what to do|where (?:to|can|should)|museum|"
    r"실내|갈 ?곳|가 ?볼|볼 ?만한|추천|할 ?거리|뭐 ?하|어디 ?가|"
    r"室内|去哪|推荐|景点|好玩|"
    r"行く|行け|おすすめ|観光|"
    r"trong nhà|đi đâu|tham quan|gợi ý",
    re.I)
RE_JUDGE = re.compile(
    r"illegal|\blegal|\blaw\b|licen[cs]|permit|\bfine[ds]\b|\bfine (?:for|of)\b|penalt|punish|"
    r"불법|합법|위법|무허가|허가|벌금|과태료|처벌|고소|소송|"
    r"违法|非法|合法|许可|罚款|罚金|处罚|"
    r"違法|不法|合法|許可|罰金|罰則|過料|処罰|"
    r"bất hợp pháp|hợp pháp|trái phép|giấy phép|\bphạt\b|\bluật\b",
    re.I)
# 가까운 곳 목록 카드 (2026-12-04 강사 피드백 「밤에 문 연 약국」): 질문이 이 주제면 답에 near 를 붙이고,
# 화면(index.html SP_CHAT_NEAR)이 자기 공공데이터로 숙소(홈은 구청)에서 가까운 곳을 그린다(버스 · 지하철역은 숙소 또는 고른 장소). AI 는 목록을 보지도 바꾸지도 않는다.
# 앞에 있는 주제가 먼저 (응급실 질문에 「병원」이 섞여도 응급실)
NEAR_TOPICS = [(k, re.compile(p, re.I)) for k, p in [
    ("er", r"emergency room|\bER\b|응급실|急诊|急救室|救急外来|救急病院|phòng cấp cứu"),
    ("aed", r"\bAED\b|defibrillat|심장충격기|제세동기|除颤|除細動|máy khử rung"),
    ("quake", r"earthquake|지진|地震|động đất"),
    ("shelter", r"shelter|evacuat|대피소|대피 ?시설|대피 ?장소|避难|避難|trú ẩn|sơ tán"),
    ("pharm", r"pharmac|drug ?store|chemist|약국|药店|药房|薬局|ドラッグストア|nhà thuốc|hiệu thuốc"),
    ("fire", r"fire station|소방서|안전센터|消防|cứu hỏa|phòng cháy"),
    ("police", r"police|경찰|파출소|지구대|警察|派出所|交番|công an|cảnh sát"),
    ("post", r"post office|우체국|邮局|郵便局|bưu điện"),
    ("emb", r"embass|consulate|대사관|영사관|大使馆|领事馆|大使館|領事館|đại sứ quán|lãnh sự"),
    ("imm", r"immigration|\bvisa\b|출입국|비자|出入境|签证|入管|出入国|ビザ|xuất nhập cảnh|thị thực"),
    ("mwc", r"foreign(?:er)?s?'? resident|외국인 ?주민|外国居民|外国人住民|người nước ngoài cư trú"),
    ("tic", r"tourist info|information (?:center|centre|desk)|관광 ?안내|旅游咨询|游客中心|観光案内|thông tin du lịch"),
    ("hosp", r"hospital|clinic|doctor|dentist|병원|의원|치과|한의원|医院|诊所|牙科|病院|クリニック|歯医者|bệnh viện|phòng khám|nha khoa|bác sĩ"),
    ("toilet", r"toilet|restroom|washroom|화장실|厕所|洗手间|卫生间|トイレ|お手洗い|nhà vệ sinh"),
    ("wifi", r"(?:free|public) ?wi-?fi|(?:공공|무료) ?와이파이|(?:免费|公共) ?wi-?fi|(?:無料|公衆|フリー) ?wi-?fi|wi-?fi (?:miễn phí|công cộng)"),
    ("locker", r"locker|luggage stor|짐 ?보관|짐 ?맡|보관함|寄存|储物柜|ロッカー|手荷物預|tủ đồ|gửi hành lý"),
    # 2026-12-05: 편의점 · 마트 · 음식점 — 화면이 카카오 장소 검색으로 그때그때 찾는다(저장 안 함)
    ("cs", r"convenience store|편의점|便利店|コンビニ|cửa hàng tiện lợi"),
    ("mart", r"supermarket|grocery|(?<!스)마트|超市|スーパー|siêu thị"),
    ("rest", r"restaurant|place to eat|음식점|식당|餐厅|饭店|饭馆|レストラン|食堂|飲食店|nhà hàng|quán ăn"),
    ("events", r"event|festival|concert|행사|축제|공연|活动|节日|庆典|演出|イベント|祭り|お祭|公演|lễ hội|sự kiện|biểu diễn"),
    # 2026-12-05: 버스 정류장 · 가까운 지하철역 — 화면이 숙소 기준 또는 이용자가 이름으로 고른 서울 안 장소 기준으로 그린다(내 위치는 안 씀)
    ("bus", r"bus ?stop|bus station|버스 ?정류|정류장|정류소|公交站|公交车站|巴士站|バス停|trạm xe buýt|điểm dừng xe buýt"),
]]
# 지하철역은 「가까운 · 근처」 말이 함께 있을 때만 — 「한성대입구역 막차?」는 지금처럼 문서로 답한다
RE_NEAR_WORD = re.compile(r"가까운|가깝|근처|주변|nearest|closest|near|nearby|最近|附近|近く|最寄|gần nhất|gần đây|gần", re.I)
RE_STN_WORD = re.compile(r"subway|metro|station|지하철|전철|(?<![지경영구])역|地铁|车站|駅|ga tàu|tàu điện ngầm", re.I)


def near_topic(text):
    k = next((k for k, r in NEAR_TOPICS if r.search(text)), "")
    if not k and RE_NEAR_WORD.search(text) and RE_STN_WORD.search(text):
        k = "subway"
    return k


RE_WIFI_PW = re.compile(r"password|passcode|비밀번호|비번|패스워드|密码|パスワード|mật khẩu", re.I)
RE_TEL = re.compile(r"phone|telephone|call the (host|owner)|전화|연락처|电话|電話|連絡先|điện thoại", re.I)
RE_EMAIL = re.compile(r"e-?mail|이메일|메일|邮箱|邮件|メール", re.I)
RE_HANGUL = re.compile(r"[가-힣]")
RE_KANA = re.compile(r"[぀-ヿ]")
RE_HAN = re.compile(r"[一-鿿]")
# 베트남어에만 있는 글자(모음 · 성조 표시). 없으면 영어와 구별하기 어렵다
RE_VI = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)


def _answer_lang(q, screen):
    """답 언어: 질문 글자로 분명하면 그 언어, 짧거나 애매하면 화면 언어"""
    if RE_KANA.search(q):
        return "ja"
    if RE_HANGUL.search(q):
        return "ko"
    if len(RE_HAN.findall(q)) >= 2:
        return "zh"
    if RE_VI.search(q):
        return "vi"
    words = re.findall(r"[A-Za-z]+", q)
    if len(words) >= 2 and sum(len(w) for w in words) >= 6:
        return "vi" if screen == "vi" else "en"   # 베트남어 화면에서 성조 없이 친 글은 베트남어로 본다
    return screen


# ---------- 조각 읽기 (처음 한 번만) ----------
def _load_chunks():
    items = []
    for p in sorted(CHUNK_DIR.glob("*.md")):
        lines = p.read_text(encoding="utf-8").splitlines()
        if len(lines) < 2 or not lines[0].startswith("출처:"):
            continue
        head = lines[0][3:].strip()
        doc = head.split(" · ## ")[0].lstrip("# ").strip()
        kw = lines[1][4:].strip() if lines[1].startswith("키워드:") else ""
        body = "\n".join(lines[2:]).strip()
        items.append({"doc": doc, "head": head, "kw": kw, "body": body,
                      # 문서 이름은 모든 조각에 같으니 본문 점수로, 소제목 · 키워드는 높은 점수로
                      "kwl": (head[len(doc) + 2:] + " " + kw).lower(), "bodyl": (doc + " " + body).lower()})
    return {"ok": True, "items": items}


def chunks():
    return cached("chat_chunks", 10 ** 9, _load_chunks)["items"]


# 한 글자 낱말은 검색에서 버리므로(「절대 · 절차」 같은 엉뚱한 맞춤 방지), 자주 묻는 것만 두 글자 이상 말로 바꿔 찾는다
SYN1 = {"절": "사찰 temple", "산": "등산 hiking", "약": "약국 pharmacy", "돈": "환전 money",
        "짐": "물품보관함 luggage", "빵": "빵집 bakery", "밥": "식당 맛집"}


def _terms(text):
    out = set()
    for t in re.findall(r"[0-9A-Za-z가-힣぀-ヿ一-鿿]+", text.lower()):
        base = t[:-1] if len(t) == 2 and t[-1] in "은는이가을를에의도로" else t   # 「절에 · 짐을」 → 절 · 짐
        if base in SYN1:
            out.update(SYN1[base].split())
        if len(t) >= 2 and not (t.isascii() and len(t) < 3):
            out.add(t)
            if RE_HANGUL.search(t) and len(t) >= 3 and t[-1] in "은는이가을를에의도로":
                out.add(t[:-1])   # 조사 떼기
    return out


def search(query):
    items = chunks()
    terms = _terms(query)
    if not terms:
        return [], 0.0
    n = len(items)
    scored = []
    for t in terms:
        df_kw = sum(1 for c in items if t in c["kwl"])
        df_body = sum(1 for c in items if t in c["bodyl"])
        w_kw = math.log((n + 1) / (df_kw + 1)) + 0.5
        w_body = (math.log((n + 1) / (df_body + 1)) + 0.1) * 0.15
        scored.append((t, w_kw, w_body))
    ranked = []
    for i, c in enumerate(items):
        s = 0.0
        for t, w_kw, w_body in scored:
            if t in c["kwl"]:
                s += 10 * w_kw
            elif t in c["bodyl"]:
                s += w_body
        if s > 0:
            ranked.append((s, i))
    ranked.sort(reverse=True)
    picked, total, per_doc = [], 0, {}
    for s, i in ranked[:30]:
        size = min(len(items[i]["body"]), CHUNK_MAX) + len(items[i]["head"])
        if total + size > CTX_MAX or per_doc.get(items[i]["doc"], 0) >= 2:   # 한 문서는 2조각까지 (여러 문서를 고루)
            continue
        per_doc[items[i]["doc"]] = per_doc.get(items[i]["doc"], 0) + 1
        picked.append(items[i])
        total += size
        if len(picked) >= 5:
            break
    return picked, (ranked[0][0] if ranked else 0.0)


def _hanyang_rows():
    """한양도성 표의 「제목 → 영어 소개 원문」"""
    rows = {}
    for c in chunks():
        if c["doc"] != HANYANG_DOC:
            continue
        for line in c["body"].splitlines():
            cells = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(cells) >= 4 and cells[0].isdigit():
                rows[html.unescape(cells[2]).lower()] = (html.unescape(cells[2]), html.unescape(" | ".join(cells[3:])))
    return rows


# ---------- 숙소 정보 ----------
def _stay_for_ai(stay, lang):
    """wifiPw · tel · email 은 밖으로 보내지 않는다 (규칙 11)"""
    out = {}
    for k, v in stay.items():
        if k in ("wifiPw", "tel", "email"):
            continue
        if isinstance(v, dict) and (lang in v or "en" in v):   # 베트남어 칸이 없는 숙소 글은 영어판을 준다
            v = v.get(lang) or v.get("en", "")
        elif isinstance(v, list):
            v = [x.get(lang) or x.get("en", "") if isinstance(x, dict) else x for x in v]
        out[k] = v
    return out


def _private_fixed(q, stay, lang):
    """와이파이 비밀번호 · 전화 · 이메일은 서버가 고정 문장으로 (AI 에게 보내지 않음)"""
    parts = []
    if RE_WIFI_PW.search(q):
        pw = str(stay.get("wifiPw") or "").strip()
        parts.append(WIFI_PW[lang].format(wifi=stay.get("wifi") or "-", pw=pw) if pw else NOT_SET[lang])
    if RE_EMAIL.search(q):
        v = str(stay.get("email") or "").strip()
        parts.append(EMAIL[lang].format(v=v) if v else NOT_SET[lang])
    elif RE_TEL.search(q):
        v = str(stay.get("tel") or "").strip()
        parts.append(TEL[lang].format(v=v) if v else NOT_SET[lang])
    return parts


# ---------- AI ----------
def _ask_json(prompt, model=HAIKU):
    data = json.loads(_ask_ai(prompt, model))
    if not isinstance(data, dict):
        raise ValueError("JSON 객체가 아닙니다")
    return data


def _to_korean(q):
    """외국어 질문 → 한국어 검색어 (조각이 한국어라서) + 응급 · 날씨 여부"""
    prompt = (
        "A foreign tourist staying in Seongbuk-gu, Seoul asked the question below. "
        "Return JSON: {\"ko\": \"Korean search keywords (5-10 words, include common synonyms, no sentence)\", "
        "\"en\": \"English keywords (3-6 words)\", "
        "\"emergency\": true if the person describes being hurt, sick, in danger, robbed, lost, or a fire, else false, "
        "\"weather\": true if the question asks about weather, rain, temperature or fine dust, else false}.\n"
        "Question: " + q)
    return _ask_json(prompt)


# ---------- 페르소나 (docs/페르소나.md) ----------
def _persona_md():
    try:
        return PERSONA_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        return ""   # 없거나 못 읽으면 페르소나 없이 규칙만으로 답한다


def _persona_block():
    md = _persona_md()
    if not md:
        return ""
    return ("\nPERSONA (name, tone and role only; it is not a source document. "
            "Follow it only where it does not conflict with the Rules above — the Rules always win):\n" + md + "\n")


def persona_public():
    """GET /api/persona: 화면이 쓸 이름 · 첫 인사 (「## 이름」 · 「## 첫 인사」 아래 「- en: …」 줄)"""
    out, sec = {"name": {}, "hello": {}}, None
    for line in _persona_md().splitlines():
        if line.startswith("## "):
            sec = {"이름": "name", "첫 인사": "hello"}.get(line[3:].strip())
        elif sec:
            m = re.match(r"-\s*(en|zh|ja|ko|vi)\s*:\s*(.+)", line.strip())
            if m:
                out[sec][m.group(1)] = m.group(2).strip()
    ok = all(len(out[k]) == len(LANGS) for k in out)
    return {"ok": ok, **out} if ok else {"ok": False, "reason": "페르소나 문서가 없거나 이름 · 첫 인사가 5개 언어로 다 있지 않습니다"}


def _answer(q, lang, docs, stay_ai, history, near=""):
    ctx = "\n\n".join(f"[{i + 1}] 출처: {c['head']}\n키워드: {c['kw']}\n{c['body'][:CHUNK_MAX]}" for i, c in enumerate(docs))
    hist = "\n".join(f"{'User' if h['role'] == 'user' else 'Assistant'}: {h['text']}" for h in history)
    prompt = f"""You are the guide chatbot of "Seongbuk SafePass", a web app for foreign short-term tourists staying in Seongbuk-gu, Seoul.

Today in Seoul: {datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d (%A)")}

Rules:
- Use ONLY the numbered documents and the STAY data below. Never use outside knowledge, never guess, never invent facts.
- Use a document only for what it is about (e.g. a public toilet list is not a list of hospitals).
- If they do not contain the answer, say clearly that you do not have that information and set "found" to false.
- If the question is about the stay (check-in, check-out, Wi-Fi name, rules, address, etc.) and STAY is null, say no stay has been selected so you have no stay information, and set "found" to false.
- Give guidance only. Do not make definitive legal, licensing or penalty judgments.
- Never state weather or fine-dust numbers.
- For events, festivals, opening periods and schedules, compare the dates with today: do not present ones that have already ended as upcoming. If all of them have ended, say so.
- Documents titled "서울시 한양도성 관심지점정보(영문)" must NOT be translated, summarized or restated in any way. If you use one, write only one short sentence such as "Here is the official description of <place>." and put the exact place titles (the 제목 column) in "hanyang". The server adds the original text.
- When you name the stay's neighborhood (dong), copy STAY.dong exactly, character for character. Never translate, romanize or change it. If STAY.dong is empty, do not name the dong.
- Never refer to the documents themselves in the answer (no "Document 1", "[2]", "the documents say", "according to the data"). Just state the facts directly; the app shows the source names under your answer.
{NEAR_RULE if near else ""}{NEAR_NOHOURS if near in ("cs", "mart", "rest") else ""}- Write the answer in {LANG_NAME[lang]}, plain and short (at most about 6 sentences). No markdown tables.
{_persona_block()}

STAY: {json.dumps(stay_ai, ensure_ascii=False) if stay_ai is not None else "null"}

DOCUMENTS:
{ctx or "(none)"}

Recent conversation:
{hist or "(none)"}

Question: {q}

Return JSON only: {{"answer": "...", "used_docs": [numbers of documents you actually used], "used_stay": true/false, "hanyang": ["exact title", ...], "found": true/false}}"""
    return _ask_json(prompt, SONNET)   # 긴 문서 조각을 읽고 근거 · 모름 규칙을 지켜야 해서 Sonnet


NEAR_RULE = ("- The app shows a list of the nearest such places (name, distance, source) right under your answer. "
             "If the documents do not list them, do not say you have no information: say in one sentence to check the list below, "
             "and add any useful facts from the documents. Never write place names, distances or hours that are not in the documents. "
             "Do not offer places from a document about something else as if they were the asked kind of place "
             "(e.g. garbage-bag sellers are not a list of convenience stores).\n")


# 편의점 · 마트 · 음식점 목록(카카오 장소 검색)에는 영업 여부가 없다 — AI 가 「영업 중인지도 나와요」라고 하지 않게 (2026-12-05)
NEAR_NOHOURS = "- That list shows only name, distance and source. It does NOT show opening hours or whether a place is open now; never say it does.\n"
NEAR_SEE = {k: {"en": f"Here are the nearest {v[0]}. Please check the list below.",
                 "zh": f"下面是最近的{v[1]}，请查看下方列表。",
                 "ja": f"近くの{v[2]}は下の一覧をご覧ください。",
                 "ko": f"가까운 {v[3]} 아래 목록을 확인해 주세요.",
                 "vi": f"{v[4]} gần nhất có trong danh sách bên dưới."}
            for k, v in {"cs": ("convenience stores", "便利店", "コンビニ", "편의점은", "Cửa hàng tiện lợi"),
                         "mart": ("supermarkets", "超市", "スーパー", "마트는", "Siêu thị"),
                         "rest": ("restaurants", "餐厅", "飲食店", "음식점은", "Nhà hàng")}.items()}


# ---------- 본체 ----------
def handle(body):
    q = str(body.get("q") or "").strip()[:500]
    lang = body.get("lang") if body.get("lang") in LANGS else "en"
    stay = body.get("stay") if isinstance(body.get("stay"), dict) else None
    history = []
    for h in (body.get("history") or [])[-6:] if isinstance(body.get("history"), list) else []:
        if isinstance(h, dict) and h.get("role") in ("user", "bot") and isinstance(h.get("text"), str):
            history.append({"role": h["role"], "text": h["text"][:500]})
    if not q:
        return 200, {"ok": False, "reason": "질문이 비어 있습니다"}
    lang = _answer_lang(q, lang)   # 고정 문장 · AI 답 모두 이 언어로

    emergency = bool(RE_EMERGENCY.search(q))
    weather = bool(RE_WEATHER.search(q))
    private = _private_fixed(q, stay, lang) if stay else []

    # 숙소 동 이름: 표에 있는 성북구 동만 쓴다. 「여기」만 묻는 질문도 그 동 자료를 찾도록 검색어에 붙인다
    dk = dong_key(stay.get("dong")) if stay else ""
    query = q + (" " + dk if dk else "")
    docs, _ = search(query)
    # 검색어 넓히기 (규칙 8): 외국어는 늘 한국어 검색어로. 한국어는 질문만으로 찾은 점수가 낮을 때만 AI 를 부른다
    # (동 이름을 붙인 검색어로 재면 동 이름만으로 점수가 올라가 「약국」 같은 질문도 넓히지 않게 된다)
    if not RE_HANGUL.search(q) or search(q)[1] < EXPAND_MIN:
        try:
            t = _to_korean(q)
            query = " ".join([query, str(t.get("ko") or ""), str(t.get("en") or "")])
            emergency = emergency or t.get("emergency") is True
            weather = weather or t.get("weather") is True
            docs, _ = search(query)
        except Exception:
            pass   # 번역이 안 되면 첫 검색 결과를 쓴다

    near = near_topic(q) or near_topic(query)   # 가까운 곳 목록 카드 주제: 질문 글자가 먼저, 없으면 번역한 검색어까지 (「마트」 질문의 번역에 「편의점」이 섞여도 마트)
    if near in ("cs", "mart", "rest"):   # 쓰레기봉투 판매소 목록을 편의점 · 마트 목록처럼 내놓지 않게
        docs = [c for c in docs if c["doc"] != "성북구 종량제 봉투 판매소"]
    fixed = []
    if emergency:
        fixed.append(EMERGENCY[lang])
    if weather:
        fixed.append(weather_text(lang))
    fixed += private

    # 날씨 · 개인정보 질문은 AI 를 부르지 않는다 (규칙 6 · 11)
    weather_only = weather and not RE_WEATHER_MORE.search(q)
    if (weather_only or private) and not emergency:
        sources = [STAY_SRC] if private else []
        if private and stay.get("sample") is True:
            fixed.append(SAMPLE[lang])
        return 200, {"ok": True, "answer": "", "sources": sources, "fixed": "\n".join(fixed), "near": near}

    stay_ai = _stay_for_ai(stay, lang) if stay else None
    if stay_ai is not None:
        stay_ai["dong"] = dong_label(dk, lang)   # 표에 없으면 빈칸 (AI 가 동 이름을 지어내지 않게)
    try:
        r = _answer(q, lang, docs, stay_ai, history, near)
    except Exception:
        if emergency:   # 응급이면 AI 가 안 돼도 고정 문장은 보낸다
            return 200, {"ok": True, "answer": CONTACT[lang], "sources": [], "fixed": "\n".join(fixed), "near": near}
        return 200, {"ok": False, "reason": "AI 답을 받지 못했습니다"}

    answer = str(r.get("answer") or "").strip()
    if near in NEAR_SEE and r.get("found") is False:   # 편의점 · 마트 · 음식점: 문서에 없어도 아래 카드가 답이다 (「정보가 없어요」와 어긋나지 않게)
        answer, r = NEAR_SEE[near][lang], {**r, "found": True, "used_docs": []}
    used = [docs[i - 1] for i in r.get("used_docs") or [] if isinstance(i, int) and 1 <= i <= len(docs)]
    used_stay = bool(stay) and r.get("used_stay") is True
    sources = list(dict.fromkeys(c["doc"] for c in used))
    if used_stay:
        sources.append(STAY_SRC)

    extra = []
    # 한양도성 영문 설명: 원문 그대로 + 출처 (규칙 10)
    # 출처는 원문 제목이 맞든 안 맞든 이 문서를 인용했으면 한 번 붙인다 (성북구청 한양도성 문서에는 붙이지 않는다)
    if any(c["doc"] == HANYANG_DOC for c in used):
        rows = _hanyang_rows()
        for title in r.get("hanyang") or []:
            row = rows.get(str(title).strip().lower())
            if row:
                extra.append(f"{row[0]}: \"{row[1]}\"")
        extra.append(HANYANG_NOTE)
    # 오래된 자료의 기준일 (규칙 9)
    for d in sources:
        if d in OLD_DOCS:
            extra.append(OLD_NOTE[lang].format(y=OLD_DOCS[d], doc=d))
    # 근거가 없으면 문의처 (규칙 2 · 3)
    judge = bool(RE_JUDGE.search(q))
    if r.get("found") is False or not sources:
        sources = [] if r.get("found") is False else sources
        if not ("1330" in answer and "120" in answer) and not judge and not (near and r.get("found") is not False):   # 목록 카드가 답을 대신하면 문의처 생략   # JUDGE 에 같은 문의처가 있다
            extra.append(CONTACT[lang])
    # 법 · 허가 · 처벌 질문 (AI 답변 규칙: 판정 단정 금지)
    if judge:
        extra.append(JUDGE[lang])
    # 샘플 숙소 표시 (규칙 7)
    if used_stay and stay.get("sample") is True:
        extra.append(SAMPLE[lang])

    answer = "\n\n".join([x for x in [answer] + extra if x])
    return 200, {"ok": True, "answer": answer, "sources": sources, "fixed": "\n".join(fixed), "near": near}
