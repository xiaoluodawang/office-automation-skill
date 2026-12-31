#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交付前自检器（只用 Python 3.8+ 标准库）。

检查交付物是否真的能打开、结构是否完整、有没有残留占位符，适合在把 xlsx/docx/pptx
交给用户之前跑一遍。只读，不修改文件。

用法：
    python check_delivery.py 报表.xlsx 汇报.pptx 报告.docx
    python check_delivery.py *.docx --json
    python check_delivery.py 报告.docx --strict   # 警告也当失败

返回码：0 全部通过；1 有错误（或 --strict 下有警告）。
"""

import argparse
import json
import os
import re
import sys
import zipfile

TEXT_EXT = {".csv", ".txt", ".md", ".sql", ".json", ".log"}
OFFICE_EXT = {".xlsx", ".docx", ".pptx", ".xlsm", ".docm", ".pptm"}

REQUIRED_PARTS = {
    ".docx": ["word/document.xml"],
    ".docm": ["word/document.xml"],
    ".xlsx": ["xl/workbook.xml"],
    ".xlsm": ["xl/workbook.xml"],
    ".pptx": ["ppt/presentation.xml"],
    ".pptm": ["ppt/presentation.xml"],
}

ERROR_PATTERNS = [
    (re.compile(r"\{\{[^}]{0,40}\}\}"), "残留占位符 {{...}}"),
    (re.compile(r"\bTODO\b", re.IGNORECASE), "残留 TODO"),
    (re.compile(r"\bTBD\b", re.IGNORECASE), "残留 TBD"),
    (re.compile(r"\bXXX+\b"), "残留 XXX"),
]
WARN_PATTERNS = [
    (re.compile(r"待补充|待填写|待确认|待核实|待定"), "含「待补充/待确认」类字样，确认是有意保留"),
    (re.compile(r"\bN/?A\b"), "含 N/A 字样，确认不是漏填"),
]


def office_text(zf, ext):
    """从 office 包里抽正文文本，用于占位符扫描。"""
    names = []
    if ext in (".docx", ".docm"):
        names = ["word/document.xml"]
    elif ext in (".pptx", ".pptm"):
        names = [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
    elif ext in (".xlsx", ".xlsm"):
        names = [n for n in zf.namelist() if n in ("xl/sharedStrings.xml", "xl/workbook.xml")]
        names += [n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
    chunks = []
    for n in names:
        try:
            raw = zf.read(n).decode("utf-8", "ignore")
        except KeyError:
            continue
        # 只留标签之间的文字，避免把标签名当成正文
        text = re.sub(r"<[^>]+>", " ", raw)
        chunks.append(text)
    return " ".join(chunks)


def check_file(path, strict):
    result = {"file": os.path.abspath(path), "errors": [], "warnings": [], "info": {}}
    if not os.path.exists(path):
        result["errors"].append("文件不存在")
        return result
    size = os.path.getsize(path)
    result["info"]["size_bytes"] = size
    if size == 0:
        result["errors"].append("文件为空（0 字节）")
        return result
    if size < 1024:
        result["warnings"].append("文件小于 1KB，可能只有空壳")

    ext = os.path.splitext(path)[1].lower()
    result["info"]["type"] = ext or "(无扩展名)"
    text = ""

    if ext in OFFICE_EXT:
        try:
            with zipfile.ZipFile(path) as zf:
                bad = zf.testzip()
                if bad:
                    result["errors"].append("压缩包内文件损坏：%s" % bad)
                for part in REQUIRED_PARTS.get(ext, []):
                    if part not in zf.namelist():
                        result["errors"].append("缺少关键部件：%s" % part)
                if ext in (".xlsx", ".xlsm"):
                    sheets = [n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
                    result["info"]["sheets"] = len(sheets)
                    if not sheets:
                        result["errors"].append("没有工作表")
                if ext in (".pptx", ".pptm"):
                    slides = [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
                    result["info"]["slides"] = len(slides)
                    if not slides:
                        result["errors"].append("没有幻灯片")
                if ext in (".docx", ".docm"):
                    doc = zf.read("word/document.xml") if "word/document.xml" in zf.namelist() else b""
                    result["info"]["paragraphs"] = len(re.findall(rb"<w:p[ >]", doc))
                    if result["info"]["paragraphs"] == 0:
                        result["errors"].append("正文段落数为 0")
                text = office_text(zf, ext)
        except zipfile.BadZipFile:
            result["errors"].append("不是有效的 %s 文件（zip 结构损坏，可能是改了扩展名的旧格式）" % ext)
            return result
    elif ext == ".pdf":
        with open(path, "rb") as f:
            head = f.read(5)
        if head != b"%PDF-":
            result["errors"].append("不是有效的 PDF（文件头不是 %PDF-）")
    elif ext in TEXT_EXT:
        raw = open(path, "rb").read()
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                text = raw.decode(enc)
                result["info"]["encoding"] = enc
                break
            except UnicodeDecodeError:
                continue
        if not text:
            result["warnings"].append("无法按 UTF-8/GBK 解码，可能是二进制或编码异常")
        result["info"]["lines"] = text.count("\n") + 1 if text else 0
    else:
        result["warnings"].append("未识别的扩展名，只做了存在性与大小检查")

    if text:
        if ext in (".md", ".txt"):
            # 文档里用反引号举例说明占位符规范（如 `{{待补充}}`）不算残留
            text = re.sub(r"`[^`\n]*`", " ", text)
        for pattern, msg in ERROR_PATTERNS:
            hits = pattern.findall(text)
            if hits:
                sample = ", ".join(sorted({str(h)[:30] for h in hits})[:5])
                result["errors"].append("%s：%s" % (msg, sample))
        for pattern, msg in WARN_PATTERNS:
            hits = pattern.findall(text)
            if hits:
                sample = ", ".join(sorted({str(h)[:20] for h in hits})[:5])
                result["warnings"].append("%s（%s）" % (msg, sample))

    if strict and result["warnings"]:
        result["errors"].append("--strict 模式：警告计为错误")
    return result


def main():
    ap = argparse.ArgumentParser(description="交付物自检：文件完整性 + 占位符残留")
    ap.add_argument("files", nargs="+", help="待检查的文件路径")
    ap.add_argument("--strict", action="store_true", help="警告也当失败")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    results = [check_file(p, args.strict) for p in args.files]
    failed = [r for r in results if r["errors"]]

    if args.json:
        print(json.dumps({
            "status": "failed" if failed else "ok",
            "checked": len(results),
            "failed": len(failed),
            "results": results,
        }, ensure_ascii=False, indent=2))
    else:
        for r in results:
            flag = "通过" if not r["errors"] else "有问题"
            desc = ", ".join("%s=%s" % (k, v) for k, v in r["info"].items())
            print("[%s] %s" % (flag, r["file"]))
            if desc:
                print("    %s" % desc)
            for e in r["errors"]:
                print("    × %s" % e)
            for w in r["warnings"]:
                print("    ! %s" % w)
        print("\n共检查 %d 个文件，%d 个有问题。" % (len(results), len(failed)))
        if failed:
            print("先修完再交付：占位符补内容、文件另存重生成。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
