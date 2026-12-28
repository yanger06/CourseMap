"""本地面试：从已保存的问答重建进度，出题和评价共用一份要点量表。"""
import re
from time import monotonic
from typing import NamedTuple
from unicodedata import normalize

from .topics import TOPICS


class _Check(NamedTuple):
    goal: str                # 可直接作为反馈的具体做法
    pattern: str | tuple[str, ...]  # 元组内的条件须在同一条回答中同时出现
    probe: str               # 不把参考答案写进追问
    critical: bool = False
    contradiction: str = ''  # 明确否定关键做法时，不能因提到术语而给分

    def matches(self, answer: str) -> bool:
        patterns = (self.pattern,) if isinstance(self.pattern, str) else self.pattern
        return all(re.search(pattern, answer) for pattern in patterns)


class _Case(NamedTuple):
    question: str
    checks: tuple[_Check, ...]
    extension: _Check        # 基础项全覆盖才追问，实际作答后才纳入量表


_CASES = {
    'python.collections': _Case(
        '课程访问日志里有重复的课程 ID。如何保留首次访问顺序、去重并统计每门课的访问次数？', (
            _Check('用字典的键或集合判重，避免反复扫描列表。',
                   r'字典|dict|集合|(?<![a-z])set(?![a-z])|counter', '每来一个 ID，怎样快速判断之前是否见过？'),
            _Check('利用字典插入顺序，或只在首次出现时追加到列表。',
                   r'插入顺序|字典.{0,6}有序|保序|dict\.fromkeys|首次.{0,10}(?:追加|放入|加入)|append\(',
                   '输入 B、A、B 时，怎样保证结果是 B、A 而不是 A、B？'),
            _Check('按课程 ID 累加次数，例如 counts[cid] += 1 或 Counter。',
                   r'counter|累加|加一|加\s*1|\+\s*=?\s*1|自增', '再次遇到同一门课时怎样更新次数？'),
        ), _Check('字典查找平均为 O(1)，遍历所有记录平均为 O(n)。',
                  r'o\(\s*n\s*\)|线性时间', '处理 n 条访问记录，平均总时间复杂度是多少？')),
    'python.exceptions': _Case(
        '报名人数来自文本框。用 Python 把输入转为整数时，怎样处理 abc，又不掩盖程序本身的错误？', (
            _Check('把 int(text) 转换放进范围尽量小的 try 块。',
                   (r'(?<![a-z])try', r'int\s*(?:\(|转换)|转(?:换)?为?整数|类型转换'),
                   '哪些语句应该放在异常保护范围内？'),
            _Check('只捕获转换失败的 ValueError，不笼统吞掉所有异常。',
                   r'(?:except|捕获|处理|捕捉)[^,。;]{0,10}valueerror|valueerror.{0,8}捕获',
                   'int("abc") 会触发哪种异常？写出捕获它的语句。'),
            _Check('提示输入格式并让用户重新输入，不继续保存无效值。',
                   r'提示|重输|重新输入|再次输入|重试|返回错误', '转换失败后如何让用户修正，而不是直接退出？'),
        ), _Check('用 with 管理文件，或在 finally 中保证关闭。',
                  r'with\s+open|上下文管理器|finally', '如果改成从文件读人数，异常时怎样保证文件被关闭？')),
    'python.functions': _Case(
        '用 Python 写一个逐行处理大文件的生成器函数。它如何交出结果，下次迭代从哪里开始？为什么比返回完整列表省内存？', (
            _Check('在循环里用 yield 逐条交出结果。', r'yield', '哪条语句能返回一行而不结束函数？'),
            _Check('迭代器保留执行位置，下一次 next 或 for 迭代时恢复。',
                   r'next\s*\(|(?:保存|保留).{0,8}(?:位置|状态|现场)|恢复执行|继续执行|从.{0,8}暂停.{0,8}继续',
                   '调用方如何取下一行？函数会从头执行吗？'),
            _Check('惰性读取，只保留当前行等必要状态，不一次加载整个文件。',
                   r'惰性|按需|懒加载|只(?:保存|保留|读|加载).{0,6}(?:当前|一行)|不.{0,6}(?:一次|全部|整[个份])',
                   '文件比内存还大时，哪些数据必须常驻内存？'),
        ), _Check('迭代耗尽时 next 抛出 StopIteration，for 会自动结束。',
                  r'stopiteration', '文件读完以后再调用 next 会怎样？')),
    'sql.ownership': _Case(
        '学习记录表 learning 有 user_id 和 created_at。请写 SQL 只取当前用户最近 10 条记录，说明用户 ID 的来源、传参方式和越权防护。', (
            _Check('从服务端已验证的登录会话中读取当前用户 ID。',
                   r'(?:会话|session|登录态|认证上下文|验证过的令牌).{0,16}(?:用户|user|uid|id|身份)|'
                   r'(?:用户\s*id|user_id|uid).{0,12}(?:会话|session|登录态)|current_user\.id',
                   '查询用的用户 ID 从哪里获取，为什么这个来源可信？', critical=True,
                   contradiction=r'(?:不从|不用|不使用|不依赖|无需)[^,。;]{0,6}(?:会话|session|登录态)'),
            _Check('在查询中用 WHERE user_id = ? 限定记录归属。',
                   r'where\s+(?:\w+\.)?[`"]?user_id[`"]?\s*=\s*(?:\?|:\w+|%s|\$\d+|@\w+)|'
                   r'(?:按|用|根据|通过).{0,8}(?:用户\s*id|user_id).{0,6}(?:过滤|筛选|限制)',
                   '写出限定学习记录归属的 WHERE 条件。', critical=True),
            _Check('把当前用户 ID 作为参数绑定到占位符，不拼接输入。',
                   r'参数化(?:查询|语句|sql)|绑定.{0,8}(?:参数|id|占位符)|(?:参数|id|占位符).{0,6}绑定|'
                   r'execute\s*\(.{0,160},\s*[\[({]',
                   '执行 SQL 时如何传入这个 ID，避免把值拼到语句里？', critical=True,
                   contradiction=r'(?:不|无需|没有)(?:需要|使用|采用|用|做|进行)?\s*(?:参数化|绑定)|'
                                 r'(?:^|[,;。])\s*直接(?:用字符串)?拼接'),
            _Check('按 created_at 降序排列，用 LIMIT 10 截取最近十条。',
                   (r'order\s+by\s+(?:\w+\.)?created_at\s+desc|(?:时间|created_at).{0,5}(?:降序|倒序)',
                    r'limit\s+10(?!\d)|(?:取|限制|返回).{0,3}(?:十|10)\s*条'),
                   '记录超过十条时，如何确保选出时间最近的十条？'),
            _Check('拒绝或忽略客户端指定的其他用户 ID，不能让它替换登录身份。',
                   r'(?:拒绝|忽略|禁止|不(?:能|可|允许|接受|用|信任|相信|采用|使用|取|依赖))[^,。;]{0,12}'
                   r'(?:客户端|前端|请求|传入|其他用户|他人)|(?:客户端|前端|请求|其他用户|他人).{0,16}'
                   r'(?:拒绝|忽略|不可信|不接受|不采信|403)',
                   '如果请求中还传了另一个人的 ID，服务端应该怎样处理？', critical=True,
                   contradiction=r'(?:^|[,;。])\s*(?:直接|可以)?(?:接受|使用|信任|采用)(?:客户端|前端)'),
        ), _Check('时间相同再按唯一主键排序，例如 ORDER BY created_at DESC, id DESC。',
                  r'(?:主键|唯一.{0,3}id|id\s+desc|id\s+asc|第二排序键)',
                  '如果第十条和第十一条时间戳相同，怎样保证查询结果稳定？')),
    'sql.join': _Case(
        '有 users(id) 和 learning(id, user_id) 两张表。如何统计每个用户的学习记录数，让没有记录的用户也显示 0？', (
            _Check('以 users 为左表，LEFT JOIN learning，按用户 ID 关联。',
                   r'left\s+(?:outer\s+)?join|左外?[连联]接|左关联', '哪种连接能保留未匹配到记录的用户？'),
            _Check('按用户主键 GROUP BY，确保每人一行。',
                   r'group\s+by\s+(?:\w+\.)?(?:user_)?id|按用户.{0,6}(?:分组|group by)',
                   '应按哪个字段分组，避免同名用户被合并？'),
            _Check('用 COUNT(learning.id) 计数，空匹配时不计 NULL，不能用 COUNT(*)。',
                   r'count\s*\(\s*(?:(?!(?:users|u)\.)\w+\.(?:user_)?id|user_id)\s*\)|统计.{0,8}非空',
                   '没有学习记录时，COUNT(*) 会得到什么值？应改为统计哪一列？'),
        ), _Check('把学习时间的过滤条件放在 JOIN 的 ON 子句中。',
                  r'on\s*子句|(?:放|写|加|在).{0,12}on|on\s+.{0,40}created_at',
                  '仅统计本月记录，同时保留零记录用户，时间条件写在哪里？')),
    'sql.index': _Case(
        'learning 按 user_id 等值过滤、按 created_at 倒序取前十条很慢。怎样设计索引、验证效果并评估代价？', (
            _Check('建立以 user_id 在前、created_at 在后的联合索引。',
                   r'user_id\s*(?:在前)?[,、+]\s*created_at|先.{0,5}user_id.{0,8}再.{0,5}created_at',
                   '两个字段在索引中的先后顺序如何确定？'),
            _Check('用 EXPLAIN 对比执行计划中的扫描和排序。',
                   r'explain|执行计划', '如何确认数据库真的使用了这个索引？'),
            _Check('索引占空间，并在写入时增加维护成本。',
                   r'(?:写入|更新|插入|维护).{0,8}(?:开销|成本|变慢|代价)|(?:额外|占用|磁盘|存储).{0,4}空间|写放大',
                   '大量新增学习记录时，额外索引有什么代价？'),
        ), _Check('只按时间查时缺少最左前缀，通常需要单独的时间索引。',
                  r'最左|前导列|单独.{0,6}时间索引', '去掉 user_id 条件后，为什么这个联合索引未必适合全站时间排序？')),
    'sql.transaction': _Case(
        '账户转账包含扣款和入账两步。入账失败或两笔扣款同时发生时，如何保证资金一致？', (
            _Check('把两步放在同一事务里，全部成功后再提交。',
                   (r'事务|begin', r'提交|commit'), '扣款成功时能立即提交吗？两次余额变更的边界如何划分？'),
            _Check('任一步失败都回滚整个事务。', r'回滚|rollback', '扣款后入账失败，如何撤销这次扣款？'),
            _Check('用行锁、条件更新或可串行化隔离防止并发透支。',
                   r'行锁|加锁|for\s+update|乐观锁|版本号|串行化|条件更新|balance\s*>=|原子更新', '两笔转账都读到余额充足时，如何避免重复扣款造成透支？'),
        ), _Check('用唯一业务流水号保证重试幂等。',
                  r'幂等|唯一.{0,6}(?:流水|单号|请求|约束)', '转账提交后响应丢失，客户端重试怎样避免二次扣款？')),
    'sql.normalization': _Case(
        '选课表以 (学号, 课号) 为主键，还存课程名和成绩。改课名要改很多行，违反了哪条范式？如何拆表并保持关联？', (
            _Check('课程名只依赖课号，部分依赖复合主键，违反第二范式。',
                   r'部分依赖|第二范式|2nf|课程?名.{0,6}依赖.{0,3}课号', '课程名依赖完整主键还是其中一部分？'),
            _Check('单独建立课程表，用课号唯一确定课程名。',
                   r'课程表.{0,16}课程?名|课程?名.{0,12}课程表|课号\s*(?:->|→)\s*课程?名', '课程名应该单独存在哪里，用什么键标识？'),
            _Check('选课表保留学号、课号、成绩，课号作为外键引用课程表。',
                   r'外键|foreign\s+key|课号.{0,6}(?:引用|关联)', '如何保证选课表中的课号对应真实课程？'),
        ), _Check('用学号与课号的复合主键或唯一约束防止重复选课。',
                  r'联合主键|复合主键|联合唯一|唯一约束|unique\s*\(', '如何在数据库层禁止同一学生重复选择同一门课？')),
    'http.rest': _Case(
        '设计一个 REST 接口创建学习记录。给出 HTTP 方法、资源路径，以及成功、输入非法和未登录时的响应。', (
            _Check('向集合资源发 POST 请求，例如 POST /learning-records。',
                   r'post\s+(?:https?://[^/ ]+)?/[a-z]|post.{0,12}(?:集合|资源|/learning)|/learning.{0,16}post', '请写出创建请求的第一行，包含方法和路径。'),
            _Check('创建成功返回 201 Created，可用 Location 指向新资源。',
                   r'(?<!\d)201(?!\d)', '用什么状态码表示已创建新资源？'),
            _Check('参数错误返回 400 或 422，缺少有效身份返回 401。',
                   (r'(?<!\d)(?:400|422)(?!\d)', r'(?<!\d)401(?!\d)'), '怎样用不同的状态码区分请求体错误和缺少登录凭证？'),
        ), _Check('为同一次创建请求携带幂等键，在服务端去重。',
                  r'幂等|idempotency|请求.{0,8}去重', '创建成功但客户端超时后重发，怎样避免多建一条记录？')),
    'http.async': _Case(
        '桌面应用要向接口拉取报告，网络偶尔很慢或短暂失败。怎样让界面保持响应，并控制等待和重试？', (
            _Check('把请求移出 UI 线程，用工作线程或异步 I/O 等待。',
                   r'qthread|线程池|工作线程|子线程|后台线程|异步|asyncio|await', '耗时请求在哪里执行才不会阻塞界面事件循环？'),
            _Check('设置连接和读取超时，超时后结束等待。',
                   r'(?:设|加|指定|配置).{0,10}超时|连接超时|读取超时|timeout\s*=|超时.{0,5}\d+', '接口一直不返回时，如何限制等待时间？'),
            _Check('只对暂时性错误做有限次数的退避重试。',
                   r'退避|有限.{0,6}重试|最多.{0,8}次|重试.{0,5}(?:上限|[一二三\d]+次)', '怎样避免接口故障期间反复立即重发请求？'),
        ), _Check('通过信号或消息队列把结果交回主线程更新界面。',
                  r'信号|signal|队列|主线程.{0,8}(?:刷新|更新)', '工作线程拿到结果，如何安全地刷新窗口？')),
    'ml.svm': _Case(
        '用 SVM 做二分类时，多个平面都能分开样本，应该选哪个？哪些样本决定边界？遇到非线性边界怎么办？', (
            _Check('选择几何间隔最大的分离超平面。',
                   r'最大.{0,5}间隔|间隔.{0,6}最大|最大化.{0,4}距离|max(?:imum)?.{0,3}margin', '两个都能分对的超平面，怎样比较它们离两类样本的距离？'),
            _Check('边界由支持向量决定，包括落在间隔边界上的样本。',
                   r'支持向量|support vectors?|离.{0,6}(?:平面|边界)最近', '哪些点移动时最可能改变分界面？'),
            _Check('使用核函数（如 RBF）在特征空间分离样本。',
                   r'核函数|核技巧|rbf|高斯核|多项式核|kernel|映射.{0,6}高维', '两类样本呈同心圆时，可以怎样变换特征空间？'),
        ), _Check('增大 C 会加大对间隔违规的惩罚，更不容忍训练误差。',
                  r'(?:惩罚|代价).{0,5}(?:增|变大|更大|更重)|(?:加大|增加|更大).{0,6}惩罚|容忍.{0,5}(?:降低|变小)',
                  '软间隔 SVM 中把 C 调大，对违反间隔的样本会怎样？')),
    'ml.evaluation': _Case(
        '正例只占 1%，分类器准确率达到 99% 就够了吗？如何分别衡量实际正例找回了多少、预测正例有多少是真的？', (
            _Check('先看类别不平衡：全部预测为负类也有 99% 准确率。',
                   r'不[均平]衡|不均匀|全.{0,6}(?:负类|阴性|为负|判负|预测负|预测为\s*0)|多数类', '一个从不报正例的模型也能得到多高的准确率？'),
            _Check('召回率以实际正例为分母：TP / (TP + FN)。',
                   r'召回率|查全率|recall|tp\s*/\s*\(\s*tp\s*\+\s*fn', '漏报的代价很高时，应该优先看哪个指标？'),
            _Check('精确率以预测正例为分母：TP / (TP + FP)。',
                   r'精确率|精准率|查准率|precision|tp\s*/\s*\(\s*tp\s*\+\s*fp', '误报会打扰用户时，应看哪个指标？'),
        ), _Check('用 F1，即精确率和召回率的调和平均来综合衡量。',
                  r'f[1₁]|调和平均', '精确率和召回率同等重要时，可用哪个指标综合比较？')),
    'ml.overfit': _Case(
        '训练集表现很好，验证集却很差。可能是什么问题？如何结合交叉验证做标准化、评估和改进？', (
            _Check('识别过拟合：模型记住了训练样本却不能良好泛化。',
                   r'过拟合|overfit|泛化.{0,5}(?:差|弱|不足)', '训练和验证误差差距很大通常说明什么？'),
            _Check('在每一折内只用训练部分拟合标准化参数，再转换验证部分。',
                   r'pipeline|(?:训练集|训练折|训练部分|训练子集|训练数据).{0,14}(?:fit|拟合|均值|标准化)|'
                   r'(?:fit|拟合).{0,8}(?:训练集|训练折)|折内.{0,8}(?:标准化|预处理)', '每折的均值和标准差应从哪些样本计算，才能避免数据泄漏？'),
            _Check('尝试正则化、降低模型复杂度或早停，再比较验证结果。',
                   r'正则|regularization|简化模型|降低.{0,6}复杂度|早停|剪枝|增加.{0,6}(?:样本|数据)', '用哪种手段限制模型过度记忆训练样本？'),
        ), _Check('保留独立测试集，调参完成后只做最终评估。',
                  r'独立测试|测试集.{0,10}(?:一次|最后|最终)|(?:最后|最终).{0,8}测试集', '反复用验证集调参后，怎么得到更可信的最终表现？')),
    'ml.regression': _Case(
        '用梯度下降拟合一元线性回归。如何定义损失、决定参数更新方向？学习率过大会发生什么？', (
            _Check('最小化预测与真实值的均方误差 MSE。',
                   r'均方误差|均方损失|mse|平方(?:和|误差|损失)|误差平方', '怎样把所有样本的预测偏差合成一个非负损失？'),
            _Check('沿负梯度方向更新，参数减去学习率乘以梯度。',
                   r'负梯度|梯度.{0,5}(?:反方向|反向|相反)|(?:减去|[-−]).{0,16}(?:梯度|grad|∇|偏导)', '如果损失对斜率的偏导为正，斜率应向哪个方向更新？'),
            _Check('步长过大会越过最优点，可能振荡甚至发散。',
                   r'[震振]荡|发散|不收敛|越过.{0,5}(?:最优|最小)', '每一步都跨得太大时，损失曲线可能怎样变化？'),
        ), _Check('先标准化特征，减少量纲差异造成的收敛问题。',
                  r'标准化|归一化|缩放|scaler', '扩展到多个特征且量纲相差很大时，可先做什么预处理？')),
    'data.cleaning': _Case(
        'Pandas 表里同一用户有多行，更新时间还混有空字符串和无效日期。如何为每个用户只保留最新一条有效记录？', (
            _Check('用 pd.to_datetime(..., errors="coerce") 将无效时间转为 NaT。',
                   (r'to_datetime|转.{0,6}(?:日期|时间)', r'coerce|nat|无效.{0,8}(?:空|缺失)'), '时间列混有非法日期时，如何转换类型而不中断整个流程？'),
            _Check('用 dropna 或 notna 排除时间缺失的行。',
                   r'dropna|notna|notnull|(?:去掉|剔除|删除|过滤|丢弃|排除).{0,8}(?:空|缺失|无效|nat)', '一个用户只有无效时间时，怎么防止这些行被选中？'),
            _Check('按时间升序排列后按用户去重保留末行，或按用户分组取时间最大值的行。',
                   r'(?:升序|从早到晚).{0,40}(?:最后|末[行条]|last)|(?:降序|从晚到早).{0,40}(?:第一|首[行条]|first)|'
                   r'sort_values.{0,100}(?:ascending\s*=\s*false.{0,60}drop_duplicates|keep\s*=\s*[\'\"]last|tail\(1\))|'
                   r'groupby.{0,80}idxmax|分组.{0,12}最大',
                   '同一用户有多条有效记录时，排序方向如何与保留位置配合？'),
        ), _Check('再指定唯一记录 ID 等次排序键，显式处理时间相同的情况。',
                  r'记录\s*id|主键|次排序|第二排序|唯一.{0,5}(?:键|编号|id)', '两条更新时间完全相同的记录怎样稳定地选一条？')),
    'data.visualization': _Case(
        '同一份学习数据要展示每月访问趋势和各课程访问量排名。分别用什么图？比较柱高时如何避免夸大差异？', (
            _Check('按月份顺序画折线图观察时间趋势。',
                   r'折线|曲线图|line\s*(?:chart|plot)|plt\.plot', '月份连续变化时，用什么图容易看出拐点？'),
            _Check('用按访问量排列的条形图或柱状图比较课程。',
                   r'条形|柱(?:状|形)图|bar\s*(?:chart|plot)|plt\.bar', '课程是离散类别，怎样展示排名便于比较长度？'),
            _Check('柱状图数值轴从零开始，保持长度与数值成比例。',
                   r'(?:从|起点|基线|起始|下限|起于|轴).{0,6}[0零]|[0零].{0,4}(?:起点|基线|开始|起步)|不截断', '柱状图数值轴下限取多少才不会误导？'),
        ), _Check('课程名很长时，改用水平条形图为标签留出空间。',
                  r'水平|横向|横条|barh', '课程名称很长挤在一起，怎样调整图形朝向使标签易读？')),
}


