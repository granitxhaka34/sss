"""
네이버 뉴스 검색 크롤러
========================
Naver 뉴스 검색 내부 API를 이용해 BMW 관련 뉴스를 수집하고
Google Sheets에 업로드합니다.

실행 방법:
    python naver_news_crawler.py

Claude Code Routines 예약 실행:
    Schedule: 0 0 * * *  (UTC 기준 = KST 오전 9시)
"""

import re
import sys
import time
import json
import traceback
import requests
import pandas as pd
from collections import Counter
from datetime import date as _date
from bs4 import BeautifulSoup
import gspread


# ── 수집 설정 ──────────────────────────────────────────
DELAY         = 0.5   # 검색 API 요청 간격(초)
BODY_DELAY    = 0.3   # 기사 본문 요청 간격(초)
PER_SHEET_MAX = 30    # 고객사·경쟁사·Market 시트 일일 최대 수집 건수
PER_BRAND_MAX = 6     # 경쟁사 브랜드별 일일 최대 수집 건수

# Google Sheets 설정
SPREADSHEET_ID    = "1BPH-QkFya5HyzH4X47YD3ButXxDj30U-Kwo8TVzVuoI"
SERVICE_ACCT_FILE = "service_account.json"

# 경쟁사 언급 탐지 목록 (본문·제목 전문 검색용)
COMPETITORS = [
    "벤츠", "메르세데스", "Mercedes",
    "아우디", "Audi",
    "포르쉐", "Porsche",
    "렉서스", "Lexus",
    "볼보", "Volvo",
    "재규어", "Jaguar",
    "랜드로버", "Land Rover",
    "테슬라", "Tesla",
    "제네시스", "Genesis",
    "현대", "기아",
]

# 경쟁사 브랜드별 검색어 그룹
BRAND_GROUPS = {
    "벤츠":    ["벤츠", "벤츠 신차", "벤츠 할인", "벤츠 리콜", "벤츠 캠페인"],
    "아우디":  ["아우디", "아우디 신차", "아우디 할인", "아우디 리콜", "아우디 캠페인"],
    "렉서스":  ["렉서스", "렉서스 신차", "렉서스 할인", "렉서스 리콜", "렉서스 캠페인"],
    "테슬라":  ["테슬라", "테슬라 신차", "테슬라 할인", "테슬라 리콜", "테슬라 캠페인"],
    "제네시스": ["제네시스", "제네시스 신차", "제네시스 할인", "제네시스 리콜", "제네시스 캠페인"],
}

# 시트별 검색어 목록
SHEET_CONFIG = {
    "고객사 (BMW)": [
        "BMW", "BMW 신차", "BMW 코리아", "BMW 할인",
        "BMW 캠페인", "BMW 프로모션", "BMW 이벤트", "BMW AS", "BMW 수리", "BMW 리콜",
    ],
    "Market (수입차)": [
        "수입차", "수입차 판매", "수입차 시장", "수입차 순위",
        "프리미엄카", "럭셔리카", "수입 SUV",
        "전기차", "전기차 시장", "전기차 판매", "수입 전기차",
        "EV 시장", "EV 판매량", "전기차 보조금", "전기차 충전",
        "자동차 애프터서비스", "자동차 AS",
    ],
}

BASE_URL = "https://s.search.naver.com/p/newssearch/3/api/tab/more"

HEADERS = {
    "accept": "application/json, text/javascript, */*; q=0.01",
    "accept-language": "ko-KR,ko;q=0.9",
    "origin": "https://search.naver.com",
    "referer": "https://search.naver.com/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/148.0.0.0 Safari/537.36"
    ),
}

PARAMS_BASE = {
    "abt": "null",
    "cluster_rank": "27",
    "de": "",
    "ds": "",
    "field": "0",
    "is_dts": "0",
    "is_sug_officeid": "0",
    "mynews": "0",
    "nso": "so:r,p:all,a:all",
    "office_category": "",
    "office_section_code": "0",
    "office_type": "0",
    "pd": "-1",
    "photo": "0",
    "query": "",
    "rev": "0",
    "sm": "tab_smr",
    "sort": "0",
    "spq": "0",
    "ssc": "tab.news.all",
    "start": "1",
}


# ── HTML 파싱용 CSS 클래스 ────────────────────────────
TITLE_CLS   = "ZndmRRvmX99p7vSVdwfb"
DESC_CLS    = "C_1BhQhHmSg2jyIC5psm"
PRESS_CLS   = "EdZ1Vho1Lpj3PhoXANbY"
CLUSTER_CLS = "inbDFyD69tVML6kwyUED"

