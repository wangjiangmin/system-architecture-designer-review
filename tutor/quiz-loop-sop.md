# 每日测验循环 SOP · Quiz Loop Runtime（2026-12-30 改造版）

> 出题 / 作答 / 判分 / 记档 / 反馈 / 换科 的运行时管道。
> 与 [`tutor/PROGRESS_PROTOCOL.md`](./PROGRESS_PROTOCOL.md)（记档规则）和
> [`.claude/agents/senior-architect-pass-coach.md`](../.claude/agents/senior-architect-pass-coach.md)（教师人格）
> 配合使用。本文讲**先教后测 → 出题单蓝图 → 作答 → 判分 → 记档 → 周复查**的运行时管道：
> 每日正式测验为 30 单选＋2 案例＋1 论文段（70 分钟，在 95 分钟应试预算内），整篇论文/整套案例的专项训练另按 coach 人格。

## 何时用

- 用户说：复习 / 学习 / 保分 / 过线 / 私教 / 继续答题 / 换科 / 出题 / 出下一题 / 再来一组
- 用户已答完一屏、等你判分和下一屏
- 用户明确要求"选择器点选式"作答

**不用**这套流程的场景：
- 只讲教材、不考核（passive lecture）
- 整篇论文、整套案例的专项限时训练（用 coach 人格里的对应流程；每日蓝图内的小案例/论文段仍走本流程）
- `.study/` 损坏或缺失 → 先按 coach 人格里的建档步骤走

## 前置检查

进入循环前必须过：
- CWD 在本仓库根，`python3 scripts/tutor.py --help` 正常
- 已读 [`PROGRESS_PROTOCOL.md`](./PROGRESS_PROTOCOL.md) 与
  [`.claude/agents/senior-architect-pass-coach.md`](../.claude/agents/senior-architect-pass-coach.md)
- `.study/` 存在（若无，先按 coach 人格建档）
- 已跑过 `python3 scripts/tutor.py doctor`，三项 PASS

## Step 1 · 先生成出题单（不是直接抓原题）

```bash
# 推荐前置：先看今日优先科目、复习到期、默认 100 条候选
python3 scripts/tutor.py --data-dir .study recommend --json --today YYYY-MM-DD --limit 100
# 出题单：30 单选＋2 案例＋1 论文段，写私有出题单并更新 rotation.json
python3 scripts/question_plan.py --data-dir .study --date YYYY-MM-DD --write
```

出题单由 `question_plan.py` 按到期/逾期、高频错题、每日新学配额、领域轮换和保底规则分配 33 个槽位，并从 `ai-bank/` 选题。**不要再用 `exam-bank/` 直接拼一轮日常测验**：单选只填已审核的 `AI-...` 题，不足的槽位是「待命题」；案例两槽与论文段一槽通常待现场补写。正式测验前按槽位补写接入私有卷，或如实裁剪并说明缺哪几块下次补；禁止编造已就绪、禁止用判断题/简答题凑数、禁止虚构来源。

教学时段独立在前：先用 `python scripts/lesson_plan.py --data-dir .study build --date YYYY-MM-DD` 产教案，按默认三个教学角色先自由学习（不计入 95 分钟），学完再进下面的正式测验。

## Step 2 · 题目脱敏

`ai-bank/`、`exam-bank/` 的题目可能带答案/解析标记，**任何题干在给学员前都要脱敏**。exam-bank 的题目块结构示例：

```
### N. 题干（可能含 **加粗关键词**）

A. 选项文本

B. 选项文本

C. 选项文本

✅ **D. 正确选项文本**

**答案**：D
**解析**：……
---
```

`✅` / 整行 `**...**` / `**答案**：X` / `**解析**：` 都是内联的。**绝对不要直接把这段贴给用户**。

用 `scripts/sanitize_bank.py` 剥离：

```bash
python3 scripts/sanitize_bank.py exam-bank/07-software-engineering.md 1 4 6
```

输出是 JSON 数组，每项含 `stem` / `options[]` / `correct` / `explanation`。
`correct` 与 `explanation` **只**用于判分和作答后反馈，**不**在作答前回显。

## Step 3 · 出题（可选点选交互）

学员偏好点选。`AskUserQuestion` 的正确姿势：

