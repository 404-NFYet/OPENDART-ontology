# Neo4j Supply Graph Explorer (Vercel)

간단한 Cypher 실행 UI + 그래프 렌더링을 제공하는 정적 웹앱입니다.
Vercel에 배포하면 팀원들과 공유할 수 있습니다.

## 1) 환경변수

Vercel Project Settings → Environment Variables에 아래 값을 추가하세요.

- `NEO4J_URI`
- `NEO4J_USER`
- `NEO4J_PASSWORD`
- (선택) `MAX_RECORDS` (기본 1000)

> 외부에서 접근 가능한 Neo4j 주소가 필요합니다 (Neo4j Aura 등).

## 2) 로컬 테스트 (선택)

```bash
cd web-neo4j-viz
npm install
NEO4J_URI=neo4j://... NEO4J_USER=neo4j NEO4J_PASSWORD=... \
  npx vercel dev
```

## 3) 배포

Vercel Deploy 스크립트를 사용합니다.

```bash
bash /Users/jinsuhhur/.codex/skills/vercel-deploy/scripts/deploy.sh web-neo4j-viz
```
