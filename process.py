# -*- coding: utf-8 -*-
"""清洗、脱敏并输出带 YAML front matter 的 Markdown 文件"""
import json, re, os, datetime

RAW = "raw_records.json"
OUT = "output/md"
COLLECTED = datetime.date.today().isoformat()

# ---------- 脱敏 ----------
ORG_SUFFIX = ["有限责任公司", "股份有限公司", "有限公司", "个体工商户", "个人独资企业",
              "合伙企业", "分公司", "幼儿园", "有限公司分公司", "公司", "幼儿园有限公司",
              "事务所", "合作社", "研究院", "医院", "学校", "超市", "便利店", "餐饮店",
              "药店", "药房", "诊所", "酒店", "宾馆", "商行", "门市部", "商店", "店", "厂",
              "中心", "会所", "农庄", "工作室"]

def mask_org(name):
    """机构名称脱敏：保留行政区划前缀与主体类型后缀，字号（识别性主体部分）整体屏蔽"""
    name = name.strip()
    if not name:
        return ""
    # 末尾括号内的组织形式，如（个体工商户）
    paren = ""
    m = re.search(r"[（(](个体工商户|个人独资企业|普通合伙|特殊普通合伙|合伙企业)[）)]\s*$", name)
    if m:
        paren = "（" + m.group(1) + "）"
        name = name[: m.start()].strip()
    # 主体类型后缀（取最长匹配）
    tail = ""
    for s in sorted(ORG_SUFFIX, key=len, reverse=True):
        if name.endswith(s) and len(name) - len(s) >= 3:
            tail = s
            break
    core = name[: len(name) - len(tail)] if tail else name
    # 行政区划前缀
    m2 = re.match(r"^(深圳(?:市)?(?:[\u4e00-\u9fa5]{2,4}?(?:区|县|新区))?)", core)
    region = m2.group(1) if m2 else ""
    mid = core[len(region):] if region else core
    if mid:
        return region + "*" * len(mid) + tail + paren
    return core[:1] + "*" * max(1, len(core) - 1) + tail + paren

def mask_person(name):
    """自然人：保留姓氏"""
    name = name.strip()
    if not name:
        return ""
    if len(name) == 1:
        return name + "*"
    return name[0] + "*" * (len(name) - 1)

def mask_code(code, head=4, tail=4):
    code = (code or "").strip()
    if not code:
        return ""
    if len(code) <= head + tail:
        return code[:1] + "*" * (len(code) - 1)
    return code[:head] + "*" * (len(code) - head - tail) + code[-tail:]

# ---------- 清洗 ----------
def norm(s):
    if not s:
        return ""
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    s = re.sub(r"[ \t\r\n]+", " ", s)
    return s.strip(" ;；,，")

NUM = r"[\d〇零一二三四五六七八九十百千]"
CLAUSE_RE = re.compile(r"^(第" + NUM + r"+([章节条款项]))")

def peel(p):
    """从一段文字前端逐级剥离「第X编/章/节/条/款」，返回(条款层级列表, 剩余正文)"""
    clauses, rest = [], p.strip()
    while rest:
        m = CLAUSE_RE.match(rest)
        if not m:
            break
        tok, unit = m.group(1), m.group(2)
        tail = rest[len(tok):].strip()
        if unit in "章节":
            # 章/节标题与编号连写时整体作为条款
            if tail and len(tail) <= 20 and not re.search(r"[。；，]", tail):
                clauses.append(tok + tail)
                rest = ""
                break
            clauses.append(tok)
            rest = tail
            continue
        clauses.append(tok)
        rest = tail
        # 条 之后若非“第X款”，剩余即条文正文
        if unit == "条" and rest and not rest.startswith("第"):
            break
    return clauses, rest

def norm_keep(s):
    """仅压缩空白，保留原有标点（用于法条正文）"""
    if not s:
        return ""
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    s = re.sub(r"[ \t\r\n]+", " ", s)
    return s.strip()

