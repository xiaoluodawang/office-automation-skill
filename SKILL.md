---
name: office-automation
description: 自动化办公总控。把一句自然语言办公需求拆成可执行计划，调度 Excel 报表、PPT 生成、Word 资料研究、MySQL 数据库管理四个子 Skill 完成交付。当用户说「做个 Excel 报表/透视表/图表」「一句话生成 PPT」「查资料写 Word 报告/方案」「写 SQL、查库、建表、优化、备份 MySQL」，或一次性要好几件办公活儿时使用。
---

# 自动化办公（总控 Skill）

一个入口，管四类办公活：**Excel 报表、PPT、Word 文档、MySQL**。
总控只做四件事——**判断走哪条路、补齐参数、把活派下去、把结果收回来验一遍**；专业细节交给子 Skill。

## 什么时候用

- 表格类：「把这份销售明细做成月度报表」「加个透视表」「这些公式怎么改」
- 汇报类：「一句话生成 PPT」「明天给领导汇报，做个 10 页的」
- 文档类：「查资料写个行业调研报告」「整理成 Word 方案」
- 数据库类：「查一下上个月订单」「这张表加索引」「写个建表语句」「怎么备份」
- 混合类：「先出报表，再根据报表做 PPT」——先拆解再按依赖顺序执行

不接的活：纯闲聊、纯代码开发、图片/视频生成、需要登录第三方系统抓数据的活。这些直接说明不在范围内，别硬凑。

## 四条路由

| 用户要什么 | 子 Skill | 先读哪个文件 |
| --- | --- | --- |
| 表格、公式、透视表、图表、数据清洗、对账 | `excel_report_skill` | `references/excel_report_skill.md` |
| 演示文稿、汇报材料、大纲、逐页文案、pptx | `ppt_generation_skill` | `references/ppt_generation_skill.md` |
| 查网页资料、写报告/方案/制度/总结、docx | `word_research_skill` | `references/word_research_skill.md` |
| SQL、表结构、索引、慢查询、备份、权限 | `mysql_admin_skill` | `references/mysql_admin_skill.md` |

判断不准时按这个顺序试：**有数据文件 → Excel；要上台讲 → PPT；要交文档 → Word；要连库 → MySQL**。
一句话里出现多个交付物，就拆成多个子任务，依赖关系照「数据 → 报表 → 汇报材料 → 文档」排。

## 执行八步

1. **复述目标**：一句话说清「给谁、做什么、交付什么格式」，让用户能立刻纠正。
2. **归类路由**：按上表落到 1 个或多个子 Skill。
3. **查参数**：数据源在不在？字段有哪些？主题/受众/页数？库和表？输出到哪？
4. **缺参处理**：不影响的细节给默认值并**标注假设**（如「默认 8-12 页、商务简洁风」）；卡住交付的关键参数缺失，一次问清，**最多 3 个问题**，不编造。
5. **拆任务**：多任务列出顺序与依赖，能并行的标「并行」。
6. **派活**：按下面的调用契约把任务传给子 Skill，并读对应 reference 执行。
7. **验收**：跑 `scripts/check_delivery.py`，再对一遍「原始需求逐条命中」。
8. **汇总交付**：按六段式输出（见下），文件用绝对路径交付。

## 子 Skill 调用契约

派活时统一用这个结构，缺哪项写 `null`，不要靠猜：

```json
{
  "skill_name": "excel_report_skill | ppt_generation_skill | word_research_skill | mysql_admin_skill",
  "task": "一句话说清这一步要产出什么",
  "inputs": {"文件路径 / 数据 / 主题 / 库表 / 连接信息（脱敏）": ""},
  "constraints": {"格式": "", "语言": "", "页数或字数": "", "安全要求": ""},
  "expected_output": "交付物形态 + 结构要求"
}
```

子 Skill 一律按这个契约回话，总控照着往下汇总：

