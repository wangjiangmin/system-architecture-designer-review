# AI 自命题库（变式 / 新题）

> **与 `exam-bank/` 的区别**：`exam-bank/` 是历年真题与沉淀原题（可复用但受 15 天去重约束）；本目录是一线教师按变式规则**新出的题**，每道题都带 `AI-` 编号、考点、来源与变式变量，供 `scripts/lesson_plan.py` 每日抽用。
>
> 规则来源：`AGENTS.md`「题库复用与变式纪律」、`tutor/quiz-loop-sop.md`「变式与自命题」。

## 硬规则

1. **每条必须有**：`### AI-<考点短码>-<序号> <标题>`、`- 考点：<curriculum topic_id>`、`- 来源：`（变式写原题＋变量；新题写 URL 与核验日期）、`题干`、`答案`。
2. **变式至少动一个变量**：规模 / 约束 / 视角 / 故障注入 / 成本口径。
3. **一次只考一个考点**；选项不能有"也说得通"的干扰项。
4. 数值类题干必须与仓库材料或可核验来源一致，**不许编造数字**。
5. 已在测验中使用过的编号不得改写（判分记录会引用），需要改题就新增编号并在旧条目标 `⚠️ 已废弃`。
6. 每周由定时任务复查（`scripts/review_questions.py`），复查结论回写本文件末尾。
7. **素材匹配**：云原生/微服务类题目一律用**智慧旅游（黄山）**项目（`past-papers/case-projects/huangshan-smart-tourism.md`）；无人机主线项目是单体应用，只能用于单体/实时/边缘/可用性类题目（见 `AGENTS.md`「素材与考点匹配」）。

## 解析格式（脚本按此抽取，勿改）

```
### AI-P04-01 标题
- 考点：C04.CASE_MICROSERVICE
- 来源：[变式] exam-bank/15-microservice-cloud-native.md#3 ＋ 变量:约束
- 题型：单选
题干：
……
A. ……    B. ……    C. ……    D. ……
- 答案：B
- 解析：……
```


---

## 题库分卷

| 文件 | 覆盖考点 | 题量 |
|---|---|---|
| [`quality-and-microservice.md`](./quality-and-microservice.md) | C04 微服务案例 / P04 微服务与云原生 / P01 软件架构设计 / K09 质量属性 / K12 微服务基础 / K27 前沿技术 | 18 |
| [`ip-and-standards.md`](./ip-and-standards.md) | K17 知识产权、著作权与标准化 | 2 |
| [`systems-and-uml.md`](./systems-and-uml.md) | K01 操作系统 / K03 软件设计与 UML | 4 |
| [`architecture-and-evaluation.md`](./architecture-and-evaluation.md) | K04 架构风格与 ABSD / K13 视图与 SOA / K19 ATAM | 6 |
| [`quality-reliability-security.md`](./quality-reliability-security.md) | K09 质量属性 / K25 可靠性 / K20 安全 | 6 |
| [`engineering-pm-data.md`](./engineering-pm-data.md) | K05 软件工程与模式 / K08 软件过程模型 / K23 项目管理 / K10 数据库 / K21 中间件 | 10 |
| [`patterns-evolution-frontier.md`](./patterns-evolution-frontier.md) | K12 模式与 SOA / K26 架构演化 / K27 前沿技术 / K28 数学 | 8 |

> 合计 **54 道**：覆盖 18 个高频考点（K01/K03/K04/K05/K08/K09/K10/K12/K13/K17/K19/K20/K21/K23/K25/K26/K27/K28）每点 ≥2 道，另含 C04 案例及 P01、P04 论文向题目。
>
> 2026-12-29 晚间测验入库 9 道：`AI-20261229-01`（票务核心一致性方案选型）、`-02`（治理组件职责）、`-03`（12-Factor 容器化做法）、`-04`（HPA 弹性扩缩）、`-05`（本地事务与分布式事务边界·判断）、`-06`（是否应全部微服务化·判断）记 K12 microservices recognition；`-07`（案例评审：票务核心改造方案，C04 application）、`-08`（论文诊断并改写微服务与云原生实践段，P04 production）、`-09`（低空无人机监控的架构决策与评估，P01 production）。出题四查：考点唯一 ✓、答案唯一 ✓、无二义 ✓、有出处（解析逐题标注材料行号）✓。当日正式测验同时复用未使用过的 `AI-K19-01`、`AI-K19-02`、`AI-K13-01`。
>
> 2026-12-29 补题：`AI-C04-01`（预约与库存扣减拆分代价）、`AI-C04-02`（放票瞬间削峰）补足 C04 至 2 道；出题四查：考点唯一 ✓、答案唯一 ✓、无二义 ✓、有出处（past-papers/case-projects/huangshan-smart-tourism.md 评分点、exam-bank/15-microservice-cloud-native.md#1/#2）✓。
>
> 2026-12-28 补题：`AI-K08-01`（螺旋模型四象限）、`AI-K08-02`（RUP 精化阶段）补足 K08 至 2 道；出题四查：考点唯一 ✓、答案唯一 ✓、无二义 ✓、有出处（exam-bank/07-software-engineering.md#3/#4）✓。

## 复查结论

### 2026-12-27 周复查（报告：`.study/复查/2026-12-27-AI题复查.md`）

- **数据口径**：近 7 天作答事件 135 条，其中 `AI-` 题 0 条（0%）；教案已排 AI 题位，但没有按 AI 编号记分的作答。自动「待抽查清单」为空（详见报告的人工口径说明）。
- **本轮抽查 10 道、不合格 10 道，已全部当场重写**：`AI-K17-01`、`AI-K17-02`、`AI-P04-01`、`AI-P04-02`、`AI-P01-01`、`AI-P01-03`、`AI-K09-02`、`AI-K09-03`（原重号 `AI-K09-01`）、`AI-K09-04`（原 `AI-P01-02`）、`AI-K27-03`（原重号 `AI-K27-01`）。逐题问题、法规/原题依据和改法见报告末尾「已修正」。
- **结构清点**：在册 41 道，全部可被 `lesson_plan.py` 解析，41 个唯一题号；覆盖 17 个高频考点且每点 ≥2 道、P01/P04 各 2 道。**其余 31 道本轮只做结构清点，未完成实质四查，不标为合格**；已列入下周优先复核池。
- **复用告警**：近 15 天实际记录中，`exam-bank/14-absd-views.md#2` 等 12 个题号在 2–4 天重复出现；逐题变式方案见报告「复用告警与变式方案」。下周日测前先跑 `review_questions.py --recent 15`。
- **工具待办**：`review_questions.py` 的待抽查清单只认 `item_id` 以 `AI-` 开头的记录，后续须用 `tutor.py record/mock` 按实际 AI 编号记分；不得手改作答档案来“补占比”。
- **教案防重**：`scripts/lesson_plan.py` 选 AI 题时排除相邻 14 天内其他日教案已排的题号；27、28 日教案已重建为两组不重复的题并校验通过。历史 26 日教案保持原样。
