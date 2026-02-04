# OpenDART → Neo4j 공급망 온톨로지 그래프 구축 가이드

목표: `listed_companies_stock_dart.csv`에 있는 기업들을 대상으로 **최신 분기보고서**에서

- `Ⅱ. 사업의 내용 > 2. 주요 제품 및 서비스`
- `Ⅱ. 사업의 내용 > 3. 원재료 및 생산설비`

를 추출하고, 각 회사의 **SUPPLIED_BY(주요 매입처/매입처)** 관계를 **회사 노드(Company)**로 직접 연결해서 Neo4j 그래프에 적재합니다.

## 1) Neo4j 실행

레포에는 Neo4j 서비스가 `docker-compose.yml`에 `graph` 프로파일로 추가돼 있습니다.

```bash
docker compose --profile graph up -d neo4j
```

- Browser: `http://localhost:7474`
- 기본 계정: `neo4j / password` (변경 시 `NEO4J_AUTH` 사용)

## 2) OpenDART API Key 설정

```bash
export OPENDART_API_KEY="YOUR_KEY"
```

## 3) 그래프 적재 실행

```bash
python3 backend-fastapi/scripts/opendart_supply_graph_neo4j.py \
  --input-csv listed_companies_stock_dart.csv \
  --neo4j-http http://localhost:7474 \
  --neo4j-user neo4j \
  --neo4j-password password \
  --max-companies 999999
```

옵션:
- `--skip-existing`: 이미 `ingested=true`인 회사는 스킵
- `--since YYYYMMDD`: 공시 검색 시작일(기본 `20200101`)
- `--offset N`: CSV에서 앞의 N개 건너뛰기(청크 처리용)
- `--max-companies N`: `offset` 이후 최대 N개 처리
- `--only-stock-codes 005930,009150`: 특정 종목만 처리(디버깅/샘플링)
- `--sleep-ms 200`: 회사 1개 처리 후 200ms 대기(레이트리밋/안정성)

## 4) Neo4j Browser에서 “그리기” (BFS 느낌)

### (1) 특정 회사 1-hop 공급사

```cypher
MATCH (c:Company {stock_code:'005930'})-[r:SUPPLIED_BY]->(s:Company)
RETURN c, r, s
LIMIT 200
```

### (2) 2-hop 공급망(BFS) 경로

```cypher
MATCH p=(c:Company {stock_code:'005930'})-[:SUPPLIED_BY*1..2]->(x:Company)
RETURN p
LIMIT 200
```

## 4-1) “모든 것을 노드로 펼친” 온톨로지 보기

### (1) 회사 → 사업부 → (제품/원재료) → (용도/공급사)

```cypher
MATCH (c:Company {stock_code:'005930'})-[:HAS_DIVISION]->(d:Division)
OPTIONAL MATCH (d)-[p:PRODUCES]->(prod:Product)
OPTIONAL MATCH (d)-[q:PROCURES]->(inp:Input)
OPTIONAL MATCH (inp)-[:USED_FOR]->(u:UseCase)
OPTIONAL MATCH (sup:Company)-[:SUPPLIES_INPUT]->(inp)
RETURN c,d,p,prod,q,inp,u,sup
LIMIT 400
```

### (2) “삼성전자만 보이는 문제” 해결: 교차 연결을 보여주는 쿼리

같은 공급사/같은 Input/Product를 공유하는 회사들이 같이 보이도록 탐색합니다.

```cypher
// 특정 공급사가 공급하는 Input을 여러 회사가 조달하는 패턴
MATCH (sup:Company)<-[:SUPPLIED_BY]-(c:Company)
WITH sup, collect(DISTINCT c)[0..20] AS cs
WHERE size(cs) >= 3
UNWIND cs AS c
MATCH (c)-[:HAS_DIVISION]->(d)-[:PROCURES]->(i:Input)<-[:SUPPLIES_INPUT]-(sup)
RETURN sup, c, d, i
LIMIT 400
```

## 5) 그래프 모델(현재 적재되는 형태)

- 노드: `(:Company {id, corp_code?, stock_code?, name, is_listed? ...})`
  - `id`는 DART 기업이면 `corp_code`, 외부/매칭 실패 공급사는 `ext:...` 형태
- 엣지: `(Company)-[:SUPPLIED_BY {division, item, use, rcept_no, rcept_dt}]->(Company)`
  - “어떤 품목(item)을 어떤 용도(use)로 샀는지”는 관계 프로퍼티로 저장
  - 공급사도 항상 Company 노드로 생성되어 **직접 연결**

## 6) 운영 팁

- 기업 수가 많아지면(OpenDART 3,000+ 회사 등) 네트워크/시간/공시 데이터 품질 이슈로 일부 회사는 추출 실패할 수 있습니다.
- 스크립트는 실패한 회사는 `Company.ingest_error`에 에러를 기록하고 계속 진행합니다.

## 7) Input 카테고리(옵션)

뉴스/리포트가 쌓이면 `Input`이 너무 다양한 텍스트로 늘어나기 때문에, `(:InputCategory)`를 추가해 `Input`을 다중 축으로 태깅해서 볼 수 있습니다.

### (1) 카테고리 적재

```bash
python3 scripts/categorize_inputs_neo4j.py \
  --neo4j-http http://localhost:7474 \
  --neo4j-user neo4j \
  --neo4j-password password
```

※ CSV로만 테스트(Neo4j 없이):

```bash
python3 scripts/categorize_inputs_neo4j.py --input-csv export.csv --dry-run
```

### (2) 조회 예시

```cypher
// Input -> Category 전체 보기(샘플)
MATCH (i:Input)-[r:HAS_CATEGORY]->(c:InputCategory)
RETURN i,r,c
LIMIT 400
```

```cypher
// 특정 회사(삼성전자) 기준: 조달 Input + 카테고리
MATCH (co:Company {stock_code:'005930'})-[:HAS_DIVISION]->(:Division)-[:PROCURES]->(i:Input)
OPTIONAL MATCH (i)-[:HAS_CATEGORY]->(c:InputCategory)
RETURN co,i,c
LIMIT 400
```
