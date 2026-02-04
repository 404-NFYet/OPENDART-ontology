# Google Finance 뉴스 → 기존 온톨로지에 “붙이고 영향 보기” 예시

이 문서는 **기존 공급망/기업 온톨로지(Company/Division/Product/Input/UseCase + InputCategory)**에,
Google Finance에서 모은 뉴스 링크를 **Article/NewsEvent 레이어로 적재**하고 “영향”을 탐색하는 예시입니다.

> 참고: Google Finance의 “뉴스 리스트”는 페이지에서 동적으로 로딩되는 경우가 많습니다.  
> 자동 수집은 브라우저 자동화가 필요할 수 있고, 운영 환경에선 **뉴스 제공사 API/RSS/라이선스** 사용을 권장합니다.  
> 아래 예시는 “Google Finance에서 보이는 외부 기사 URL”을 입력으로 쓰는 형태입니다.

## 0) TL;DR (우리가 지금까지 한 것)

- **기준 온톨로지(안정 레이어)**: `Company/Division/Product/Input/UseCase` + `InputCategory`(Input 카테고리)
  - Input 카테고리 적재 스크립트: `scripts/categorize_inputs_neo4j.py`
- **뉴스 레이어(변동/누적)**: `Article/NewsEvent` + 기존 노드로의 링크
  - 뉴스 적재 스크립트: `scripts/news_ingest_neo4j.py`
  - 지원 링크:
    - `NewsEvent -> Company` (`MENTIONS`)
    - `NewsEvent -> InputCategory` (`ABOUT_CATEGORY`)
    - 거시/정책/환율: `NewsEvent -> MacroFactor` (`ABOUT_FACTOR`)
    - `MacroFactor -> Jurisdiction` (`APPLIES_TO`)
    - `MacroFactor -> InputCategory` (`AFFECTS_CATEGORY`)
    - `Company -> MacroFactor` (`EXPOSED_TO`, 노출도/민감도)

이 구조의 장점은 **뉴스가 들어와도 기존 온톨로지 노드/관계를 “수정”하기보다 링크만 추가**해서,
나중에 영향도를 **그래프 탐색(거리/카테고리/공급망 확장) + 스코어링**으로 계산할 수 있다는 점입니다.

## 1) 권장 모델(레이어 분리 / 관계)

- **온톨로지(기준 그래프, 안정)**: `Company/Division/Product/Input/UseCase/InputCategory`
- **뉴스 레이어(변동, 누적)**: `Article/NewsEvent` + 기존 노드로의 링크(관계)

```mermaid
classDiagram
  class Company
  class Division
  class Product
  class Input
  class UseCase
  class InputCategory

  class Article
  class NewsEvent
  class MacroFactor
  class Jurisdiction

  Company "1" --> "many" Division : HAS_DIVISION
  Division "1" --> "many" Product : PRODUCES
  Division "1" --> "many" Input : PROCURES
  Input "1" --> "many" UseCase : USED_FOR
  Company "many" --> "many" Input : SUPPLIES_INPUT
  Input "many" --> "many" InputCategory : HAS_CATEGORY

  Article "1" --> "many" NewsEvent : HAS_EVENT
  NewsEvent "many" --> "many" Company : MENTIONS
  NewsEvent "many" --> "many" InputCategory : ABOUT_CATEGORY
  NewsEvent "many" --> "many" MacroFactor : ABOUT_FACTOR
  MacroFactor "many" --> "many" Jurisdiction : APPLIES_TO
  Company "many" --> "many" MacroFactor : EXPOSED_TO
  MacroFactor "many" --> "many" InputCategory : AFFECTS_CATEGORY
```

핵심은 **뉴스가 들어와도 기존 Company/Input 등을 “수정”하기보다**, `NewsEvent`가 기존 노드를 가리키게 해서
나중에 “영향”을 그래프 탐색/스코어링으로 계산하는 방식입니다.

## 2) 준비물(선택 포함)

- Neo4j가 떠 있어야 함 (`docker-compose.yml` 참고)
- 기준 온톨로지 적재가 되어 있어야 “영향 탐색(공급망 확장)”이 의미가 있음
  - 적재 스크립트: `scripts/opendart_supply_graph_neo4j.py`
- Input 카테고리(`InputCategory`)는 “뉴스 도메인 태깅 → 공급망 영향 확장”에 유용
  - 적재 스크립트: `scripts/categorize_inputs_neo4j.py`

## 3) Input 카테고리 태깅(옵션이지만 추천)

