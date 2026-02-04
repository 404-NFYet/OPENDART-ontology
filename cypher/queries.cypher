// 1) 전체 그래프(샘플)
MATCH (c:Company)-[r:SUPPLIED_BY]->(s:Company)
RETURN c, r, s
LIMIT 2000;

// 2) "모든 것을 노드로 펼친" 온톨로지 (회사 1개 예시: 삼성전자)
MATCH (c:Company {stock_code:'005930'})-[:HAS_DIVISION]->(d:Division)
OPTIONAL MATCH (d)-[p:PRODUCES]->(prod:Product)
OPTIONAL MATCH (d)-[q:PROCURES]->(inp:Input)
OPTIONAL MATCH (inp)-[:USED_FOR]->(u:UseCase)
OPTIONAL MATCH (sup:Company)-[:SUPPLIES_INPUT]->(inp)
RETURN c,d,p,prod,q,inp,u,sup
LIMIT 400;

// 3) 연결(degree) 많은 Company Top 50 + 온톨로지 경로 반환(Neo4j 5+)
MATCH (c:Company)
WITH c, COUNT { (c)--() } AS deg
ORDER BY deg DESC
LIMIT 50
WITH collect(c) AS top
CALL {
  WITH top
  UNWIND top AS c
  MATCH p=(c)-[:SUPPLIED_BY]->(:Company)
  RETURN p
  UNION
  WITH top
  UNWIND top AS c
  MATCH p=(c)-[:HAS_DIVISION]->(:Division)-[:PRODUCES]->(:Product)
  RETURN p
  UNION
  WITH top
  UNWIND top AS c
  MATCH p=(c)-[:HAS_DIVISION]->(:Division)-[:PROCURES]->(:Input)-[:USED_FOR]->(:UseCase)
  RETURN p
  UNION
  WITH top
  UNWIND top AS c
  MATCH p=(c)-[:HAS_DIVISION]->(:Division)-[:PROCURES]->(i:Input)<-[:SUPPLIES_INPUT]-(:Company)
  RETURN p
}
RETURN p
LIMIT 5000;

