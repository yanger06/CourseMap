"""本地讲义与抽取式问答。归一化只用于匹配，引用始终取自课件正文。"""
from dataclasses import dataclass
import re
from time import monotonic
from unicodedata import normalize

from ..integration import BusinessError
from ..lecture_format import example_markdown
from .learning_examples import EXAMPLES
from .analysis import LEVELS
from .retrieval import details_supported, rewrite
from .topics import TOPICS
from .course_lexicon import canonical_terms


_PRACTICE = {
    'python.collections': '用同一组含重复值的记录分别做顺序读取、按键查找和去重，写出每一步的结果。',
    'python.exceptions': '给输入转换函数传入合法值、空串和非数字，记录每次的返回值或异常类型。',
    'python.functions': '写一个逐项产生数据的函数，连续取两项，再记录耗尽时的行为。',
    'sql.ownership': '准备两个用户各一条记录，分别用本人和他人的编号查询，检查返回行的归属。',
    'sql.join': '画两张各三行的小表，留一个无法匹配的键，手算关联结果和各组计数。',
    'sql.index': '选一条带筛选条件的查询，对比建索引前后的执行计划，记录读取的行数。',
    'sql.transaction': '把一次转账拆成两步，模拟第二步失败，检查回滚后两个账户的余额。',
    'sql.normalization': '从一张重复记录客户信息的订单表出发，标出依赖关系，拆表后尝试还原一条订单。',
    'http.rest': '为一次资源查询写出请求方法、路径和两种预期响应，分别覆盖存在与不存在的资源。',
    'http.async': '画一条请求时间线，标上超时、等待和重试，计算第二次请求还剩多少时间。',
    'ml.svm': '画出两类样本和两条候选分界线，标出距每条线最近的样本，比较两侧的间隔。',
    'ml.evaluation': '列出十条预测和真实标签，手填混淆矩阵，再核对精确率和召回率的分母。',
    'ml.overfit': '画出三折训练与验证的划分，逐折标注哪些样本参与了预处理参数的拟合。',
    'ml.regression': '给出三个数据点和一条候选直线，逐点计算预测误差，再试着改变斜率。',
    'data.cleaning': '建一张含空值和重复行的小表，逐步清洗，核对每步前后的行数和空值数。',
    'data.visualization': '用同一份数据分别呈现趋势和类别差异，标清单位，说明选图理由。',
}


def _check_time(deadline):
    if monotonic() >= deadline:
        raise TimeoutError('学习内容生成超时')


def _citation(material):
    title = material.get('title', '').strip()
    source = material['source'].strip()
    return f'{title} · {source}' if title and title not in source else source


def _pages(materials, deadline):
    for material in materials:
        _check_time(deadline)
        if material.get('source', '').strip() and material.get('content', '').strip():
            yield material