`Input`이 텍스트로 다양하게 늘어날수록(뉴스/리포트 누적) 도메인 연결이 어려워서,
`(:Input)-[:HAS_CATEGORY]->(:InputCategory)`를 먼저 붙여두는 게 좋습니다.

```bash
python3 scripts/categorize_inputs_neo4j.py \
  --neo4j-http http://localhost:7474 \
  --neo4j-user neo4j \
  --neo4j-password password
```

CSV로만 규칙 결과 확인(Neo4j 없이):

```bash
python3 scripts/categorize_inputs_neo4j.py --input-csv export.csv --dry-run
```

## 4) 예시 데이터(뉴스 샘플 JSONL)

`examples/news_google_finance_sample.jsonl`은 Google Finance에서 보이는 기사 링크(외부 URL) 2개를 예시로 넣어둔 샘플입니다.

- DIGITIMES(2026-02-04): “Giheung 캠퍼스 R&D 센터 관련”
- Samsung Newsroom(2024-11-18): “NRD-K milestone”

이 두 건 모두 `input_categories=["domain:ElectronicsSemicon"]`로 태깅해 “반도체/전자” 카테고리로 연결합니다.

### 4-1) JSONL 스키마(핵심 필드만)

한 줄에 기사 1개(JSON)이고, `events[]`에 “뉴스 이벤트(한글 type_ko 포함)”를 넣습니다.

- `events[].companies[]`: 회사 연결(가능하면 `stock_code`나 `corp_code`로)
- `events[].input_categories[]`: 도메인/산업 카테고리(예: `domain:ElectronicsSemicon`)
- `events[].factors[]`: 거시/정책/환율 같은 요인(`MacroFactor`) + 관할권 + 영향을 받는 카테고리
- `events[].exposures[]`: 기업별 노출도(`EXPOSED_TO`)를 명시적으로 추가하고 싶을 때 사용

## 5) Neo4j에 적재(Article/NewsEvent 레이어 + 거시요인)

```bash
python3 scripts/news_ingest_neo4j.py \
  --neo4j-http http://localhost:7474 \
  --neo4j-user neo4j \
  --neo4j-password password \
  --input-jsonl examples/news_google_finance_sample.jsonl
```

드라이런:

```bash
python3 scripts/news_ingest_neo4j.py --input-jsonl examples/news_google_finance_sample.jsonl --dry-run
```

## 6) “붙인 결과”를 그래프에서 보기

### (1) 기사/이벤트/회사/카테고리/거시요인

```cypher
MATCH (a:Article)-[:HAS_EVENT]->(e:NewsEvent)
OPTIONAL MATCH (e)-[m:MENTIONS]->(c:Company)
OPTIONAL MATCH (e)-[ac:ABOUT_CATEGORY]->(cat:InputCategory)
OPTIONAL MATCH (e)-[af:ABOUT_FACTOR]->(f:MacroFactor)
OPTIONAL MATCH (f)-[:APPLIES_TO]->(j:Jurisdiction)
OPTIONAL MATCH (c)-[ex:EXPOSED_TO]->(f)
RETURN a, e, m, c, ac, cat, af, f, j, ex
LIMIT 400;
```

### (2) 반도체/전자(카테고리) 뉴스만 보기

```cypher
MATCH (e:NewsEvent)-[:ABOUT_CATEGORY]->(:InputCategory {id:'domain:ElectronicsSemicon'})
OPTIONAL MATCH (e)-[:MENTIONS]->(c:Company)
RETURN e,c
LIMIT 400;
```

## 7) “영향 보기” 예시(공급망까지 확장)

아이디어: 이벤트가 특정 `Company`와 특정 `InputCategory`에 붙으면,
그 회사가 실제로 조달(`PROCURES`)하는 Input 중 **해당 카테고리**를 가진 것들을 찾고,
그 Input을 공급(`SUPPLIES_INPUT`)하는 공급사까지 확장합니다.

```cypher
// 특정 NewsEvent(id=$event_id)가 "반도체/전자"와 연결되었을 때,
// (이벤트가 언급한) 회사들의 반도체/전자 Input 조달 + 공급사까지 펼치기
MATCH (e:NewsEvent {id:$event_id})
MATCH (e)-[:ABOUT_CATEGORY]->(:InputCategory {id:'domain:ElectronicsSemicon'})
OPTIONAL MATCH (e)-[:MENTIONS]->(co:Company)
WITH e, collect(DISTINCT co) AS cos
UNWIND cos AS co
MATCH (co)-[:HAS_DIVISION]->(:Division)-[:PROCURES]->(i:Input)-[:HAS_CATEGORY]->(:InputCategory {id:'domain:ElectronicsSemicon'})
OPTIONAL MATCH (sup:Company)-[:SUPPLIES_INPUT]->(i)
RETURN e, co, i, sup
LIMIT 400;
```

