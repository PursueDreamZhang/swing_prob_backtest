# 研究管理系统 P0 验收记录

2026-12-31 · 基准 `d99205cd1253fd23ce8ee87e062be6817d5b8280` · 被测对象为该提交上的本地 P0 改动，未提交。

**P0 验收通过。** [原计划](./2026-12-30-research-management-v2.md)中的 T01–T04 已实施。[验收清单](./2026-12-30-research-management-v2-acceptance.md)的 A01–A24 通过。A25–A50 属 P1/P2，本次 NOT_RUN。P0 只做查询、检查和交接。

## 复核方式

从仓库根使用 Python 3.13.1 和 [研究环境](../../../requirements-research.txt)。本机 `.venv` 已按独立依赖文件安装，未修改其他项目环境。命令均在当前工作区使用，破坏性场景只在测试生成的临时仓库中执行。

```bash
PY=.venv/bin/python
"$PY" -B -m pytest tests/ -v -p no:cacheprovider
"$PY" -B -m research.library doctor --base d99205c --format json
"$PY" -B -m research.library handoff '继续研究 Step 3 的板块转向确认问题'
"$PY" -B -m research.library impact research/step3_confirmation/entries.csv
"$PY" -B -m research.manage check
"$PY" -B -m research.manage status
```

- 测试 120 项通过，其中原有 65 项、新增 55 项。独立规格复核覆盖 24 项的 37 次代表性调用及 7 次故障复测。另做代码质量复核和收尾抽测。
- 在真实工作区执行 7 次查询，对照查询前后的工作文件清单及字节摘要，未发现写入。证据在仓库外保存。测试副本使用独立的本地 Git 基线，未向实际项目提交任何变更。
- 历史基准对照的是该版本确实保存的字节。缺少更早基准时不能判断已经随提交删除的研究。原始行情未读取，未重建或重新运行交易策略。本次没有为任何专题提升复现等级或效果验证等级。

## 分项证据

表中“测试”列是对应 pytest 函数名，均省略 test_ 前缀。可用上面的 pytest 命令加 `-k` 复查。预期报错的故障用例通过，表示程序按预期识别问题。

| 项目 | 结果 | 实际行为或读数 | 测试 |
|---|---|---|---|
| A01 | PASS | 23 个专题、11 条决定、6 份数据、4 个实验、8 次运行。三个入口只读 | inventory_and_read_only、no_git_and_all_commands_are_read_only |
| A02 | PASS | 重号保留两个来源，错位标出目录。重号决定不得授予采纳状态 | conflict_and_bad_folder、duplicate_decision_never_grants_approval |
| A03 | PASS | 重复键、缺状态、编码错误、符号链接和非法嵌套值逐件诊断 | report_multiple_errors、confined_paths、bad_nested_fields_do_not_crash |
| A04 | PASS | 首版复算复用首跑，跨目录共享样本按原路径核对 | legacy_and_shared、scope_numbers |
| A05 | PASS | 同时列出缺失和损坏的两个输出 | outputs_collected_individually |
| A06 | PASS | 整次运行丢失可定位到原编号，删除已提交后仍可传旧基准检出 | lost_repeat |
| A07 | PASS | 移除实验及引用仍能查到原实验和两次运行 | whole_experiment_lost_without_references |
| A08 | PASS | 空运行和未登记产物分别报错 | empty_run_and_extra_output |
| A09 | PASS | 同步改写结果与摘要、伪封存无法绕过历史比较 | paired_rewrite_and_false_archive |
| A10 | PASS | 缺 live.csv 标为输入问题，不误报归档输出损坏 | missing_frozen_slice |
| A11 | PASS | 自指、跨实验、悬空比较、快照成员差异和选样不符均可发现 | invalid_comparison、snapshot_internal_inconsistency、selection_binding |
| A12 | PASS | 35 张表、937 行，430 段、173 条关联、31 个信号、28 笔去重模拟成交 | real_tables_and_relations |
| A13 | PASS | 缺 windows.csv 精确关联 R-S3-011 与 R-S4-002。R-S5-002 仍可读。同行数重复主键被拦截 | historical_table_failure_is_local、missing_table_and_duplicate_key |
| A14 | PASS | 缺决定、误标已采纳、仅有验证时间安排时均提示依据不充分 | approval_requires_own_scope、display_alias_cannot_promote_research、schedule_only_does_not_approve_trading_parameters |
| A15 | PASS | 定位失效引用与章节。5 条跨题实验引用、14 条仅专题侧的决定引用不误报 | broken_target_and_anchor、real_tables_and_relations |
| A16 | PASS | 识别漏掉的 E-S3-011-003、两次运行和一张图。无首页仍可交接 | stale_snapshot、handoff_without_snapshot |
| A17 | PASS | 同日正文、状态、实验问题和运行归属变化可见。显示同义词不会误报 | display_fields_same_date |
| A18 | PASS | 示例句命中 R-S3-011，展示 3 个实验、6 次运行、4 条相关决定及未决定边界 | step_three |
| A19 | PASS | 阶段查询列 5 个候选，歧义退出 2。23 份专题按原题名和编号均命中 | query_ambiguities、exact_queries_and_relative_evidence |
| A20 | PASS | 94−69 与 96−71 均为 25。430 段、30 时点、32 配对分开，损坏摘要不输出数值 | scope_numbers、do_not_quote_corrupt_summary |
| A21 | PASS | entries.csv 在三个实验中分别承担封存、参考、输入用途 | input_roles_and_provenance |
| A22 | PASS | 窗口代码变动关联 4 次计算、6 个直接专题，报告模板仅关联两次展示 | window_and_report_versions |
| A23 | PASS | SOP 关联 22 个专题，D-S3-003 关联和依赖分为 2 与 3，出场引擎计算和重建分开 | broad_and_narrow_roles |
| A24 | PASS | 平保损坏不阻止转向交接。无 Git、过早基准、缺解析器均有明确说明 | unrelated_result_corruption_is_local、baseline_predating_archives、unavailable_parser_or_usage |

## 本机检查留下的提示

- 对照 d99205c 的 110 份历史文件未发现遗失或改写。原检查入口所见 4 个实验、8 次运行核档通过。两项实验共四次运行保存的 research/manage.py 与当前文件不同。本次未改该文件，记录保留。
- 首页实收 3 个实验、6 次运行和 11 张图，分别比原件少 1、2、1。首页内嵌的 R-S3-011、R-S3-004 与研究索引原已落后，本次增加命令说明后 GUIDE 也与旧快照不同。P0 只报告，不替换页面。
- 依赖反查覆盖已登记路径。已采纳的判断仍需回到对应决定核对，程序不能从对话之外鉴定用户真实意图。未安装提交钩子，未改变远端设置。