# 仅归并同一概念的跨语言写法。核函数、间隔等不能因同属 ml.svm 就互相替代。
_EQUIVALENTS = {
    r'支持向量机|\b(?:svms?|svc|support vector (?:machines?|classifiers?))\b': 'svm',
    r'核函数|\bkernels?(?: functions?)?\b': 'kernel',
    r'\b(?:maximal|maximum) margin\b': '最大间隔',
    r'\bsupport vectors?\b': '支持向量',
    r'\bhyperplanes?\b': '超平面',
    r'\bnon ?linear\b': '非线性',
    r'\bcross validation\b': '交叉验证',
    r'\boverfitting\b': '过拟合',
    r'\bprecision\b': '精确率', r'\brecall\b': '召回率',
    r'\bapis\b': 'api', r'\bdatabases?\b': '数据库',
    r'举(?:一?个)?例(?:子)?|例子|例如|比如|示例|举例|\bexamples?\b': 'example',
}
_EQUIVALENTS = [(re.compile(pattern, re.ASCII), token) for pattern, token in _EQUIVALENTS.items()]
_QUESTION = re.compile(
    r'请问|请|麻烦|能否|能不能|可不可以|可以|再|继续|接着|详细|具体|简单|一点|一下|给我|给出|讲讲|说说|'
    r'介绍|讲解|解释|说明|根据|课件|材料|资料|文中|上面|刚才|前面|提到|这个|那个|它们?|那|其中|这里|'
    r'什么时候用|为什么|怎么样?|如何|什么(?:意思)?|哪些|怎样|怎么|为何|有何|有什么|作用|用途|目的|含义|定义|'
    r'概念|原理|用来|用于|处理|解决|问题|主要|影响|意味着|告诉我|避免|防止|预防|减少|缓解|应该|区别|关系|'
    r'优化|限制|展示|加速|没有|返回后|在|里的|的|是|呢|吗|啊|呀|了|与|和|及|能|会|'
    r'\b(?:what|which|why|how|does|do|is|are|can|could|you|please|explain|describe|tell|me|about|'
    r'the|a|an|of|in|for|to|and|or|it|its|that|this|more|purpose|role|use|used|work|works|give|avoid|prevent)\b',
    re.ASCII)
_WORDS = re.compile(r'[a-z0-9]+(?:\+\+|#)?|[\u3400-\u9fff]+')


def _terms(text, *, question=False):
    text = normalize('NFKC', canonical_terms(text)).casefold()
    text = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text)
    text = re.sub(r'[\s_‐‑–-]+', ' ', text)
    for pattern, token in _EQUIVALENTS:
        text = pattern.sub(f' {token} ', text)
    if question:
        text = _QUESTION.sub(' ', text)
    terms = set()
    for word in _WORDS.findall(text):
        if word.isascii():
            terms.add(word)
        else:
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
    return terms


@dataclass
class _Excerpt:
    section: str
    text: str
    terms: set[str]


# 识别课件小节；普通导入材料则按自然句提取。不在小数、包名内部断句。
_SECTION = re.compile(r'^[ \t#]*(概念|原理|注意点|例子|示例|思考题|练习)[ \t：:]*$', re.M)
_BOUNDARY = re.compile(r'(?<=[。！？])|(?<=[.!?])(?=\s|$)|\n\s*\n|(?m:^[ \t]*#+[ \t]+[^\n]*$)')


def _excerpts(content, deadline):
    blocks = _SECTION.split(content)
    structured = len(blocks) > 1 and content.lstrip().startswith('循图')
    for i in range(0, len(blocks), 2):
        _check_time(deadline)
        section = blocks[i - 1] if i else ''
        if section in ('思考题', '练习') or (structured and not section):
            continue
        body = blocks[i].strip()
        if structured:
            # 随包课件：小节标题下一行是副标题，后面才是完整原文（含 PDF 折行）。
            body = body.partition('\n')[2].strip() or body
        chunks = [body] if section and len(body) <= 360 else _BOUNDARY.split(body)
        for chunk in chunks:
            _check_time(deadline)
            text = chunk.strip()
            if not text or text.startswith('#') or (not section and text.endswith(('?', '？'))):
                continue
            terms = _terms(text)
            if len(terms) > 1:
                kind = '例子' if section in ('例子', '示例') or (not section and 'example' in terms) else section
                yield _Excerpt(kind, text, terms)


def _quote(excerpts, source):
    return '\n\n'.join(f'> {p.text}' for p in excerpts) + f'\n\n来源：{source}'


_ACTION = re.compile(r'如何|怎么|怎样|为什么|避免|防止|预防|解决|优化|处理|原理|步骤|方法|\b(?:how|why|avoid|prevent)\b', re.I)
_MORE = re.compile(r'它|这个|上面|刚才|继续|接着|再|\b(?:it|that|more)\b', re.I)
# 提问中的人物、时间等不能靠术语相似度推断；需在同页找到相应的直接证据。
_DETAIL = (
    (re.compile(r'谁|作者|发明|创始|提出者|\b(?:who|author|invent\w*)\b', re.I),
     re.compile(r'作者|发明|创始|提出者|由.{1,30}提出|\b(?:author|invented by|proposed by)\b', re.I)),
    (re.compile(r'哪年|哪一年|年份|何时|什么时候(?!用)|\b(?:when|year)\b', re.I), re.compile(r'(?:19|20)\d{2}')),
)


