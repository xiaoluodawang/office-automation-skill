# 自动化办公（office-automation）

一个给 AI Agent 用的办公自动化 Skill：**一个总控 + 四个子 Skill**，把「做报表、做 PPT、写文档、动数据库」这四件最常干的活拆开、路由、执行、验收。

零依赖：三个脚本只用 Python 3.8+ 标准库，不需要 `pip install`。

## 能做什么

| 你说什么 | 走哪个子 Skill | 交付 |
| --- | --- | --- |
| 「把这份销售明细做成月度报表」「加个透视表」「公式怎么改」 | `excel_report_skill` | xlsx 报表 + 公式清单 + 校验 |
| 「一句话生成 PPT」「做个 10 页汇报」 | `ppt_generation_skill` | pptx + 大纲表 |
| 「查资料写个行业调研报告」 | `word_research_skill` | docx + 来源清单 |
| 「查上个月订单」「加索引」「怎么备份」 | `mysql_admin_skill` | SQL + 风险分级 + 执行结果 |
| 「先出报表，再照报表做 PPT」 | 总控拆解 | 多份交付物，按依赖串行 |

## 目录结构

```text
自动化办公/
├── SKILL.md                          # 总控入口，Agent 先读这个
├── README.md
├── LICENSE
├── references/                       # 四个子 Skill 的完整提示词
│   ├── excel_report_skill.md
│   ├── ppt_generation_skill.md
│   ├── word_research_skill.md
│   └── mysql_admin_skill.md
├── templates/                        # 四张可直接填的需求/交付单
│   ├── excel-report-spec.md
│   ├── ppt-outline.md
│   ├── word-report.md
│   └── mysql-change-request.md
├── scripts/                          # 三个零依赖脚本
│   ├── sql_guard.py                  # SQL 风险分级，拦 DELETE/UPDATE 无 WHERE
│   ├── xlsx_peek.py                  # 不装 openpyxl 也能看 xlsx 结构
│   └── check_delivery.py             # 交付前自检：文件完好 + 无占位符残留
└── examples/
    └── end-to-end.md                 # 一条混合需求的完整走法
```

## 怎么用

**装进 Agent**：把整个 `自动化办公` 文件夹放进 Agent 的 Skill 目录，或用客户端的「导入本地 Skill」选择该文件夹。之后直接说人话即可，触发词见 SKILL.md 的「什么时候用」。

**手动跑脚本**：

```bash
# 1. SQL 风险分级（低=可跑 / 中=需确认 / 高=拦下）
python scripts/sql_guard.py --sql "DELETE FROM orders WHERE id=1"
python scripts/sql_guard.py --file change.sql --text
# 返回码：0 可执行，2 需确认，3 高危或已拦下

# 2. xlsx 体检（工作表、行列数、表头、每列类型与空值）
python scripts/xlsx_peek.py 销售明细.xlsx
python scripts/xlsx_peek.py 销售明细.xlsx --sheet 明细 --rows 15 --json

# 3. 交付前自检
python scripts/check_delivery.py 报表.xlsx 汇报.pptx 报告.docx
# 返回码非 0 就别交付
```

## 设计要点

- **总控不抢活**：它只判断路由、补参数、派活、验收，专业细节在 `references/` 里。
- **统一契约**：派活用固定 JSON（skill_name / task / inputs / constraints / expected_output），子 Skill 回 `status / summary / artifacts / sources / risks / next_actions`，多任务串起来不会丢信息。
- **安全默认值**：数据库默认只读；写操作先给影响范围再等确认；不带 WHERE 的 `DELETE`/`UPDATE` 和 `DROP`/`TRUNCATE` 由脚本直接拦。
- **不编数据**：缺的写 `{{待补充}}`，查不到的写「未能核实」，`check_delivery.py` 会把残留占位符挑出来。
- **能力不足就降级说清**：没有 openpyxl 就交付 CSV + 公式清单，没有 python-pptx 就交付大纲 + 文案，不会假装已经生成了文件。

## 环境要求

Python 3.8+（脚本只用标准库）。Windows / macOS / Linux 均可。生成 xlsx/docx/pptx 时，优先用宿主 Agent 自带的 Office 工具，其次用 openpyxl / python-docx / python-pptx（可选依赖）。

## 已知边界

- `xlsx_peek.py` 读单元格数据，不读图表、图片、宏；合并单元格与多级表头需要人工确认表头。
- `sql_guard.py` 是静态规则判断，不连库、不看执行计划，最终风险由人拍板。
- `check_delivery.py` 验结构和占位符，不验业务口径是否正确。

## 许可证

MIT
