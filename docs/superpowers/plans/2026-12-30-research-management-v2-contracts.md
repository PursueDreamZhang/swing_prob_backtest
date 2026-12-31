# 研究管理系统 2.0 · 数据结构与接口

[返回主方案](./2026-12-30-research-management-v2.md) · [开发任务](./2026-12-30-research-management-v2-tasks.md) · [验收](./2026-12-30-research-management-v2-acceptance.md)

下列约定覆盖三个阶段。已实施范围见[P0 验收记录](./2026-12-31-research-management-p0-verification.md)。`research/` 下的示例均使用仓库相对路径。旧文件原地兼容，不要求一次改完 23 份专题。

## 一　事实存在哪里

| 对象 | 事实来源与标识 | 校验及变更约定 |
|---|---|---|
| 专题 R | `research/topics/<阶段>/*.md` 的 `id`，含 title、step、updated、五项状态、experiments、depends_on | 同号唯一。正文可更新，保留版本历史。可选 aliases、summary、featured_run 只存该专题的人工选择 |
| 决定 D | `research/decisions/*.md` 的 id、date、topics、status，正文含确认依据、范围、替代关系、生效位置 | 新增决定需明确用户依据。新增可选 supersedes、effective_refs 和 applies_to，分别引用旧决定、正式文档章节和具体议题。旧决定原文保留 |
| 实验 E | `research/experiments/<E>/experiment.json` 的 experiment_id、topic_id、dataset_id、question、usage | 一个主专题，可以被其他专题引用。运行后定义冻结。改变样本、问题或算法含义时用新实验，并说明理由 |
| 数据 DS | `research/datasets/<DS>/dataset.json` 的 id、files、selection、parent 或 tables | 每个输入用规范路径和指纹标识。数据定义和冻结内容不可覆盖，切片或筛选变更分配新版本 |
| 运行 RUN | `research/experiments/<E>/runs/<RUN>/result.json`，主键为实验号加运行号 | 每次只追加。记录真实的 versions、outputs、environment、summary、comparison、matched。禁止跨实验比较和自指 |
| 历史表 | 数据集号加表路径，tables 中的 topics、key、rows、source、scope | 先校验文件指纹和表键，后校验跨表逻辑。历史汇总不能伪装为一次运行 |
| 图与文档 | 固定图用相对路径，运行图用实验号、运行号和产物名。文档用路径和可选章节名 | 标题、别名和人工编写的导读允许单独保存，不能再存一套研究状态和运行数字 |

### 现有格式分三类读取

1. **封存实验**　现有 001 的 `archive.json` 逐文件校验。旧 `versions` 是扁平映射，其路径按原版研究目录解释。旧数据定义的文件名相对于定义所在目录。复算通过 `evidence_run` 引用原首跑，物理文件不重复计数。不能给新版实验临时塞入 archive.json 降低检查强度。
2. **现行实验**　复用 [manage.py](../../../research/manage.py) 的核档、选择条件和依赖分组。对比 dataset_sha256、selection、切片指纹、每份 result.sha256、实际输出、比较关系。按目录检查 RUN 的身份，确认输出非空且包含本引擎要求的明细。未知引擎可以浏览定义和文件，计算能力标“未验证”。
3. **历史补录**　DS-S012-001 和 DS-S345-001 不要求 engine、运行号或实验。两批共 35 张表。reference_at_archive 是参考资料的历史版本。变化需要提示，不能当作归档表内容损坏。核对 [跨表脚本](../../../research/datasets/DS-S345-001/verify.py) 的前提是参考版本齐全且断言开启。条件不满足时明确区分“当前参考不同”和“表内关联错误”。

### 映射原则

- YAML 使用安全加载、拒绝重复键。step 允许数值 0，exit 用小写字符串。日期按 ISO 格式读取，UTC 运行号沿用原格式。JSON 重复键、无效编码、越界路径、跨目录符号链接及解析异常必须报告具体文件，不能默默跳过。索引不加载实验定义里指定的任意分析模块。
- 对每个引用保留 `source_path`、字段或行号、关系类型。目录名、文件名与声明编号不符时列出双方。含保留字符的本地链接先解码，再在仓库内解析。相同文件名在不同目录按完整路径区分。向原计算接口传表时若两个输入会落在相同 basename 上，停止该次运行。
- 五项状态沿用 [GUIDE](../../../research/GUIDE.md)。旧首页“已采纳”可映射为“用户采纳”做显示对比。新增的完整性、环境、时效和待复核信息都单独计算。D-S5-001 只确认验证安排，不能让 R-S5-004 的所有参数变为已采纳。
- 新决定与旧决定并列存在时只按明确且无环的替代链确定有效范围。正文缺少结构化范围或两份有效决定冲突时，列出原文请核对，不用日期排序裁决。程序只核对引用、版本及所需说明，不能鉴定用户原意。