def _check_time(deadline):
    if monotonic() >= deadline:
        raise TimeoutError('面试处理超时')


def _text(value):
    return ' '.join(normalize('NFKC', value).casefold().split())


def _assess(points, turns, deadline):
    """按知识点记录每项的有效命中轮次。追问能补充或纠正，复述不重复计分。"""
    evidence = {}
    for number, turn in enumerate(turns, 1):
        _check_time(deadline)
        pid = turn.get('knowledge_point_id')
        if pid not in points:
            continue
        answer = _text(turn.get('answer') or '')
        if not answer:
            continue
        case = _CASES[pid]
        if pid not in evidence:
            evidence[pid] = dict.fromkeys(case.checks)
        hits = evidence[pid]
        if turn.get('question_id') == f'{pid}:extension':
            hits.setdefault(case.extension, None)
        # 题干、岗位描述都不是候选人的回答证据。
        question = _text(turn.get('question') or '')
        if question:
            answer = answer.replace(question, '')
        for check, hit in hits.items():
            if check.contradiction and re.search(check.contradiction, answer):
                hits[check] = None
            elif hit is None and check.matches(answer):
                hits[check] = number
    _check_time(deadline)
    return evidence


def _points(knowledge_points):
    return [p['id'] for p in knowledge_points if p['id'] in _CASES]


