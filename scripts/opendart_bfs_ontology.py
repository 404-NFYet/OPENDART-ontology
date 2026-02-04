#!/usr/bin/env python3
"""
Fetch the most recent OpenDART quarterly report for a starting company, extract:
  - "Ⅱ. 사업의 내용" > "2. 주요 제품 및 서비스" (major products)
  - "Ⅱ. 사업의 내용" > "3. 원재료 및 생산설비" (raw materials: item/use/suppliers)
Then expand to SUPPLIED_BY companies (BFS) and emit a Mermaid ontology graph.

Notes / constraints:
  - OpenDART provides report contents via `document.xml` (zip -> DART XML).
  - Supplier names may not map to OpenDART corp codes (e.g., overseas vendors).
    Those suppliers are included as leaf company nodes but are not expanded.

Usage:
  OPENDART_API_KEY=... python3 backend-fastapi/scripts/opendart_bfs_ontology.py \
    --start-stock-code 005930 --max-depth 2 --max-companies 8 \
    --output docs/03_architecture/opendart-bfs-ontology.md
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import io
import json
import os
import re
import tempfile
import textwrap
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


OPENDART_BASE = "https://opendart.fss.or.kr/api"


def _http_get(url: str, *, timeout_sec: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "narrative-ai-opendart-bfs/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return resp.read()


def _fetch_json(endpoint: str, params: Dict[str, str], *, timeout_sec: int = 60) -> dict:
    url = f"{OPENDART_BASE}/{endpoint}?{urllib.parse.urlencode(params)}"
    raw = _http_get(url, timeout_sec=timeout_sec).decode("utf-8", errors="replace")
    obj = json.loads(raw)
    if obj.get("status") != "000":
        raise RuntimeError(f"OpenDART error {obj.get('status')}: {obj.get('message')} ({endpoint})")
    return obj


def _download_corp_codes_xml(api_key: str, *, cache_path: str) -> bytes:
    if os.path.exists(cache_path):
        with open(cache_path, "rb") as f:
            return f.read()
    url = f"{OPENDART_BASE}/corpCode.xml?crtfc_key={urllib.parse.quote(api_key)}"
    data = _http_get(url, timeout_sec=120)
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "wb") as f:
        f.write(data)
    return data


def _normalize_company_name(name: str) -> str:
    s = name.strip().lower()
    s = re.sub(r"\(.*?\)", "", s)  # drop parentheticals
    s = s.replace("㈜", "").replace("(주)", "").replace("주식회사", "").replace("유한회사", "")
    # keep only letters/numbers (incl. hangul)
    s = re.sub(r"[^0-9a-z가-힣]+", "", s)
    return s


@dataclasses.dataclass(frozen=True)
class CorpIndex:
    by_stock_code: Dict[str, str]  # 6-digit stock -> corp_code
    by_norm_name: Dict[str, List[str]]  # normalized name -> corp_codes
    corp_name_by_code: Dict[str, str]
    stock_code_by_corp_code: Dict[str, str]


def load_corp_index(api_key: str) -> CorpIndex:
    cache_dir = os.path.join(tempfile.gettempdir(), "opendart_cache")
    cache_zip = os.path.join(cache_dir, "corpCode.zip")
    zip_bytes = _download_corp_codes_xml(api_key, cache_path=cache_zip)

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        if not names:
            raise RuntimeError("corpCode.zip is empty")
        xml_bytes = zf.read(names[0])

    root = ET.fromstring(xml_bytes)

    by_stock: Dict[str, str] = {}
    by_norm: Dict[str, List[str]] = {}
    name_by_code: Dict[str, str] = {}
    stock_by_code: Dict[str, str] = {}

    for item in root.findall("list"):
        corp_code = (item.findtext("corp_code") or "").strip()
        corp_name = (item.findtext("corp_name") or "").strip()
        stock_code = (item.findtext("stock_code") or "").strip()
        if not corp_code or not corp_name:
            continue

        name_by_code[corp_code] = corp_name
        if stock_code:
            by_stock[stock_code] = corp_code
            stock_by_code[corp_code] = stock_code

        norm = _normalize_company_name(corp_name)
        by_norm.setdefault(norm, []).append(corp_code)

    return CorpIndex(
        by_stock_code=by_stock,
        by_norm_name=by_norm,
        corp_name_by_code=name_by_code,
        stock_code_by_corp_code=stock_by_code,
    )


@dataclasses.dataclass
class SupplierRef:
    name: str
    corp_code: Optional[str] = None


@dataclasses.dataclass
class InputRow:
    division: str
    item: str
    use: str
    suppliers: List[SupplierRef]


@dataclasses.dataclass
class ProductRow:
    division: str
    products: List[str]


@dataclasses.dataclass
class CompanyExtract:
    corp_code: str
    corp_name: str
    stock_code: Optional[str]
    rcept_no: str
    rcept_dt: str
    report_nm: str
    products: List[ProductRow]
    inputs: List[InputRow]


def _find_latest_quarterly_report(api_key: str, corp_code: str, *, bgn_de: str = "20200101") -> Tuple[str, str, str]:
    # Returns (rcept_no, rcept_dt, report_nm)
    # Use periodic disclosure filter to avoid scanning thousands of filings for large corporates.
    # Quarterly reports are "정기공시" (pblntf_ty='A'), which makes this a single-call operation in most cases.
    obj = _fetch_json(
        "list.json",
        {
            "crtfc_key": api_key,
            "corp_code": corp_code,
            "bgn_de": bgn_de,
            "pblntf_ty": "A",
            "page_no": "1",
            "page_count": "100",
        },
        timeout_sec=60,
    )
    results = [it for it in (obj.get("list", []) or []) if "분기보고서" in (it.get("report_nm") or "")]

    if not results:
        raise RuntimeError(f"No quarterly report found for corp_code={corp_code}")

    latest = max(results, key=lambda x: (x.get("rcept_dt") or "", x.get("rcept_no") or ""))
    return latest["rcept_no"], latest["rcept_dt"], latest["report_nm"]


def _download_document_xml(api_key: str, rcept_no: str) -> str:
    cache_dir = os.path.join(tempfile.gettempdir(), "opendart_cache", "documents")
    cache_path = os.path.join(cache_dir, f"{rcept_no}.xml")
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    url = f"{OPENDART_BASE}/document.xml?crtfc_key={urllib.parse.quote(api_key)}&rcept_no={urllib.parse.quote(rcept_no)}"
    zip_bytes = _http_get(url, timeout_sec=120)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        if not names:
            raise RuntimeError(f"document zip is empty for rcept_no={rcept_no}")
        xml = zf.read(names[0]).decode("utf-8", errors="replace")
        os.makedirs(cache_dir, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            f.write(xml)
        return xml


_AMP_FIX_RE = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)")


def _sanitize_dart_xml(xml_text: str) -> str:
    # OpenDART document.xml sometimes contains raw '&' in text (e.g., 'S&P') which breaks XML parsing.
    # Make it parseable for ElementTree by escaping only non-entity ampersands.
    xml_text = _AMP_FIX_RE.sub("&amp;", xml_text)
    # Some reports contain literal angle-brackets expressed as "<...>" inside text nodes (e.g., "<컴포넌트 ...>"),
    # which breaks XML. DART tags are effectively uppercase; escape "<" that does NOT start an uppercase tag/end-tag.
    xml_text = re.sub(r"<(?!/|!|\?|[A-Z])", "&lt;", xml_text)
    # Remove ASCII control chars disallowed in XML 1.0 (except TAB/LF/CR)
    xml_text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", xml_text)
    return xml_text


def _extract_section_block(xml_text: str, title_contains: str) -> Optional[str]:
    idx = xml_text.find(title_contains)
    if idx < 0:
        return None
    start = xml_text.rfind("<SECTION-2", 0, idx)
    if start < 0:
        return None
    end = xml_text.find("</SECTION-2>", idx)
    if end < 0:
        return None
    end += len("</SECTION-2>")
    return xml_text[start:end]


def _parse_section(xml_text: str, title_contains: str) -> Optional[ET.Element]:
    block = _extract_section_block(xml_text, title_contains)
    if not block:
        return None
    # Parse only the target section to avoid failures from unrelated malformed parts of the report.
    wrapped = f"<ROOT>{block}</ROOT>"
    root = ET.fromstring(wrapped)
    return root.find("SECTION-2")


def _clean_text(s: str) -> str:
    s = re.sub(r"\s+", " ", s.replace("\u00a0", " ")).strip()
    return s


def _table_to_rows(table: ET.Element) -> List[List[str]]:
    # Normalize tables with basic ROWSPAN/COLSPAN expansion.
    # This is critical for DART tables that rowspan the "부문/사업부문" column.
    rows: List[List[str]] = []
    pending: Dict[int, Tuple[str, int]] = {}  # col_idx -> (text, remaining_rows)
    max_cols = 0

    def _fill_pending(row: List[str], start_col: int) -> int:
        col = start_col
        while col in pending:
            txt, rem = pending[col]
            if len(row) <= col:
                row.extend([""] * (col + 1 - len(row)))
            row[col] = txt
            rem -= 1
            if rem <= 0:
                del pending[col]
            else:
                pending[col] = (txt, rem)
            col += 1
        return col

    for tr in table.iter("TR"):
        tds = [c for c in list(tr) if c.tag in ("TD", "TH")]
        if not tds and not pending:
            continue

        row: List[str] = []
        col_idx = _fill_pending(row, 0)

        for cell in tds:
            col_idx = _fill_pending(row, col_idx)

            txt = _clean_text(" ".join(cell.itertext()))
            rowspan = int((cell.attrib.get("ROWSPAN") or "1").strip() or "1")
            colspan = int((cell.attrib.get("COLSPAN") or "1").strip() or "1")
            if colspan < 1:
                colspan = 1
            if rowspan < 1:
                rowspan = 1

            if len(row) < col_idx + colspan:
                row.extend([""] * (col_idx + colspan - len(row)))
            for k in range(colspan):
                row[col_idx + k] = txt
                if rowspan > 1:
                    pending[col_idx + k] = (txt, rowspan - 1)
            col_idx += colspan

        # If the remainder of the row is covered by rowspans, fill contiguous pending.
        _fill_pending(row, col_idx)

        if any(c.strip() for c in row):
            rows.append(row)
            max_cols = max(max_cols, len(row))

    # Pad to rectangular
    for r in rows:
        if len(r) < max_cols:
            r.extend([""] * (max_cols - len(r)))
    return rows


def _score_table(rows: List[List[str]], keywords: Sequence[str]) -> int:
    hay = " ".join(" ".join(r) for r in rows[:4])
    score = 0
    for kw in keywords:
        if kw in hay:
            score += 1
    return score


def _pick_best_table(section: ET.Element, keywords: Sequence[str]) -> Optional[List[List[str]]]:
    best: Optional[List[List[str]]] = None
    best_score = 0
    for table in section.iter("TABLE"):
        rows = _table_to_rows(table)
        if not rows:
            continue
        sc = _score_table(rows, keywords)
        if sc > best_score:
            best_score = sc
            best = rows
    return best


def _find_header_row(rows: List[List[str]], required_labels: Sequence[str], *, max_scan: int = 8) -> Tuple[int, Dict[str, int]]:
    best_i = 0
    best_map: Dict[str, int] = {}
    for i, row in enumerate(rows[:max_scan]):
        col_map: Dict[str, int] = {}
        for col_idx, cell in enumerate(row):
            for label in required_labels:
                if label in cell and label not in col_map:
                    col_map[label] = col_idx
        if len(col_map) > len(best_map):
            best_map = col_map
            best_i = i
    return best_i, best_map


def _split_list(text: str) -> List[str]:
    s = text.strip()
    if not s or s in ("-", "—", "–"):
        return []
    s = s.replace(" 및 ", ",")
    s = s.replace("ㆍ", ",")
    s = s.replace("·", ",")
    s = s.replace("등", "")
    parts = [p.strip() for p in re.split(r"[,/]", s) if p.strip()]
    # de-dup while preserving order
    seen = set()
    out: List[str] = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _map_supplier(name: str, corp_index: CorpIndex) -> SupplierRef:
    norm = _normalize_company_name(name)
    codes = corp_index.by_norm_name.get(norm, [])
    corp_code = codes[0] if codes else None
    return SupplierRef(name=name, corp_code=corp_code)


def extract_company_sections(
    api_key: str, corp_code: str, corp_index: CorpIndex, *, bgn_de: str = "20200101"
) -> CompanyExtract:
    rcept_no, rcept_dt, report_nm = _find_latest_quarterly_report(api_key, corp_code, bgn_de=bgn_de)
    xml = _sanitize_dart_xml(_download_document_xml(api_key, rcept_no))

    corp_name = corp_index.corp_name_by_code.get(corp_code, corp_code)
    stock_code = corp_index.stock_code_by_corp_code.get(corp_code)

    products_section = _parse_section(xml, "2. 주요 제품 및 서비스")
    materials_section = _parse_section(xml, "3. 원재료 및 생산설비")

    products: List[ProductRow] = []
    inputs: List[InputRow] = []

    if products_section is not None:
        # Keywords vary between companies, so keep it broad.
        prod_rows = _pick_best_table(products_section, keywords=["주요", "제품", "매출", "비중", "구체"])
        if prod_rows:
            header_i, col_map = _find_header_row(prod_rows, ["부", "사업부문", "주요", "제품", "구체", "용도", "매출", "비중"])
            # Choose columns
            def _col(label_candidates: Sequence[str]) -> Optional[int]:
                for lbl in label_candidates:
                    for k, v in col_map.items():
                        if lbl in k:
                            return v
                return None

            div_col = _col(["부", "사업부문"])
            prod_col = _col(["주요", "제품"])
            if div_col is not None and prod_col is not None:
                last_div = ""
                for row in prod_rows[header_i + 1 :]:
                    if len(row) <= max(div_col, prod_col):
                        continue
                    div = row[div_col].strip() or last_div
                    last_div = div or last_div
                    if not div or any(x in div for x in ("합", "총")):
                        continue
                    prod_text = row[prod_col]
                    # If prod_text is empty but previous rows had it, skip.
                    prods = _split_list(prod_text)
                    if not prods:
                        continue
                    products.append(ProductRow(division=div, products=prods))

    if materials_section is not None:
        mat_rows = _pick_best_table(materials_section, keywords=["품목", "용도", "매입", "매입처", "업체"])
        if mat_rows:
            header_i, col_map = _find_header_row(mat_rows, ["부", "사업부문", "품목", "품 목", "용도", "구체", "매입처", "업체명"])

            def _find_col_contains(substrs: Sequence[str]) -> Optional[int]:
                # prefer exact matches by scanning header row cells directly
                header = mat_rows[header_i]
                for idx, cell in enumerate(header):
                    for s in substrs:
                        if s in cell:
                            return idx
                # fallback to col_map guesses
                for k, idx in col_map.items():
                    for s in substrs:
                        if s in k:
                            return idx
                return None

            div_col = _find_col_contains(["부", "사업부문"])
            item_col = _find_col_contains(["품목", "품 목"])
            use_col = _find_col_contains(["구체", "용도"])
            sup_col = _find_col_contains(["매입처", "업체명"])

            if None not in (div_col, item_col, use_col, sup_col):
                last_div = ""
                for row in mat_rows[header_i + 1 :]:
                    if len(row) <= max(div_col, item_col, use_col, sup_col):
                        continue
                    div = row[div_col].strip() or last_div
                    if div:
                        last_div = div
                    if not div or any(x in div for x in ("소 계", "합 계", "총", "계")):
                        continue

                    item = row[item_col].strip()
                    use = row[use_col].strip()
                    suppliers_text = row[sup_col].strip()
                    if not item or item in ("-", "—"):
                        continue
                    supplier_names = _split_list(suppliers_text)
                    if not supplier_names:
                        continue
                    suppliers = [_map_supplier(n, corp_index) for n in supplier_names]
                    inputs.append(InputRow(division=div, item=item, use=use, suppliers=suppliers))

    return CompanyExtract(
        corp_code=corp_code,
        corp_name=corp_name,
        stock_code=stock_code,
        rcept_no=rcept_no,
        rcept_dt=rcept_dt,
        report_nm=report_nm,
        products=products,
        inputs=inputs,
    )


def _slug_id(prefix: str, text: str, *, max_len: int = 40) -> str:
    # Mermaid node ids must be ASCII-ish; many Korean strings would collapse to digits only.
    # Always include a short hash suffix to avoid collisions across similar ids.
    base = re.sub(r"[^0-9a-zA-Z_]+", "_", text)
    base = re.sub(r"_+", "_", base).strip("_")
    h = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    if not base:
        base = h
        return f"{prefix}_{base}"
    # Reserve space for "_" + hash
    suffix = "_" + h
    if len(base) + len(suffix) > max_len:
        base = base[: max_len - len(suffix)]
        base = base.rstrip("_")
    return f"{prefix}_{base}{suffix}"


def _company_node_id(corp_code: Optional[str], name: str) -> str:
    if corp_code:
        return f"C_{corp_code}"
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
    return f"C_EXT_{h}"


def _quote_label(label: str) -> str:
    # Always quote to avoid Mermaid parse errors with punctuation/parentheses.
    safe = label.replace('"', '\\"')
    return f"\"{safe}\""


def build_mermaid_bfs_graph(
    extracts: List[CompanyExtract],
    *,
    include_products: bool = True,
    include_inputs: bool = True,
) -> str:
    # Pre-declare company nodes (for cross-subgraph edges)
    company_nodes: Dict[str, str] = {}  # node_id -> label
    for ex in extracts:
        cid = _company_node_id(ex.corp_code, ex.corp_name)
        company_nodes[cid] = f"Company: {ex.corp_name}"
        for inp in ex.inputs:
            for sup in inp.suppliers:
                sid = _company_node_id(sup.corp_code, sup.name)
                company_nodes.setdefault(sid, f"Company: {sup.name}")

    lines: List[str] = ["```mermaid", "graph LR"]

    for node_id, label in sorted(company_nodes.items()):
        lines.append(f"  {node_id}[{_quote_label(label)}]")

    # Company subgraphs
    for ex in extracts:
        cnode = _company_node_id(ex.corp_code, ex.corp_name)
        sub_id = _slug_id("SG", f"{ex.corp_code}_{ex.rcept_no}")
        date_label = f"{ex.rcept_dt[:4]}-{ex.rcept_dt[4:6]}-{ex.rcept_dt[6:]}"
        title = f"{ex.corp_name} / {ex.report_nm} / {date_label}"
        lines.append(f"  subgraph {sub_id}[{_quote_label(title)}]")

        if include_products and ex.products:
            for pr in ex.products:
                pnode = _slug_id("P", f"{ex.corp_code}_{pr.division}_{'|'.join(pr.products)}")
                prod_label = f"Products ({pr.division}): " + ", ".join(pr.products)
                lines.append(f"    {pnode}[{_quote_label(prod_label)}]")
                lines.append(f"    {cnode} -->|PRODUCES| {pnode}")

        if include_inputs and ex.inputs:
            for idx, inp in enumerate(ex.inputs, start=1):
                inode = _slug_id("I", f"{ex.corp_code}_{idx}_{inp.item}")
                ilabel = f"Input ({inp.division}): {inp.item}"
                lines.append(f"    {inode}[{_quote_label(ilabel)}]")
                lines.append(f"    {cnode} -->|PROCURES| {inode}")

                if inp.use:
                    unode = _slug_id("U", f"{ex.corp_code}_{idx}_{inp.use}")
                    ulabel = f"Use: {inp.use}"
                    lines.append(f"    {unode}[{_quote_label(ulabel)}]")
                    lines.append(f"    {inode} -->|USED_FOR| {unode}")

                for sup in inp.suppliers:
                    snode = _company_node_id(sup.corp_code, sup.name)
                    # Ensure direct company node connection (no intermediate 'Supplier:' node)
                    lines.append(f"    {inode} -->|SUPPLIED_BY| {snode}")

        lines.append("  end")

    lines.append("```")
    return "\n".join(lines) + "\n"


def bfs_extract(
    api_key: str,
    corp_index: CorpIndex,
    start_corp_code: str,
    *,
    max_depth: int,
    max_companies: int,
    bgn_de: str,
) -> List[CompanyExtract]:
    visited: set[str] = set()
    queue: List[Tuple[str, int]] = [(start_corp_code, 0)]
    out: List[CompanyExtract] = []

    while queue and len(out) < max_companies:
        corp_code, depth = queue.pop(0)
        if corp_code in visited:
            continue
        visited.add(corp_code)

        try:
            ex = extract_company_sections(api_key, corp_code, corp_index, bgn_de=bgn_de)
        except Exception as e:
            # Skip companies without accessible quarterly report, but keep traversal going.
            print(f"[warn] failed to extract corp_code={corp_code}: {e}")
            continue

        out.append(ex)
        if depth >= max_depth:
            continue

        # Expand via SUPPLIED_BY companies that are also OpenDART corporates
        next_codes: List[str] = []
        for inp in ex.inputs:
            for sup in inp.suppliers:
                if sup.corp_code and sup.corp_code not in visited:
                    next_codes.append(sup.corp_code)

        # Deterministic-ish order: prioritize suppliers that are listed (have stock code)
        next_codes = list(dict.fromkeys(next_codes))  # de-dup preserve order
        next_codes.sort(key=lambda c: (0 if c in corp_index.stock_code_by_corp_code else 1, c))
        for nc in next_codes:
            queue.append((nc, depth + 1))

    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenDART BFS ontology graph generator (Mermaid).")
    parser.add_argument("--api-key", default=os.environ.get("OPENDART_API_KEY") or "", help="OpenDART API key")
    parser.add_argument("--start-stock-code", default="005930", help="6-digit stock code (default: 005930)")
    parser.add_argument("--max-depth", type=int, default=2, help="BFS depth over SUPPLIED_BY companies")
    parser.add_argument("--max-companies", type=int, default=8, help="Maximum number of companies to expand")
    parser.add_argument("--bgn-de", default="20200101", help="Disclosure search start date (YYYYMMDD)")
    parser.add_argument("--output", default="docs/03_architecture/opendart-bfs-ontology.md", help="Output markdown path")
    args = parser.parse_args()

    if not args.api_key:
        raise SystemExit("Missing OpenDART API key. Set OPENDART_API_KEY or pass --api-key.")

    corp_index = load_corp_index(args.api_key)
    start_corp_code = corp_index.by_stock_code.get(args.start_stock_code)
    if not start_corp_code:
        raise SystemExit(f"Unknown stock code: {args.start_stock_code}")

    extracts = bfs_extract(
        args.api_key,
        corp_index,
        start_corp_code,
        max_depth=args.max_depth,
        max_companies=args.max_companies,
        bgn_de=args.bgn_de,
    )

    now = dt.datetime.now(dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    header = textwrap.dedent(
        f"""\
        # OpenDART BFS 온톨로지 그래프 (Mermaid)

        - 생성 시각: {now}
        - 시작 종목코드: {args.start_stock_code}
        - BFS: `SUPPLIED_BY` 기준, max_depth={args.max_depth}, max_companies={args.max_companies}
        - 데이터: OpenDART 최신 분기보고서에서 `Ⅱ. 사업의 내용` 섹션 중
          - `2. 주요 제품 및 서비스`
          - `3. 원재료 및 생산설비`
          테이블을 휴리스틱으로 추출

        """
    )

    md = header + "\n" + build_mermaid_bfs_graph(extracts)
    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"wrote: {args.output} (companies={len(extracts)})")


if __name__ == "__main__":
    main()