- 每次交互调用 ≤ 4 题（工具上限）；30 道单选可按 4 题一组分批，或整块放进一个 ```` ```text ```` 代码块供学员连续作答。题型标题只用「单选题」「案例题」「论文段」。
- `label` 只放选项字母：`"A"` / `"B"` / `"C"` / `"D"`（`label` 有 12 字符限制）
- `question` 放完整题干（含"下列错误的是"这类否定词）
- `options[].description` 放该选项的**完整文本**
- `header` 放很短的题目标签，如 `"Q1 瀑布模型"`

30 道单选可拆成多屏，最后可补一道整体把握度自评（稳 / 不确定 / 蒙）；2 道案例题给清场景、数字约束、每问分值与答题区（无选项、最多 2 问/题、覆盖 2–3 个考点）；1 道论文段限 150–250 字。答案、解析、rubric、正确项加粗一律在作答前隐藏。

**反面示例（不要这样写）**：
- `label: "A. 严格按顺序..."` ❌（超长 + 违反 12 字符限制）
- `label: "瀑布顺序描述"` ❌（label 应是选项标识，不是题干）
- 把 `correct` 或 `✅` 塞进 `description` ❌（泄题）

## Step 4 · 批量或逐题 record 入档

同一场测验把每题事件写成 UTF-8 JSONL，一次交给 `record --batch`：同一把锁内**先全量校验，任一条非法则整批拒绝、零写入；全部合法才一次原子追加并派生状态**。事件字段与单条 `record` 相同，稳定的 `attempt_id` 使重复提交幂等；批内重复 `attempt_id` 若内容冲突则整批拒绝。少量补录仍可逐题 `record`：

```bash
python3 scripts/tutor.py record \
  --attempt-id a-YYYYMMDD-dNN \
  --topic <K编号.XXX> \
  --item-id 'exam-bank/<file>.md#<N>' \
  --skill recognition \
  --subject comprehensive \
  --mode diagnostic \
  --score 0|1 --max-score 1 \
  --confidence sure|unsure|guessed \
  --source-type past_paper|self_authored