def split_basis(txt):
    """处罚依据：拆为多条引用，每条含 法规名 / 条款路径 / 条文内容"""
    t = norm_keep(txt)
    if not t:
        return []
    blocks = re.split(r"(?<=[。；：])\s+(?=[^ \u3000]{4,60}/(?:第|总则|附则))", t)
    cites = []
    for blk in blocks:
        parts = [p.strip() for p in blk.split("/") if p.strip()]
        if not parts:
            continue
        law = parts[0]
        m = re.match(r"^(.+?[）)])\s*(.+)$", law)
        if m and m.group(2) in m.group(1):
            law = m.group(1)
        clauses, texts = [], []
        for p in parts[1:]:
            if not texts:
                cs, rest = peel(p)
                if cs:
                    clauses.extend(cs)
                    if rest:
                        texts.append(rest)
                    continue
            texts.append(p)
        cites.append({
            "law": law,
            "clause": " / ".join(clauses),
            "text": " ".join(texts),
        })
    return cites

def money(pattern, txt):
    m = re.search(pattern, txt or "")
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None

def entity_kind(name):
    if "个体工商户" in name:
        return "个体工商户"
    if name.endswith("幼儿园") or "学校" in name:
        return "事业单位/社会组织"
    if name.endswith(("有限公司", "有限责任公司", "股份有限公司", "公司", "分公司")):
        return "企业法人"
    return "其他组织"

def yq(v):
    """YAML 标量：字符串统一双引号（JSON 转义即合法 YAML）"""
    if v is None or v == "":
        return '""'
    return json.dumps(str(v), ensure_ascii=False)

def ylist(items):
    return "[" + ", ".join(yq(i) for i in items) + "]"