BODY_SELECTORS = [
    "#dic_area", "#articleBodyContents", ".article_body", "#articleBody",
    ".article-body", "#article-body", "#newsct_article", ".news_body",
    "#newsView", ".news-article-body", "#contents_area", ".view_con",
    ".article_txt", "[itemprop='articleBody']", ".article_body_ct",
    ".news_content", ".entry-content", "article",
]

AMP_BODY_SELECTORS = [".article__body", ".article-body", ".news_body", "article", "main"]

KOREAN_STOPWORDS = {
    "있는", "있다", "하는", "하고", "이다", "했다", "됩니다", "합니다",
    "위해", "통해", "대한", "관련", "지난", "올해", "이번", "이후",
    "으로", "에서", "에는", "에도", "에게", "부터", "까지", "그리고",
    "하지만", "때문", "이상", "이하", "지난해", "현재", "이전", "이날",
    "지금", "가장", "더욱", "또한", "이를", "해당", "모든", "않는",
    "않고", "없는", "없다", "것이", "것을", "것은", "것도", "것으로",
    "수있", "수도", "바있", "만큼", "기자", "특파원", "뉴스",
}


# ── 보조 추출 함수 ──────────────────────────────────────

def _extract_body(soup, selectors):
    for sel in selectors:
        el = soup.select_one(sel)
        if el:
            return el.get_text(separator="\n", strip=True)
    return ""


def _extract_date(soup) -> str:
    for sel in [
        "meta[property='article:published_time']", "meta[name='pubdate']",
        "meta[name='date']", "meta[name='article.published']",
    ]:
        el = soup.select_one(sel)
        if el:
            val = el.get("content", "").strip()
            if val:
                return val[:10]
    for el in soup.find_all("time"):
        dt = el.get("datetime", "").strip()
        if dt:
            return dt[:10]
    return ""


def _extract_category(soup) -> str:
    for sel in ["meta[property='article:section']", "meta[name='category']"]:
        el = soup.select_one(sel)
        if el:
            val = el.get("content", "").strip()
            if val:
                return val
    for sel in [".media_end_categorize_item", ".article_category", ".breadcrumb a", ".category"]:
        el = soup.select_one(sel)
        if el:
            txt = el.get_text(strip=True)
            if txt:
                return txt
    return ""


def extract_keywords(text: str, top_n: int = 7) -> str:
    words = re.findall(r"[가-힣]{2,}", text)
    filtered = [w for w in words if w not in KOREAN_STOPWORDS]
    counts = Counter(filtered)
    return ", ".join(w for w, _ in counts.most_common(top_n))


def find_competitors(text: str, competitors: list) -> str:
    found = [c for c in competitors if c in text]
    return ", ".join(dict.fromkeys(found))


def clean_body(text: str) -> str:
    """기사 본문에서 광고, UI 요소, 저작권 등 불필요한 텍스트 제거"""
    if not text:
        return text

    STOP_SIGNALS = [
        r'^관련기사\s*$',
        r'무단\s*전재.*재배포\s*금지',
        r'무단\s*복제.*배포.*금지',
        r'AI\s*학습\s*이용\s*금지',
        r'^ⓒ\s',
        r'^Copyright\s*©',
        r'^GoodNews paper',
        r'^저작권자',
        r'\[email\s*protected\]',
        r'\bby Dable\b',
        r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}',
    ]

    LINE_SKIP_PATTERNS = [
        r'^가\s*$',
        r'^기사의 본문 내용은 이 글자크기로 변경됩니다',
        r'^이 기사를 공유합니다',
        r'^이 기사 어떠세요',
        r'^SNS 기사보내기',
        r'^본문듣기',
        r'^글씨크기',
        r'^맨 위로\s*$',
        r'^구독\s*$',
        r'^다른기사 보기',
        r'^기사제보',
        r'^\*재판매\s*및\s*DB\s*금지',
        r'^\*\s*재판매',
        r'^AD\s*$',
        r'^공유\s*$',
        r'^이메일\s*$',
        r'^기사저장\s*$',
        r'^좋아요\s*\d*$',
        r'^슬퍼요\s*\d*$',
        r'^화나요\s*\d*$',
        r'^후속기사\s*원해요',
        r'^공감\s*\d*$',
        r'^가슴이에요\s*\d*$',
        r'^재미있어요\s*\d*$',
        r'^함께 보면 좋은 기사\s*$',
        r'^#[가-힣A-Za-z0-9_]+',
        r'^ⓒ',
        r'^View\s*$',
        r'^English\s*$',
        r'^Article\s*$',
        r'^\d+$',
    ]

    compiled_stops = [re.compile(p) for p in STOP_SIGNALS]
    compiled_skips = [re.compile(p) for p in LINE_SKIP_PATTERNS]

    result_lines = []
    for line in text.split('\n'):
        stripped = line.strip()
        if any(pat.search(stripped) for pat in compiled_stops):
            break
        if stripped and any(pat.search(stripped) for pat in compiled_skips):
            continue
        result_lines.append(stripped)

    cleaned = '\n'.join(result_lines)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()


