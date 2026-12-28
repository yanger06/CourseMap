"""离线岗位画像与滚动计划。JD 的词、课程映射和个人作答是三种不同的证据。"""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
import re

from . import analysis as v1
from .topics import TOPICS


_ROLES = {'data': '数据分析', 'backend': '后端开发', 'ml': '机器学习', 'unknown': '方向待确认'}
_LEVELS = {'required': '必需', 'preferred': '加分', 'excluded': '排除', 'mentioned': '仅提及'}
_TITLES = {
    'data': r'数据分析|商业分析|数据运营|业务分析|增长分析|数据挖掘分析|\bdata analyst\b|\bbusiness analyst\b',
    'backend': r'后端|服务端|后台开发|\bback[ -]?end\b|\bserver[ -]side\b',
    'ml': r'机器学习|算法(?:实习|岗|工程师|研究|开发|研发)|深度学习|\bmachine learning\b|\bML\b',
}
_TITLE = {k: re.compile(v, re.I | re.ASCII) for k, v in _TITLES.items()}
_OTHER_ROLE = re.compile(r'前端(?:开发|实习|岗|工程师)|产品经理|新媒体运营|平面设计|测试工程师|财务实习|'
                         r'\b(?:front[ -]?end|product manager|graphic designer)\b', re.I | re.ASCII)

# 仅合并同义词，不把同属一个 TOPICS 点的工具视为同义词（例如 Django 和 Flask）。
_NAMES = {
    'machine learning': '机器学习', 'data analysis': '数据分析', 'data cleaning': '数据清洗',
    'data preprocessing': '数据预处理', 'dataframe': 'DataFrame', 'data frame': 'DataFrame',
    'classification': '分类模型', 'model evaluation': '模型评估', 'overfitting': '过拟合',
    'cross-validation': '交叉验证', 'cross validation': '交叉验证', 'data leakage': '数据泄漏',
    'linear regression': '线性回归', 'gradient descent': '梯度下降', 'confusion matrix': '混淆矩阵',
    'missing value': '缺失值', 'visualization': '可视化', 'visualisation': '可视化', 'dashboard': '看板',
    'database': '数据库', 'transaction': '事务', 'index': '索引', 'indexing': '索引',
    'query optimization': '查询优化', 'query optimisation': '查询优化', 'exception handling': '异常处理',
    'async': '异步', 'asynchronous': '异步', 'timeout': '超时', 'retry': '重试',
    'join': 'JOIN', 'group by': 'GROUP BY', 'RESTful': 'REST', '接口设计': '接口', '接口开发': '接口',
}
# 在目录以外补充题目可能用到的场景词。场景词只按题目实际内容匹配。
_EXTRA = {
    '转化': ('转化率', 'conversion rate'), '留存': ('留存率', 'retention'),
    '指标口径': ('指标定义',), '业务指标': (), '指标体系': (), '指标波动': ('指标异动',), '归因分析': (),
    '渠道分析': (), '漏斗': (), '看板': (), '报表': (), '时间窗口': ('时间窗',),
    '对账': (), '数据质量': (), '加权平均': (), '趋势分析': (),
    '外连接': ('左连接', '左联接', 'LEFT JOIN', 'LEFT OUTER JOIN'), '窗口函数': ('window function',),
    '接口': ('接口调试',), '幂等': ('幂等性', 'idempotency'), '并发': (), '状态码': (),
    '参数校验': (), '记录归属': (), '退避': (), '原子性': (),
    '模型训练': ('训练模型',), '模型评估': ('评估模型', '模型评价', '模型评测', '模型效果评估'),
    '数据泄漏': ('数据泄露',), '特征工程': (), '准确率': (), '精确率': ('查准率', 'precision'),
    '召回率': ('查全率', 'recall'), '机器学习': ('ML',), 'F1': ('F1-score',), '均方误差': ('MSE',),
    '阈值': (), '误报': (), '时间序列': (), '学习率': (), '标准化': (), '泛化': (),
}
# 这些技术即使与课程相邻也不自动映射。例如 PyTorch 不能拿 SVM 来补位。
_OUTSIDE = set(('Excel VBA PowerPoint SPSS SAS R MATLAB Stata NumPy Photoshop Figma AutoCAD 剪映 视频剪辑 直播 '
                'Java JavaScript TypeScript HTML CSS Vue React Node.js C C++ C# Go Rust Kotlin Swift PHP Scala '
                'Spring SpringBoot Linux Shell Git Docker Kubernetes Redis Kafka MongoDB Elasticsearch Nginx '
                'Spark PySpark Hadoop Hive Flink HBase ClickHouse ETL 数据仓库 大数据 分布式 微服务 消息队列 '
                'PyTorch TensorFlow Keras XGBoost LightGBM 深度学习 大模型 LLM NLP 计算机视觉 强化学习 '
                'A/B测试 统计学 AUC ROC 随机森林 集成学习 缓存').split())
