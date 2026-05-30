# 네이버 뉴스 크롤러

BMW 관련 네이버 뉴스를 수집해 Google Sheets에 업로드하는 자동화 스크립트.

## 구성 파일

| 파일 | 설명 |
|------|------|
| `naver_news_crawler.py` | 메인 크롤러 |
| `service_account.json` | Google Sheets 서비스 계정 키 (비공개) |

## 실행

```bash
python naver_news_crawler.py
```

## 자동 실행 루틴

> **스케줄**: 매일 KST 09:00 (= UTC 00:00, cron: `0 0 * * *`)

```
python naver_news_crawler.py
```

완료 후 각 시트별 신규 수집 건수를 요약 출력합니다.  
오류 발생 시 전체 traceback을 출력합니다.

## 수집 대상

| 시트 | 검색어 수 | 일일 최대 |
|------|-----------|-----------|
| 고객사 (BMW) | 10개 쿼리 | 30건 |
| 경쟁사 | 브랜드 5개 × 5쿼리 | 브랜드별 6건 / 전체 30건 |
| Market (수입차) | 17개 쿼리 | 30건 |

## 환경 변수 / 시크릿

`service_account.json`은 Google Cloud 서비스 계정 키 파일입니다.  
Claude Code on the web 환경에서는 **Secrets**에 등록하거나 리포지토리에 포함하지 마세요.