# ── 기사 정보 수집 ──────────────────────────────────────

def fetch_article_info(url: str, session: requests.Session) -> dict:
    def _get_soup(target_url):
        try:
            resp = session.get(target_url, timeout=15)
            resp.raise_for_status()
        except requests.RequestException:
            return None, ("", "")
        soup = BeautifulSoup(resp.text, "html.parser")
        date_val = _extract_date(soup)
        cat_val  = _extract_category(soup)
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "figure"]):
            tag.decompose()
        return soup, (date_val, cat_val)

    soup, (date_val, cat_val) = _get_soup(url)
    if soup is None:
        return {"body": "", "date": "", "category": ""}

    body = _extract_body(soup, BODY_SELECTORS)
    if body:
        return {"body": body, "date": date_val, "category": cat_val}

    amp_link = soup.find("link", rel="amphtml")
    if amp_link:
        amp_url = amp_link.get("href", "")
        if amp_url:
            amp_soup, (amp_date, amp_cat) = _get_soup(amp_url)
            if amp_soup:
                body = _extract_body(amp_soup, AMP_BODY_SELECTORS)
                if body:
                    return {"body": body, "date": amp_date or date_val, "category": amp_cat or cat_val}

    return {"body": "", "date": date_val, "category": cat_val}


# ── 검색 결과 파싱 ──────────────────────────────────────

def parse_articles(html_fragment: str) -> list:
    soup = BeautifulSoup(html_fragment, "html.parser")
    titles  = soup.find_all("a", class_=TITLE_CLS)
    descs   = soup.find_all("a", class_=DESC_CLS)
    presses = soup.find_all("a", class_=PRESS_CLS)

    results = []
    for i, title_a in enumerate(titles):
        results.append({
            "title": title_a.get_text(strip=True),
            "link":  title_a.get("href", ""),
            "press": presses[i].get_text(strip=True) if i < len(presses) else "",
            "desc":  descs[i].get_text(strip=True)   if i < len(descs)   else "",
        })

    main_links = {a.get("href", "") for a in titles}
    for a in soup.find_all("a", class_=CLUSTER_CLS):
        href = a.get("href", "")
        if href not in main_links:
            results.append({"title": a.get_text(strip=True), "link": href, "press": "", "desc": ""})

    return results


# ── 단일 쿼리 크롤러 ────────────────────────────────────

def crawl_naver_news(query: str, max_articles: int = 30,
                     delay: float = 0.5, body_delay: float = 0.3,
                     max_pages: int = 50, seen: set = None) -> pd.DataFrame:
    """단일 검색어로 최대 max_articles건 수집. seen 집합을 공유하면 URL 중복 제거."""
    valid = []
    if seen is None:
        seen = set()
    session = requests.Session()
    session.headers.update(HEADERS)
    start = 1
    today = _date.today().strftime("%Y-%m-%d")

    while len(valid) < max_articles and start <= max_pages * 10:
        params = {**PARAMS_BASE, "query": query, "start": str(start)}
        try:
            resp = session.get(BASE_URL, params=params, timeout=10)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"    [오류] start={start}: {e}")
            break

        data       = resp.json()
        collection = data.get("collection", [])
        html_body  = collection[0].get("html", "") if collection else ""

        if not html_body:
            print(f"    [종료] 더 이상 결과 없음")
            break

        batch = parse_articles(html_body)
        if not batch:
            print(f"    [종료] 파싱된 기사 없음")
            break

        for art in batch:
            if len(valid) >= max_articles:
                break
            if art["link"] in seen:
                continue
            seen.add(art["link"])

            info = fetch_article_info(art["link"], session)
            time.sleep(body_delay)

            body_clean = clean_body(info["body"])
            if art["desc"] and body_clean:
                search_text = art["title"] + " " + body_clean
                valid.append({
                    "추출일":       today,
                    "뉴스 카테고리": info["category"],
                    "뉴스사":       art["press"],
                    "제목":        art["title"],
                    "링크":        art["link"],
                    "본문":        body_clean,
                    "날짜":        info["date"],
                    "언급 경쟁사":  find_competitors(search_text, COMPETITORS),
                    "핵심키워드":   extract_keywords(search_text),
                })
                print(f"    [✓ {len(valid)}/{max_articles}] {art['title'][:40]}...")
            else:
                reason = f"desc={'O' if art['desc'] else 'X'}, body={'O' if body_clean else 'X'}"
                print(f"    [제외] {art['title'][:40]}... ({reason})")

        start += 10
        time.sleep(delay)

    return pd.DataFrame(valid).reset_index(drop=True)