_EXTRA.update({'Kubernetes': ('K8s',), 'Go': ('Golang',), 'SpringBoot': ('Spring Boot',),
               'A/B测试': ('A/B 测试', 'AB测试', 'AB 测试', 'A/B实验', 'A/B 实验', 'AB实验', 'A/B test'), '数据仓库': ('数仓',)})


def _key(word):
    return v1._SEPARATORS.sub(' ', word.strip().casefold())


def _lexicon():
    names = {word: _NAMES.get(skill, skill) for word, (_, skill) in v1._ALIASES.items()}
    points = {names[word]: point for word, (point, _) in v1._ALIASES.items()}
    for word in sorted(_OUTSIDE | _EXTRA.keys()):
        for alias in (word, *_EXTRA.get(word, ())):
            names[_key(alias)] = word
    patterns = []
    for name in sorted(names, key=len, reverse=True):
        left = r'(?<![a-z0-9_])' if name[0].isascii() else ''
        right = r'(?![a-z0-9_])' if name[-1].isascii() else ''
        patterns.append(left + re.escape(name).replace(r'\ ', v1._SEPARATORS.pattern) + right)
    return names, points, re.compile('|'.join(patterns), re.I | re.ASCII)


_ALIASES, _POINT, _TERM = _lexicon()


def _terms(text):
    for match in _TERM.finditer(text):
        term = _ALIASES[_key(match[0])]
        if term in {'Go', 'R', 'C'} and match[0].islower() and text.isascii():
            continue
        if v1._technical(match, text):
            yield term
        elif term in {'事务', 'JOIN', '索引', 'REST'}:
            # 分句后可能没有 SQL/HTTP 上下文；只补回独立技能项，不命中“日常事务”“join our team”。
            before, after = text[:match.start()], text[match.end():]
            if (re.search(r'(?:^|[、和与及]|熟悉|掌握|了解|精通|要求|无[须需]|不需(?:要)?|不考[查察]?|不用)\s*$', before)
                    and re.match(r'\s*(?:$|[、和与及；;。.]|不|无[须需]|优先|加分|必[须需备]|经验|相关)', after)):
                yield term


_HEADER = re.compile(
    rf'(?:^|(?<=[\s，,；;。]))(?:#+\s*)?[【\[]?({v1._DUTY_HEADER}|岗位描述|职位职责|'
    r'任职资格|任职条件|任职要求|技能要求|岗位要求|职位要求|基本要求|能力要求|技术要求|要求|必[须需]项?|必备(?:技能|条件)?|'
    r'加分(?:项|条件)?|优先(?:条件|项)?|非必需|不要求|无需|技术栈|团队介绍|公司介绍|'
    r'requirements?|required(?: skills)?|qualifications|must[- ]haves?|preferred(?: qualifications| skills)?|'
    r'nice[- ]to[- ]haves?|bonus|not required)\s*(?:[】\]]\s*[:：]?|[:：])', re.I)
_NEG = re.compile(r'无[须需]|而非|不(?:再|[作做](?:硬性)?|强制)?(?:要求?|涉及|需|使用|考[察查]?|限定|用|必)|不强制|无.{0,12}要求|'
                  r'不(?:是|为|属(?:于)?)必[须需备]|(?:不会|没用过|没有).{1,20}也可|'
                  r'不作为(?:硬性)?(?:条件|要求)|不在.{0,8}范围|非本岗|排除|'
                  r'\b(?:not (?:required|necessary|needed)|no .{0,45}(?:required|needed)|without|do not require)\b',
                  re.I | re.ASCII)
