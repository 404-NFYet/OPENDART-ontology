#!/usr/bin/env python3
"""
Categorize (:Input) nodes and attach (:InputCategory) nodes in Neo4j.

Design:
  - Adds nodes: (:InputCategory {id, axis, code, name})
  - Adds rels:  (:Input)-[:HAS_CATEGORY {source, confidence, rule, updated_at}]->(:InputCategory)

Run:
  python3 scripts/categorize_inputs_neo4j.py \
    --neo4j-http http://localhost:7474 \
    --neo4j-user neo4j --neo4j-password password

Dry-run (no Neo4j needed):
  python3 scripts/categorize_inputs_neo4j.py --input-csv export.csv --dry-run
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass(frozen=True)
class InputRow:
    input_id: Optional[str]
    name: str


@dataclass(frozen=True)
class CategoryDef:
    axis: str  # "kind" | "domain"
    code: str
    name: str

    @property
    def id(self) -> str:
        return f"{self.axis}:{self.code}"


@dataclass(frozen=True)
class CategoryHit:
    category: CategoryDef
    confidence: float
    rule: str


KIND_RAW_MATERIAL = CategoryDef(axis="kind", code="RawMaterial", name="원재료/소재")
KIND_COMPONENT = CategoryDef(axis="kind", code="Component", name="부품")
KIND_MODULE_ASSEMBLY = CategoryDef(axis="kind", code="ModuleAssembly", name="모듈/조립품")
KIND_EQUIPMENT_TOOLING = CategoryDef(axis="kind", code="EquipmentTooling", name="장비/치공구/금형")
KIND_PACKAGING = CategoryDef(axis="kind", code="Packaging", name="포장재")
KIND_CONSUMABLE = CategoryDef(axis="kind", code="Consumable", name="소모품/케미컬")
KIND_GENERIC_ETC = CategoryDef(axis="kind", code="GenericEtc", name="기타/불명확(…외/…등)")

DOMAIN_ELECTRONICS_SEMICON = CategoryDef(axis="domain", code="ElectronicsSemicon", name="반도체/전자")
DOMAIN_DISPLAY_GLASS = CategoryDef(axis="domain", code="DisplayGlass", name="디스플레이/유리")
DOMAIN_BATTERY_ENERGY = CategoryDef(axis="domain", code="BatteryEnergy", name="배터리/에너지")
DOMAIN_CHEMICAL_MATERIALS = CategoryDef(axis="domain", code="ChemicalMaterials", name="화학/소재")
DOMAIN_METAL_MATERIALS = CategoryDef(axis="domain", code="MetalMaterials", name="금속/소재")
DOMAIN_MECHANICAL = CategoryDef(axis="domain", code="Mechanical", name="기계/기구")
DOMAIN_PHARMA_BIO = CategoryDef(axis="domain", code="PharmaBio", name="제약/바이오")
DOMAIN_TOBACCO_FOOD = CategoryDef(axis="domain", code="TobaccoFood", name="담배/식품")


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat()


def _read_input_csv(path: str) -> list[InputRow]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise SystemExit(f"Empty CSV: {path}")

        has_id = "id" in reader.fieldnames or "input_id" in reader.fieldnames
        name_col = "name" if "name" in reader.fieldnames else reader.fieldnames[0]
        out: list[InputRow] = []
        for row in reader:
            name = (row.get(name_col) or "").strip()
            if not name:
                continue
            input_id = None
            if has_id:
                input_id = (row.get("id") or row.get("input_id") or "").strip() or None
            out.append(InputRow(input_id=input_id, name=name))
        return out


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
            "User-Agent": "opendart-ontology/input-categorizer/1.0",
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


def _neo4j_fetch_inputs(neo4j_http: str, neo4j_user: str, neo4j_password: str) -> list[InputRow]:
    obj = _neo4j_commit(
        neo4j_http,
        neo4j_user,
        neo4j_password,
        "MATCH (i:Input) RETURN i.id AS id, i.name AS name ORDER BY i.name",
        {},
    )
    data = obj.get("results", [{}])[0].get("data", [])
    out: list[InputRow] = []
    for rec in data:
        row = rec.get("row") or []
        if len(row) != 2:
            continue
        input_id, name = row
        if name:
            out.append(InputRow(input_id=str(input_id) if input_id else None, name=str(name)))
    return out


def _compile_rules() -> list[tuple[re.Pattern[str], CategoryHit]]:
    rules: list[tuple[re.Pattern[str], CategoryHit]] = []

    def add(pattern: str, category: CategoryDef, confidence: float, rule: str) -> None:
        rules.append((re.compile(pattern, re.IGNORECASE), CategoryHit(category=category, confidence=confidence, rule=rule)))

    # kind
    add(r"(?:\bbox\b|\bcarton\b|\blabel\b|\btape\b|\btray\b|\bpack(?:age|ing)?\b|포장|박스|골판지|라벨|테이프|완충|원지)", KIND_PACKAGING, 0.9, "kind:packaging")
    add(r"(?:equipment|tool|jig|fixture|mold|mould|설비|장비|치공구|금형)", KIND_EQUIPMENT_TOOLING, 0.9, "kind:equipment")
    add(r"(?:\bmodule\b|모듈|ass[' ]?y|assy|assembly|ctrlbox)", KIND_MODULE_ASSEMBLY, 0.85, "kind:module_assembly")
    add(r"(?:\b(?:ic|chip|pcb|fpcb|fpca|mmic)\b|센서|sensor|connector|케이블|cable|wire|harness|actuator|adaptor|adapter|antenna|모터|motor|image sensor|카메라)", KIND_COMPONENT, 0.8, "kind:component")
    add(r"(?:acid|resin|oxide|powder|foil|ingot|monomer|polymer|solvent|수지|원료|동박|규사|소다회|파유리)", KIND_RAW_MATERIAL, 0.75, "kind:raw_material")
    add(r"(?:chemical|ipa\b|acetone|toluene|xylene|methanol|ethanol|ammonia|peroxide|h2o2)", KIND_CONSUMABLE, 0.7, "kind:consumable")
    add(r"(?:\betc\b|기타|원재료외|.*(?:외|등)$)", KIND_GENERIC_ETC, 0.7, "kind:generic_etc")

    # domain
    add(r"(?:\b(?:wafer|chip|ic|soc|npu|gpu|dram|nand|hbm|package|substrate|leadframe|pcb|fpcb|fpca|mmic)\b|반도체|엑시노스|스냅드래곤)", DOMAIN_ELECTRONICS_SEMICON, 0.85, "domain:electronics_semicon")
    add(r"(?:\b(?:oled|lcd|panel|display|tft|blu)\b|cover glass|pvb|편광|필름)", DOMAIN_DISPLAY_GLASS, 0.75, "domain:display_glass")
    add(r"(?:2차전지|배터리|전지|ess|pcs|cathode|anode|electrolyte|separator)", DOMAIN_BATTERY_ENERGY, 0.85, "domain:battery_energy")
    add(r"(?:acid|resin|solvent|monomer|polymer|epoxy|adhesive|additive|chemical|수지|가소제|슬러그)", DOMAIN_CHEMICAL_MATERIALS, 0.7, "domain:chemical_materials")
    add(r"(?:\b(?:copper|aluminum|aluminium|nickel|cobalt|manganese|lithium|tin|silver|gold|iron|steel)\b|동박|알루미늄|니켈|코발트|망간|리튬|규소강판|고철)", DOMAIN_METAL_MATERIALS, 0.8, "domain:metal_materials")
    add(r"(?:bearing|gear|screw|bolt|nut|spring|shaft|forging|housing|bracket|frame|bellows|filter|injection|사출|가공|기구|하우징|케이스|프레임|브라켓)", DOMAIN_MECHANICAL, 0.7, "domain:mechanical")
    add(r"(?:citrate|sulfate|api\b|media\b|fbs\b|cell|pharma|drug|정제|주사|캡슐)", DOMAIN_PHARMA_BIO, 0.6, "domain:pharma_bio")
    add(r"(?:담배|잎담배|담배부원료|맛동산)", DOMAIN_TOBACCO_FOOD, 0.8, "domain:tobacco_food")

    return rules


def categorize_input(name: str, rules: list[tuple[re.Pattern[str], CategoryHit]]) -> list[CategoryHit]:
    n = (name or "").strip()
    if not n:
        return []

    hits: list[CategoryHit] = []
    for pat, hit in rules:
        if pat.search(n):
            hits.append(hit)

    # Keep at most 1 per axis (highest confidence).
    best_by_axis: dict[str, CategoryHit] = {}
    for h in hits:
        prev = best_by_axis.get(h.category.axis)
        if prev is None or h.confidence > prev.confidence:
            best_by_axis[h.category.axis] = h
    return list(best_by_axis.values())


def _batched(it: list[dict], n: int) -> Iterable[list[dict]]:
    for i in range(0, len(it), n):
        yield it[i : i + n]


def main() -> None:
    parser = argparse.ArgumentParser(description="Categorize Input nodes and attach InputCategory nodes.")
    parser.add_argument("--neo4j-http", default=os.environ.get("NEO4J_HTTP", "http://localhost:7474"), help="Neo4j HTTP base URL")
    parser.add_argument("--neo4j-user", default=os.environ.get("NEO4J_USER", "neo4j"), help="Neo4j user")
    parser.add_argument("--neo4j-password", default=os.environ.get("NEO4J_PASSWORD", "password"), help="Neo4j password")
    parser.add_argument("--input-csv", default="", help="Optional CSV with at least a 'name' column (e.g. export.csv)")
    parser.add_argument("--dry-run", action="store_true", help="Print mapping only (no Neo4j writes)")
    parser.add_argument("--batch-size", type=int, default=400, help="Neo4j UNWIND batch size")
    args = parser.parse_args()

    rules = _compile_rules()

    if args.input_csv:
        inputs = _read_input_csv(args.input_csv)
    else:
        if args.dry_run:
            raise SystemExit("--dry-run requires --input-csv (Neo4j is not queried in dry-run mode).")
        inputs = _neo4j_fetch_inputs(args.neo4j_http, args.neo4j_user, args.neo4j_password)

    rows: list[dict] = []
    for inp in inputs:
        hits = categorize_input(inp.name, rules)
        for h in hits:
            rows.append(
                {
                    "input_id": inp.input_id,
                    "input_name": inp.name,
                    "category_id": h.category.id,
                    "axis": h.category.axis,
                    "code": h.category.code,
                    "category_name": h.category.name,
                    "confidence": float(h.confidence),
                    "rule": h.rule,
                }
            )

    if args.dry_run:
        for r in rows[:200]:
            target = r["input_id"] or r["input_name"]
            print(f"{target}\t=>\t{r['category_id']} ({r['category_name']}) conf={r['confidence']:.2f} rule={r['rule']}")
        print(f"\nTotal categorized links: {len(rows)} (showing up to 200)")
        return

    now = _now_iso()
    _neo4j_commit(
        args.neo4j_http,
        args.neo4j_user,
        args.neo4j_password,
        "CREATE CONSTRAINT input_category_id IF NOT EXISTS FOR (c:InputCategory) REQUIRE c.id IS UNIQUE",
        {},
    )
    _neo4j_commit(
        args.neo4j_http,
        args.neo4j_user,
        args.neo4j_password,
        "CREATE INDEX input_category_axis IF NOT EXISTS FOR (c:InputCategory) ON (c.axis)",
        {},
    )

    cypher_by_id = """
    UNWIND $rows AS row
    MATCH (i:Input {id: row.input_id})
    MERGE (c:InputCategory {id: row.category_id})
    SET c.axis = row.axis,
        c.code = row.code,
        c.name = row.category_name,
        c.updated_at = $now
    MERGE (i)-[r:HAS_CATEGORY]->(c)
    SET r.source = $source,
        r.confidence = row.confidence,
        r.rule = row.rule,
        r.updated_at = $now
    """

    cypher_by_name = """
    UNWIND $rows AS row
    MATCH (i:Input)
    WHERE i.name = row.input_name
    MERGE (c:InputCategory {id: row.category_id})
    SET c.axis = row.axis,
        c.code = row.code,
        c.name = row.category_name,
        c.updated_at = $now
    MERGE (i)-[r:HAS_CATEGORY]->(c)
    SET r.source = $source,
        r.confidence = row.confidence,
        r.rule = row.rule,
        r.updated_at = $now
    """

    any_has_id = any(r.get("input_id") for r in rows)
    cypher = cypher_by_id if any_has_id else cypher_by_name

    wrote = 0
    for batch in _batched(rows, max(50, args.batch_size)):
        # When categorizing by ID, rows missing ID can't be linked.
        if any_has_id:
            batch = [r for r in batch if r.get("input_id")]
        if not batch:
            continue
        _neo4j_commit(
            args.neo4j_http,
            args.neo4j_user,
            args.neo4j_password,
            cypher,
            {"rows": batch, "now": now, "source": "heuristic:v1"},
        )
        wrote += len(batch)

    print(f"Done. wrote {wrote} HAS_CATEGORY links (from {len(rows)} hits).")


if __name__ == "__main__":
    main()

