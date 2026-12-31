#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零依赖 xlsx 结构读取器（只用 Python 3.8+ 标准库，不需要 openpyxl）。

用途：做 Excel 报表前先「体检」——看清工作表、行列数、表头、样例行、每列空值比例，
以及哪些数字/日期被存成了文本。只读，不修改任何文件。

用法：
    python xlsx_peek.py 销售明细.xlsx
    python xlsx_peek.py 销售明细.xlsx --rows 15
    python xlsx_peek.py 销售明细.xlsx --sheet 明细 --json
    python xlsx_peek.py 销售明细.xlsx --list

不支持：xls 老格式、宏、图片、图表内容（只看单元格数据）。
"""

import argparse
import json
import re
import sys
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"

BUILTIN_DATE_FMTS = set(list(range(14, 23)) + list(range(45, 48)))
EPOCH = datetime(1899, 12, 30)


def col_index(cell_ref):
    m = re.match(r"([A-Za-z]+)", cell_ref or "")
    if not m:
        return None
    idx = 0
    for ch in m.group(1).upper():
        idx = idx * 26 + (ord(ch) - 64)
    return idx


def col_name(idx):
    name = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        name = chr(65 + rem) + name
    return name


def read_shared_strings(zf):
    try:
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    out = []
    for si in root.findall(NS + "si"):
        parts = [t.text or "" for t in si.iter(NS + "t")]
        out.append("".join(parts))
    return out


def read_styles(zf):
    """返回 cellXfs 的 numFmtId 列表，以及自定义格式码表。"""
    try:
        root = ET.fromstring(zf.read("xl/styles.xml"))
    except KeyError:
        return [], {}
    custom = {}
    for fmt in root.iter(NS + "numFmt"):
        try:
            custom[int(fmt.get("numFmtId"))] = fmt.get("formatCode") or ""
        except (TypeError, ValueError):
            continue
    xfs = []
    cell_xfs = root.find(NS + "cellXfs")
    if cell_xfs is not None:
        for xf in cell_xfs.findall(NS + "xf"):
            try:
                xfs.append(int(xf.get("numFmtId") or 0))
            except ValueError:
                xfs.append(0)
    return xfs, custom


def is_date_format(num_fmt_id, custom):
    if num_fmt_id in BUILTIN_DATE_FMTS:
        return True
    code = custom.get(num_fmt_id, "")
    if not code:
        return False
    cleaned = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code)
    return re.search(r"[ymdhs]", cleaned, re.IGNORECASE) is not None


def serial_to_date(value):
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num <= 0 or num > 2958465:
        return None
    dt = EPOCH + timedelta(days=num)
    if abs(num - int(num)) < 1e-9:
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def cell_value(cell, shared, xfs, custom):
    t = cell.get("t")
    if t == "inlineStr":
        return "".join(x.text or "" for x in cell.iter(NS + "t"))
    v = cell.find(NS + "v")
    if v is None or v.text is None:
        return ""
    raw = v.text
    if t == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return ""
    if t == "b":
        return "TRUE" if raw == "1" else "FALSE"
    if t in ("str", "e"):
        return raw
    style = cell.get("s")
    try:
        fmt_id = xfs[int(style)] if style is not None else 0
    except (ValueError, IndexError):
        fmt_id = 0
    if is_date_format(fmt_id, custom):
        as_date = serial_to_date(raw)
        if as_date:
            return as_date
    try:
        num = float(raw)
        if num == int(num) and abs(num) < 1e15:
            return str(int(num))
    except ValueError:
        pass
    return raw


def sheet_targets(zf):
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = {}
    try:
        rel_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        for rel in rel_root.findall(PKG_REL + "Relationship"):
            rels[rel.get("Id")] = rel.get("Target")
    except KeyError:
        pass
    sheets = []
    for sh in wb.iter(NS + "sheet"):
        rid = sh.get(NS_REL + "id")
        target = rels.get(rid, "")
        if target.startswith("/"):
            path = target.lstrip("/")
        elif target.startswith("worksheets/"):
            path = "xl/" + target
        elif target:
            path = "xl/" + target.lstrip("./")
        else:
            path = ""
        sheets.append({"name": sh.get("name"), "sheet_id": sh.get("sheetId"), "path": path})
    return sheets


def read_sheet(zf, path, shared, xfs, custom):
    root = ET.fromstring(zf.read(path))
    rows = []
    for row in root.iter(NS + "row"):
        values = {}
        seq = 0
        for cell in row.findall(NS + "c"):
            seq += 1
            idx = col_index(cell.get("r")) or seq
            values[idx] = cell_value(cell, shared, xfs, custom)
        if values:
            width = max(values)
            rows.append([values.get(i, "") for i in range(1, width + 1)])
        else:
            rows.append([])
    return rows


def summarize(name, rows, sample_rows):
    header_idx = None
    for i, row in enumerate(rows):
        if any(str(c).strip() for c in row):
            header_idx = i
            break
    header = rows[header_idx] if header_idx is not None else []
    data = rows[header_idx + 1:] if header_idx is not None else []
    data = [r for r in data if any(str(c).strip() for c in r)]
    width = max([len(r) for r in rows] + [0])
    cols = []
    for c in range(width):
        non_empty = 0
        numeric = 0
        date_like = 0
        for r in data:
            val = str(r[c]).strip() if c < len(r) else ""
            if not val:
                continue
            non_empty += 1
            if re.fullmatch(r"-?\d+(\.\d+)?", val):
                numeric += 1
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2}:\d{2})?", val):
                date_like += 1
        kind = "空列"
        if non_empty:
            if date_like >= non_empty * 0.8:
                kind = "日期"
            elif numeric >= non_empty * 0.8:
                kind = "数值"
            else:
                kind = "文本"
        cols.append({
            "column": col_name(c + 1),
            "header": header[c] if c < len(header) else "",
            "type": kind,
            "non_empty": non_empty,
            "empty": max(len(data) - non_empty, 0),
        })
    sample = []
    for r in data[:sample_rows]:
        sample.append([str(c) for c in r])
    return {
        "sheet": name,
        "total_rows": len(rows),
        "header_row_number": (header_idx + 1) if header_idx is not None else None,
        "data_rows": len(data),
        "columns": width,
        "header": [str(c) for c in header],
        "column_stats": cols,
        "sample": sample,
    }


def main():
    ap = argparse.ArgumentParser(description="零依赖 xlsx 结构读取器")
    ap.add_argument("path", help="xlsx 文件路径")
    ap.add_argument("--sheet", help="只看指定工作表")
    ap.add_argument("--rows", type=int, default=8, help="样例行数，默认 8")
    ap.add_argument("--list", action="store_true", help="只列出工作表")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    try:
        zf = zipfile.ZipFile(args.path)
    except FileNotFoundError:
        print("文件不存在：%s" % args.path)
        return 1
    except zipfile.BadZipFile:
        print("不是有效的 xlsx（可能是 xls 老格式或文件损坏）：%s" % args.path)
        return 1

    with zf:
        sheets = sheet_targets(zf)
        if args.list:
            for i, s in enumerate(sheets, 1):
                print("%d. %s" % (i, s["name"]))
            return 0

        shared = read_shared_strings(zf)
        xfs, custom = read_styles(zf)
        chosen = sheets
        if args.sheet:
            chosen = [s for s in sheets if s["name"] == args.sheet]
            if not chosen:
                print("找不到工作表「%s」，现有：%s" % (args.sheet, "、".join(s["name"] for s in sheets)))
                return 1

        results = []
        for s in chosen:
            if not s["path"]:
                continue
            try:
                rows = read_sheet(zf, s["path"], shared, xfs, custom)
            except KeyError:
                continue
            results.append(summarize(s["name"], rows, args.rows))

    if args.json:
        print(json.dumps({"file": args.path, "sheet_count": len(sheets), "sheets": results}, ensure_ascii=False, indent=2))
        return 0

    print("文件：%s" % args.path)
    print("工作表：%d 个（%s）" % (len(sheets), "、".join(s["name"] for s in sheets)))
    for r in results:
        print("\n== %s ==" % r["sheet"])
        print("  行 %d（含表头，数据 %d 行）× 列 %d｜表头在第 %s 行" % (
            r["total_rows"], r["data_rows"], r["columns"], r["header_row_number"]))
        print("  表头：%s" % " | ".join(h for h in r["header"] if h))
        print("  列概览：")
        for c in r["column_stats"]:
            print("    %-4s %-14s %s  非空 %d / 空 %d" % (
                c["column"], (c["header"] or "(无表头)")[:14], c["type"], c["non_empty"], c["empty"]))
        if r["sample"]:
            print("  样例（前 %d 行）：" % len(r["sample"]))
            for i, row in enumerate(r["sample"], 1):
                print("    %d: %s" % (i, " | ".join(row)))
    text_cols = []
    for r in results:
        for c in r["column_stats"]:
            if c["type"] == "文本" and c["header"] and c["non_empty"]:
                text_cols.append("%s!%s" % (r["sheet"], c["header"]))
    if text_cols:
        print("\n提醒：以下列是文本类型，若里面装的是数字/日期，做透视和求和前要先转类型：%s" % "、".join(text_cols[:12]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