_REQ = re.compile(r'必[须需备]|硬性|应当|(?:^|需|应|要)会|需(?:要|有|能)|了解|精[通于]|基础扎实|能够|能(?:用|写|解释|独立)|'
                  r'有.{1,32}(?:经验|基础|能力)|\b(?:familiar(?:ity)? with|experience (?:in|with)|knowledge of)\b',
                  re.I | re.ASCII)
_CONTEXT = re.compile(r'仅(?:提及|供参考|作参考|作示例)|举例|(?:团队|公司)(?:内部|目前|现在)?(?:使用|用|采用|技术栈)|技术栈|协作方|配合.{0,10}团队')
_SPLIT = re.compile(r'[,，：:|｜]|但(?:是)?|不过|(?=而非)|\b(?:but|while|whereas)\b|'
                    r'[（(](?=\s*(?:无[须需]|不要求|不需要|会|熟悉|掌握)\s*[^\s）)])|'
                    r'(?:以及|和|与|及)\s*(?=无[须需]|不要求|不需要|熟悉|掌握|优先|必须|加分)|'
                    r'(?<=岗)(?!位)|(?<=岗位)|(?<=实习生)|(?<=工程师)',
                    re.I | re.ASCII)
_LIST = re.compile(r'、|\band\b', re.I | re.ASCII)


def _section(heading):
    if re.fullmatch(v1._DUTY_HEADER + '|岗位描述|职位职责', heading, re.I):
        return 'duty'
    if _NEG.search(heading):
        return 'excluded'
    if v1._PREFERRED.search(heading):
        return 'preferred'
    return 'mentioned' if heading in {'技术栈', '团队介绍', '公司介绍'} else 'required'


def _cue(text):
    if _NEG.search(text):
        return 'excluded'
    if _CONTEXT.search(text):
        return 'mentioned'
    if v1._PREFERRED.search(text):
        return 'preferred'
    if v1._REQUIRED.search(text) or _REQ.search(text):
        return 'required'
    if v1._DUTY.search(text):
        return 'duty'
    return None


def _spans(text, split, start, end):
    for m in split.finditer(text, start, end):
        yield start, m.start()
        start = m.end()
    yield start, end


def _parts(sentence, section):
    # 顿号优先于逗号成组；有多个独立限定词时才拆开“SQL 必需、Python 优先”。
    parts = []
    for start, end in _spans(sentence, _SPLIT, 0, len(sentence)):
        text = sentence[start:end].strip()
        if not text.strip(' 。;；.!?'):
            continue
        items = [(a, b, _cue(sentence[a:b].strip())) for a, b in _spans(sentence, _LIST, start, end)]
        if sum(bool(cue) for _, _, cue in items) > 1:
            parts.extend(items)
            continue
        cue = _cue(text)
        if not cue:
            residue = _TERM.sub('', text)
            bare = re.fullmatch(r'(?:[\s；;。./&+和与及或、]|and|or|经验|技能|语言|等)*', residue, re.I)
            if not bare or any(p.search(text) for p in _TITLE.values()):
                cue = section or 'mentioned'
        parts.append((start, end, cue))
    # “熟悉 SQL、Python，Pandas 加分”与“SQL、Python 优先”分别向后、向前共享。
    groups = []
    for start, end, cue in parts:
        if groups and ((not cue and groups[-1][2] != 'mentioned') or not groups[-1][2]):
            first, _, previous = groups.pop()
            groups.append((first, end, previous or cue))
        else:
            groups.append((start, end, cue))
    for start, end, cue in groups:
        text = sentence[start:end].strip()
        if text.endswith(('）', ')')) and not re.search(r'[（(]', text):
            text = text[:-1].rstrip()
        level = cue or section or 'mentioned'
        if section in ('excluded', 'preferred') and level == 'required' and not re.search('必须|必需|强制', text):
            level = section
        yield text, level


def _clauses(jd):
    """分栏标题跨行生效，行内限定词只传给紧邻的并列清单，不传到下一个独立要求。"""
    section = None
    for lineno, line in enumerate(jd.splitlines(), 1):
        line = re.sub(r'^\s*(?:[-*•]|\d+[、.)])?\s*', '', line)
        standalone = _HEADER.fullmatch(line + ':')
        if standalone:
            section = _section(standalone[1])
            continue
        for i, block in enumerate(_HEADER.split(line)):
            if i % 2:
                section = _section(block)
                continue
            for sentence in v1._BREAK.split(block):
                for text, level in _parts(sentence, section):
                    if not v1._BIAS.search(text):
                        yield lineno, text, level


