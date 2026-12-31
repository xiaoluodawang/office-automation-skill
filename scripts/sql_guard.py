#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQL 风险分级器（只依赖 Python 3.8+ 标准库）。

把一段 SQL 拆成独立语句，逐条判定风险等级，给出是否必须二次确认。
- 低风险：SELECT / SHOW / DESCRIBE / EXPLAIN —— 可直接执行
- 中风险：INSERT / UPDATE ... WHERE / CREATE INDEX —— 说明影响后执行，需确认
- 高风险：DELETE / DROP / TRUNCATE / ALTER / RENAME / 权限变更 —— 先备份，二次确认
- 直接拦下：不带 WHERE 的 DELETE/UPDATE、WHERE 1=1、DROP/TRUNCATE、多语句混写

用法：
    python sql_guard.py --sql "DELETE FROM orders WHERE id=1"
    python sql_guard.py --file change.sql
    echo "SELECT 1" | python sql_guard.py

返回码：0 低风险可执行；2 中风险需确认；3 高风险或已拦下。
"""

import argparse
import json
import re
import sys

LOW = "low"
MID = "mid"
HIGH = "high"
RANK = {LOW: 0, MID: 1, HIGH: 2}

READONLY_KEYWORDS = {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "USE", "SET"}
MID_KEYWORDS = {"INSERT", "UPDATE", "REPLACE", "CREATE"}
HIGH_KEYWORDS = {"DELETE", "DROP", "TRUNCATE", "ALTER", "RENAME", "GRANT", "REVOKE", "FLUSH"}

RISK_ADVICE = {
    LOW: "可直接执行（只读）。",
    MID: "执行前说明影响行数并取得确认，建议先在同条件 SELECT 下核对范围。",
    HIGH: "先给出备份方案（mysqldump 或 CREATE TABLE 备份表 AS SELECT），拿到明确确认再执行。",
}


def strip_comments(sql: str) -> str:
    """去掉 -- 行注释、# 行注释、/* */ 块注释，保留字符串字面量内容。"""
    out = []
    i, n = 0, len(sql)
    quote = None
    while i < n:
        ch = sql[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(sql[i + 1])
                i += 2
                continue
            if ch == quote:
                # 处理 '' 或 "" 转义
                if i + 1 < n and sql[i + 1] == quote:
                    out.append(sql[i + 1])
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if sql.startswith("--", i) or ch == "#":
            while i < n and sql[i] != "\n":
                i += 1
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j == -1 else j + 2
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_statements(sql: str):
    """按分号切分语句，忽略字符串与反引号内的分号。"""
    stmts, buf = [], []
    quote = None
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(sql[i + 1])
                i += 2
                continue
            if ch == quote:
                if i + 1 < n and sql[i + 1] == quote:
                    buf.append(sql[i + 1])
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == ";":
            stmts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if "".join(buf).strip():
        stmts.append("".join(buf))
    return [s.strip() for s in stmts if s.strip()]


def first_keyword(stmt: str) -> str:
    body = stmt.lstrip("( \t\r\n")
    m = re.match(r"[A-Za-z_]+", body)
    if not m:
        return ""
    kw = m.group(0).upper()
    if kw == "WITH":
        # CTE：取最外层动词，兜底按查询处理
        tail = body[m.end():]
        for cand in ("INSERT", "UPDATE", "DELETE", "REPLACE", "SELECT"):
            if re.search(r"\b%s\b" % cand, tail, re.IGNORECASE):
                return cand
        return "SELECT"
    return kw


def has_where(stmt: str) -> bool:
    return re.search(r"\bWHERE\b", stmt, re.IGNORECASE) is not None


def trivial_where(stmt: str) -> bool:
    """识别 WHERE 1=1 / WHERE 'a'='a' / WHERE TRUE 这类恒真条件。"""
    m = re.search(r"\bWHERE\b(.*?)(\bORDER\b|\bLIMIT\b|\bGROUP\b|$)", stmt, re.IGNORECASE | re.DOTALL)
    if not m:
        return False
    cond = re.sub(r"[\s()]", "", m.group(1)).lower()
    if not cond:
        return True
    trivial = {"1=1", "true", "1", "'a'='a'", "'1'='1'", "0=0", "2>1", "1like1"}
    if cond in trivial:
        return True
    return re.fullmatch(r"(\d+)=(\d+)", cond) is not None and cond.split("=")[0] == cond.split("=")[1]


def analyze(stmt: str):
    kw = first_keyword(stmt)
    reasons = []
    risk = LOW

    if kw in READONLY_KEYWORDS:
        risk = LOW
        reasons.append("只读语句（%s）" % kw)
    elif kw == "CREATE":
        if re.search(r"\bINDEX\b", stmt, re.IGNORECASE):
            risk = MID
            reasons.append("CREATE INDEX：在线建索引，大表会占用 IO")
        else:
            risk = HIGH
            reasons.append("DDL（CREATE TABLE/VIEW 等）：需先确认表结构与备份")
    elif kw in MID_KEYWORDS:
        risk = MID
        reasons.append("写操作（%s）" % kw)
        if kw == "UPDATE":
            if not has_where(stmt):
                risk = HIGH
                reasons.append("UPDATE 不带 WHERE：会影响整表，已拦下")
            elif trivial_where(stmt):
                risk = HIGH
                reasons.append("UPDATE 的 WHERE 恒为真：等价于全表更新，已拦下")
    elif kw in HIGH_KEYWORDS:
        risk = HIGH
        reasons.append("高风险语句（%s）" % kw)
        if kw == "DELETE":
            if not has_where(stmt):
                reasons.append("DELETE 不带 WHERE：会清空整表，已拦下")
            elif trivial_where(stmt):
                reasons.append("DELETE 的 WHERE 恒为真：等价于清空整表，已拦下")
        if kw in ("DROP", "TRUNCATE"):
            reasons.append("%s 不可回滚，必须备份并二次确认" % kw)
        if kw in ("GRANT", "REVOKE"):
            reasons.append("权限变更：确认授权对象与最小权限")
    elif kw in ("BEGIN", "START", "COMMIT", "ROLLBACK"):
        risk = LOW
        reasons.append("事务控制语句")
    else:
        risk = MID
        reasons.append("未识别的语句类型（%s），按需确认处理" % (kw or "空"))

    if re.search(r"\bSELECT\s+\*", stmt, re.IGNORECASE):
        reasons.append("提示：SELECT * 会拖慢大表传输，建议只取需要的列")
    if kw == "SELECT" and not re.search(r"\bLIMIT\b", stmt, re.IGNORECASE) and not re.search(r"\bCOUNT\s*\(", stmt, re.IGNORECASE):
        reasons.append("提示：查询未加 LIMIT，大表可能拖库")
    if re.search(r"\b(UPDATE|DELETE)\b", stmt, re.IGNORECASE) and not re.search(r"\bLIMIT\b", stmt, re.IGNORECASE):
        reasons.append("提示：写操作未加 LIMIT，建议小批量执行")
    return kw, risk, reasons


def main():
    ap = argparse.ArgumentParser(description="SQL 风险分级器")
    ap.add_argument("--sql", help="直接给 SQL 文本")
    ap.add_argument("--file", help="从文件读 SQL")
    ap.add_argument("--text", action="store_true", help="输出人类可读文本而不是 JSON")
    args = ap.parse_args()

    if args.file:
        with open(args.file, "r", encoding="utf-8-sig") as f:
            raw = f.read()
    elif args.sql:
        raw = args.sql
    elif not sys.stdin.isatty():
        raw = sys.stdin.read()
    else:
        ap.error("需要 --sql / --file，或通过管道传入 SQL")

    cleaned = strip_comments(raw)
    statements = split_statements(cleaned)
    if not statements:
        print("没有解析到有效 SQL。")
        return 1

    results, overall = [], LOW
    blocked = False
    for idx, stmt in enumerate(statements, 1):
        kw, risk, reasons = analyze(stmt)
        if any(("拦下" in r) or ("不可回滚" in r) for r in reasons):
            blocked = True
        overall = risk if RANK[risk] > RANK[overall] else overall
        results.append({
            "index": idx,
            "keyword": kw,
            "risk": risk,
            "blocked": any("拦下" in r or "不可回滚" in r for r in reasons),
            "reasons": reasons,
            "statement": re.sub(r"\s+", " ", stmt).strip()[:500],
        })

    multi = len(statements) > 1
    if multi:
        overall = HIGH
        blocked = True

    need_confirm = overall != LOW
    exit_code = 0 if overall == LOW else (3 if (overall == HIGH) else 2)
    payload = {
        "status": "blocked" if blocked else ("need_confirm" if need_confirm else "ok"),
        "overall_risk": overall,
        "need_confirm": need_confirm,
        "blocked": blocked,
        "statement_count": len(statements),
        "multi_statement_warning": multi,
        "advice": RISK_ADVICE[overall],
        "statements": results,
    }

    if args.text:
        print("总体风险：%s｜需确认：%s｜已拦下：%s" % (overall.upper(), "是" if need_confirm else "否", "是" if blocked else "否"))
        print("建议：%s" % RISK_ADVICE[overall])
        for r in results:
            print("\n[%d] %s 风险=%s 语句=%s" % (r["index"], r["keyword"] or "-", r["risk"].upper(), r["statement"]))
            for reason in r["reasons"]:
                print("    - %s" % reason)
        if multi:
            print("\n注意：检测到多条语句混写，已按高风险处理，请逐条执行。")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
