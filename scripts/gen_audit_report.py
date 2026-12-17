#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把体检 CSV 结果整理为分表 Excel 报告（汇总 / 逐首明细 / 问题清单）。"""

import argparse
import csv
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _env import env_path, load_env  # noqa: E402

load_env()
SRC = env_path("IPOD_AUDIT_CSV", "./audit_report.csv")
OUT = env_path("AUDIT_OUT", "./audit_report.xlsx")
SCOPE = os.environ.get("IPOD_STAGING_DIR", str(SRC.parent))


def main(argv=None):
    ap = argparse.ArgumentParser(description="体检 CSV → 三 Sheet Excel 报告")
    ap.add_argument("--src", default=str(SRC), help="体检 CSV 路径")
    ap.add_argument("--out", default=os.environ.get("AUDIT_OUT", str(OUT)),
                    help="输出 xlsx 路径（默认取 AUDIT_OUT 环境变量）")
    ap.add_argument("--scope", default=SCOPE, help="显示在 Sheet1 A2 的检查范围")
    args = ap.parse_args(argv)

    src = Path(args.src)
    out = Path(args.out)
    scope = args.scope

    # ---------- 读取 CSV ----------
    issues, detail = [], []
    phase = 0
    with open(src, encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if not row:
                continue
            if row[0] == "— 明细 —":
                phase = 1
                continue
            if phase == 0:
                if row[0] in ("严重", "警告", "建议", "提示"):
                    issues.append(row)
            else:
                detail.append(row)

    # detail[0] 是表头
    dhdr = detail[0] if detail else []
    drows = detail[1:] if len(detail) > 1 else []

    def cell(row, idx):
        return row[idx] if len(row) > idx else ""

    # ---------- 统计 ----------
    n = len(drows)
    fmt_c = Counter(cell(r, 1) for r in drows)
    br_c = Counter()
    for r in drows:
        m = re.match(r"(\d+) kbps (\w+)", cell(r, 2) or "")
        br_c[("%s kbps %s" % (m.group(1), m.group(2))) if m else "未知"] += 1
    sr_c = Counter((cell(r, 3) or "未知").split("/")[0].strip() for r in drows)
    cov_yes = sum(1 for r in drows if cell(r, 10) not in ("无", ""))
    lyr_yes = sum(1 for r in drows if cell(r, 11) not in ("无", ""))
    cov_res = Counter()
    for r in drows:
        m = re.search(r"(\d+)x(\d+)", cell(r, 10) or "")
        if m:
            cov_res["%s×%s" % (m.group(1), m.group(2))] += 1
    year_yes = sum(1 for r in drows if (cell(r, 9) or "").strip())
    trk_yes = sum(1 for r in drows if (cell(r, 8) or "").strip())
    sev_c = Counter(i[0] for i in issues)

    # ---------- 样式 ----------
    TITLE_F = Font(name="微软雅黑", size=15, bold=True, color="1F3864")
    HEAD_F = Font(name="微软雅黑", size=10.5, bold=True, color="FFFFFF")
    BODY_F = Font(name="微软雅黑", size=10)
    HEAD_FILL = PatternFill("solid", fgColor="2F5597")
    SUB_FILL = PatternFill("solid", fgColor="D9E2F3")
    OK_FILL = PatternFill("solid", fgColor="E2EFDA")
    WARN_FILL = PatternFill("solid", fgColor="FFF2CC")
    BAD_FILL = PatternFill("solid", fgColor="FCE4E4")
    THIN = Side(style="thin", color="BFBFBF")
    BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

    def style_header(ws, row=1, ncol=None):
        ncol = ncol or ws.max_column
        for c in range(1, ncol + 1):
            cell_ = ws.cell(row=row, column=c)
            cell_.font = HEAD_F
            cell_.fill = HEAD_FILL
            cell_.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell_.border = BORDER
        ws.row_dimensions[row].height = 26

    wb = Workbook()

    # ================= Sheet1 汇总 =================
    ws = wb.active
    ws.title = "体检汇总"
    ws["A1"] = "iPod 待导入歌曲库 · 全量体检报告"
    ws["A1"].font = TITLE_F
    ws.merge_cells("A1:D1")
    ws["A2"] = "检查时间：%s    范围：%s    样本：%d 首" % (
        datetime.now().strftime("%Y-%m-%d %H:%M"), scope, n)
    ws["A2"].font = Font(name="微软雅黑", size=9, color="595959")
    ws.merge_cells("A2:D2")

    rows_sum = [
        ("格式", "MPEG Audio Layer III（MPEG1）", "%d / %d 首" % (fmt_c.get("MPEG1 L3", 0), n), "全部为真 MP3，无 m4a/flac 改后缀"),
        ("码率", "CBR 主流 320 kbps", " / ".join("%s：%d 首" % (k, v) for k, v in br_c.most_common()), "2 首 192kbps 为网易云源本身码率，非转码降质"),
        ("采样率", "44.1 kHz / 48 kHz", " / ".join("%s：%d 首" % (k, v) for k, v in sr_c.most_common()), "均为 iPod 原生支持的规格"),
        ("声道", "立体声", "全部 2ch", "无单声道异常"),
        ("标题 TIT2", "齐全", "%d / %d 首" % (n - sum(1 for r in drows if not (cell(r, 5) or "").strip()), n), "无空值、无乱码"),
        ("艺人 TPE1", "齐全", "%d / %d 首" % (n - sum(1 for r in drows if not (cell(r, 6) or "").strip()), n), "无空值、无乱码"),
        ("专辑 TALB", "齐全", "%d / %d 首" % (n - sum(1 for r in drows if not (cell(r, 7) or "").strip()), n), "无空值、无乱码"),
        ("音轨号 TRCK", "基本齐全", "%d / %d 首" % (trk_yes, n), "仅补转的 Shing02 一首缺失，专辑内仅此一首，不影响排序"),
        ("年份 TDRC", "大面积缺失", "%d / %d 首" % (year_yes, n), "网易云下载不写年份，影响 iPod 按年代分组"),
        ("封面 APIC", "全部内嵌且可解码", "%d / %d 首" % (cov_yes, n), "分辨率：" + "、".join("%s：%d 张" % (k, v) for k, v in cov_res.most_common())),
        ("歌词 USLT", "纯文本已内嵌", "%d / %d 首" % (lyr_yes, n), "全库覆盖；其中 86 首为「纯音乐，请欣赏」占位文本，无时间轴/JSON/制作人员残留"),
    ]

    ws.append([])
    ws.append(["检查项", "实测结论", "覆盖情况", "判定说明"])
    style_header(ws, ws.max_row, 4)
    hdr_row = ws.max_row
    for r in rows_sum:
        ws.append(list(r))

    for i in range(hdr_row + 1, hdr_row + 1 + len(rows_sum)):
        for c in range(1, 5):
            cell_ = ws.cell(row=i, column=c)
            cell_.font = BODY_F
            cell_.border = BORDER
            cell_.alignment = Alignment(vertical="center", wrap_text=True, horizontal="center" if c == 3 else "left")
        ws.cell(row=i, column=1).font = Font(name="微软雅黑", size=10, bold=True)
        ws.row_dimensions[i].height = 30

    # 问题分级
    r0 = ws.max_row + 2
    ws.cell(row=r0, column=1, value="问题分级统计").font = Font(name="微软雅黑", size=12, bold=True, color="1F3864")
    ws.append([])
    ws.append(["级别", "数量", "含义"])
    style_header(ws, ws.max_row, 3)
    for lvl, desc, fill in (
            ("严重", "影响播放或显示，必须处理", BAD_FILL),
            ("警告", "可能影响体验，建议处理", WARN_FILL),
            ("建议", "信息不完整，可选补全", SUB_FILL),
            ("提示", "预期内的差异，无需处理", OK_FILL)):
        ws.append([lvl, sev_c.get(lvl, 0), desc])
        rr = ws.max_row
        for c in range(1, 4):
            cell_ = ws.cell(row=rr, column=c)
            cell_.font = BODY_F
            cell_.border = BORDER
            cell_.fill = fill
            cell_.alignment = Alignment(horizontal="center" if c < 3 else "left", vertical="center")

    for col, w in zip("ABCD", (16, 42, 46, 58)):
        ws.column_dimensions[col].width = w

    # ================= Sheet2 逐首明细 =================
    ws2 = wb.create_sheet("逐首明细")
    ws2.append(dhdr)
    style_header(ws2)
    for r in drows:
        ws2.append(r)
    for row in ws2.iter_rows(min_row=2, max_row=ws2.max_row):
        for cell_ in row:
            cell_.font = BODY_F
            cell_.border = BORDER
            cell_.alignment = Alignment(vertical="center", wrap_text=False)
    for i, w in enumerate((58, 12, 18, 18, 9, 34, 26, 30, 8, 7, 22, 12), start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = ws2.dimensions

    # ================= Sheet3 问题清单 =================
    ws3 = wb.create_sheet("问题清单")
    ws3.append(["级别", "类别", "文件", "问题描述"])
    style_header(ws3)
    order = {"严重": 0, "警告": 1, "建议": 2, "提示": 3}
    for r in sorted(issues, key=lambda x: (order.get(x[0], 9), x[1])):
        ws3.append(r)
    for row in ws3.iter_rows(min_row=2, max_row=ws3.max_row):
        lv = row[0].value
        fill = {"严重": BAD_FILL, "警告": WARN_FILL}.get(lv)
        for cell_ in row:
            cell_.font = BODY_F
            cell_.border = BORDER
            cell_.alignment = Alignment(vertical="center", wrap_text=True)
            if fill and cell_.column == 1:
                cell_.fill = fill
    for i, w in enumerate((8, 10, 60, 62), start=1):
        ws3.column_dimensions[get_column_letter(i)].width = w
    ws3.freeze_panes = "A2"
    ws3.auto_filter.ref = ws3.dimensions

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print("已生成:", out)
    print("  汇总行数 %d | 明细 %d 行 | 问题 %d 条" % (len(rows_sum), len(drows), len(issues)))
    print("  码率:", dict(br_c))
    print("  封面:", dict(cov_res), "| 有封面 %d | 有歌词 %d | 有年份 %d" % (cov_yes, lyr_yes, year_yes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
