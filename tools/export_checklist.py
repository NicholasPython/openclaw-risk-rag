#!/usr/bin/env python3
"Generate the risk-assessment checklist Markdown directly from the RiskRAG knowledge base."
import os, sys, re
from pathlib import Path
import frontmatter

KB_DIR = Path(os.environ.get("RISK_RAG_KB_DIR", r"C:\RiskRAG\knowledge_base"))
OUT_DIR = Path(os.environ.get("RISK_RAG_OUT_DIR", r"C:\RiskRAG\projects\output_reports"))
OUT_NAME = sys.argv[1] if len(sys.argv) > 1 else "risk_assessment_checklist.md"

DOMAIN_ORDER = ["安全物理环境", "安全通信网络", "安全区域边界", "安全计算环境", "安全管理中心", "数据安全", "安全管理"]

STANDARD_ORDER = [
    "等保2.0三级",
    "《中华人民共和国网络安全法》",
    "《中华人民共和国数据安全法》(2021年6月10日通过,2021年9月1日施行)",
    "《中华人民共和国计算机信息系统安全保护条例》",
    "《计算机信息网络国际联网安全保护管理办法》(2011修订)",
    "《关键信息基础设施安全保护条例(征求意见稿)》(2017征求意见稿,非现行有效)",
    "《网络安全审查办法》(国家互联网信息办公室公告第6号,2020年6月1日施行)",
    "GA 1277.1《互联网交互式服务安全管理要求 第1部分:基本要求》(报批稿)",
    "YD/T 3802-2020《电信网和互联网数据安全通用要求》(报批稿)",
    "YD/T 3956《电信领域数据安全评估规范》(送审稿)",
    "YD/T 3867-2024《电信领域重要数据识别指南》",
    "GB/T 22240-2020《信息安全技术 网络安全等级保护定级指南》",
    "《工业和信息化部网络安全管理局关于请做好OpenClaw(\"龙虾\")开源智能体安全风险防范的函》(2026-03-12)",
]

DOMAIN_MATERIALS = {
    "安全物理环境": ["机房设计施工与验收资料", "门禁与视频监控配置及录像留存周期证明", "防雷接地检测报告、供配电系统验收资料", "UPS 与自备发电测试记录", "温湿度与漏水监测告警记录", "介质台账与出入库登记"],
    "安全通信网络": ["网络拓扑图与安全域划分说明", "核心设备与关键链路清单（含冗余情况）", "交换机/路由器/防火墙配置导出与基线核查报告", "防火墙访问控制策略清单与审批记录", "管理面访问白名单与登录超时配置", "设备操作日志留存周期证明"],
    "安全区域边界": ["边界设备部署位置与接口清单", "直连链路/私有网络互联排查说明", "边界 IDS/IPS/WAF 部署证明与规则库更新记录", "出入流量策略与出网白名单清单", "边界日志集中留存与防篡改证明", "网络接入控制（NAC、802.1X、证书）策略"],
    "安全计算环境": ["服务器与虚机清单（系统、版本、角色）", "账号与权限台账（含三员账号及授权范围）", "安全审计开启配置与日志留存不少于 180 天证明", "恶意代码防护组件部署证明与特征库更新记录", "漏洞扫描报告与高危漏洞整改闭环", "资源监控与阈值告警配置", "安全配置基线文档与核查记录", "介质销毁与账号注销记录", "时间同步配置与偏差核查记录", "真实身份核验流程与核验记录", "智能体部署主机清单与低权限账户说明", "高危命令黑名单与二次确认策略配置", "技能包安装前审查记录与来源台账"],
    "安全管理中心": ["运维入口清单与堡垒机/运维平台部署证明", "会话录像与命令审计留存证明", "实名运维账号清单与角色权限矩阵", "集中日志平台部署证明与关联分析规则", "备份平台任务台账与失败告警记录", "变更工单、审批记录与回退预案"],
    "数据安全": ["数据分类分级制度与数据资源目录", "存储/传输加密方案（算法、密钥管理方式）", "备份策略与异地容灾架构（RTO/RPO）", "备份恢复与容灾切换演练记录", "开发测试环境数据脱敏规则与流水线截图", "介质台账与销毁记录", "数据导入导出审批流程与操作日志", "个人信息采集清单、去标识化方案、个人信息影响评估", "第三方数据共享协议与安全评估报告", "数据库与中间件配置基线核查报告", "密钥管理服务配置与轮换记录", "用户信息保护制度与访问审批记录", "个人信息权利响应工单与处理记录", "数据存储地域清单与出境评估材料", "数据资产清单与变更登记记录", "重要数据识别分析表与目录备案材料", "数据处理活动分析表", "合作方管理台账与安全协议"],
    "安全管理": ["内部安全管理制度与操作规程清单", "网络安全负责人授权文件", "等级保护定级报告与备案证明", "定级对象划分依据与专家评审意见", "国际联网备案证明", "计算机机房验收与检测资料", "信息系统案件报告流程与演练记录", "公安机关监督检查与整改台账", "安全专用产品销售许可证材料", "员工行为规范与保密承诺", "应急预案、演练计划与演练报告", "变更管理制度与变更工单样本", "系统退出检查清单与销毁确认记录", "从业人员培训与技能考核记录", "投诉举报制度与受理台账", "供应商安全能力评估报告与合同安全条款", "组件清单（SBOM）与漏洞扫描记录", "上线前安全测评报告与整改闭环记录", "开源智能体部署台账与责任人清单", "采购国家安全风险预判报告", "定级备案与变更重新定级记录", "数据安全风险评估报告与报送凭证"],
}