## 二　目录与历史基准相互独立

`catalog` 是扫描时的内存对象，可用 JSON 输出。每次从原件重建。路径有重叠时按规范路径去重，同时保留不同用途。排序按阶段、编号、相对路径、运行号固定。目录包含如下集合。

| 字段 | 结构及必备信息 |
|---|---|
| schema_version | 整数 1，新增不兼容结构时增版 |
| nodes | 按稳定 ID 索引。含 kind、id、path、title、来源、原生属性。RUN 的键形如 `E-S3-011-003/RUN-20261230T073454274057Z` |
| edges | 每条为 from、to、role、source_path、field、可选版本。方向统一为“依赖方指向来源” |
| files | 相对路径 → 内容摘要、用途集合、跟踪状态。各运行当时使用的摘要独立保留 |
| issues | code、level、subject、path、scope、message、action、可选 expected 与 actual |
| coverage | 逐项报告 checked、skipped、failed 和原因，标明历史基准是否可用、检查边界、当前工作区是否有未提交输入 |

一次关系记录的示例。

```json
{
  "from": "E-S3-011-003/RUN-20261230T073454274057Z",
  "to": "research/step3_confirmation/entries.csv",
  "role": "run.dataset",
  "source_path": "research/experiments/E-S3-011-003/runs/RUN-20261230T073454274057Z/result.json",
  "field": "versions.dataset",
  "sha256": "d250064f0695bf1914ab2281a12280270ef42fc4c31b0673d61924a52adefaa6"
}
```

### 历史核对算法

1. 接收独立选定的 `--base`，解析为完整提交号。通过 Git 树读取历史目录及内容，不检出、不切换分支、不从当前目录反推旧清单。本地默认 HEAD 只覆盖尚未提交的差异。正式发布需要明确给出上一个已接受的提交，合并检查从目标侧注入。候选分支不能自行重设它。
2. 基准和工作区分别枚举受保护集合，包含所有历史运行目录下的文件、封存清单及其列出的文件、已运行实验的定义、冻结定义和全部切片，包括目录外共享 CSV。若旧基准中有对象但当前没有，单独报告缺失。若连同全部引用一起删除仍能发现。目录内新增未登记产物也要报告。
3. 按读取到的旧文件字节与当前文件字节比较。旧版本已登记但未保存对应字节的依赖，按当时的摘要找可恢复副本。只有摘要时标“源文件未找到”。变更记录和当前校验文件一起重写也不能替代历史对照。
4. 专题、决定、独立图、文档按逻辑身份比较。专题内容可演进，移动保留原 ID 并修好链接。决定改义须有新决定和替代记录。模板、测试、代码、参考资料正常变更单列。一个文件同时承担冻结输入和参考时，严格保护冻结字节，另一条引用仍展示自己的用途。
5. 当前依赖清单和历史 versions 分别求新增、删除、组别变化及内容变化。检查实际引用文件是否已被 Git 跟踪或有单独可取回的外部版本。`output/research/` 默认受忽略，不可因本机可读就标为已交接。原始行情只标外部恢复条件。
6. 已接受版本无法取得时，可继续列出现存证据，显示“历史完整性未知”。发布检查不得通过。恢复一律在新目录进行，核验首跑源码、匹配的 CSV 和结果后再给出差异，不向原件写回。只检出运行的 `git_base` 不足以恢复当前档案。

## 三　依赖追踪与复核

程序按反向引用查影响。每条结果携带实际路径和动作，保留多种用途。仅数据派生、运行比较、决定替代三类关系分别检查循环。题目互引、理论引用和实验归属不参加循环判断。