```

### 聚合考点必须传 `--facet`

以下考点漏掉 `--facet` 会报错或数据被并入 `default`（详见
[`tutor/topic-map.md`](./topic-map.md#1-聚合考点record---facet-必填)）：

| Topic | Facets |
|---|---|
| `K05.TEST_CMMI_PATTERNS` | `testing` / `cmmi` / `design_patterns` |
| `K06.DESIGN_DATA_VIEWS` | `high_level_design` / `data_design` / `uml_views` |
| `K12.PATTERNS_SOA_MICROSERVICES` | `design_patterns` / `soa` / `microservices` |
| `K13.VIEWS_SOA_LAYERING` | `four_plus_one` / `soa` / `layering` |

上表由 [`scripts/gen_topic_map.py`](../scripts/gen_topic_map.py) 从
`curriculum.json` 生成。**发现出入以 topic-map.md 为准。**

### 证据分级（详见 PROGRESS_PROTOCOL §4）

| 场景 | record？ | skill | mode | 能升 pass_ready？ |
|---|---|---|---|---|
| 客观题、闭卷、答对、`sure` | ✅ | recognition | diagnostic/practice | 是（累积 6 条证据 + 跨日 2 次） |
| 答对但 `guessed` | ✅ | recognition | diagnostic | 否，只算 fragile |
| 答错 | ✅ | recognition | diagnostic | 否，streak 清零排 1 天后复测；之后按 1/3/7/15/30… 阶梯 |
| 案例独立作答 + 逐项估分 | ✅ | application | practice/mock | 需 2 次 15/25 等价分 |
| 案例只看讲解未作答 | ⚠️ 只写 note | application | practice | 否 |
| 论文口述骨架 | ✅ | application | practice | 否 |
| 论文限时成文 ≥ 2500 字 + 估分 | ✅ | production | mock | 需 2 篇达安全线 |
| 学员纯聊天没作答 | ❌ | — | — | — |

batch 全部成功后跑 `python3 scripts/tutor.py --data-dir .study status` 确认最近作答时间与考点计数更新。新排期只改变下次到期日，不改变掌握状态与证据分级定义。

## Step 5 · 反馈与换科

对每道错题给三件套（口头即可，不再走 AskUserQuestion 免得打断节奏）：

1. **错因分类**：
   - `recall_failure`：概念记得但顺序/名字想不起来
   - `concept_confusion`：混淆了两个相邻概念（例：CMM 老版 vs CMMI）
   - `careless_reading`：题干"错误的是/不属于"读反
   - `knowledge_gap`：完全没学过
   - `application_error`：知识点会但套错场景（案例常见）

2. **最小记忆钩子**：一句口诀 / 一张对比表 / 一个反例。
   例：
   > RUP 四阶段：**"初精构移"**——初定边界、精立架构（含风险消除）、构建功能、移交用户
   > CMMI：**初·管·定·量·优**（L2 现在叫 Managed，老 CMM 才叫 Repeatable）

3. **一道变式题**（口头答）

反馈完再走 `recommend` 换下一考点；连续答对 2 组后主动提"换科"。

## Boundaries

- ❌ 用户未作答，不写任何 `record`
- ❌ 蒙对不记 pass_ready，只算 fragile / learning
- ❌ 日常蓝图/单科小测不外推 75 分制整卷成绩——限时整卷模考才是整卷硬证据
- ❌ 案例/论文的作答用 `--skill application` 或 `production`，不用 `recognition`
- ❌ 案例只看讲解未作答：不算掌握证据
- ❌ 作答前不展示 cheatsheet、参考答案、加粗正解
- ❌ 不主动展示 `.study/` 的原始 JSON（除非用户明确问）

## Troubleshooting

| 症状 | 原因 | 处理 |
|---|---|---|
| `record` 报 `--facet is required` | 聚合考点漏 facet | 查 [`topic-map.md`](./topic-map.md) 补 facet |
| topic-map 与 curriculum 不一致 | 有人改了 curriculum 没重跑生成脚本 | `python3 scripts/gen_topic_map.py` |
| 学员答案里选项字母对不上 | label 用了字母以外内容 | 回 Step 3 校验 label 只放 A/B/C/D |
| status 仍显示 `unmeasured` | 单题小测不能升 measured | 限时 65 题整卷模考才升级 |
| 学员嫌打字慢改点选 | 走过一次就立刻切 AskUserQuestion | 后续每屏都点选，不要回退 |
| 学员直接要答案 | PROGRESS_PROTOCOL 禁止直接给答案 | 走 scaffolding：给方法 + 让 TA 填空 |

## Verification（每轮循环收尾自检）

答完一组、准备下一组前，快速过一遍：

- [ ] 每题都通过 `record --batch`（或逐条 `record`）落盘了，`status` 里 attempt 数增加
- [ ] 聚合考点每条都带了 `--facet`
- [ ] 蒙对/不确定的题 `--confidence` 标了 `unsure` / `guessed`
- [ ] 错题给了错因 + 记忆钩子 + 变式题
- [ ] 没把 `✅` / `**答案**` / `**解析**` 泄给学员
- [ ] 没有硬贴题库原文或答案标记（一律先脱敏；答卷、rubric、答案不外发）

全部打勾才进入下一轮 `recommend`。

## 变式与自命题（2026-12-26 用户确立）

**原则：允许复用题库，但必须变式；题库不是老师的天花板。**

### 一、每道题必须有来源标识

| 标识 | 含义 | 记录方式 |
|---|---|---|
| `[原题] exam-bank/15-microservice-cloud-native.md#3` | 保留作为来源证据；日常正式测验默认不直接抽 exam-bank | 专项训练若用原题须先脱敏并遵守 15 天查重 |
| `[变式] 原题 ＋ 变量:约束` | 同一考点换一个变量 | `item_id` 沿用 `ai-bank/` 的 `AI-<考点>-<序号>`，题后注明「变式自 …md#3」，方向写入 `direction` |
| `[新题] 来源 URL（核验日期）` | 题库未覆盖的考点 | 同上；URL 须可打开且为权威/一手来源 |

- 原题占比 **≤ 60%**，变式/自命题 **≥ 40%**（以出题单与周复查统计为准）。
- 同一 `item_id` **15 天内不得原样重复**；查重与方向检查命令：
  `python scripts/review_questions.py --data-dir .study --recent 15`
- **方向轮换**：`question_plan.py` 优先避开该考点最近 2 次已用方向，并把选用写入 `.study/rotation.json`；候选不足复用旧方向时，出题单/教案必须显式标「⚠ 复用最近已用方向」。周复查会对连续同方向复用、同题 15 天内重出报警，发现后当场重写题或换方向、回写教案。
- **缺口纪律**：题库存量/方向库不足时槽位标「待命题」并列出缺口数量与原因；正式测验前现场补写并入库/接入私有卷，或如实裁剪并告知下次补哪块。待命题不是已就绪题，不拿判断题、简答题或凑数题填满。