# ── 다중 쿼리 크롤러 ────────────────────────────────────

def crawl_sheet(queries: list, max_total: int,
                delay: float = 0.5, body_delay: float = 0.3,
                initial_seen: set = None) -> pd.DataFrame:
    """검색어를 순서대로 순환하며 max_total건 수집. URL 중복 제거 공유."""
    seen = set(initial_seen) if initial_seen else set()
    all_records = []
    for query in queries:
        if len(all_records) >= max_total:
            break
        remaining = max_total - len(all_records)
        print(f"  [쿼리: '{query}'] 목표 {remaining}건")
        df_part = crawl_naver_news(query, max_articles=remaining,
                                   delay=delay, body_delay=body_delay, seen=seen)
        all_records.extend(df_part.to_dict("records"))
        print(f"  → 누적 {len(all_records)}/{max_total}건\n")
    return pd.DataFrame(all_records).reset_index(drop=True)


def crawl_competitor_sheet(brand_groups: dict, per_brand: int = 6, max_total: int = 30,
                            delay: float = 0.5, body_delay: float = 0.3,
                            initial_seen: set = None) -> pd.DataFrame:
    """브랜드별 최대 per_brand건 수집. 전체 max_total건 초과 시 중단."""
    all_records = []
    seen_global = set(initial_seen) if initial_seen else set()

    for brand, queries in brand_groups.items():
        if len(all_records) >= max_total:
            break
        brand_limit = min(per_brand, max_total - len(all_records))
        print(f"  ── {brand} (최대 {brand_limit}건) ──")
        df_brand = crawl_sheet(queries, max_total=brand_limit,
                               delay=delay, body_delay=body_delay,
                               initial_seen=seen_global)
        records = df_brand.to_dict("records")
        for rec in records:
            rec["경쟁사"] = brand
        all_records.extend(records)
        if not df_brand.empty and "링크" in df_brand.columns:
            seen_global.update(df_brand["링크"].tolist())
        print(f"  ▶ {brand} 완료: {len(df_brand)}건\n")

    if not all_records:
        return pd.DataFrame()

    df_all = pd.DataFrame(all_records)
    cols = ["경쟁사"] + [c for c in df_all.columns if c != "경쟁사"]
    return df_all[cols].reset_index(drop=True)


# ── Google Sheets 업로드 ─────────────────────────────────

def get_existing_links(spreadsheet, sheet_name: str) -> set:
    """시트에서 기존 수집 링크를 읽어 set으로 반환 (재수집 방지용)."""
    ws = spreadsheet.worksheet(sheet_name)
    try:
        all_data = ws.get('B1:L') or []
    except Exception:
        return set()

    if not all_data or len(all_data) < 2:
        return set()

    headers = all_data[0]
    try:
        link_idx = headers.index("링크")
    except ValueError:
        return set()

    links = set()
    for row in all_data[1:]:
        if link_idx < len(row) and row[link_idx]:
            links.add(row[link_idx])
    return links


def upload(spreadsheet, sheet_name: str, df: pd.DataFrame) -> None:
    ws            = spreadsheet.worksheet(sheet_name)
    cutoff        = (pd.Timestamp.today() - pd.Timedelta(days=7)).strftime("%Y-%m-%d")
    expected_cols = df.columns.tolist()
    n_cols        = len(expected_cols)
    end_col       = chr(ord('A') + n_cols)

    try:
        existing_raw = ws.get(f'B1:{end_col}') or []
    except Exception:
        existing_raw = []

    if len(existing_raw) > 1 and list(existing_raw[0]) == expected_cols:
        padded = [list(r) + [''] * max(0, n_cols - len(r)) for r in existing_raw[1:]]
        df_old = pd.DataFrame(padded, columns=expected_cols)
        df_old = df_old[df_old["추출일"] >= cutoff]
        df_combined = pd.concat([df_old, df], ignore_index=True)
    else:
        df_combined = df.copy()

    df_combined = df_combined.drop_duplicates(subset=["링크"], keep="last")

    df_combined["_s1"] = pd.to_datetime(df_combined["추출일"], errors="coerce")
    df_combined["_s2"] = pd.to_datetime(df_combined["날짜"],   errors="coerce")
    df_combined = (df_combined
                   .sort_values(["_s1", "_s2"], ascending=[False, False])
                   .drop(columns=["_s1", "_s2"])
                   .reset_index(drop=True))

    ws.clear()
    all_data = [df_combined.columns.tolist()] + df_combined.fillna("").astype(str).values.tolist()
    try:
        ws.update(all_data, 'B1', value_input_option='USER_ENTERED')
    except TypeError:
        ws.update('B1', all_data, value_input_option='USER_ENTERED')
    new_count = len(df)
    print(f"  [{sheet_name}] 총 {len(all_data)-1}건 (신규 {new_count}건) 업로드 완료\n")
    return new_count