| 关系 | 传播规则 | 例子 |
|---|---|---|
| run.dataset、dataset.files | 冻结输入缺失或改变会阻止该次复算。只沿实际使用的路径传播 | entries.csv 进入 003，002 将它列为参考，001 将它封存 |
| run.calculation | 计算代码有变化时提示新版本复算。历史产物仍可查 | window.py 涉及 002、003，还有 6 个专题直接声明依赖 |
| run.presentation | 只要求检查展示。若生成后的历史产物本身改变，按不可覆盖处理 | report.py 与运行内 comparison.html 分开 |
| run.rebuild、run.reference、run.tests、environment | 分开提示重建、交叉核对、测试或环境差异 | exit_engine.py 对平保是计算依赖，对两个 Step 3 现行实验是重建依赖 |
| dataset.parent、table.topics | parent 表示来源，不能据此断言用了父集所有文件。具体表优先定位，未标表的关联显示范围待查 | DS-S345-001 被 11 个专题引用，windows.csv 具体登记 2 个 |
| topic.theory、topic.decision | 提醒复读或核对规则，不直接触发数值失效。章节不存在时退化为文档级提醒 | D-S3-003 直接关联 2 个专题，有 3 个专题依赖它 |
| experiment.owner、topic.experiment | 标明主研究与引用。共用实验不会让两个题目继承对方的采纳状态 | 4 个主归属、5 条跨专题引用。决定另有 14 条仅从专题侧引用的关系 |

P0 至少返回直接关系及“文件 → 运行 → 实验 → 专题”链。P2 按角色分层遍历全部可追踪链，访问键使用对象、角色与版本。展示最短路径和其他来源数量。只有路径上的实际输入变化，才提示对应下游重算。外部数据未检查时明确留空，不推断稳定。

**复核如何关闭**　P2 在 `research/reviews/<专题号>/<记录号>.json` 追加记录。记录含 subject、role、before_digest、after_digest、evidence_refs、method、reviewer、reviewed_at、outcome 与限制。outcome 可为一致、存在差异、无法验证。只有同一用途、同一对版本且凭据仍有效的“一致”记录可关闭该条复核。删除证据或再次变更后重新提示。复核不会删除历史差异，也不能豁免缺失的档案。

## 四　操作入口与返回值

新入口为 `python -B -m research.library`。P0 不修改原 `research.manage`，避免因为新增只读能力引入计算源版本差异。以下命令是拟定用法。

```bash
PY=.venv/bin/python
"$PY" -B -m research.library doctor --base d99205c --format json
"$PY" -B -m research.library handoff '继续研究 Step 3 的板块转向确认问题'
"$PY" -B -m research.library handoff R-S3-011 --format json
"$PY" -B -m research.library impact research/step3_confirmation/entries.csv
"$PY" -B -m research.library impact D-S3-003 --format json
"$PY" -B -m research.library sync --check
"$PY" -B -m research.library sync --write
"$PY" -B -m research.library doctor --release --base d99205c
```

| 命令 | 输出与副作用 |
|---|---|
| doctor | 默认只读，汇总旧 check、status、补录、关系、历史和页面检查。归档损坏时继续收集其他错误。读取当前项目环境，不启动重建。release 模式核对可移交性 |
| handoff | 只读，输出 Markdown 或 JSON。按精确 ID、完整原题名、别名、阶段加标题及主实验问题定位。证据不足返回候选，禁止自动执行后续回测 |
| impact | 只读，参数可为路径、专题、决定、实验、数据集、运行组合键。分开返回直接、间接、来源和建议动作。未知对象给出明确诊断 |
| sync | P1。必须二选一。check 仅在内存或隔离目录比对。write 仅写声明的派生页面、索引区段与生成版本记录。不写专题或决定 |
| 原 manage 命令 | check、status、run、rebuild 的调用方式保留。只有 run 可增加运行。P1 在项目内成功发布运行后尝试同步。缺少页面依赖不影响隔离副本复算 |

**输出契约**　JSON 通用字段为 schema_version、command、result、issues、coverage、exit_code。doctor 的 result 含 counts、base_commit、home、drift。handoff 含 topic、states、decisions、experiments、evidence、sample_usage、limitations、next、related、candidates。impact 含 direct、indirect、paths。sync 含 changed_paths、input_digest、written。路径使用仓库相对地址。标准输出仅一个文档，诊断进标准错误。