_ROLE_WORDS = {
    'data': {'转化', '留存', '指标口径', '业务指标', '指标体系', '指标波动', '归因分析', '渠道分析', '漏斗', '看板',
             '报表', '数据分析', '趋势分析'},
    'backend': {'接口', '幂等', '状态码', '并发', '事务', '索引', '慢查询', '参数校验'},
    'ml': {'模型训练', '特征工程', '准确率', '学习率', '泛化'},
}


def _direction(clauses):
    # 明示的职位强于工作场景，工作场景强于附加技能；SQL、Python 单独不足以区分岗位。
    votes = defaultdict(dict)
    for n, text, level, words in clauses:
        if level == 'excluded' or _CONTEXT.search(text):
            continue
        if level == 'mentioned' and _OTHER_ROLE.search(text):
            votes['unknown'][5] = (n, text)
        for role, title in _TITLE.items():
            if title.search(text):
                is_title = level == 'mentioned' or re.search('实习|工程师|岗|职位|分析师|intern|engineer|analyst', text, re.I)
                rank = 5 if is_title else 3
                votes[role].setdefault(1 if level == 'preferred' else rank, (n, text))
            family = {'data': 'data.', 'backend': 'http.', 'ml': 'ml.'}[role]
            if any(t in _ROLE_WORDS[role] or _POINT.get(t, '').startswith(family) for t in words):
                rank = {'preferred': 1, 'duty': 4}.get(level, 2)
                votes[role].setdefault(rank, (n, text))
    best = max((max(ranks) for ranks in votes.values()), default=0)
    winners = [r for r in votes if best in votes[r]]
    if len(winners) != 1 or 'unknown' in winners:
        return 'unknown', None
    role = winners[0]
    return role, votes[role][best]


_DIAGNOSIS = {'data': ('Pandas', '数据清洗'), 'backend': ('接口', '异常处理'), 'ml': ('模型评估', '数据泄漏')}
_PREREQS = {
    '转化': ('指标口径', '去重', '外连接', '时间窗口'), '留存': ('指标口径', '去重', '时间窗口'),
    '指标波动': ('指标口径',), '业务指标': ('指标口径',), '指标体系': ('指标口径',),
    'Pandas': ('数据清洗',), '接口': ('HTTP', '异常处理'),
    'API': ('HTTP',), '重试': ('超时', '幂等'), '模型训练': ('模型评估', '数据泄漏'),
    '机器学习': ('模型评估', '数据泄漏'), '交叉验证': ('数据泄漏',),
}


def _join(words):
    return '、'.join(words) or '无'


def _blocked(p):
    blocked = {_canonical(t) for k in ('excluded', 'uncovered') for t in p.get(k, [])}
    if 'SQL' in blocked:
        blocked.add('外连接')
    if 'Python' in blocked:
        blocked.update(('Pandas', '异常处理'))
    if 'HTTP' in blocked:
        blocked.update(('接口', 'API'))
    if '机器学习' in blocked:
        blocked.update(_DIAGNOSIS['ml'])
    return blocked


def _quote(source, terms=()):
    n, text = source
    if len(text) > 110 and terms:
        # 长句不能只引开头，导致被标注的词恰好落在省略部分。
        remaining = set(terms)
        snippets = []
        for m in _TERM.finditer(text):
            if _ALIASES[_key(m[0])] in remaining:
                snippet = text[max(0, m.start() - 32):m.end() + 32]
                snippets.append(f'「{snippet}」')
                remaining.difference_update(_terms(snippet))
        return f'第{n}行' + '…'.join(snippets)
    return f'第{n}行「{text[:110]}」' + ('…' if len(text) > 110 else '')