# ---------- 主流程 ----------
def main():
    rows = json.load(open(RAW, encoding="utf-8"))
    os.makedirs(OUT, exist_ok=True)
    index_lines = []

    for i, r in enumerate(rows, 1):
        raw_org = norm(r.get("行政相对人名称", ""))
        raw_legal = norm(r.get("法定代表人(负责人)姓名", ""))
        m_org = mask_org(raw_org)
        m_legal = mask_person(raw_legal)

        name = norm(r.get("处罚名称", ""))
        result = norm(r.get("处罚结果", ""))
        reason = norm(r.get("处罚事由", ""))
        basis = norm_keep(r.get("处罚依据", ""))

        # 正文中的主体名替换
        for src, dst in ((raw_org, m_org), (raw_legal, m_legal)):
            if src and len(src) >= 2:
                name = name.replace(src, dst)
                result = result.replace(src, dst)
                reason = reason.replace(src, dst)
                basis = basis.replace(src, dst)
        # 结果中“对相关责任人XXX”未在字段中出现的自然人
        result = re.sub(r"(责任人)([\u4e00-\u9fa5]{2,4})(?=[处采罚，,;；]|$)",
                        lambda m: m.group(1) + mask_person(m.group(2)), result)
        # 兜底：残留的本案相对人短名
        name = re.sub(re.escape(m_org).replace(r"\*", r"[\u4e00-\u9fa5\*]"), m_org, name)

        cites = split_basis(basis)
        law_names = [c["law"] for c in cites]
        fine = money(r"罚款\s*([\d.]+)\s*元", result)
        confisc = money(r"没收违法所得\s*([\d.]+)\s*元", result)

        doc_no = norm(r.get("行政处罚决定书文号", ""))
        date = norm(r.get("处罚决定日期", "")) or norm(r.get("_api_date", ""))[:10]
        kind = entity_kind(raw_org)
        ptype = norm(r.get("处罚类别", ""))
        tags = ["行政处罚", "市场监管", ptype.replace(";", "/")]
        if reason:
            tags.append(reason)

        fname = re.sub(r"[\\/:*?\"<>|〔〕]", "", f"{date}_{i:02d}_{doc_no}")
        path = os.path.join(OUT, fname + ".md")

        fm = [
            "---",
            f"title: {yq(f'{doc_no}｜{name}')}",
            f"doc_no: {yq(doc_no)}",
            f"penalty_name: {yq(name)}",
            f"decision_date: {date}",
            f"entity_name: {yq(m_org)}",
            f"entity_type: {yq(kind)}",
            f"legal_representative: {yq(m_legal)}",
            f"credit_code: {yq(mask_code(r.get('统一社会信用代码')))}",
            f"business_reg_no: {yq(mask_code(r.get('工商登记码')))}",
            f"penalty_type: {yq(ptype)}",
            f"penalty_reason: {yq(reason)}",
            f"penalty_result: {yq(result)}",
            f"fine_amount_cny: {fine if fine is not None else 'null'}",
            f"confiscation_amount_cny: {confisc if confisc is not None else 'null'}",
            f"authority: {yq(norm(r.get('处罚机关','')))}",
            f"law_basis: {yq(basis)}",
            f"law_names: {ylist(law_names)}",
            "source: \"深圳市市场监督管理局 信用信息双公示（行政处罚）\"",
            "source_url: \"https://amr.sz.gov.cn/outer/doublePublic/list.html\"",
            f"source_record_id: {yq(r.get('_url','').split('id=')[-1].split('&')[0])}",
            f"lookup_key: {yq(doc_no)}",
            f"collected_at: {COLLECTED}",
            "desensitized: true",
            f"tags: {ylist(tags)}",
            "---",
            "",
        ]

        lines = list(fm)
        lines.append(f"# {name}")
        lines.append("")
        lines.append("| 字段 | 内容 |")
        lines.append("| --- | --- |")
        rows_tbl = [
            ("行政处罚决定书文号", doc_no),
            ("处罚名称", name),
            ("处罚类别", ptype),
            ("处罚事由", reason),
            ("行政相对人名称", m_org),
            ("主体类型", kind),
            ("法定代表人（负责人）", m_legal),
            ("统一社会信用代码", mask_code(r.get("统一社会信用代码"))),
            ("工商登记码", mask_code(r.get("工商登记码"))),
            ("处罚结果", result),
            ("处罚决定日期", date),
            ("处罚机关", norm(r.get("处罚机关", ""))),
        ]
        for k, v in rows_tbl:
            lines.append(f"| {k} | {v if v else '—'} |")
        lines.append("")
        lines.append("## 处罚依据")
        lines.append("")
        if cites:
            for n, c in enumerate(cites, 1):
                head = f"**{n}. {c['law']}**"
                if c["clause"]:
                    head += f"　`{c['clause']}`"
                lines.append(head)
                lines.append("")
                if c["text"]:
                    lines.append(f"> {c['text']}")
                    lines.append("")
        else:
            lines.append("—")
            lines.append("")
        lines.append("## 数据来源")
        lines.append("")
        lines.append("- 来源：深圳市市场监督管理局（深圳市知识产权局）信用信息“双公示”平台（行政处罚公示）")
        lines.append("- 平台入口：https://amr.sz.gov.cn/outer/doublePublic/list.html")
        lines.append(f"- 记录标识：{r.get('_url','').split('id=')[-1].split('&')[0]}")
        lines.append(f"- 检索键：按决定书文号「{doc_no}」检索可复现原始公示")
        lines.append(f"- 采集时间：{COLLECTED}")
        lines.append("- 说明：本文数据已做脱敏处理，主体名称、自然人姓名及主体标识码均作屏蔽，"
                     "保留主体类型与地域前缀用于语义识别。原始记录以官方公示为准。")
        lines.append("- 注：官方详情页链接内嵌可解码出原始主体名称的加密参数，按脱敏要求未予保留，"
                     "改以记录标识 + 决定书文号作为溯源依据。")
        lines.append("")
        open(path, "w", encoding="utf-8").write("\n".join(lines))
        index_lines.append((date, doc_no, m_org, ptype, result, os.path.basename(path)))
        print(f"{i:02d} ✓ {os.path.basename(path)}")

    # 索引文件
    idx = [
        "---",
        "title: \"深圳市市场监督管理局 行政处罚公示数据（最新10条）\"",
        f"generated_at: {COLLECTED}",
        "source: \"深圳市市场监督管理局 信用信息双公示\"",
        "source_url: \"https://amr.sz.gov.cn/outer/doublePublic/list.html\"",
        "record_count: 10",
        "frequency: \"一次性（最新公示）\"",
        "desensitized: true",
        f"tags: {ylist(['行政处罚', '市场监管', '深圳', '数据采集'])}",
        "---",
        "",
        "# 深圳市市场监督管理局 行政处罚公示（最新 10 条）",
        "",
        f"采集时间：{COLLECTED}　|　数据条数：10　|　排序：处罚决定日期倒序",
        "",
        "| # | 决定日期 | 决定书文号 | 行政相对人（脱敏） | 处罚类别 | 处罚结果 | 文件 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, (d, no, org, pt, res, fn) in enumerate(index_lines, 1):
        idx.append(f"| {i} | {d} | {no} | {org} | {pt} | {res} | [{fn}](./{fn}) |")
    idx += [
        "",
        "## 字段说明",
        "",
        "| 字段 | 说明 |",
        "| --- | --- |",
        "| `doc_no` | 行政处罚决定书文号 |",
        "| `entity_name` | 行政相对人名称（脱敏：保留前 2 字 + 主体类型后缀） |",
        "| `legal_representative` | 法定代表人/负责人（脱敏：保留姓氏） |",
        "| `credit_code` | 统一社会信用代码（脱敏：保留前 4 位与后 4 位） |",
        "| `penalty_type` | 处罚类别（罚款/没收违法所得/警告等，多项以分号分隔） |",
        "| `penalty_result` | 处罚结果原文（已清洗空白，人名同步脱敏） |",
        "| `law_basis` / `law_names` | 处罚依据原文；`law_names` 为从中抽取的所引法规名称列表 |",
        "| `fine_amount_cny` | 罚款金额（元），从处罚结果中结构化提取 |",
        "| `source_record_id` / `lookup_key` | 平台内部记录标识 / 溯源检索键（决定书文号） |",
        "",
        "## 采集与清洗说明",
        "",
        "1. **采集方式**：目标站点启用加速乐（`__jsl_clearance_s`）JS 挑战，直接 HTTP 请求返回 521/412。"
        "采用无头浏览器（Chrome + Playwright）完成挑战后，复用页面会话调用站内 JSON 接口 "
        "`/outer/xzcf/loading_xzcf_list.do` 取列表，再逐条进入详情页解析完整字段。",
        "2. **结构化解析**：详情页为 `label/value` 表格布局，按单元格标签提取字段；"
        "相对人代码子表按表头映射（统一社会信用代码 / 工商登记码等）。",
        "3. **清洗规则**：统一全角空格与不可见字符、压缩连续空白、去除尾部标点；"
        "处罚依据按 `/` 拆分为法规名称与条款路径；从处罚结果正则提取罚款金额与没收金额。",
        "4. **脱敏规则**：机构名称保留行政区划前缀与主体类型后缀（如「深圳市龙岗区****超市（个体工商户）」），"
        "字号部分整体以 `*` 替换；自然人保留姓氏；统一社会信用代码/工商登记码保留前 4 位与后 4 位；"
        "处罚名称、处罚结果等自由文本中的主体名与责任人姓名同步替换。处罚机关为政府机构，不作脱敏。",
        "5. **溯源链接处理**：官方详情页 URL 的 `name` 参数为可逆加密的处罚名称（可解码出完整主体名称），"
        "为免脱敏失效已剔除，改用平台入口 + `source_record_id` + 决定书文号 `lookup_key` 作为溯源依据。",
        "",
    ]
    open(os.path.join(OUT, "README.md"), "w", encoding="utf-8").write("\n".join(idx))
    print("索引已写入 output/md/README.md")

if __name__ == "__main__":
    main()
