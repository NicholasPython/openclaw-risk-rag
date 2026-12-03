#!/usr/bin/env python3
r"""
RiskRAG v2 Three-Layer Ingestion Script
Builds three isolated LanceDB tables in C:\RiskRAG\db_storage:
  1. regulations  - Laws, national/industry standards & Telecom risk assessment criteria (with status/data_level/category)
  2. policies     - Fine-grained chapter/section chunks of 58 Group / Beijing 58 internal policies
  3. evidence     - Structured evidence & screenshot indices with strict entity isolation
                    (目标主体 / 集团通用 / 关联主体B)

All tables use local Ollama (bge-m3) dense embeddings + LanceDB ngram FTS (BM25) for hybrid search.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import frontmatter
import lancedb
import ollama
import pyarrow as pa

KB_DIR = Path(os.environ.get("RISK_RAG_KB_DIR", r"C:\RiskRAG\knowledge_base"))
KB_TELECOM_DIR = Path(os.environ.get("RISK_RAG_TELECOM_DIR", r"C:\RiskRAG\knowledge_base_telecom"))
DOCS_DIR = Path(os.environ.get("RISK_RAG_DOCS_DIR", r"C:\RiskRAG\projects\target_system_docs"))
DB_DIR = Path(os.environ.get("RISK_RAG_DB_DIR", r"C:\RiskRAG\db_storage"))
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3")
EMBED_BATCH_SIZE = 32


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ensure_ollama_running(host: str = OLLAMA_HOST, timeout: float = 15.0) -> None:
    version_url = f"{host.rstrip('/')}/api/version"
    try:
        with urllib.request.urlopen(version_url, timeout=2):
            return
    except Exception:
        pass
    if "127.0.0.1" not in host and "localhost" not in host:
        return
    ollama_exe = shutil.which("ollama")
    if not ollama_exe:
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.exists():
            ollama_exe = str(candidate)
    if not ollama_exe:
        return
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(
        [ollama_exe, "serve"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(version_url, timeout=2):
                return
        except Exception:
            time.sleep(0.5)


def embed_texts(client: ollama.Client, texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    ensure_ollama_running()
    all_vecs: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[i : i + EMBED_BATCH_SIZE]
        resp = client.embed(model=EMBED_MODEL, input=batch)
        embs = resp.get("embeddings") if isinstance(resp, dict) else resp.embeddings
        if not embs or len(embs) != len(batch):
            raise RuntimeError(f"Ollama returned {0 if not embs else len(embs)} embeddings for batch of {len(batch)}")
        all_vecs.extend([list(map(float, v)) for v in embs])
    return all_vecs


def extract_title(body: str, fallback: str) -> str:
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip()
    return fallback


def infer_reg_status(meta: dict[str, Any], standard: str) -> str:
    if meta.get("status"):
        return str(meta["status"]).strip()
    if "征求意见稿" in standard or "非现行有效" in standard:
        return "征求意见稿"
    if "网络安全审查办法" in standard and "2020" in standard:
        return "已废止"
    if "送审稿" in standard:
        return "送审稿"
    if "报批稿" in standard:
        return "报批稿"
    return "现行有效"


def collect_regulations() -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc).isoformat()
    sources = []
    if KB_DIR.exists():
        for p in sorted(KB_DIR.glob("*.md")):
            if p.name.startswith("EV-"):
                continue
            sources.append((p, KB_DIR, "knowledge_base"))
    if KB_TELECOM_DIR.exists():
        for p in sorted(KB_TELECOM_DIR.glob("*.md")):
            sources.append((p, KB_TELECOM_DIR, "knowledge_base_telecom"))

    for md_path, root, prefix in sources:
        raw = md_path.read_text(encoding="utf-8-sig")
        post = frontmatter.loads(raw)
        meta = post.metadata or {}
        body = post.content.strip()
        stem = md_path.stem
        default_id = stem.split("_", 1)[0] if "_" in stem else stem
        check_id = str(meta.get("check_id") or default_id).strip()
        domain = str(meta.get("domain") or "").strip()
        standard = str(meta.get("standard") or "").strip()
        status = infer_reg_status(meta, standard)
        category = str(meta.get("category") or "法规标准").strip()
        sub_category = str(meta.get("sub_category") or domain).strip()
        data_level = str(meta.get("data_level") or "通用").strip()
        title = extract_title(body, stem)
        rel = f"{prefix}/{md_path.relative_to(root).as_posix()}"

        search_text = "\n".join(
            p for p in [
                f"编号: {check_id}",
                f"安全域: {domain}" if domain else "",
                f"类别: {category} / {sub_category}",
                f"数据级别: {data_level}",
                f"效力状态: {status}",
                f"标准依据: {standard}" if standard else "",
                f"标题: {title}",
                body,
            ] if p
        )
        docs.append({
            "check_id": check_id,
            "domain": domain,
            "standard": standard,
            "status": status,
            "category": category,
            "sub_category": sub_category,
            "data_level": data_level,
            "title": title,
            "content": body,
            "search_text": search_text,
            "source_file": rel,
            "content_hash": sha256_text(raw),
            "updated_at": now,
        })
    return docs


HEADING_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百0-9]+[章节条款]|[一二三四五六七八九十]+[、.．]\s*\S|\d+(?:\.\d+){1,3}\s+\S|#{1,4}\s+\S)"
)
TOC_RE = re.compile(r"(?:PAGEREF\s+_Toc|TOC\s+\\o)")


def clean_policy_name(filename: str) -> str:
    name = Path(filename).stem
    name = re.sub(r"^input-\d+_", "", name)
    name = re.sub(r"---[0-9a-f-]{20,}$", "", name)
    return name.strip()


def chunk_policy_text(text: str, policy_name: str, entity: str, rel_path: str, max_chars: int = 750) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc).isoformat()
    raw_lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            raw_lines.append("")
            continue
        if TOC_RE.search(s):
            continue
        if s in ("|", "目录"):
            continue
        raw_lines.append(s)

    sections: list[tuple[str, list[str]]] = []
    cur_heading = "总览与元信息"
    cur_buf: list[str] = []

    for line in raw_lines:
        if line and len(line) <= 65 and HEADING_RE.match(line):
            if cur_buf:
                sections.append((cur_heading, cur_buf))
            cur_heading = line.lstrip("#").strip()
            cur_buf = []
        else:
            if line:
                cur_buf.append(line)
    if cur_buf:
        sections.append((cur_heading, cur_buf))

    chunks: list[dict[str, Any]] = []
    idx = 0
    for heading, lines in sections:
        block = "\n".join(lines).strip()
        if len(block) < 25:
            continue
        # Split overly long sections cleanly by line boundaries
        parts: list[str] = []
        cur = ""
        for ln in lines:
            if cur and len(cur) + len(ln) + 1 > max_chars:
                parts.append(cur.strip())
                cur = ln
            else:
                cur = f"{cur}\n{ln}" if cur else ln
        if cur.strip():
            parts.append(cur.strip())

        for p_i, part in enumerate(parts, 1):
            idx += 1
            sec_label = heading if len(parts) == 1 else f"{heading} (片段{p_i}/{len(parts)})"
            chunk_id = f"POL-{hashlib.md5((rel_path + str(idx)).encode()).hexdigest()[:8]}"
            search_text = f"制度名称: {policy_name}\n适用主体: {entity}\n章节: {sec_label}\n{part}"
            chunks.append({
                "chunk_id": chunk_id,
                "policy_name": policy_name,
                "section": sec_label,
                "entity": entity,
                "content": part,
                "search_text": search_text,
                "source_file": rel_path,
                "content_hash": sha256_text(search_text),
                "updated_at": now,
            })
    return chunks


def collect_policies() -> list[dict[str, Any]]:
    all_chunks: list[dict[str, Any]] = []
    # 1. 58 Group extracted policy texts
    group_dir = DOCS_DIR / "示例企业_数据安全管理制度" / "提取文本"
    if group_dir.exists():
        for txt_path in sorted(group_dir.glob("*.txt")):
            text = txt_path.read_text(encoding="utf-8-sig", errors="ignore")
            pname = clean_policy_name(txt_path.name)
            rel = txt_path.relative_to(DOCS_DIR).as_posix()
            all_chunks.extend(chunk_policy_text(text, pname, "集团通用", rel))

    # 2. Beijing 58 dedicated policies (if any added later)
    bj_pol_dir = DOCS_DIR / "目标主体_调研输入" / "policies"
    if bj_pol_dir.exists():
        for p in sorted(list(bj_pol_dir.glob("*.txt")) + list(bj_pol_dir.glob("*.md"))):
            text = p.read_text(encoding="utf-8-sig", errors="ignore")
            pname = clean_policy_name(p.name)
            rel = p.relative_to(DOCS_DIR).as_posix()
            all_chunks.extend(chunk_policy_text(text, pname, "目标主体", rel))
    return all_chunks


def infer_ev_entity(check_id: str, body: str) -> tuple[str, str]:
    # EV-001~EV-006 are Shanghai Ruijia / Anjuke specific
    m = re.match(r"EV-(\d+)", check_id)
    if m and int(m.group(1)) <= 6:
        return "关联主体B", "仅限关联主体B（示例子公司），严禁直接作为目标主体合规证明"
    if "关联主体B" in body and "目标主体" not in body and "集团" not in body:
        return "关联主体B", "仅限关联主体B"
    return "集团通用", "集团通用制度/技术底座，用于目标主体时需结合本地落地记录核验"


def split_markdown_by_h2_h3(text: str, base_id: str, entity: str, ev_type: str, scope: str, rel_path: str) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc).isoformat()
    parts = re.split(r"(?m)^(?=#{2,3}\s+)", text)
    items: list[dict[str, Any]] = []
    seq = 0
    for part in parts:
        part = part.strip()
        if len(part) < 40:
            continue
        seq += 1
        title = extract_title(part, f"{base_id}-{seq}")
        ev_id = f"{base_id}-{seq:02d}"
        search_text = f"证据编号: {ev_id}\n适用主体: {entity}\n证据类型: {ev_type}\n边界说明: {scope}\n标题: {title}\n{part}"
        items.append({
            "evidence_id": ev_id,
            "title": title,
            "entity": entity,
            "evidence_type": ev_type,
            "scope_boundary": scope,
            "content": part,
            "search_text": search_text,
            "source_file": rel_path,
            "content_hash": sha256_text(search_text),
            "updated_at": now,
        })
    return items


def collect_evidence() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc).isoformat()

    # 1. Existing EV-*.md in knowledge_base
    if KB_DIR.exists():
        for p in sorted(KB_DIR.glob("EV-*.md")):
            raw = p.read_text(encoding="utf-8-sig")
            post = frontmatter.loads(raw)
            meta = post.metadata or {}
            body = post.content.strip()
            cid = str(meta.get("check_id") or p.stem.split("_", 1)[0]).strip()
            title = extract_title(body, p.stem)
            entity, scope = infer_ev_entity(cid, body)
            ev_type = "证据摘要"
            rel = f"knowledge_base/{p.name}"
            search_text = f"证据编号: {cid}\n适用主体: {entity}\n证据类型: {ev_type}\n边界说明: {scope}\n标题: {title}\n{body}"
            items.append({
                "evidence_id": cid,
                "title": title,
                "entity": entity,
                "evidence_type": ev_type,
                "scope_boundary": scope,
                "content": body,
                "search_text": search_text,
                "source_file": rel,
                "content_hash": sha256_text(raw),
                "updated_at": now,
            })

    # 2. Structured evidence indices in target_system_docs
    index_specs = [
        (DOCS_DIR / "示例企业_基础资料" / "示例企业-部门信息.md", "DEPT", "集团通用", "权威部门表", "集团总部14项权威部门表（以权威组织架构表为准；不混同委员会与行政部门）"),
        (DOCS_DIR / "示例企业_社会责任材料" / "图片证据索引.md", "IMG", "集团通用", "系统截图索引", "集团系统与能力截图（用于报告附图及佐证材料子册，引用时须核实目标主体适用性）"),
        (DOCS_DIR / "示例企业_数据安全管理制度" / "制度证据索引.md", "POLIDX", "集团通用", "制度证据索引", "集团通用数据安全制度清单及条款映射"),
        (DOCS_DIR / "示例企业_地方数据安全专项专项" / "地方数据安全专项证据索引.md", "PJ", "关联主体B", "专项评估参考", "仅限关联主体B上海通管局地方数据安全专项专项，严禁直接用于目标主体"),
        (DOCS_DIR / "示例企业_第三方认证" / "DSMC认证证据索引.md", "DSMC", "关联主体B", "第三方认证参考", "仅限关联主体B（独立子公司业务），严禁表述为集团本部或目标主体通过认证"),
        (DOCS_DIR / "示例企业_文档扫描" / "文档扫描证据索引.md", "DS", "集团通用", "文档扫描证据索引", "内部文档库自动扫描得到的安全能力/保护措施材料索引（引用时须核实目标主体本地适用性）"),
        (DOCS_DIR / "示例企业_文档扫描" / "图片证据索引.md", "DSIMG", "集团通用", "文档扫描截图索引", "内部文档库扫描获得的配图索引（报告附图引用时须核实主体适用性并脱敏）"),
    ]
    for path, prefix, entity, ev_type, scope in index_specs:
        if path.exists():
            txt = path.read_text(encoding="utf-8-sig", errors="ignore")
            rel = path.relative_to(DOCS_DIR).as_posix()
            items.extend(split_markdown_by_h2_h3(txt, prefix, entity, ev_type, scope, rel))

    # 3. Beijing 58 dedicated intake & evidence files
    bj_dir = DOCS_DIR / "目标主体_调研输入"
    if bj_dir.exists():
        for p in sorted(list(bj_dir.glob("*.md")) + list(bj_dir.glob("*.txt"))):
            txt = p.read_text(encoding="utf-8-sig", errors="ignore")
            rel = p.relative_to(DOCS_DIR).as_posix()
            base_id = f"BJ58-{hashlib.md5(p.name.encode()).hexdigest()[:6]}"
            items.extend(
                split_markdown_by_h2_h3(
                    txt,
                    base_id,
                    "目标主体",
                    "目标主体调研与证明",
                    "目标评估主体有限公司专属评估输入与落地证明",
                    rel,
                )
            )
    return items


def build_table(db: lancedb.DBConnection, client: ollama.Client, table_name: str, rows: list[dict[str, Any]], fields: list[tuple[str, pa.DataType]]) -> None:
    if not rows:
        print(f"[WARN] No rows for table '{table_name}', skipping.")
        return
    print(f"[INFO] Embedding {len(rows)} row(s) for table '{table_name}' via '{EMBED_MODEL}'...")
    t0 = time.time()
    vectors = embed_texts(client, [r["search_text"] for r in rows])
    vec_dim = len(vectors[0])
    for r, v in zip(rows, vectors):
        r["vector"] = v
    schema = pa.schema([pa.field(name, dtype) for name, dtype in fields] + [pa.field("vector", pa.list_(pa.float32(), vec_dim))])
    table = db.create_table(table_name, data=rows, schema=schema, mode="overwrite")
    table.create_fts_index(
        "search_text",
        replace=True,
        with_position=False,
        base_tokenizer="ngram",
        ngram_min_length=2,
        ngram_max_length=3,
        prefix_only=False,
        stem=False,
        lower_case=True,
    )
    print(f"[OK] Table '{table_name}' built: {len(rows)} rows, dim={vec_dim}, elapsed={time.time()-t0:.1f}s")


def main() -> int:
    parser = argparse.ArgumentParser(description="RiskRAG v2 Three-Layer Ingestion")
    parser.add_argument("--tables", nargs="*", default=["regulations", "policies", "evidence"], help="Tables to rebuild")
    args = parser.parse_args()

    DB_DIR.mkdir(parents=True, exist_ok=True)
    db = lancedb.connect(str(DB_DIR))
    client = ollama.Client(host=OLLAMA_HOST)

    if "regulations" in args.tables:
        reg_rows = collect_regulations()
        build_table(
            db, client, "regulations", reg_rows,
            [
                ("check_id", pa.string()),
                ("domain", pa.string()),
                ("standard", pa.string()),
                ("status", pa.string()),
                ("category", pa.string()),
                ("sub_category", pa.string()),
                ("data_level", pa.string()),
                ("title", pa.string()),
                ("content", pa.string()),
                ("search_text", pa.string()),
                ("source_file", pa.string()),
                ("content_hash", pa.string()),
                ("updated_at", pa.string()),
            ],
        )

    if "policies" in args.tables:
        pol_rows = collect_policies()
        build_table(
            db, client, "policies", pol_rows,
            [
                ("chunk_id", pa.string()),
                ("policy_name", pa.string()),
                ("section", pa.string()),
                ("entity", pa.string()),
                ("content", pa.string()),
                ("search_text", pa.string()),
                ("source_file", pa.string()),
                ("content_hash", pa.string()),
                ("updated_at", pa.string()),
            ],
        )

    if "evidence" in args.tables:
        ev_rows = collect_evidence()
        build_table(
            db, client, "evidence", ev_rows,
            [
                ("evidence_id", pa.string()),
                ("title", pa.string()),
                ("entity", pa.string()),
                ("evidence_type", pa.string()),
                ("scope_boundary", pa.string()),
                ("content", pa.string()),
                ("search_text", pa.string()),
                ("source_file", pa.string()),
                ("content_hash", pa.string()),
                ("updated_at", pa.string()),
            ],
        )

    print("[DONE] RiskRAG v2 ingestion complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