def profile(jd: str) -> dict:
    """识别显式关键词。未覆盖是独立维度，目录外的门槛仍要保留其原始层级。"""
    clauses = [(n, text, level, list(dict.fromkeys(_terms(text)))) for n, text, level in _clauses(jd)]
    role, basis = _direction(clauses)
    result = dict(role=role, required=[], preferred=[], excluded=[], inferred=[], uncovered=[])
    lines = [f'岗位方向：{_ROLES[role]}' + (f' · {_quote(basis)}' if basis else '，请补充具体的岗位名称或职责。')]
    facts = defaultdict(dict)
    duties = {}
    targets = {}
    for n, text, level, words in clauses:
        if level == 'duty':
            duties.setdefault(text, (n, text))
        for term in words:
            facts[term].setdefault('mentioned' if level == 'duty' else level, (n, text))
            if level == 'duty':
                targets.setdefault(term, None)
    lines.append('工作职责（原文）：' + ('；'.join(map(_quote, duties.values())) or '未单列'))
    quotes = {key: defaultdict(list) for key in _LEVELS}
    for term, seen in facts.items():
        level = next(k for k in ('excluded', 'required', 'preferred', 'mentioned') if k in seen)
        if level != 'mentioned':
            result[level].append(term)
        if 'excluded' in seen and ('required' in seen or 'preferred' in seen):
            lines.append(f'{term} 要求冲突，暂按排除处理，请核对：' + '；'.join(map(_quote, seen.values())))
        if term in _OUTSIDE and level != 'excluded' and (level != 'mentioned' or term in targets):
            result['uncovered'].append(term)
        quotes[level][seen[level]].append(term)
    for key, label in _LEVELS.items():
        entries = [f'{_join(terms)} ← {_quote(source, terms)}' for source, terms in quotes[key].items()]
        lines.append(f'{label}：' + ('；'.join(entries) or '无'))

    blocked = _blocked(result)
    direct = set(result['required'] + result['preferred'])
    suggestions = defaultdict(list)
    if role != 'unknown':
        for term in [*targets, *result['required'], *result['preferred']]:
            if term in blocked:
                continue
            skills = _DIAGNOSIS[role] if term == 'Python' else _PREREQS.get(term, ())
            if term in targets:
                skills = (term, *skills)
            for skill in skills:
                if skill not in direct | blocked and skill not in result['inferred']:
                    suggestions[term].append(skill)
                    result['inferred'].append(skill)
        if not (targets or direct or blocked) and set(facts) <= {'数据分析', '机器学习', 'Python'}:
            result['inferred'].extend(_DIAGNOSIS[role])
            suggestions[_ROLES[role]].extend(result['inferred'])
    links = [('职责诊断：' + _join(terms) if origin in terms else f'{origin} → {_join(terms)}')
             for origin, terms in suggestions.items()]
    lines.append('系统推断（先诊断，非招聘方硬要求）：' + ('；'.join(links) or '无'))
    if role == 'unknown' and not result['uncovered']:
        lines.append('暂未覆盖：岗位方向不明确，不自动匹配练习。')
    else:
        lines.append('暂未覆盖（目录外）：' + _join(result['uncovered']))
    result['evidence'] = '\n'.join(lines)
    return result


def compare(a: dict, b: dict) -> str:
    """对比可编辑的结构化层级，不重新解析旧的证据文字。"""
    def explicit(p):
        return {s: _LEVELS[level] for level in ('preferred', 'required') for s in p.get(level, [])
                if s not in p.get('excluded', [])}

    left, right = explicit(a), explicit(b)
    shared = [s for s in left if s in right]
    lines = [f"A · {_ROLES[a['role']]}　对比　B · {_ROLES[b['role']]}",
             '共同必需：' + _join(s for s in shared if left[s] == right[s] == '必需'),
             '共同加分：' + _join(s for s in shared if left[s] == right[s] == '加分'),
             '层级不同：' + _join(f'{s}（A {left[s]} / B {right[s]}）' for s in shared if left[s] != right[s])]
    for label, p, own, other in [('A', a, left, right), ('B', b, right, left)]:
        lines.append(f'仅 {label} 明确要求：' + _join(f'{s}（{v}）' for s, v in own.items() if s not in other))
        lines.append(f"{label} 排除：{_join(p.get('excluded', []))}；暂未覆盖：{_join(p.get('uncovered', []))}")
        lines.append(f"{label} 诊断建议（推断）：{_join(p.get('inferred', []))}")
    return '\n'.join(lines)


