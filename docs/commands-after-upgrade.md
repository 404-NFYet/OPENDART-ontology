# 업데이트 후 새로 추가된 실행 명령어 모음

이 문서는 **이전 버전 사용자**가 이번 업데이트에서 **추가로 실행하면 되는 명령어만** 정리합니다.

## 1) Input 카테고리 태깅 추가 (`InputCategory`)

기존에 적재된 `(:Input)`에 대해 `(:Input)-[:HAS_CATEGORY]->(:InputCategory)`를 생성합니다.

```bash
python3 scripts/categorize_inputs_neo4j.py \
  --neo4j-http http://localhost:7474 \
  --neo4j-user neo4j \
  --neo4j-password password
```

Neo4j 없이 규칙 결과만 확인(옵션):

```bash
python3 scripts/categorize_inputs_neo4j.py --input-csv export.csv --dry-run
```

## 2) 뉴스 기사/이벤트 적재 추가 (`Article/NewsEvent`)

뉴스를 `(:Article)`, `(:NewsEvent)`로 적재하고, 기존 온톨로지 노드(Company/InputCategory 등)로 링크를 생성합니다.

```bash
python3 scripts/news_ingest_neo4j.py \
  --neo4j-http http://localhost:7474 \
  --neo4j-user neo4j \
  --neo4j-password password \
  --input-jsonl examples/news_google_finance_sample.jsonl
```

드라이런(옵션):

```bash
python3 scripts/news_ingest_neo4j.py \
  --input-jsonl examples/news_google_finance_sample.jsonl \
  --dry-run
```

## 3) 거시/정책/환율 요인 연결(뉴스 입력에 포함 시 자동)

`scripts/news_ingest_neo4j.py`는 뉴스 JSONL에 아래 필드가 있으면 함께 생성/연결합니다(추가 명령어 없음).

- `events[].factors[]` → `(:MacroFactor)` + `(:Jurisdiction)` + `ABOUT_FACTOR/APPLIES_TO/AFFECTS_CATEGORY`
- `events[].exposures[]` → `(:Company)-[:EXPOSED_TO]->(:MacroFactor)`

자세한 모델/쿼리 예시는 `docs/news-to-ontology-google-finance.md`를 참고하세요.