_COMPARE = re.compile(r'对比|区别|相比|比较|差异|有(?:什么|何|啥)?(?:关联|联系)|关系|分别|与|和|还是|以及|'
                      r'跟(?=.+(?:比|关联|关系|联系))|\b(?:vs|versus|and)\b', re.I)


def _select(passages, query, question, previous, context):
    """在同页选互补的小节。标题、历史和其他页均不能代替正文命中。"""
    example = 'example' in query
    wanted = query - {'example'}
    available = set().union(*(p.terms for p in passages))
    hits, missing = wanted & available, wanted - available
    if missing and (any(t.isascii() for t in missing) or len(hits) < max(2, len(missing))):
        return None
    # 比较对象或所问属性必须各自有依据，不能只靠前半句的主题词过关。
    if missing:
        for part in re.split(r'的|及|' + _COMPARE.pattern, question, flags=re.I):
            terms = _terms(part, question=True) - {'example'}
            if terms and not terms & available:
                return None
    candidates = [p for p in passages if (not example or p.section == '例子')
                  and details_supported(question.casefold(), p.text.casefold())]
    if not candidates:
        return None
    for intent, evidence in _DETAIL:
        if intent.search(question):
            candidates = [p for p in candidates if evidence.search(p.text)]
            if not candidates:
                return None
    action = bool(_ACTION.search(question))
    chosen = []
    remaining = hits.copy()
    while candidates and len(chosen) < 3:
        best = max(candidates, key=lambda p: (
            len(remaining & p.terms), p.section == ('原理' if action else '概念'),
            len(p.terms & context), p.section != '例子', p is not previous))
        if chosen and not remaining & best.terms:
            break
        chosen.append(best)
        remaining -= best.terms
        candidates = [p for p in candidates if p is not best]
        if example or not remaining:
            break
    # 方法类问题的对象往往定义在“概念”，实际操作在后续“原理”段。
    if action and not example and not any(p.section == '原理' for p in chosen):
        method = next((p for p in candidates if p.section == '原理'), None)
        if method:
            chosen.append(method)
    return chosen, hits, missing


# 不能把“找到主题”当成“能回答属性”。场景中的业务名词可以不同，但技术对象、
# 口径对比、人物与时间等不能据相似度补全。只给最有依据的一段，不合成新事实。
_TECH_TERMS = {term.casefold() for _, aliases in TOPICS.values() for term in aliases
               if not term.isascii() and term not in {'数据库', '数据分析', '机器学习'}}


def _related_quote(pages, query, question, deadline):
    if 'example' in query or any(pattern.search(question) for pattern, _ in _DETAIL):
        return None
    anchors = set(rewrite(question))
    contextual = set(rewrite(question, contextual=True))
    technical = {t for t in _TECH_TERMS if t in question}
    code = {t for t in query if t.isascii()}
    parts = [(_terms(part, question=True), rewrite(part)) for part in _COMPARE.split(question)]
    best, result = (), None
    for source, passages in pages:
        for passage in passages:
            _check_time(deadline)
            text = passage.text.casefold()
            if passage.section == '例子' or not details_supported(question.casefold(), text):
                continue
            if not code <= passage.terms:
                continue
            normalized = ' '.join(text.split())
            if len(parts) > 1 and any(terms and not terms & passage.terms and
                                      not any(a in normalized for a in rewritten)
                                      for terms, rewritten in parts):
                continue
            expanded = {a for a in anchors if a in normalized}
            explicit = {t for t in technical if t in normalized}
            hits = query & passage.terms
            # 两个独立侧面共同指向原段术语，或术语之外另有操作词。英文多词
            # 也可能只是一个名字（如 GROUP BY），不拆成多个证据计数。
            other = hits - code - _terms(' '.join(explicit | expanded))
            if not (expanded & contextual or len(expanded) >= 2 or
                    (other and (expanded or explicit or code))):
                continue
            # 同一主题贯穿多段时，优先保留场景动作更接近的原段，单字只作消歧。
            overlap = {ch for word in query if not word.isascii() for ch in word if ch in text}
            score = (len(hits) + len(expanded), len(overlap), passage.section == '概念')
            if score > best:
                best, result = score, _quote([passage], source)
    return result