# 由考点到上位概念是单向的：索引题属于数据库，但数据库题未必讲索引。
_FAMILY = {'python': ('Python',), 'data': ('数据分析',), 'sql': ('SQL', '数据库'),
           'http': ('HTTP',), 'ml': ('机器学习',)}
_FOCUS = {
    'python.exceptions': ('异常处理',), 'python.collections': ('数据结构',),
    'sql.index': ('索引',), 'sql.transaction': ('事务',), 'sql.join': ('多表',),
    'sql.normalization': ('数据库规范化',), 'http.rest': ('接口', 'API'), 'http.async': ('异步',),
    'data.cleaning': ('数据清洗',), 'data.visualization': ('可视化',), 'ml.svm': ('SVM',),
    'ml.evaluation': ('模型评估',), 'ml.overfit': ('过拟合',), 'ml.regression': ('线性回归',),
}


def _canonical(word):
    return _ALIASES.get(_key(word), word.strip().casefold())


def _case_terms(case):
    words = {_canonical(tag) for tag in case['tags']}
    words.update(_terms('；'.join([case['title'], *case['tags']])))
    return words


def _case_words(point, terms):
    words = set(terms)
    words.update(_FAMILY[point.partition('.')[0]])
    words.update(_FOCUS.get(point, ()))
    if 'Pandas' in words:
        words.add('Python')
    if '外连接' in words:
        words.add('JOIN')
    if 'API' in words or '接口' in words:
        words.update(('API', '接口'))
    return words


def eligible(profile: dict, case: dict) -> bool:
    """手选、组卷、复测共用的硬约束。未被排除不等于应当主动推荐。"""
    role = profile.get('role')
    if (role not in _DIAGNOSIS or case.get('role') != role or case.get('withdrawn')
            or case.get('point') not in TOPICS):
        return False
    banned = {_canonical(t) for t in profile.get('excluded', [])}
    if not banned:
        return True
    # 不读封存变式，不通过个人复核、混合标签或历史队列绕过否定项。
    terms = _case_terms(case)
    terms.update(_terms('；'.join(case['questions'])))
    return case['point'] not in banned and banned.isdisjoint(_case_words(case['point'], terms))


def _history_reason(last, seen_transfer):
    status = last['status']
    if status == 'pass':
        detail = {'retry': '提示后通过，仍需独立验证', 'first': '首答通过，待独立验证',
                  'transfer': '迁移已通过', 'review': '上次巩固已通过', 'practice': '上次练习通过'}[last['stage']]
    else:
        detail = {'incorrect': '上次答错，先纠错', 'partial': '上次只答对一部分，补齐薄弱点',
                  'uncertain': '上次待确认，先澄清依据，不按错答处理'}[status]
    if last['due']:
        action = '巩固复习，不重复计迁移' if seen_transfer else '换题独答'
        return f"到期复测（{last['due']}）：{detail}；{action}"
    return '个人复习：' + detail


_REVIEW_TIER = {'必需': 0, '加分': 3, '了解': 5}


@dataclass(frozen=True)
class _Task:
    point: str
    start: int
    priority: int
    tier: int
    weakness: int
    skills: set[str]
    relevance: tuple
    reason: str

    def rank(self, covered, points):
        # 到期日和薄弱项优先；未诊断时先覆盖不同技能，再补同考点的第二个情境。
        return (self.priority, self.start, self.tier, self.weakness, not (self.skills - covered),
                self.point in points, self.relevance)


def _targets(profile):
    blocked = _blocked(profile)
    required, preferred, inferred = ([t for t in map(_canonical, profile.get(k, [])) if t not in blocked]
                                     for k in ('required', 'preferred', 'inferred'))
    # 用户可能手动改岗；泛称的诊断方向以当下目标为准。
    if 'Python' in required + preferred:
        inferred = [t for t in inferred if not any(t in v for v in _DIAGNOSIS.values())]
        inferred += [t for t in _DIAGNOSIS[profile['role']] if t not in blocked and t not in required + preferred]
    return required, preferred, inferred