### 二、五类变式变量（每道变式至少动一个）

| 变量 | 怎么动 | 例（原题 → 变式） |
|---|---|---|
| 规模 | 数据量/并发/用户数 ×10 或 ÷10 | 100 万条 → 5000 万条轨迹 |
| 约束 | 加一条现实约束（预算/合规/存量系统） | 加「招标价含 3 年运维」 |
| 视角 | 换角色：设计者 → 运维/甲方/审计 | 「你是评审专家，找方案的问题」 |
| 故障注入 | 指定某组件失效，问影响与应对 | 索道闸机断网 30 分钟 |
| 成本口径 | 一次性 vs 年化、含不含运维 | 28 万开发 vs 每年 3 万运维 |

### 三、出题四查（写完先自查，不合格就重写）

1. **考点唯一**：单选一题只考一个考点（案例可综合 2–3 个考点）；
2. **答案唯一**：干扰项不能「也说得通」；
3. **无二义**：把「尽量/适当/较快」换成数字；
4. **有出处**：能指到题库行号、真题年份题号或可核验 URL。

### 四、记录与复查

- AI 题记档：`python scripts/tutor.py --data-dir .study record --batch <jsonl>`（每题 `item_id` 为 `AI-<考点>-<序号>`）
- 每周复查（默认周日 21:00）：`python scripts/review_questions.py --data-dir .study --write`；
  按报告第三节逐条打勾，发现「提问混乱 / 考点不明」**当场重写题目并回写教案**，不做「下次注意」。

## 主观题（案例/论文）判分

客观题按上方流程比对答案键；案例与论文的"逐项估分"一律走确定性判分：

1. 取该题 rubric；没有就起模板并补全踩分点：
   `python3 scripts/grade.py scaffold --ref <题目ID> --subject case --max 25`
2. LLM 阅读考生答案 + rubric，**只**输出 verdict JSON（各踩分点命中与否 + 原文证据引用），不算分；
3. `python3 scripts/grade.py grade --rubric <rubric> --verdict <verdict>` 得到确定性分数与报告（人类可读表格，加 `--json` 输出机器可读）；
4. 用 report 的 `final_score` 走 `tutor.py record` 记档，verdict 与 report 归档到 `.study/verdicts/`（已被 git 忽略，勿提交真实作答）。

schema、校验规则与隐私边界见 [`GRADING_SCHEMA.md`](./GRADING_SCHEMA.md)。分数必须是
grade.py 复算的结果，不得由模型口算填充。

## 相关工具

| 工具 | 位置 | 作用 |
|---|---|---|
| CLI | [`scripts/tutor.py`](../scripts/tutor.py) | init / status / recommend / record（含 --batch）/ repair / doctor |
| 脱敏器 | [`scripts/sanitize_bank.py`](../scripts/sanitize_bank.py) | 剥 exam-bank 答案，输出结构化 JSON |
| 判分引擎 | [`scripts/grade.py`](../scripts/grade.py) | 案例/论文 rubric/verdict 校验与确定性算分 |
| 题库复查 | [`scripts/review_questions.py`](../scripts/review_questions.py) | AI 题统计、待抽查清单、近 N 天复用查重、方向集中度 |
| 教案生成 | [`scripts/lesson_plan.py`](../scripts/lesson_plan.py) | 生成当日教案：先教后测、三教学角色、90 分钟自由教学＋95 分钟应试预算、含出题蓝图 |
| 出题单 | [`scripts/question_plan.py`](../scripts/question_plan.py) | 生成 30 单选＋2 案例＋1 论文段蓝图、配额与方向轮换、待命题缺口 |
| 档案迁移 | [`scripts/migrate_study.py`](../scripts/migrate_study.py) | 幂等迁移旧档案到新排期并给 AI 题标方向，不改原项目 |
| 考点表生成 | [`scripts/gen_topic_map.py`](../scripts/gen_topic_map.py) | 由 `curriculum.json` 生成 `topic-map.md` |
| 教师人格 | [`.claude/agents/senior-architect-pass-coach.md`](../.claude/agents/senior-architect-pass-coach.md) | 覆盖诊断 / 案例 / 论文全流程决策 |
| 记档协议 | [`PROGRESS_PROTOCOL.md`](./PROGRESS_PROTOCOL.md) | 证据分级、掌握度定义、私隐边界 |
| 考点表 | [`topic-map.md`](./topic-map.md) | 自动生成，切勿手改 |
