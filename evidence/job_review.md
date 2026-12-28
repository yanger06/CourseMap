# 实习岗位与技术依据核验记录

检索与实验：2026-12-23（UTC+8）。[来源目录](../resources/jobs.json)中 `jd-` 是岗位要求，`doc-` 是技术依据。下表按主方向计数，文档不计入岗位数。

|方向|企业官网或雇主招聘板|学校就业网|实习僧|独立 JD|有发布日期|技术文档|
|---|---:|---:|---:|---:|---:|---:|
|数据分析 `data`|7|1|4|12|8|14|
|Python 后端 `backend`|6|0|6|12|6|12|
|机器学习 `ml`|6|1|5|12|7|14|
|合计|19|2|15|36|21|40|

## 如何核验

- 用“数据分析实习生 SQL”“后端开发实习生 Python”“算法实习生 机器学习”及相应英文岗位词找线索。打开详情核对雇主、实习性质、项目职责和资格要求，再按职位编号、团队、职责与要求排除转载和换地点的同岗。`jd-ml-03`、`jd-ml-06` 的职位名未写“实习”，详情均明确为实习招聘并列出每周天数及三个月周期。
- 企业来源为 Amazon Jobs 3、Stripe Careers 2，以及雇主在 Greenhouse 8、SmartRecruiters 4、Lever 2 个职位页上发布的岗位。学校来源为香港中文大学（深圳）就业网：[喜岳投资](https://career.cuhk.edu.cn/job/view/id/467813)、[杉数科技](https://career.cuhk.edu.cn/job/view/id/469382)。实习僧是第三方信息，未当作企业官网。
- `date` 取学校的发布时间、Amazon 公开职位列表的 `posted_date`、Greenhouse 雇主职位板的 `first_published`，或职位页结构化数据的 `datePosted` 等发布字段。按来源日期记录，21 份在 2026-04-15 至 2026-12-23 之间。另 15 份仅能确认刷新或截止时间，日期留空，不能算作已证实近一年发布。文档不以最后修改日代替首发日；`checked` 是实际访问日。
- 首批 73 个收录链接最终均返回 HTTP 200，并核对了正文；13 个带片段的文档链接在返回页找到对应锚点。Python 字典和 AWS 重试文章经官方重定向可读。上海交大部分检索入口要求登录，部分 SAP、Pinterest 页面返回 403，部分校园招聘页仅返回脚本外壳，均未作证据。只有外链而无职责、未涉及 Python 的后端岗、刷新停在 2023 年但截止日很新的条目未计入。

- 逐题核验时另补 3 个正文来源：[SQLite 窗口排序](https://www.sqlite.org/windowfunctions.html)、[PostgreSQL 并发更新条件复核](https://www.postgresql.org/docs/current/transaction-iso.html)、[《动手学深度学习》损失曲面与步长](https://zh.d2l.ai/chapter_optimization/gd.html)。最后一项首轮 HTTP 200 但下载过慢超时，已从正文核对梯度与步长，改用压缩响应后完整读取成功。scikit-learn 模型评估总页与同文档锚点合并计数。最终逐题对应关系及试排结果见 [本地核查](content_v2.json)。

## 招聘要求与技术推论的分界

- **数据分析。** 12 份中 11 份标有 SQL、10 份标有 Python，包含优先项及工具示例。Amazon 三份分别是[北京 AI 产品采用分析](https://www.amazon.jobs/en/jobs/10621752/business-analyst-intern-analytics-operations-and-programs)、[美国业务分析](https://www.amazon.jobs/en/jobs/10575250/business-analyst-intern-summer-2027)、[美国 BI 工程](https://www.amazon.jobs/en/jobs/10553765/business-intelligence-engineer-internship-2027-us)，并非一个岗位拆分城市。第二份把基础 SQL 和优先掌握的连接、分组分开。`jd-data-04` 涉及留存与渠道，`jd-data-05` 把读改 SQL 列为基础、Python 列为加分，`jd-data-07` 以 Excel 为主、pandas 加分。不能由“做留存”推断招聘方指定了某种 JOIN 或某道题。
- **后端。** 12 份均提及 Python。`jd-backend-01/02/06/08/10` 明确要求 Python 基础或实践，08 还要求 Kotlin；03 要求 Java、Python 中熟练掌握一门，另一门有学习或实践经历；其余 6 份接受多种语言或把 Python 作为实现选项。因此不能报告为 12 份都硬性要求 Python。
- **机器学习。** `jd-ml-11` 在优先条件中列出 SVM 等分类方法；[GoFundMe](https://job-boards.greenhouse.io/gofundme/jobs/8438752) 明确涉及过拟合和数据泄漏。如何按组切分、如何在训练折内拟合预处理，则分别由 `doc-cv`、`doc-leak` 支持，不是雇主的逐条要求。

## 可复核的本地实验

运行环境：Python 3.12.16、SQLite 3.55.0（内存库）、pandas 2.2.3、NumPy 2.3.5。使用合成数据。在线文档显示 Python 3.15.3、pandas 3.1.2、NumPy 2.5、scikit-learn 1.10.0、PostgreSQL 19 等；`stable`、`current` 和主版本链接会更新，不能据此认定本机版本相同。

### 支付窗口与左连接（`doc-join`、`doc-count`、`doc-time`）

A 用户有两笔窗口内支付和一笔恰好落在第七天右边界的支付；B 用户只有待支付订单。时间统一为同一时区、同一格式。

```sql
WITH u(uid,ch,start) AS (VALUES
  (1,'A','2026-01-01 09:00:00'), (2,'B','2026-01-01 09:00:00')),
o(id,uid,state,t) AS (VALUES
  (11,1,'paid','2026-01-01 09:00:00'), (12,1,'paid','2026-01-08 08:59:59'),
  (13,1,'paid','2026-01-08 09:00:00'), (14,2,'pending','2026-01-02 10:00:00'))
SELECT ch, COUNT(*), COUNT(o.id), COUNT(DISTINCT o.uid)
FROM u LEFT JOIN o ON u.uid=o.uid
  AND o.state='paid' AND o.t>=u.start AND o.t<datetime(u.start,'+7 days')
GROUP BY ch ORDER BY ch;
```

实测返回 `A (2,2,1)`、`B (1,0,0)`。把 `AND o.state` 改为 `WHERE o.state`，使状态及时间条件都在连接后过滤，只剩 `A (2,2,1)`。B 的一行是左连接补空行，不能用 `COUNT(*)` 表示支付笔数。A 的两笔支付也不能算成两名付费用户。

### 其他对照

|依据|输入与操作|观测结果|
|---|---|---|
|`doc-fanout`|同一订单两笔支付 10、20，三条商品明细；SQLite 按订单号直连，再改为两侧各自预聚合|直连 6 行、金额 90；预聚合后 1 行、金额 30。只复现连接行数，不是 PostgreSQL 运行测试|
|`doc-dedup`、`doc-dict`|同键版本按 2、1 输入，比较直接与升序后 `keep="last"`；另用 `dict.fromkeys` 处理 B、A、B、C、A|直接保留 1，先排序保留 2；字典保序去重得到 B、A、C|
|`doc-num`、`doc-mean`、`doc-na`|`['10','bad',None,'20']` 用 `to_numeric(errors='coerce')`；另测空字符串与 None|缺失从 1 增到 2；默认均值 15，补零后 7.5；`isna` 对空字符串为假、None 为真|
|`doc-merge`、`doc-group`、`doc-weight`|两表各有一个缺失键；左表键为 1 和缺失；两渠道转化率 10%、50%，分母 90、10|缺失键相互匹配；默认分组计入 1 行，`dropna=False` 计入 2 行；简单平均 30%，按分母加权为 14%|
|`doc-planner`、`doc-index`|内存表 1,000 行，`uid=i%100, ts=i`；查询 `uid=3 AND ts>=500`，前后比较 `(uid,ts)` 索引|计划由 `SCAN orders` 变为 `SEARCH orders USING INDEX ix_u_t`，命中 5 行。未测耗时，不推断加速倍数|
|`doc-semaphore`|7 个协程用 `async with Semaphore(2)` 包住一次让出执行权的操作|区内同时运行峰值 2，结束为 0；不代表每秒只执行 2 次|
|`doc-matrix`、`doc-metric`|真实标签 `1100`、预测 `1110`，按 0/1 排列，1 为正类，用 Python 按真实行、预测列计数|矩阵 `[[1,1],[0,2]]`，精确率 2/3，召回率 1，F1 为 0.8。本机实验环境没有 scikit-learn，未调用该库|
|`doc-gradcn`、`doc-rate`|用 Python 对损失 `(w-2)²` 从 `w=0` 按负梯度更新三次|学习率 0.1 时损失从 4 降至 1.048576；1.1 时升至 11.943936。只说明此例，不给出通用学习率|

## 联调检查与局限

- 校验 JSON 数组、十个字段、枚举、日期、非空标签、HTTPS 地址及 ID 和 URL 唯一性。单独运行 `xuntu/coach.py` 的目录读取和标签关联函数，读取 73 条；与同目录其他来源无 ID 冲突。按当时的 24 道题，24 道能匹配技术文档，23 道能匹配同方向 JD。交集可能只有 SQL、Python 等宽泛词，不能视作该知识点被招聘方逐项要求。这不是界面或端到端测试。
- 23 道题的 `reference` 与收录文档 URL 完全一致。`gradient` 的 Google `.com` 入口超时，改核对同课程的[官方中文页面](https://developers.google.cn/machine-learning/crash-course/linear-regression/gradient-descent?hl=zh-cn)。本批 ML 岗位未找到明确的梯度下降、线性回归或学习率要求，该题没有直接 JD 标签命中。
- 按展示名称计 30 个雇主品牌，Amazon 3 份，Agoda、Stripe、Bosch、Tinder 各 2 份。样本混合境内外岗位、不同入职年份及学位门槛，且第三方平台占 15/36。详情可读不表示仍在招，例如 `jd-data-08` 的入职月份早于核验日。样本适合核对要求与设计练习，不代表总体招聘分布或面试出题频率。