FIELDS = ["判定标准", "常见风险点", "标准回答话术", "整改建议"]

def row(vals):
    return "| " + " | ".join(str(v) for v in vals) + " |"

def parse(md):
    post = frontmatter.loads(md.read_text(encoding="utf-8-sig"))
    meta = post.metadata or {}
    body = post.content.strip()
    title = ""
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("#"):
            title = s.lstrip("#").strip()
            break
    if title.startswith("检查项："):
        title = title[4:].strip()
    out = {}
    for f in FIELDS:
        m = re.search(r"\*\*" + f + r"\*\*：(.+)", body)
        out[f] = m.group(1).strip() if m else ""
    out["id"] = str(meta.get("check_id") or md.stem.split("_")[0])
    out["domain"] = str(meta.get("domain") or "")
    out["standard"] = str(meta.get("standard") or "")
    out["title"] = title
    return out

def main():
    docs = [parse(p) for p in sorted(KB_DIR.glob("*.md")) if not p.stem.startswith("EV-")]
    stds = []
    for d in docs:
        if d["standard"] not in stds:
            stds.append(d["standard"])
    L = []
    L.append("# 等保 2.0 三级 + 法律法规 风险评估检查表（" + str(len(docs)) + " 项）")
    L.append("")
    L.append("> **用途**：待评估系统材料到位前的「核查底稿」。每项的判定标准、常见风险点、标准回答话术与整改建议均**原样引用 RiskRAG 知识库原文**，未经改写；法规类条目的判定标准内含具体条款号，可溯源到原文。")
    L.append(">")
    L.append("> 条目总数：" + str(len(docs)) + "　|　依据文件：" + str(len(stds)) + " 部　|　导出方式：直接读取 `knowledge_base/*.md`（YAML frontmatter + 四字段正文）")
    L.append("")
    L.append("## 一、使用说明")
    L.append("")
    L.append("1. **结论口径**：`符合` / `部分符合` / `不符合` / `待核实`。")
    L.append("2. **严禁编造事实**：材料未覆盖的关键数值与配置项一律保留 `[待核实]`，不得以「通常如此」代替证据。")
    L.append("3. **整改建议强制项**：结论为「部分符合」或「不符合」时必须附该项整改建议；结论为「符合」时套用标准回答话术并替换占位符。")
    L.append("4. **依据可溯源**：判定标准中标注了条款号或标准章节号，可回查 `C:\RiskRAG\laws\` 下的原文。")
    L.append("5. **适用性标注**：")
    L.append("   - `CSL-016`~`CSL-022`、`CIC-001`~`CIC-010` 为**关键信息基础设施专有义务**，仅在系统被认定为关基时适用；`CIC-*` 来自 2017 年**征求意见稿，尚未生效**，属前瞻性参考。")
    L.append("   - `REG-002`~`REG-004`、`NIC-*`、`GAS-*` 仅在系统从事国际联网或提供互联网交互式服务时适用。")
    L.append("   - `SCR-*` 仅在采购网络产品服务影响或可能影响国家安全时适用。")
    L.append("   - `TEL-*`、`TAS-*`、`TKD-*` 适用于电信领域数据处理者。")
    L.append("   - `MIIT-*` 适用于在中华人民共和国境内部署使用 OpenClaw（\"龙虾\"）开源智能体的单位。")
    L.append("6. **未纳入条目说明**：GB/T 22239-2019、GB/T 25058-2019、GB/T 25070-2019 三份标准的 PDF 正文在本机提取时为乱码（字体子集映射缺失），未据其新增条目；等保类条目沿用已入库条目。定级流程类内容以 GB/T 22240-2020 可读章节单独成条（`GRD-*`）。")
    L.append("")
    L.append("## 二、依据文件与覆盖度")
    L.append("")
    L.append(row(["依据文件", "条目数", "编号范围"]))
    L.append(row(["---", "---", "---"]))
    ordered = [s for s in STANDARD_ORDER if s in stds] + [s for s in stds if s not in STANDARD_ORDER]
    for s in ordered:
        g = [d for d in docs if d["standard"] == s]
        groups = {}
        for d in g:
            p = d["id"].split("-")[0]
            groups[p] = groups.get(p, 0) + 1
        rng = "、".join(p + "-001~" + p + "-" + str(groups[p]).zfill(3) for p in sorted(groups))
        L.append(row([s, len(g), rng]))
    L.append(row(["**合计**", "**" + str(len(docs)) + "**", "—"]))
    L.append("")
    L.append(row(["安全域", "条目数"]))
    L.append(row(["---", "---"]))
    for dom in DOMAIN_ORDER:
        n = len([d for d in docs if d["domain"] == dom])
        if n:
            L.append(row([dom, n]))
    L.append("")
    L.append("## 三、评估结论汇总（待填写）")
    L.append("")
    L.append(row(["编号", "安全域", "依据", "检查项", "结论", "整改责任方"]))
    L.append(row(["---", "---", "---", "---", "---", "---"]))
    for d in docs:
        L.append(row(["`" + d["id"] + "`", d["domain"], d["standard"], d["title"], "`[待核实]`", "待指定"]))
    L.append("")
    L.append(row(["结论", "数量"]))
    L.append(row(["---", "---"]))
    L.append(row(["符合", 0]))
    L.append(row(["部分符合", 0]))
    L.append(row(["不符合", 0]))
    L.append(row(["待核实", len(docs)]))
    L.append(row(["**合计**", "**" + str(len(docs)) + "**"]))
    L.append("")
    L.append("## 四、按安全域逐项展开")
    L.append("")
    for dom in DOMAIN_ORDER:
        items = [d for d in docs if d["domain"] == dom]
        if not items: continue
        L.append("### " + dom + "（" + str(len(items)) + " 项）")
        L.append("")
        for d in items:
            L.append("#### `" + d["id"] + "` ｜ " + d["title"])
            L.append("")
            L.append("- **依据**：`" + d["standard"] + "`")
            for f in FIELDS:
                L.append("- **" + f + "**：" + d[f])
            L.append("- **结论**：`[待核实]`")
            L.append("")
    L.append("## 五、待补充材料清单")
    L.append("")
    L.append("### 5.1 按安全域汇总")
    L.append("")
    for dom in DOMAIN_ORDER:
        mats = DOMAIN_MATERIALS.get(dom)
        if not mats: continue
        L.append("**" + dom + "**")
        L.append("")
        for i, m in enumerate(mats, 1):
            L.append(str(i) + ". " + m)
        L.append("")
    L.append("## 六、报告生成说明")
    L.append("")
    L.append("- 导出脚本：`C:\RiskRAG\tools\export_checklist.py`（读取 knowledge_base 的 YAML frontmatter 与四字段正文，全文原样引用，不改写）。")
    L.append("- 法规原文与国标 PDF 留存于 `C:\RiskRAG\laws\`。")
    L.append("- 编码：UTF-8 无 BOM。")
    L.append("")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / OUT_NAME
    out.write_text("\n".join(L), encoding="utf-8")
    print("[OK] " + str(out) + " | " + str(len(docs)) + " items | " + str(len(L)) + " lines | " + str(out.stat().st_size) + " bytes")

if __name__ == "__main__":
    main()