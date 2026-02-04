# OpenDART → Neo4j Ontology (Export Folder)

이 폴더(`opendart-ontology/`)는 **별도 레포로 그대로 옮겨도 동작**하도록, OpenDART 기반 온톨로지/공급망 그래프 구축에 필요한 파일만 모아둔 “export” 세트입니다.

## 구성

- `scripts/opendart_supply_graph_neo4j.py`: `listed_companies_stock_dart.csv` → Neo4j 적재(풀 온톨로지)
- `scripts/opendart_bfs_ontology.py`: (옵션) OpenDART에서 BFS로 Mermaid 그래프 생성
- `docs/opendart-neo4j-supply-graph.md`: 실행/쿼리 가이드
- `docs/dart-ontology-mermaid.md`: Mermaid 예시(문서용)
- `docker-compose.yml`: Neo4j 단독 실행용

## 빠른 시작

1) Neo4j 실행
```bash
docker compose up -d
```

2) OpenDART API 키 설정
```bash
export OPENDART_API_KEY="YOUR_KEY"
```

3) 적재 실행
```bash
python3 scripts/opendart_supply_graph_neo4j.py \
  --input-csv listed_companies_stock_dart.csv \
  --neo4j-http http://localhost:7474 \
  --neo4j-user neo4j \
  --neo4j-password password \
  --skip-existing \
  --sleep-ms 100 \
  --max-companies 999999
```

4) 시각화
- `http://localhost:7474/browser/` 접속 후, `docs/opendart-neo4j-supply-graph.md`의 Cypher 실행

## CSV

이 export 폴더에는 `listed_companies_stock_dart.csv`를 포함하지 않았습니다.
새 레포로 옮길 때는 동일 경로에 CSV를 함께 두거나, `--input-csv`로 위치를 지정하세요.

