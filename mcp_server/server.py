#!/usr/bin/env python3
"""
RiskRAG v2 MCP Server (Three-Layer Isolation + Entity Guard + Deterministic DASTC Calculator)
Tools exposed via FastMCP (stdio):
  1. search_regulations      - Laws, standards & Telecom risk assessment criteria (default excludes deprecated/draft)
  2. search_policies         - Fine-grained 58 Group / Beijing 58 internal policy chapters & clauses
  3. search_evidence         - Evidence & screenshot indices with hard entity isolation (blocks Anjuke/Ruijia by default for BJ58)
  4. calculate_dastc_score   - Deterministic DASTC Telecom risk & S-score calculator (8.2.1 + Tables 1/2/3 + Chapter 6 S formula)
  5. search_risk_standard    - Legacy compatible hybrid search (routed to regulations + optional evidence)
  6. list_risk_standards     - List indexed regulation items (limit raised to 5000)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

import lancedb
import ollama
from lancedb.rerankers import RRFReranker
from fastmcp import FastMCP

DB_DIR = Path(os.environ.get("RISK_RAG_DB_DIR", r"C:\RiskRAG\db_storage"))
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3")

mcp = FastMCP("risk-rag")

_db_conn: lancedb.DBConnection | None = None
_ollama_client: ollama.Client | None = None


def _get_db() -> lancedb.DBConnection:
    global _db_conn
    if _db_conn is None:
        if not DB_DIR.exists():
            raise RuntimeError(f"LanceDB directory not found: {DB_DIR}")
        _db_conn = lancedb.connect(str(DB_DIR))
    return _db_conn


def _get_table(name: str) -> lancedb.table.Table:
    db = _get_db()
    try:
        return db.open_table(name)
    except Exception as exc:
        raise RuntimeError(
            f"LanceDB table '{name}' not found in {DB_DIR}. Please run ingest.py first. ({exc})"
        ) from exc


def _ensure_ollama_running(timeout: float = 15.0) -> None:
    version_url = f"{OLLAMA_HOST.rstrip('/')}/api/version"
    try:
        with urllib.request.urlopen(version_url, timeout=2):
            return
    except Exception:
        pass
    if "127.0.0.1" not in OLLAMA_HOST and "localhost" not in OLLAMA_HOST:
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


def _embed_query(query: str) -> list[float]:
    global _ollama_client
    _ensure_ollama_running()
    if _ollama_client is None:
        _ollama_client = ollama.Client(host=OLLAMA_HOST)
    resp = _ollama_client.embed(model=EMBED_MODEL, input=query)
    embs = resp.get("embeddings") if isinstance(resp, dict) else resp.embeddings
    if not embs:
        raise RuntimeError(f"Failed to generate embedding via Ollama model '{EMBED_MODEL}'")
    return list(map(float, embs[0]))


def _sql_escape(val: str) -> str:
    return val.replace("'", "''")


def _hybrid_search(table: lancedb.table.Table, query: str, where_clause: str | None, top_k: int) -> list[dict[str, Any]]:
    clean_query = (query or "").strip()
    if where_clause and not clean_query:
        return table.search().where(where_clause).limit(top_k).to_list()
    if not clean_query:
        return []
    qvec = _embed_query(clean_query)
    reranker = RRFReranker()
    try:
        builder = table.search(query_type="hybrid").vector(qvec).text(clean_query)
        if where_clause:
            builder = builder.where(where_clause, prefilter=True)
        return builder.rerank(reranker).limit(top_k).to_list()
    except Exception as exc:
        print(f"[WARN] Hybrid search fallback to vector search: {exc}", file=sys.stderr)
        builder = table.search(qvec)
        if where_clause:
            builder = builder.where(where_clause, prefilter=True)
        return builder.limit(top_k).to_list()


def _score_str(row: dict[str, Any]) -> str:
    sc = row.get("_relevance_score")
    if sc is None:
        sc = row.get("_score")
    return f"{float(sc):.4f}" if isinstance(sc, (int, float)) else "exact"


@mcp.tool()
def search_regulations(
    query: str = "",
    check_id: str | None = None,
    domain: str | None = None,
    category: str | None = None,
    data_level: str | None = None,
    include_deprecated: bool = False,
    top_k: int = 5,
) -> str:
    """
    检索【法规与评估标准库】（独立层，不含企业证据）。默认自动屏蔽“征求意见稿”“已废止”“旧送审稿”。

    Args:
        query: 检索关键词或评估问题描述（混合检索：bge-m3向量 + ngram BM25 + RRF）。
        check_id: 可选，精确过滤检查项编号（如 "TC-LIFE-004"、"MIIT-IMPL-003"、"DSL-001"）。
        domain: 可选，安全域过滤（如 "数据安全"、"安全管理"、"安全计算环境"、"安全通信网络"）。
        category: 可选，评估类别过滤（"正当必要性"、"基础性安全"、"全生命周期"、"安全风险分析"、"程序与合规要求"、"评估流程与方法"、"法规标准"）。
        data_level: 可选，数据级别过滤（"一般数据"、"重要和核心数据"、"通用"）。
        include_deprecated: 是否包含已废止/征求意见稿/旧送审稿条目，默认 False（正式报告请保持 False）。
        top_k: 返回条数（1-15，默认 5）。
    """
    top_k = max(1, min(int(top_k), 15))
    table = _get_table("regulations")
    clauses: list[str] = []
    if check_id and check_id.strip():
        clauses.append(f"check_id = '{_sql_escape(check_id.strip())}'")
    if domain and domain.strip():
        clauses.append(f"domain = '{_sql_escape(domain.strip())}'")
    if category and category.strip():
        clauses.append(f"category = '{_sql_escape(category.strip())}'")
    if data_level and data_level.strip():
        clauses.append(f"data_level = '{_sql_escape(data_level.strip())}'")
    if not include_deprecated and not (check_id and check_id.strip()):
        clauses.append("status IN ('现行有效', '报批稿')")
    where_clause = " AND ".join(clauses) if clauses else None

    rows = _hybrid_search(table, query, where_clause, top_k)
    if not rows:
        return f"未检索到匹配的法规/评估标准。(query={query!r}, where={where_clause!r})"

    out = [f"【法规与评估标准库】共命中 {len(rows)} 条：\n"]
    for i, r in enumerate(rows, 1):
        out.append("\n".join([
            f"## [{i}] {r.get('check_id','')} | {r.get('title','')}",
            f"- **标准依据**：{r.get('standard','')}（效力状态：**{r.get('status','')}**）",
            f"- **类别/子类**：{r.get('category','')} / {r.get('sub_category','')} | **数据级别**：{r.get('data_level','')} | **安全域**：{r.get('domain','')}",
            f"- **来源**：`{r.get('source_file','')}` | **匹配分**：{_score_str(r)}",
            "",
            str(r.get("content", "")).strip(),
            "",
            "---",
        ]))
    return "\n".join(out)


@mcp.tool()
def search_policies(
    query: str,
    policy_name: str | None = None,
    entity: str | None = None,
    top_k: int = 5,
) -> str:
    """
    检索【企业内部制度原文库】（已将 58 集团 13 份数据安全管理制度按章节条款细粒度切分入库）。
    写报告附录 A-3 / A-5 / B-3 / B-5 时用于精准定位《某制度》第 X 章第 Y 条原文。

    Args:
        query: 制度主题或具体条款关键词（如 "合作方安全能力核验"、"口令复杂度"、"备份与恢复"、"数据共享审批"）。
        policy_name: 可选，按制度名称关键词过滤。
        entity: 可选，适用主体过滤（"集团通用" 或 "目标主体"）。
        top_k: 返回片段数（1-15，默认 5）。
    """
    top_k = max(1, min(int(top_k), 15))
    table = _get_table("policies")
    clauses: list[str] = []
    if entity and entity.strip():
        clauses.append(f"entity = '{_sql_escape(entity.strip())}'")
    if policy_name and policy_name.strip():
        clauses.append(f"policy_name LIKE '%{_sql_escape(policy_name.strip())}%'")
    where_clause = " AND ".join(clauses) if clauses else None

    rows = _hybrid_search(table, query, where_clause, top_k)
    if not rows:
        return f"未检索到匹配的内部制度条款。(query={query!r}, policy_name={policy_name!r})"

    out = [f"【内部制度原文库】共命中 {len(rows)} 个条款片段：\n"]
    for i, r in enumerate(rows, 1):
        out.append("\n".join([
            f"## [{i}] 《{r.get('policy_name','')}》 > {r.get('section','')}",
            f"- **适用主体**：{r.get('entity','')} | **原文文件**：`{r.get('source_file','')}` | **匹配分**：{_score_str(r)}",
            "",
            str(r.get("content", "")).strip(),
            "",
            "---",
        ]))
    return "\n".join(out)


@mcp.tool()
def search_evidence(
    query: str,
    entity: str = "目标主体",
    include_group_common: bool = True,
    include_other_entities: bool = False,
    evidence_type: str | None = None,
    top_k: int = 5,
) -> str:
    """
    检索【企业落地证明与截图索引库】，内置【主体硬隔离】防止拿关联主体B的备案/证书去证明目标主体！

    Args:
        query: 证据检索关键词（如 "权威部门表"、"审计日志截图"、"应急演练"、"WAF防泄露"、"分类分级矩阵"）。
        entity: 本次评估主体，默认 "目标主体"。
        include_group_common: 是否同时检索 "集团通用" 底座证据（部门表、集团截图、通用演练），默认 True。
        include_other_entities: 是否放开其他主体（如 "关联主体B" 仅作参考），默认 False（正式写目标主体报告严禁设为 True）。
        evidence_type: 可选，证据类型过滤（"目标主体调研与证明"、"系统截图索引"、"权威部门表"、"制度证据索引"、"证据摘要"）。
        top_k: 返回条数（1-15，默认 5）。
    """
    top_k = max(1, min(int(top_k), 15))
    table = _get_table("evidence")
    clauses: list[str] = []
    if not include_other_entities:
        allowed = [_sql_escape(entity.strip())]
        if include_group_common and "集团通用" not in allowed:
            allowed.append("集团通用")
        in_list = ", ".join(f"'{e}'" for e in allowed)
        clauses.append(f"entity IN ({in_list})")
    if evidence_type and evidence_type.strip():
        clauses.append(f"evidence_type = '{_sql_escape(evidence_type.strip())}'")
    where_clause = " AND ".join(clauses) if clauses else None

    rows = _hybrid_search(table, query, where_clause, top_k)
    if not rows:
        return (
            f"未检索到主体 [{entity}]（含集团通用={include_group_common}）下的匹配证明材料。"
            f"(query={query!r})。提示：若属于目标主体专属证明缺口，请在报告中如实标注 [待补充-目标主体]。"
        )

    out = [f"【落地证明材料库】（主体硬过滤：entity={entity}, 含集团通用={include_group_common}, 屏蔽其他子公司={not include_other_entities}）命中 {len(rows)} 条：\n"]
    for i, r in enumerate(rows, 1):
        out.append("\n".join([
            f"## [{i}] {r.get('evidence_id','')} | {r.get('title','')}",
            f"- **适用主体**：`{r.get('entity','')}` | **证据类型**：{r.get('evidence_type','')}",
            f"- **引用边界**：{r.get('scope_boundary','')}",
            f"- **来源文件**：`{r.get('source_file','')}` | **匹配分**：{_score_str(r)}",
            "",
            str(r.get("content", "")).strip(),
            "",
            "---",
        ]))
    return "\n".join(out)


LIKELIHOOD_RANK = {"低": 1, "中": 2, "高": 3}
RISK_RANK = {"低": 1, "中": 2, "高": 3, "极高": 4}
RISK_SCORE_MAP = {"低": 1.0, "中": 0.65, "高": 0.1, "极高": 0.0}
RISK_MATRIX = {
    ("特别严重", "低"): "中",
    ("特别严重", "中"): "高",
    ("特别严重", "高"): "极高",
    ("严重", "低"): "低",
    ("严重", "中"): "中",
    ("严重", "高"): "极高",
    ("一般", "低"): "低",
    ("一般", "中"): "低",
    ("一般", "高"): "高",
}


@mcp.tool()
def calculate_dastc_score(activities_json: str) -> str:
    """
    确定性计算《电信领域数据安全风险评估规范（报批稿）》及 DASTC 模板全部量化指标，严禁大模型手算。
    自动计算：
      1) 每项数据处理活动的合规平均归一化分 (X+0.5Y)/(X+Y+Z) 与通过判定（<0.7 不通过并强制可能性=高）；
      2) 电信四维可能性就高原则 + 表 3 综合风险等级（极高/高/中/低）；
      3) 同数据项多活动风险就高原则；
      4) 第 6 章全单位综合得分 S（保留 2 位小数）、评估等级（优≥90/良≥80/中≥65/差<65）及表 6-1、表 6-2。

    Args:
        activities_json: JSON 数组字符串，每个元素代表一个数据处理活动，字段示例：
            [
              {
                "data_item": "用户身份与认证数据",
                "data_level": "重要数据",        // "核心数据" | "重要数据" | "一般数据"
                "activity_name": "用户注册登录数据处理活动",
                "necessity_ok": true,            // 8.2.2 正当必要性是否满足
                "base_counts": {"compliant": 12, "partial": 2, "non_compliant": 0, "na": 1},
                "life_counts": {"compliant": 11, "partial": 3, "non_compliant": 0, "na": 1},
                "likelihood_dims": {             // 8.3.1 电信四维，取值 "低" | "中" | "高"
                  "network_tech": "中",
                  "policy_process": "低",
                  "personnel_recipient": "低",
                  "security_posture": "低"
                },
                "impact_level": "严重"           // "一般" | "严重" | "特别严重"（一般数据自动强制为"一般"）
              }
            ]
    """
    try:
        activities = json.loads(activities_json)
        if not isinstance(activities, list) or not activities:
            return "错误：activities_json 必须为非空 JSON 数组。"
    except Exception as exc:
        return f"错误：JSON 解析失败：{exc}"

    act_results: list[dict[str, Any]] = []
    item_risks: dict[tuple[str, str], str] = {}

    for act in activities:
        data_item = str(act.get("data_item", "未命名数据项")).strip()
        data_level = str(act.get("data_level", "一般数据")).strip()
        if data_level not in ("核心数据", "重要数据", "一般数据"):
            return f"错误：data_level 必须为 核心数据/重要数据/一般数据，收到：{data_level!r}"
        act_name = str(act.get("activity_name", "未命名活动")).strip()
        nec_ok = bool(act.get("necessity_ok", True))

        bc = act.get("base_counts") or {}
        lc = act.get("life_counts") or {}
        x = int(bc.get("compliant", 0)) + int(lc.get("compliant", 0))
        y = int(bc.get("partial", 0)) + int(lc.get("partial", 0))
        z = int(bc.get("non_compliant", 0)) + int(lc.get("non_compliant", 0))
        n = int(bc.get("na", 0)) + int(lc.get("na", 0))
        denom = x + y + z
        norm_score = round((x + 0.5 * y) / denom, 4) if denom > 0 else 0.0
        comp_pass = nec_ok and (norm_score >= 0.7)

        dims = act.get("likelihood_dims") or {}
        dim_vals = [
            str(dims.get("network_tech", "中")),
            str(dims.get("policy_process", "中")),
            str(dims.get("personnel_recipient", "中")),
            str(dims.get("security_posture", "低")),
        ]
        for dv in dim_vals:
            if dv not in LIKELIHOOD_RANK:
                return f"错误：可能性级别必须为 低/中/高，收到：{dv!r}"
        max_dim_likelihood = max(dim_vals, key=lambda v: LIKELIHOOD_RANK[v])
        final_likelihood = "高" if not comp_pass else max_dim_likelihood

        raw_impact = str(act.get("impact_level", "一般")).strip()
        impact = "一般" if data_level == "一般数据" else raw_impact
        if impact not in ("一般", "严重", "特别严重"):
            return f"错误：impact_level 必须为 一般/严重/特别严重，收到：{impact!r}"

        risk_level = RISK_MATRIX[(impact, final_likelihood)]
        act_results.append({
            "data_item": data_item,
            "data_level": data_level,
            "activity_name": act_name,
            "necessity_ok": nec_ok,
            "X": x, "Y": y, "Z": z, "N": n,
            "norm_score": f"{norm_score:.2f}",
            "compliance_result": "通过" if comp_pass else "不通过",
            "likelihood_dims": dims,
            "final_likelihood": final_likelihood,
            "forced_high_by_compliance": (not comp_pass),
            "impact_level": impact,
            "risk_level": risk_level,
        })

        key = (data_level, data_item)
        if key not in item_risks or RISK_RANK[risk_level] > RISK_RANK[item_risks[key]]:
            item_risks[key] = risk_level

    # Aggregate by data_level for Chapter 6
    counts = {
        "核心数据": {"极高": 0, "高": 0, "中": 0, "低": 0},
        "重要数据": {"极高": 0, "高": 0, "中": 0, "低": 0},
        "一般数据": {"极高": 0, "高": 0, "中": 0, "低": 0},
    }
    high_or_above: list[tuple[str, str, str]] = []
    for (lvl, name), rlvl in item_risks.items():
        counts[lvl][rlvl] += 1
        if rlvl in ("高", "极高"):
            high_or_above.append((name, lvl, rlvl))

    def _mean(cdict: dict[str, int]) -> tuple[int, float]:
        tot = sum(cdict.values())
        if tot == 0:
            return 0, 0.0
        val = (
            cdict["低"] * 1.0
            + cdict["中"] * 0.65
            + cdict["高"] * 0.1
            + cdict["极高"] * 0.0
        ) / tot
        return tot, val

    a, A = _mean(counts["一般数据"])
    b, B = _mean(counts["重要数据"])
    c, C = _mean(counts["核心数据"])

    if a > 0 and b > 0 and c > 0:
        S = A * 10 + B * 27 + C * 63
        formula_used = "S = A×10 + B×27 + C×63（核心+重要+一般）"
    elif a > 0 and b > 0 and c == 0:
        S = A * 10 + B * 90
        formula_used = "S = A×10 + B×90（重要+一般）"
    elif a > 0 and b == 0 and c == 0:
        S = A * 100
        formula_used = "S = A×100（仅一般数据）"
    elif a == 0 and b > 0 and c > 0:
        S = B * 30 + C * 70
        formula_used = "S = B×30 + C×70（仅核心+重要）"
    elif a == 0 and b > 0 and c == 0:
        S = B * 100
        formula_used = "S = B×100（仅重要数据）"
    else:
        S = C * 100
        formula_used = "S = C×100（仅核心数据）"

    S_rounded = round(S, 2)
    if S_rounded >= 90:
        grade = "优"
    elif S_rounded >= 80:
        grade = "良"
    elif S_rounded >= 65:
        grade = "中"
    else:
        grade = "差"

    lines = [
        "# DASTC 电信领域数据安全风险评估确定性计算结果",
        "",
        f"- **综合数据安全风险评估得分 S**：**{S_rounded:.2f}** 分（公式：`{formula_used}`）",
        f"- **评估等级**：**{grade}**（优≥90 / 良≥80 / 中≥65 / 差<65）",
        f"- **高及以上风险数据项数量**：**{len(high_or_above)}** 项",
        "",
        "## 表 6-1 安全风险汇总表",
        "| 数据级别 | 极高风险数据项数量 | 高风险数据项数量 | 中风险数据项数量 | 低风险数据项数量 | 总数 | 均值 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        f"| 核心数据 | {counts['核心数据']['极高']} | {counts['核心数据']['高']} | {counts['核心数据']['中']} | {counts['核心数据']['低']} | {c} | {C:.4f} |",
        f"| 重要数据 | {counts['重要数据']['极高']} | {counts['重要数据']['高']} | {counts['重要数据']['中']} | {counts['重要数据']['低']} | {b} | {B:.4f} |",
        f"| 一般数据 | {counts['一般数据']['极高']} | {counts['一般数据']['高']} | {counts['一般数据']['中']} | {counts['一般数据']['低']} | {a} | {A:.4f} |",
        "",
        "## 表 6-2 高及以上风险数据项",
    ]
    if high_or_above:
        lines.append("| 序号 | 数据项名称 | 数据级别 | 风险等级 |")
        lines.append("| :---: | :--- | :---: | :---: |")
        for idx, (nm, dl, rl) in enumerate(high_or_above, 1):
            lines.append(f"| {idx} | {nm} | {dl} | {rl} |")
    else:
        lines.append("无高及以上风险数据项。")

    lines.extend([
        "",
        "## 各数据处理活动计算明细（可直接填入正文第 5 章）",
        "| 数据项 | 级别 | 处理活动 | 正当性 | X/Y/Z/N | 归一化分 | 合规结果 | 可能性 | 影响级别 | 活动风险等级 |",
        "| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ])
    for r in act_results:
        lines.append(
            f"| {r['data_item']} | {r['data_level']} | {r['activity_name']} | "
            f"{'满足' if r['necessity_ok'] else '不满足'} | {r['X']}/{r['Y']}/{r['Z']}/{r['N']} | "
            f"{r['norm_score']} | {r['compliance_result']} | {r['final_likelihood']} | "
            f"{r['impact_level']} | **{r['risk_level']}** |"
        )
    return "\n".join(lines)


# === Legacy backwards-compatible tools ===
@mcp.tool()
def search_risk_standard(
    query: str = "",
    check_id: str | None = None,
    domain: str | None = None,
    top_k: int = 3,
) -> str:
    """
    [兼容旧工具] 检索法规与评估标准库。新任务建议优先使用拆分层工具：
    search_regulations / search_policies / search_evidence / calculate_dastc_score。
    """
    return search_regulations(query=query, check_id=check_id, domain=domain, include_deprecated=False, top_k=top_k)


@mcp.tool()
def list_risk_standards(domain: str | None = None, include_deprecated: bool = False) -> str:
    """
    列出法规与评估标准库中所有已入库条目（默认过滤已废止/征求意见稿，上限 5000 条）。
    """
    table = _get_table("regulations")
    clauses: list[str] = []
    if domain and domain.strip():
        clauses.append(f"domain = '{_sql_escape(domain.strip())}'")
    if not include_deprecated:
        clauses.append("status IN ('现行有效', '报批稿')")
    builder = table.search().select(["check_id", "domain", "category", "data_level", "status", "standard", "title"])
    if clauses:
        builder = builder.where(" AND ".join(clauses))
    rows = builder.limit(5000).to_list()
    if not rows:
        return "法规与标准库中暂无匹配条目。"
    rows.sort(key=lambda r: str(r.get("check_id", "")))
    lines = [f"当前法规与评估标准库共有 {len(rows)} 条（include_deprecated={include_deprecated}）："]
    for r in rows:
        lines.append(
            f"- `{r.get('check_id','')}` | [{r.get('category','')}/{r.get('data_level','')}] "
            f"({r.get('status','')}) {r.get('title','')}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run()