_LOCAL_TEACHING = {
    'http.async': (
        '### 从课件出发：等待与并发\n\n'
        '同步 I/O 常让调用方等到结果再往下走。异步 I/O 把等结果的时间留给其他任务；'
        '结果就绪后，再恢复原来的任务。异步处理并不会让网络更快，也不会自动重试。\n\n'
        '### 从请求超时推到重试预算\n\n'
        '客户端超时只代表它没在规定时间内收到结果，请求可能已经在服务端提交。'
        '假设调用的总预算是 800 毫秒，第一次尝试用了 300 毫秒，退避等待 100 毫秒，'
        '第二次最多剩 400 毫秒。若首次已经消耗完整预算，就不再发第二次请求。\n\n'
        '### 岗位场景：响应丢失后还能重试吗？\n\n'
        '如果请求是在创建订单，直接重发可能重复下单。让两次尝试携带同一个幂等键，'
        '在服务端把幂等记录和订单写入放到同一事务；同键重放时返回已有结果，'
        '同键不同参数应拒绝。读操作则按其语义和错误类型判断能否重试。'
        '面试时先问清操作是否有副作用，再解释时限、可重试错误，以及如何测“已提交但丢响应”和并发重复提交。'),
    'sql.join': (
        '### 从连接原理到业务报表\n\n'
        '先说明每张表一行代表什么，再判断连接是一对一还是一对多。订单连订单项后，'
        '订单金额会按明细条数重复；若目标是订单总额，应先把结果恢复到一行一单，再汇总。'
        '若目标还要保留零订单用户，从用户表左连接，右表过滤条件放在 ON 内或在连接前过滤。'
        '用一个没下单的人和一个下了两条明细的人跑小样本，核对行数、分母和总额。'),
    'ml.evaluation': (
        '### 从混淆矩阵到模型上线\n\n'
        '精确率回答“报出来的有多少是真的”，召回率回答“真的有多少报出来了”。'
        '如果把告警阈值下调，可能多发现真阳性，也可能带来更多误报。'
        '先问清谁承受漏报和误报的代价，再用带标签的独立数据比较各阈值下的结果；'
        '若团队一天只能人工核查 100 条，还要把核查容量纳入阈值选择。'),
}