### 7-1) 파라미터 에러(Neo.ClientError.Statement.ParameterMissing) 해결

위 쿼리에서 `$event_id`를 안 주면 다음 에러가 납니다:

- `Expected parameter(s): event_id`

해결 방법 1) 이벤트 id 조회 후 파라미터 설정:

```cypher
MATCH (e:NewsEvent)
RETURN e.id AS event_id, e.type_ko AS type_ko, e.type AS type, e.reported_at AS reported_at
ORDER BY reported_at DESC
LIMIT 20;
```

```cypher
:param event_id => 'art:...:e0';
```

해결 방법 2) 파라미터 없이 전체 이벤트에 대해 실행(샘플):

```cypher
MATCH (e:NewsEvent)-[:ABOUT_CATEGORY]->(:InputCategory {id:'domain:ElectronicsSemicon'})
OPTIONAL MATCH (e)-[:MENTIONS]->(co:Company)
WITH e, collect(DISTINCT co) AS cos
UNWIND cos AS co
MATCH (co)-[:HAS_DIVISION]->(:Division)-[:PROCURES]->(i:Input)-[:HAS_CATEGORY]->(:InputCategory {id:'domain:ElectronicsSemicon'})
OPTIONAL MATCH (sup:Company)-[:SUPPLIES_INPUT]->(i)
RETURN e, co, i, sup
LIMIT 400;
```

## 8) “거시/정책/환율”을 붙이는 방식(권장)

도메인(InputCategory)만으로는 환율/금리/정책 같은 거시 이슈를 충분히 표현하기 어려워서,
`MacroFactor/Jurisdiction` 축을 추가하고 다음처럼 연결합니다:

```mermaid
graph LR
  A[기사(Article)] -->|HAS_EVENT| E[뉴스 이벤트(NewsEvent)]
  E -->|ABOUT_FACTOR| F[거시요인(MacroFactor)]
  F -->|APPLIES_TO| J[관할권(Jurisdiction)]
  E -->|MENTIONS| C[기업(Company)]

  C -->|EXPOSED_TO| F
  F -->|AFFECTS_CATEGORY| IC[입력 카테고리(InputCategory)]
  IC -->|HAS_CATEGORY| I[원재료/부품(Input)]
  C -->|HAS_DIVISION| D[사업부(Division)]
  D -->|PROCURES| I
```

예:
- `FX:KRWUSD`(원/달러 환율), `RATE:KOR_BASE`(기준금리), `POLICY:US_EXPORT_CONTROL_*`(수출통제) 등을 `MacroFactor`로 둠
- 기업별 “노출도”는 `(:Company)-[:EXPOSED_TO {direction, weight, rationale}]->(:MacroFactor)`로 관리

## 9) Mermaid로 “인스턴스(예시)” 보기

```mermaid
graph LR
  A[Article: DIGITIMES 2026-02-04] -->|HAS_EVENT| E[NewsEvent: SemiconductorR&D_Facility]
  E -->|MENTIONS| C[Company: 삼성전자(005930)]
  E -->|ABOUT_CATEGORY| CAT[InputCategory: domain:ElectronicsSemicon]
  E -->|ABOUT_FACTOR| F[MacroFactor: POLICY:US_EXPORT_CONTROL_AI_CHIPS]

  C -->|HAS_DIVISION| D[Division: (existing)]
  D -->|PROCURES| I[Input: (existing, semicon/electronics)]
  I -->|HAS_CATEGORY| CAT
  S[Company: (supplier)] -->|SUPPLIES_INPUT| I
```

이렇게 붙여두면, 뉴스가 누적될수록 “어떤 회사/카테고리에서 이벤트가 많아졌는지”, “그 이벤트가 공급망 어느 구간까지 영향을 줄 수 있는지”를
그래프 탐색으로 쉽게 확장할 수 있습니다.

## 10) 웹 시각화(선택)

`web-neo4j-viz`에서 예제 쿼리를 실행해 볼 수 있습니다. 예제 키:

- `news-layer`: Article/Event/Company/Category/MacroFactor를 한 번에 보기
- `macro-factors`: 거시요인 중심으로 보기
- `news-semicon-impact`: 반도체/전자 카테고리 뉴스 → 조달 Input/공급사까지 펼치기
