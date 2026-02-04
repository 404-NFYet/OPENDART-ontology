#!/usr/bin/env python3
"""
Ingest news Articles + Events into Neo4j and link them to the existing ontology.

Model (news layer):
  (:Article {id, url, title, source, published_at, fetched_at})
    -[:HAS_EVENT]-> (:NewsEvent {id, type, reported_at, occurred_at?, confidence})
    -[:MENTIONS {confidence, note?}]-> (:Company|:Input|:UseCase|:Division|:Product|:InputCategory ...)
    -[:ABOUT_FACTOR {confidence}]-> (:MacroFactor {id, type, name})

This script keeps it minimal on purpose:
  - It links events to (:Company) primarily via stock_code or corp_code; falls back to an ext id.
  - It links events to (:InputCategory) by id (e.g. "domain:ElectronicsSemicon").
  - It optionally links events to (:MacroFactor) and connects macro factors to (:Jurisdiction) / (:InputCategory).
  - It optionally writes (:Company)-[:EXPOSED_TO]->(:MacroFactor) when provided in the input.

Input format: JSONL; each line is an article object like:
{
  "url": "...",
  "title": "...",
  "source": "Digitimes",
  "published_at": "2026-02-04T00:00:00+09:00",
  "events": [
    {
      "type": "SemiconductorR&D",
      "type_ko": "반도체 R&D",
      "reported_at": "2026-02-04T08:00:00+09:00",
      "confidence": 0.65,
      "companies": [{"stock_code":"005930","name":"삼성전자"}],
      "input_categories": ["domain:ElectronicsSemicon"],
      "factors": [
        {
          "id": "POLICY:US_EXPORT_CONTROL_AI_CHIPS",
          "type": "Policy",
          "name": "미국 AI 반도체 수출통제",
          "jurisdictions": [{"id":"US","name":"United States"}],
          "affects_input_categories": ["domain:ElectronicsSemicon"]
        }
      ],
      "exposures": [
        {
          "company": {"stock_code":"005930","name":"삼성전자"},
          "factor_id": "POLICY:US_EXPORT_CONTROL_AI_CHIPS",
          "direction": -1,
          "weight": 0.7,
          "rationale": "대미 수출/고성능 반도체 규제 민감",
          "confidence": 0.6
        }
      ]
    }
  ]
}
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import urllib.parse
import urllib.request
from typing import Any, Iterable


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat()


def _sha1(s: str) -> str:
    return hashlib.sha1((s or "").encode("utf-8")).hexdigest()


def _neo4j_commit(neo4j_http: str, neo4j_user: str, neo4j_password: str, statement: str, parameters: dict) -> dict:
    url = urllib.parse.urljoin(neo4j_http.rstrip("/") + "/", "db/neo4j/tx/commit")
    payload = {"statements": [{"statement": statement, "parameters": parameters}]}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "opendart-ontology/news-ingest/1.0",
        },
        method="POST",
    )
    auth = f"{neo4j_user}:{neo4j_password}".encode("utf-8")
    req.add_header("Authorization", "Basic " + base64.b64encode(auth).decode("ascii"))
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    obj = json.loads(raw)
    if obj.get("errors"):
        raise RuntimeError(f"Neo4j error: {obj['errors'][0]}")
    return obj


def _iter_jsonl(path: str) -> Iterable[dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            yield json.loads(ln)


def _coalesce_company_id(company: dict[str, Any]) -> str:
    corp_code = (company.get("corp_code") or "").strip()
    if corp_code:
        return corp_code
    stock_code = (company.get("stock_code") or "").strip()
    if stock_code:
        return f"stock:{stock_code}"
    name = (company.get("name") or "").strip()
    if name:
        return f"ext:{_sha1(name)[:12]}"
    return f"ext:{_sha1(json.dumps(company, ensure_ascii=False))[:12]}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest news Article/Event layer into Neo4j.")
    parser.add_argument("--neo4j-http", default=os.environ.get("NEO4J_HTTP", "http://localhost:7474"))
    parser.add_argument("--neo4j-user", default=os.environ.get("NEO4J_USER", "neo4j"))
    parser.add_argument("--neo4j-password", default=os.environ.get("NEO4J_PASSWORD", "password"))
    parser.add_argument("--input-jsonl", required=True, help="JSONL path (see docstring)")
    parser.add_argument("--dry-run", action="store_true", help="Parse and print stats only (no Neo4j writes)")
    parser.add_argument("--source-tag", default="news", help="Written into relationship.source")
    args = parser.parse_args()

    articles = list(_iter_jsonl(args.input_jsonl))
    now = _now_iso()

    # Normalize into UNWIND-friendly rows.
    article_rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    mention_company_rows: list[dict[str, Any]] = []
    about_cat_rows: list[dict[str, Any]] = []
    factor_rows: list[dict[str, Any]] = []
    about_factor_rows: list[dict[str, Any]] = []
    jurisdiction_rows: list[dict[str, Any]] = []
    applies_to_rows: list[dict[str, Any]] = []
    affects_cat_rows: list[dict[str, Any]] = []
    exposure_rows: list[dict[str, Any]] = []

    for a in articles:
        url = (a.get("url") or "").strip()
        if not url:
            continue
        article_id = f"art:{_sha1(url)[:16]}"
        article_rows.append(
            {
                "id": article_id,
                "url": url,
                "title": (a.get("title") or "").strip(),
                "source": (a.get("source") or "").strip(),
                "published_at": (a.get("published_at") or "").strip(),
            }
        )

        events = a.get("events") or []
        for idx, e in enumerate(events):
            event_id = f"{article_id}:e{idx}"
            event_rows.append(
                {
                    "id": event_id,
                    "article_id": article_id,
                    "type": (e.get("type") or "Unknown").strip(),
                    "type_ko": (e.get("type_ko") or "").strip(),
                    "reported_at": (e.get("reported_at") or a.get("published_at") or "").strip(),
                    "occurred_at": (e.get("occurred_at") or "").strip(),
                    "confidence": float(e.get("confidence") or 0.5),
                }
            )

            for co in (e.get("companies") or []):
                mention_company_rows.append(
                    {
                        "event_id": event_id,
                        "company_id": _coalesce_company_id(co),
                        "corp_code": (co.get("corp_code") or "").strip() or None,
                        "stock_code": (co.get("stock_code") or "").strip() or None,
                        "name": (co.get("name") or "").strip() or None,
                        "confidence": float(co.get("confidence") or e.get("confidence") or 0.6),
                    }
                )

            for cat_id in (e.get("input_categories") or []):
                cat_id = (cat_id or "").strip()
                if not cat_id:
                    continue
                about_cat_rows.append(
                    {
                        "event_id": event_id,
                        "category_id": cat_id,
                        "confidence": float(e.get("confidence") or 0.6),
                    }
                )

            for fobj in (e.get("factors") or []):
                if isinstance(fobj, str):
                    fobj = {"id": fobj}
                fid = (fobj.get("id") or "").strip()
                if not fid:
                    continue
                factor_rows.append(
                    {
                        "id": fid,
                        "type": (fobj.get("type") or "").strip(),
                        "name": (fobj.get("name") or "").strip(),
                    }
                )
                about_factor_rows.append(
                    {
                        "event_id": event_id,
                        "factor_id": fid,
                        "confidence": float(e.get("confidence") or 0.6),
                    }
                )

                for j in (fobj.get("jurisdictions") or []):
                    if isinstance(j, str):
                        j = {"id": j}
                    jid = (j.get("id") or "").strip()
                    if not jid:
                        continue
                    jurisdiction_rows.append({"id": jid, "name": (j.get("name") or "").strip()})
                    applies_to_rows.append({"factor_id": fid, "jurisdiction_id": jid})

                for cat_id in (fobj.get("affects_input_categories") or []):
                    cat_id = (cat_id or "").strip()
                    if not cat_id:
                        continue
                    affects_cat_rows.append({"factor_id": fid, "category_id": cat_id})

            for ex in (e.get("exposures") or []):
                factor_id = (ex.get("factor_id") or "").strip()
                if not factor_id:
                    continue
                company_obj = ex.get("company") or {}
                exposure_rows.append(
                    {
                        "company_id": _coalesce_company_id(company_obj),
                        "corp_code": (company_obj.get("corp_code") or "").strip() or None,
                        "stock_code": (company_obj.get("stock_code") or "").strip() or None,
                        "name": (company_obj.get("name") or "").strip() or None,
                        "factor_id": factor_id,
                        "direction": int(ex.get("direction") or 0),
                        "weight": float(ex.get("weight") or 0.5),
                        "rationale": (ex.get("rationale") or "").strip(),
                        "confidence": float(ex.get("confidence") or e.get("confidence") or 0.6),
                    }
                )

    if args.dry_run:
        print(
            "articles="
            f"{len(article_rows)} events={len(event_rows)} "
            f"company_links={len(mention_company_rows)} category_links={len(about_cat_rows)} "
            f"factor_links={len(about_factor_rows)} exposures={len(exposure_rows)}"
        )
        return

    # Constraints (id uniqueness).
    _neo4j_commit(args.neo4j_http, args.neo4j_user, args.neo4j_password, "CREATE CONSTRAINT article_id IF NOT EXISTS FOR (a:Article) REQUIRE a.id IS UNIQUE", {})
    _neo4j_commit(args.neo4j_http, args.neo4j_user, args.neo4j_password, "CREATE CONSTRAINT newsevent_id IF NOT EXISTS FOR (e:NewsEvent) REQUIRE e.id IS UNIQUE", {})
    _neo4j_commit(args.neo4j_http, args.neo4j_user, args.neo4j_password, "CREATE CONSTRAINT macrofactor_id IF NOT EXISTS FOR (f:MacroFactor) REQUIRE f.id IS UNIQUE", {})
    _neo4j_commit(args.neo4j_http, args.neo4j_user, args.neo4j_password, "CREATE CONSTRAINT jurisdiction_id IF NOT EXISTS FOR (j:Jurisdiction) REQUIRE j.id IS UNIQUE", {})

    # Upsert articles.
    _neo4j_commit(
        args.neo4j_http,
        args.neo4j_user,
        args.neo4j_password,
        """
        UNWIND $rows AS row
        MERGE (a:Article {id: row.id})
        SET a.url = row.url,
            a.title = row.title,
            a.source = row.source,
            a.published_at = row.published_at,
            a.fetched_at = $now
        """,
        {"rows": article_rows, "now": now},
    )

    # Upsert events + connect.
    _neo4j_commit(
        args.neo4j_http,
        args.neo4j_user,
        args.neo4j_password,
        """
        UNWIND $rows AS row
        MATCH (a:Article {id: row.article_id})
        MERGE (e:NewsEvent {id: row.id})
        SET e.type = row.type,
            e.type_ko = row.type_ko,
            e.reported_at = row.reported_at,
            e.occurred_at = row.occurred_at,
            e.confidence = row.confidence,
            e.updated_at = $now
        MERGE (a)-[:HAS_EVENT]->(e)
        """,
        {"rows": event_rows, "now": now},
    )

    # Event -> Company links (create Company node if not found; prefer existing by corp_code/stock_code when possible).
    _neo4j_commit(
        args.neo4j_http,
        args.neo4j_user,
        args.neo4j_password,
        """
        UNWIND $rows AS row
        MATCH (e:NewsEvent {id: row.event_id})
        CALL {
          WITH row
          // Prefer linking to an existing Company by corp_code or stock_code.
          OPTIONAL MATCH (c1:Company {id: row.corp_code})
          WITH row, c1
          OPTIONAL MATCH (c2:Company {stock_code: row.stock_code})
          WITH row, coalesce(c1, c2) AS found
          RETURN found
        }
        WITH e, row, found
        CALL {
          WITH row, found
          WITH row, (case when found is null then row.company_id else found.id end) AS cid, found
          MERGE (c:Company {id: cid})
          SET c.name = coalesce(c.name, row.name),
              c.stock_code = coalesce(c.stock_code, row.stock_code),
              c.corp_code = coalesce(c.corp_code, row.corp_code),
              c.updated_at = $now
          RETURN c
        }
        WITH e, row, c
        MERGE (e)-[r:MENTIONS]->(c)
        SET r.source = $source,
            r.confidence = row.confidence,
            r.updated_at = $now
        """,
        {"rows": mention_company_rows, "now": now, "source": args.source_tag},
    )

    # Event -> InputCategory links.
    _neo4j_commit(
        args.neo4j_http,
        args.neo4j_user,
        args.neo4j_password,
        """
        UNWIND $rows AS row
        MATCH (e:NewsEvent {id: row.event_id})
        MERGE (c:InputCategory {id: row.category_id})
        SET c.updated_at = $now
        MERGE (e)-[r:ABOUT_CATEGORY]->(c)
        SET r.source = $source,
            r.confidence = row.confidence,
            r.updated_at = $now
        """,
        {"rows": about_cat_rows, "now": now, "source": args.source_tag},
    )

    # Macro factors.
    if factor_rows:
        _neo4j_commit(
            args.neo4j_http,
            args.neo4j_user,
            args.neo4j_password,
            """
            UNWIND $rows AS row
            MERGE (f:MacroFactor {id: row.id})
            SET f.type = coalesce(row.type, f.type),
                f.name = coalesce(row.name, f.name),
                f.updated_at = $now
            """,
            {"rows": factor_rows, "now": now},
        )

    if jurisdiction_rows:
        _neo4j_commit(
            args.neo4j_http,
            args.neo4j_user,
            args.neo4j_password,
            """
            UNWIND $rows AS row
            MERGE (j:Jurisdiction {id: row.id})
            SET j.name = coalesce(nullif(row.name,''), j.name),
                j.updated_at = $now
            """,
            {"rows": jurisdiction_rows, "now": now},
        )

    if applies_to_rows:
        _neo4j_commit(
            args.neo4j_http,
            args.neo4j_user,
            args.neo4j_password,
            """
            UNWIND $rows AS row
            MATCH (f:MacroFactor {id: row.factor_id})
            MATCH (j:Jurisdiction {id: row.jurisdiction_id})
            MERGE (f)-[:APPLIES_TO]->(j)
            """,
            {"rows": applies_to_rows},
        )

    if affects_cat_rows:
        _neo4j_commit(
            args.neo4j_http,
            args.neo4j_user,
            args.neo4j_password,
            """
            UNWIND $rows AS row
            MATCH (f:MacroFactor {id: row.factor_id})
            MERGE (c:InputCategory {id: row.category_id})
            SET c.updated_at = $now
            MERGE (f)-[:AFFECTS_CATEGORY]->(c)
            """,
            {"rows": affects_cat_rows, "now": now},
        )

    if about_factor_rows:
        _neo4j_commit(
            args.neo4j_http,
            args.neo4j_user,
            args.neo4j_password,
            """
            UNWIND $rows AS row
            MATCH (e:NewsEvent {id: row.event_id})
            MATCH (f:MacroFactor {id: row.factor_id})
            MERGE (e)-[r:ABOUT_FACTOR]->(f)
            SET r.source = $source,
                r.confidence = row.confidence,
                r.updated_at = $now
            """,
            {"rows": about_factor_rows, "now": now, "source": args.source_tag},
        )

    if exposure_rows:
        _neo4j_commit(
            args.neo4j_http,
            args.neo4j_user,
            args.neo4j_password,
            """
            UNWIND $rows AS row
            CALL {
              WITH row
              OPTIONAL MATCH (c1:Company {id: row.corp_code})
              WITH row, c1
              OPTIONAL MATCH (c2:Company {stock_code: row.stock_code})
              WITH row, coalesce(c1, c2) AS found
              RETURN found
            }
            WITH row, found
            CALL {
              WITH row, found
              WITH row, (case when found is null then row.company_id else found.id end) AS cid
              MERGE (c:Company {id: cid})
              SET c.name = coalesce(c.name, row.name),
                  c.stock_code = coalesce(c.stock_code, row.stock_code),
                  c.corp_code = coalesce(c.corp_code, row.corp_code),
                  c.updated_at = $now
              RETURN c
            }
            WITH row, c
            MATCH (f:MacroFactor {id: row.factor_id})
            MERGE (c)-[r:EXPOSED_TO]->(f)
            SET r.source = $source,
                r.direction = row.direction,
                r.weight = row.weight,
                r.rationale = row.rationale,
                r.confidence = row.confidence,
                r.updated_at = $now
            """,
            {"rows": exposure_rows, "now": now, "source": args.source_tag},
        )

    print(
        "Done. "
        f"articles={len(article_rows)} events={len(event_rows)} "
        f"company_links={len(mention_company_rows)} category_links={len(about_cat_rows)} "
        f"factor_links={len(about_factor_rows)} exposures={len(exposure_rows)}"
    )


if __name__ == "__main__":
    main()