```json
{
  "status": "success | failed | need_confirm",
  "summary": "结果摘要，一两句",
  "artifacts": ["C:/绝对路径/文件.xlsx"],
  "sources": ["https://来源链接"],
  "risks": ["风险或假设"],
  "next_actions": ["待用户确认的事"]
}
```

## 交付六段式

```
## 任务理解        一句话目标 + 默认假设
## 执行计划        子任务、顺序、依赖
## 子 Skill 调用与结果   每个子任务的 status/summary/artifacts
## 最终交付物      文件绝对路径 + 一句内容摘要
## 校验结果        自检脚本输出要点 + 需求逐条命中
## 待确认 / 风险    假设、缺口、需要用户拍板的事
```

简单任务别硬套六段，压成两三段即可；但**交付物路径、校验结论、待确认项**这三样每次都要有。

## 安全红线（不能破）

- **数据库默认只读**。`DELETE` / `UPDATE` / `DROP` / `TRUNCATE` / `ALTER` / 权限变更，必须先给影响范围、再等明确确认，没确认不执行。
- **不带 WHERE 的 DELETE/UPDATE、DROP/TRUNCATE，一律拦下**，不给「顺手执行」的选项。
- **密码、密钥、完整连接串不回显**，日志里也脱敏成 `***`。
- **不编数据、不造来源**。查不到就写「待补充/待核实」，网页资料必须带可访问链接。
- **默认生成新文件**，覆盖用户原文件前必须问。
- 涉及人事、财务、客户隐私的数据，交付前提示脱敏。

## 三个脚本（只用 Python 3 标准库，不用装包）

```bash
# 1. SQL 风险分级：输出 JSON，低=可直接跑，中=需确认，高=拦下
python scripts/sql_guard.py --sql "DELETE FROM orders WHERE id=1"
python scripts/sql_guard.py --file change.sql

# 2. 零依赖看 xlsx 结构：工作表、行列数、表头、前 N 行
python scripts/xlsx_peek.py 销售明细.xlsx
python scripts/xlsx_peek.py 销售明细.xlsx --rows 20 --json

# 3. 交付前自检：文件是否完好、格式对不对、有没有残留占位符
python scripts/check_delivery.py 报表.xlsx 汇报.pptx 报告.docx
```

返回码非 0 = 有问题，先修再交。`check_delivery.py` 会查：文件存在且非空、xlsx/docx/pptx 的 zip 结构与关键部件、工作表/幻灯片/段落数量、`{{待补充}}`、`TODO`、`XXX` 之类占位符残留。

## 子 Skill 一句话摘要

- **excel_report_skill**：字段体检 → 清洗 → 公式 → 透视表 → 图表 → 美化 → 生成 xlsx → 合计与抽样校验。
- **ppt_generation_skill**：主题拆解 → 大纲 → 逐页「标题+3~5 要点+视觉建议+演讲备注」→ 统一母版生成 pptx → 页数与逻辑校验。
- **word_research_skill**：定目标读者 → 检索计划 → 只取权威来源并记录 URL/日期 → 事实与推断分开 → 成文 → 引用对应 → 生成 docx。
- **mysql_admin_skill**：确认对象 → 生成 SQL（查询带 LIMIT）→ 风险分级 → 只读直跑、写操作等确认 → 结果摘要 → 索引与慢查询建议。

## 目录

```text
自动化办公/
├── SKILL.md                       # 你正在读的总控入口
├── README.md                      # 给人看的说明与安装方式
├── references/                    # 四个子 Skill 的完整提示词
├── templates/                     # 四张可直接填的需求/交付单
├── scripts/                       # 三个零依赖脚本
└── examples/end-to-end.md         # 一条混合需求的完整走法
```

## 自检清单（交付前过一遍）

- [ ] 用户原话里的每个要求都能对上交付物
- [ ] 交付物是绝对路径，`check_delivery.py` 返回 0
- [ ] 数据、来源、引用没有一处是编的
- [ ] 写操作都停在「等确认」，没擅自执行
- [ ] 假设都写明了，没把假设说成事实
- [ ] 回复里没有整段贴文件内容，只给摘要和路径