| 退出码 | 含义 |
|---|---|
| 0 | 请求完成。仍可能有 review 或 view 提示，调用方必须展示 |
| 1 | 相关证据或结构错误。doctor 检查全库，handoff 只限制命中对象，仍返回可读的证据和缺口 |
| 2 | 参数错误、对象不存在或未唯一匹配。返回候选，不写入 |
| 3 | sync --check 有派生差异，或 release 模式发现过期展示、未移交文件、缺少可信基准 |
| 4 | 工具或环境阻塞，例如缺必需解析器、无法读目录、写入失败。输入无效单列为数据错误 |

优先次序为执行失败、输入无法定位、证据错误、发布差异、成功。未显式指定 --base 的 release 返回 3。只读命令缺基准时显示 coverage 缺项。尚未复核的代码差异不等于证据损坏。存在已知异常时可以发布如实标记的研究观察，不能把未验证效果标成已验证。

## 五　发布、同步和恢复

**运行写入**　先校验输入再计算。最终文件写到同一文件系统的 `<E>/.pending/<随机号>/<E>/runs/<RUN>/`，保持 verify_run 所依赖的目录层次。校验输出后取得同实验发布锁，重新核对依赖、当前定义和目标不存在，再整目录改名。所有写入入口共用锁，目标冲突拒绝覆盖。原管理模块采用标准库。在本项目 macOS 上可用 fcntl 文件锁。临时目录位于正式 runs 之外，扫描明确排除，无论中断在哪一步都不会被当作正式运行。保留失败诊断，不自动清除他人残留。

**结果与展示分开**　发布完成立即返回唯一运行标识。同步单独记状态。项目命令行若遇到展示失败，保留已成功运行和原成功返回结构，另在标准错误给出运行号、失败原因与仅重新同步的指令。调用方要做正式交接时再执行 release。旧源码快照可在没有研究目录生成器的环境里独立复算。

**派生写入白名单**　P1 只更新 `research/index.html`、`research/interactive/index.html`、`research/README.md` 的受控区段及 `research/generated/view.json`。从旧首页提取已有人工摘要、显示别名、固定图说明和特殊图表配置到 `research/views/`。旧全文和数字按源文件重新生成。保留 `#topics/turn` 等深链。先渲染 README 受控区块，再把它提供给首页。生成摘要排除自身、运行时钟、绝对路径和机器环境。发布文件以源内容指纹为版本，避免包含最终提交号导致自引用。

**多文件一致性**　持有全局视图锁，在私有目录渲染和校验所有产物。按初次读取的文件指纹再核对一次，任何手改冲突先停止。保留上一套可恢复副本和发布记录，逐文件原子替换，最后写版本记录。多个文件没有跨文件原子性。中断时识别不完整批次，重新生成或从副本恢复，不能报告成功。只恢复能证明是本次写入的文件。已有手工内容不得直接整页覆盖。

## 六　多人协作与样本记录

- P2 为每轮工作在 `research/work/<专题号>/<工作号>.json` 保存负责人、开始时内容摘要、目标、状态、关联实验和最后交接位置。状态为进行中、暂停、完成或中断待核对。工作号使用 UTC 时间和随机后缀。只有正在协作或暂停时才需要额外记录，正文仍是研究判断的来源。
- 同一问题可分实验并行。相同实验复算使用独立 RUN。两位研究者写同一段落时，保存前比较初始正文摘要。变化后保留双方草稿，返回冲突和差异，不以最后一次写入为准。不同 Git 副本只能在合并时发现冲突。
- 从现有定义和专题提取已知使用范围。新增 `research/usage/<记录号>.json` 仅用于补充真实曝光、划分和验证记录。字段包括 dataset_id、experiment_id、purpose、contract_scope、identity_keys、warmup_from、signal_range、observed_to、known_at、revealed_at、evidence_refs。缺失项用 null 并说明。目的区分探索、校准、验证、历史重放。
- 按真实合约、方向、交易日及 B/E 时价核对推动身份，pid 只在同版内用。先筛时间和合约，再比主键及结果可知时间，考虑夜盘顺序和观察尾部。预热只提供历史背景，不能单凭预热重叠认定结果泄露。不同方案沿用同一切分。日期交叠但缺主键时标需复核，明确命中已看样本时不得称独立，未找到记录也不自动判为独立。
- 未见样本验证需预先记录范围、候选集、可见数据截止、选择或放弃、理由、记录时刻、揭示时刻和关联依据。先保存选择再显示结果。已有回放页不留个人选择，不能倒填成事前记录。这里只设计记录和检查，真实盲测执行器另属策略研究。