class LearningGenerator:
    def generate(self, *, job: dict, knowledge_point: dict, materials: list[dict], timeout: float) -> dict:
        deadline = monotonic() + timeout
        _check_time(deadline)
        key, title = knowledge_point['id'], knowledge_point['title']
        parts = [f'# {title} · 学习讲义', f"目标岗位：{job['title']}"]
        level = knowledge_point.get('requirement_level')
        evidence = knowledge_point.get('evidence_quote', '')
        if level == 'inferred':
            parts.append(f'岗位关联：{LEVELS[level]}。')
        elif evidence and (evidence in job.get('description', '') or evidence in job['title']):
            parts.append(f"岗位原文（{LEVELS.get(level, '提及')}）：{evidence}")

        quotes = []
        focus = _terms(title + ' ' + ' '.join(TOPICS.get(key, (title, []))[1]))
        for page in _pages(materials, deadline):
            passages = list(_excerpts(page['content'], deadline))
            core = [p for p in passages if p.section in ('概念', '原理', '注意点')]
            if not core:
                ranked = sorted(passages, key=lambda p: len(p.terms & focus), reverse=True)[:3]
                core = [p for p in passages if p in ranked]
            if core:
                quotes.append(_quote(core[:3], _citation(page)))
        if not quotes:
            raise BusinessError('NO_MATERIALS', '没有可引用的课件原文和来源，请补充资料。')
        goal = knowledge_point.get('teaching_context', {}).get('goal')
        if goal:
            parts.append(f'今日目标：{goal}')
        if key in _LOCAL_TEACHING:
            parts.extend(['## 本地讲解', _LOCAL_TEACHING[key]])
        if key in EXAMPLES:
            parts.append(example_markdown(EXAMPLES[key]))
        parts.extend(['## 课件原文', *dict.fromkeys(quotes), '## 学习建议与练习'])
        task = _PRACTICE.get(key, '自拟一个输入，写下操作步骤和预期结果，再逐步验证。')
        parts.append(f'1. 对照课件原页，圈出“{title}”的关键术语，合上课件用一句话复述。\n'
                     f'2. {task}\n3. 回到标注的来源，逐条核对你的解释，标出没有原文支持的部分。')
        _check_time(deadline)
        return {'markdown': '\n\n'.join(parts)}

    def answer(self, *, job: dict, knowledge_point: dict, materials: list[dict], question: str,
               history: list[dict], timeout: float) -> dict:
        deadline = monotonic() + timeout
        _check_time(deadline)
        refusal = {'markdown': '当前课件资料中没有足够依据回答这个问题。请补充相关资料或换一个具体问题。',
                   'grounded': False}
        pages = [(_citation(m), list(_excerpts(m['content'], deadline))) for m in _pages(materials, deadline)]
        query = _terms(question, question=True)
        # 只沿用能逐字回查的上一轮引用；绝不把自由文本回答作为事实来源。
        previous = None
        context = set()
        for turn in reversed(history):
            # 多行 Markdown 引用带有逐行的 > 前缀，先还原正文再做逐字核对。
            quoted = re.sub(r'(?m)^> ', '', turn['answer'])
            previous = next((p for _, passages in pages for p in passages if p.text in quoted), None)
            if previous is None and not query and _MORE.search(question):
                # 短引文可能在段落中间结束，只用原页能复核的引用恢复上一问的检索意图。
                for block in re.findall(r'(?m)(?:^> [^\n]*(?:\n|$))+', turn['answer']):
                    quote = re.sub(r'(?m)^> ', '', block).strip()
                    if len(quote) >= 12 and any(quote in m['content'] for m in materials):
                        query = _terms(turn['question'], question=True)
                        break
            if previous:
                context = _terms(turn['question'], question=True) & previous.terms
                break
        if query == {'example'} and history and not previous:
            return refusal
        if not query:
            if not previous or not _MORE.search(question):
                return refusal
            query = context or previous.terms

        best_score = ()
        result = refusal
        for source, passages in pages:
            _check_time(deadline)
            same_page = any(p is previous for p in passages)
            if query == {'example'} and previous and not same_page:
                continue
            selection = _select(passages, query, question, previous, context)
            if selection is None:
                continue
            chosen, hits, missing = selection
            score = (len(hits), same_page, sum(len(p.terms & context) for p in chosen))
            if score > best_score:
                best_score = score
                intro = ('课件中有以下相关内容，但没有直接说明问题的全部细节：' if missing else '课件原文：')
                result = {'markdown': intro + '\n\n' + _quote(chosen, source), 'grounded': True}
        if not best_score:
            quote = _related_quote(pages, query, question, deadline)
            if quote:
                return {'markdown': '课件中有以下相关内容，但没有直接说明问题的全部细节：\n\n' + quote,
                        'grounded': True}
        return result