class InterviewEngine:
    """无会话状态；同一个实例可同时装配到 ModuleBundle 的 interview 和 evaluator。"""

    def next_turn(self, *, job: dict, knowledge_points: list[dict], history: list[dict],
                  turn_index: int, max_turns: int, difficulty: str, timeout: float) -> dict:
        deadline = monotonic() + timeout
        _check_time(deadline)
        done = {'done': True, 'question': None}
        if max(turn_index, len(history)) >= max_turns:
            return done

        points = _points(knowledge_points)
        evidence = _assess(points, history, deadline)
        used_ids = {t.get('question_id') for t in history}
        used_texts = {t.get('question') for t in history}
        last = history[-1].get('knowledge_point_id') if history else None
        # 首答有缺口立即追问一次，再给未考查的知识点机会，最后补问其余缺口或拓展。
        candidates = []
        for pid in points:
            case = _CASES[pid]
            if pid not in evidence:
                candidates.append((1, pid, 'main', case.question))
                continue
            hits = evidence[pid]
            if all(hits.values()):
                candidates.append((3, pid, 'extension', case.extension.probe))
                continue
            first = pid == last and sum(t.get('knowledge_point_id') == pid for t in history) == 1
            for i, check in enumerate(case.checks, 1):
                if hits[check] is None:
                    candidates.append((0 if first else 2, pid, f'probe:{i}', check.probe))

        for _, pid, kind, prompt in sorted(candidates, key=lambda c: c[0]):
            qid = f'{pid}:{kind}'
            text = prompt if kind == 'main' else f'追问（{TOPICS[pid][0]}）：{prompt}'
            if qid not in used_ids and text not in used_texts:
                return {'done': False, 'question': {'id': qid, 'text': text, 'knowledge_point_id': pid}}
        return done

    def evaluate(self, *, job: dict, knowledge_points: list[dict], turns: list[dict], timeout: float) -> dict:
        deadline = monotonic() + timeout
        evidence = _assess(_points(knowledge_points), turns, deadline)
        if not evidence:
            summary = '没有可评价的已提交回答，本场不计分。'
            return {'summary': summary, 'markdown': '# 面试评价\n\n' + summary,
                    'weak_point_ids': [], 'score': None, 'details': []}

        details, weak, sections = [], [], []
        for pid, hits in evidence.items():
            matched = [check for check in hits if hits[check] is not None]
            missing = [check for check in hits if hits[check] is None]
            score = round(100 * len(matched) / len(hits))
            if score < 75 or any(check.critical for check in missing):
                weak.append(pid)
            title = TOPICS[pid][0]
            lines = [f'## {title} · {score}/100（命中 {len(matched)}/{len(hits)} 项）']
            for check in matched:
                lines.append(f'- 第 {hits[check]} 轮命中：{check.goal}')
            if not matched:
                lines.append('- 暂未识别到本题要点。')
            lines.append('\n**改进建议**')
            if missing:
                for check in missing:
                    label = '待补充（关键项）' if check.critical else '待补充'
                    lines.append(f'- {label}：{check.goal}')
            elif _CASES[pid].extension not in hits:
                lines.append('- 尝试拓展：' + _CASES[pid].extension.probe)
            else:
                lines.append('- 已覆盖拓展题。试着用一个反例验证做法的适用边界。')
            sections.append('\n'.join(lines))
            details.append({'knowledge_point_id': pid, 'score': score,
                            'rubric': [{'criterion': c.goal, 'critical': c.critical, 'turn': n}
                                       for c, n in hits.items()]})

        total = round(sum(d['score'] for d in details) / len(details))
        summary = f'要点覆盖得分 {total}/100，已评价 {len(details)} 个知识点。'
        if weak:
            summary += '建议复习：' + '、'.join(TOPICS[pid][0] for pid in weak) + '。'
        scale = ('**评分量表**：按回答中的表达匹配要点，不验证代码执行结果。每项等权，追问可补充，同项只计一次。'
                 '各知识点等权平均；低于 75 分或遗漏关键项列入复习。')
        return {'summary': summary, 'markdown': '\n\n'.join(['# 面试评价', summary, scale, *sections]),
                'weak_point_ids': weak, 'score': total, 'details': details}
