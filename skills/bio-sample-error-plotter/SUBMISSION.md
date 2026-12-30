# SUBMISSION.md

## 好任务

本 Skill 面向生物实验定量统计作图领域的「技术重复向独立生物学个体聚合、配对剔除、线性/对数尺度误差线绘制与规范英文图注自动生成」任务。

- **适用对象与场景**：处理 ELISA、细胞活力、菌落计数、病理面积、临床随访等原始长表（`raw.csv`）及实验设计配置（`design.json`），严格遵循 Nature Portfolio Reporting Summary 与 Cell Press STAR Methods 规范，自动完成个体级聚合、配对完整病例筛选、线性或对数口径统计计算与合规出图。
- **典型输入与期望产出**：输入 `raw.csv` 与 `design.json`（含列名映射、目标组序、`paired`、`error_bar`、`scale`、`y_label`、`unit_name`、`width_cm`）；输出精确 `width_cm`、高 `<= 8 cm`、Arial 6–8 pt 可编辑文字且带 `pts`/`mean`/`err`/`pair` `gid` 前缀的 `figure.svg`、600 dpi `figure.png` 及无歧义英文 `caption.txt`。
- **明确不处理的情况**：不额外执行显著性检验（p 值计算），不将技术重复误计为独立样本 `n`，不绘制 `design["groups"]` 以外的质控/预实验组。
- **任务价值**：科研生物统计图高频退修问题包括误用技术重复孔数作 `n`、未说明 SD/SEM/95% CI、配对未连线及对数数据误用算术均值；确定性脚本从数据入口彻底根治统计与图文不一致问题。

## 好作品

- **文件分工**：
  - `SKILL.md`：精简调用契约、统计口径与 `gid`/图注验收规则。
  - `make_plot.py`：核心独立可执行脚本（`python3 -X utf8 make_plot.py <raw.csv> <design.json> <输出目录>`），仅用 Python 标准库与预装 `numpy`、`pandas`、`scipy`、`matplotlib`，纯离线运行。
  - `tests/test_make_plot.py`：覆盖线性非配对 SEM、对数配对 CI95（含不完整配对剔除与技术重复）、窄幅 5.5 cm 6 组长名 SD（无技术重复、组内重复编号、BOM 与空白容错）、`caption.txt` 唯一误差线词汇校验及 SVG 宽度/高度/字号/零重叠检查的离线单测。
- **主要步骤与判断规则**：
  1. **个体级聚合**：按 `(group, unit)` 在目标尺度（`linear` 原值 / `log` 先取 `log10`）平均技术重复，自动过滤缺值、非目标组与非正对数值。
  2. **配对与误差线口径**：配对模式执行完整病例剔除确保各组 `n` 一致；严格按 `SD`（`ddof=1`）、`SEM` 或 t 分布 `CI95`（自由度 `n-1`）计算，对数尺度换回原单位展示几何均值与非对称误差线。
  3. **合规排版与图注**：锁定 `figsize` 保障精确 `width_cm` 与高 `<= 8 cm`；长组名或窄图自动换行或旋转防重叠；`pts-*`/`mean-*`/`err-*`/`pair-*` 精确落位；`caption.txt` 唯一声明所用误差线类型、中心度量、`unit_name`、技术重复与配对规则。

## 好效果

- **公开样例验证（`example/`）**：正确聚合 54 行 18 只小鼠×3 复孔 ELISA 数据（`Vehicle / LPS / LPS + Dex` 各 `n = 6 mice`），输出精确 `8.30 cm × 6.80 cm` 的 `figure.svg`、600 dpi `figure.png` 及无歧义英文 `caption.txt`（仅出现 `SEM`，无 `SD`/`95% CI` 混淆），PyMuPDF 检测零文字重叠、零越界。
- **对抗合成单测验证**：覆盖 `log` + `paired=true` + `CI95`（验证几何均值与非对称误差线、完整配对剔除与 `pair-*` 精确落点）以及 `5.5 cm` 窄图 6 组长名 + `SD` + 无技术重复 + 组内编号复用，全部测试 100% 通过。
- **已知限制**：要求 `design.json` 明确声明全部列名与统计口径；`scale="log"` 下自动忽略非正测量值。