# ── 메인 실행 ────────────────────────────────────────────

def main():
    summary: dict[str, int] = {}
    run_date = _date.today().strftime("%Y-%m-%d")
    errors: list[str] = []

    try:
        gc          = gspread.service_account(filename=SERVICE_ACCT_FILE)
        spreadsheet = gc.open_by_key(SPREADSHEET_ID)

        # 기존 수집 링크 로드 (재수집 방지)
        print("기존 수집 링크 로드 중...")
        existing_bmw    = get_existing_links(spreadsheet, "고객사 (BMW)")
        existing_comp   = get_existing_links(spreadsheet, "경쟁사")
        existing_market = get_existing_links(spreadsheet, "Market (수입차)")
        print(f"  고객사: {len(existing_bmw)}건 / 경쟁사: {len(existing_comp)}건 / Market: {len(existing_market)}건\n")

        # 1. 고객사 (BMW)
        print("=" * 60)
        print("1/3  고객사 (BMW) 수집 시작")
        print("=" * 60)
        try:
            df_bmw = crawl_sheet(SHEET_CONFIG["고객사 (BMW)"], max_total=PER_SHEET_MAX,
                                 delay=DELAY, body_delay=BODY_DELAY,
                                 initial_seen=existing_bmw)
            summary["고객사 (BMW)"] = upload(spreadsheet, "고객사 (BMW)", df_bmw)
        except Exception:
            msg = traceback.format_exc()
            errors.append(f"[고객사 (BMW)] 오류:\n{msg}")
            print(msg, file=sys.stderr)
            summary["고객사 (BMW)"] = -1

        # 2. 경쟁사
        print("=" * 60)
        print("2/3  경쟁사 수집 시작  (브랜드별 최대 %d건 / 전체 최대 %d건)" % (PER_BRAND_MAX, PER_SHEET_MAX))
        print("=" * 60)
        try:
            df_comp = crawl_competitor_sheet(BRAND_GROUPS, per_brand=PER_BRAND_MAX, max_total=PER_SHEET_MAX,
                                              delay=DELAY, body_delay=BODY_DELAY,
                                              initial_seen=existing_comp)
            summary["경쟁사"] = upload(spreadsheet, "경쟁사", df_comp)
        except Exception:
            msg = traceback.format_exc()
            errors.append(f"[경쟁사] 오류:\n{msg}")
            print(msg, file=sys.stderr)
            summary["경쟁사"] = -1

        # 3. Market (수입차)
        print("=" * 60)
        print("3/3  Market (수입차) 수집 시작")
        print("=" * 60)
        try:
            df_market = crawl_sheet(SHEET_CONFIG["Market (수입차)"], max_total=PER_SHEET_MAX,
                                    delay=DELAY, body_delay=BODY_DELAY,
                                    initial_seen=existing_market)
            summary["Market (수입차)"] = upload(spreadsheet, "Market (수입차)", df_market)
        except Exception:
            msg = traceback.format_exc()
            errors.append(f"[Market (수입차)] 오류:\n{msg}")
            print(msg, file=sys.stderr)
            summary["Market (수입차)"] = -1

    except Exception:
        print("\n[치명적 오류] 초기화 단계에서 예외 발생:", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)

    # ── 최종 요약 ──────────────────────────────────────────
    print()
    print("=" * 60)
    print(f"  신규 수집 요약  ({run_date})")
    print("=" * 60)
    total = 0
    for sheet, count in summary.items():
        if count < 0:
            status = "오류 발생"
        else:
            status = f"{count:>3}건"
            total += count
        print(f"  {sheet:<22} {status}")
    print("-" * 60)
    print(f"  {'합계':<22} {total:>3}건")
    print("=" * 60)
    print(f"  스프레드시트: https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}")
    print("=" * 60)

    if errors:
        print(f"\n[오류 상세 — {len(errors)}개 시트에서 오류 발생]", file=sys.stderr)
        for err in errors:
            print(err, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