def _task(case, profile, targets, last, seen_transfer, today):
    # 只以最新一次的 due 为准；完成间隔复习后的空 due 不复活旧错题。
    if last and last['status'] == 'pass' and not last['due']:
        return None
    point = case['point']
    terms = _case_terms(case)
    words = _case_words(point, terms)
    must, bonus, hints = ([t for t in group if t in words] for group in targets)
    review = None if last else profile.get('reviews', {}).get(point)
    paired = case['id'] in profile.get('paired_cases', ())
    if not (must or bonus or hints or last or review in _REVIEW_TIER or paired):
        return None

    # 必需 > 职责与先修诊断 > 加分。Python 泛称优先用该岗位的典型情境诊断。
    generic = 'Python' in targets[0] and not words.isdisjoint(_DIAGNOSIS[profile['role']])
    tier = 1 if must or generic else 2 if hints and not bonus else 4
    start, priority, weakness = 1, 2, 0
    if last:
        if last['due']:
            start = 1 + (date.fromisoformat(last['due']) - today).days
        priority = 0 if last['due'] else 1
        weakness = ('incorrect', 'partial', 'uncertain', 'pass').index(last['status'])
        reason = _history_reason(last, seen_transfer)
    else:
        reason = '未诊断，先做短诊断'
        external = profile.get('external_states', {}).get(point, {})
        if external.get('state') == '薄弱':
            priority, weakness = 0, 0
            reason = '普通面试/统一档案发现薄弱项，先核对原页并做情境诊断'
        elif external.get('state') == '待复测':
            priority = 1
            reason = '普通面试/统一档案提示待复测；首次情境练习不算跨日独立通过'
        if review in _REVIEW_TIER:
            tier = _REVIEW_TIER[review]
            reason += '；按个人复核排序：' + review
    if paired:
        reason += '；用于检验今日学习目标'
    if must:
        reason += '；JD 必需：' + _join(must)
    elif bonus:
        reason += '；JD 加分：' + _join(bonus)
    if hints:
        reason += f"；{_ROLES[profile['role']]}方向推断：" + _join(hints[:3])
    # 同级优先题卡直接标注的具体技术，而非仅由课程上位概念或 Python 泛称匹配。
    specific = (terms.intersection(must) - {'Python', '数据分析', '机器学习'})
    relevance = (-len(specific), -len(hints), -int(generic), -len(must), -len(bonus))
    return _Task(point, start, priority, tier, weakness, set(must or hints or bonus), relevance, reason)


def schedule(profile: dict, cases: list[dict], history: list[dict], days: int, minutes: int) -> list[dict]:
    """从今天滚动排程；不预测作答结果，不预支下次复测。每个题卡本轮至多出现一次。"""
    if profile.get('role') not in _DIAGNOSIS or days < 1 or minutes < 5:
        return []
    today = date.today()
    latest = {item['case_id']: item for item in history}
    transferred = {item['case_id'] for item in history if item['stage'] in ('transfer', 'review')}
    transferred.update(profile.get('reserved_transfers', ()))
    targets = _targets(profile)
    pending = {}
    for case in cases:
        cid = case['id']
        if cid not in pending and eligible(profile, case):
            task = _task(case, profile, targets, latest.get(cid), cid in transferred, today)
            if task and cid in profile.get('deferred', ()):
                task = replace(task, start=max(task.start, 2))
            if task and task.start <= days:
                pending[cid] = task

    plan, covered, points = [], set(), set()
    cost = min(10, minutes)  # 5～9 分钟只安排一轮短答；不把剩余零头挤成一题。
    for day in range(1, days + 1):
        if not pending:
            break
        # 当天重新排程扣除已交卷的估算耗时，不因刷新产生额外任务。
        reserved = profile.get('learning_minutes', 0) if day == 1 else 0
        budget = max(0, minutes - profile.get('spent', 0) - reserved) if day == 1 else minutes
        day_cost = min(cost, max(3, budget)) if reserved else cost
        pairs = profile.get('paired_cases', ()) if day == 1 else ()
        for _ in range(budget // day_cost):
            ready = (cid for cid, task in pending.items() if task.start <= day)
            def rank(key):
                base = pending[key].rank(covered, points)
                return (*base[:4], key not in pairs, *base[4:])

            cid = min(ready, key=rank, default=None)
            if cid is None:
                break
            task = pending.pop(cid)
            plan.append(dict(case_id=cid, day=day, minutes=day_cost, reason=task.reason))
            covered.update(task.skills)
            points.add(task.point)
    return plan
