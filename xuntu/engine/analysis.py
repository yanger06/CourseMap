"""从岗位原文提取目录中的技术要求；没有显式证据时才使用可选分类器。"""
import re
from unicodedata import normalize
from time import monotonic

from ..integration import BusinessError
from .topics import TOPICS
from .topic_registry import REGISTRY, database_context


LEVELS = {'required': '必需', 'preferred': '加分项', 'mentioned': '仅提及', 'inferred': '模型推测，非明确要求'}

# 补充目录中只有中文或缩写的英文写法。不要将同一知识点的所有别名都当成同义词。
_ENGLISH = {
    'python.collections': ('Python3', 'data structure', 'dictionary', 'tuple'),
    'python.exceptions': ('exception', 'error handling'),
    'python.functions': ('function',),
    'sql.ownership': ('Postgres', 'parameterized query'),
    'sql.index': ('index', 'indices', 'query optimisation'),
    'sql.transaction': ('isolation level', 'concurrency control'),
    'sql.normalization': ('database design', 'database normalisation', 'normal form'),
    'http.async': ('async', 'retry'),
    'ml.svm': ('support vector classifier', 'kernel function', 'maximum margin'),
    'ml.evaluation': ('classifier', 'model evaluation', 'confusion matrix', 'confusion matrices'),
    'ml.overfit': ('regularisation', 'data leakage'),
    'ml.regression': ('mean squared error',),
    'data.cleaning': ('data frame', 'missing value'),
    'data.visualization': ('visualisation', 'PowerBI'),
}
_PLURALS = set('dict list tuple structure exception iterator generator function database join transaction '
               'level form api timeout svm svc machine classifier regression validation dataframe frame value '
               'dashboard visualization visualisation'.split())
_SEPARATORS = re.compile(r'[ \t_‐‑–-]+')


def _lexicon():
    aliases = {}
    for key, topic in REGISTRY.items():
        words = topic.aliases + topic.scoped_aliases
        for word in (*words, *_ENGLISH.get(key, ())):
            name = _SEPARATORS.sub(' ', word.casefold())
            skill = {'support vector machine': 'SVM', 'support vector classifier': 'SVM',
                     '支持向量机': 'SVM', 'svc': 'SVM', 'python3': 'Python', 'powerbi': 'Power BI',
                     'sklearn': 'scikit-learn', 'postgres': 'PostgreSQL'}.get(name, word)
            aliases[name] = key, skill
            if name.split()[-1] in _PLURALS:
                aliases[name + 's'] = key, skill
            elif name.endswith('y') and name in ('dictionary', 'retry', 'parameterized query'):
                aliases[name[:-1] + 'ies'] = key, skill
            elif name == 'index':
                aliases['indexes'] = key, skill
    # 最长短语优先：“核函数”不能再命中 Python 的“函数”。英文边界允许紧邻汉字。
    patterns = []
    for name in sorted(aliases, key=len, reverse=True):
        left = r'(?<![a-z0-9_])' if name[0].isascii() else ''
        right = r'(?![a-z0-9_])' if name[-1].isascii() else ''
        patterns.append(left + re.escape(name).replace(r'\ ', _SEPARATORS.pattern) + right)
    return aliases, re.compile('|'.join(patterns), re.I | re.ASCII)


_ALIASES, _MATCH = _lexicon()
_DUTY_HEADER = r'(?:岗位职责|工作职责|主要职责|职位描述|职责|工作内容|(?:key )?responsibilities|duties|what you.ll do)'
_SECTION = re.compile(
    rf'^\s*(?:#+\s*)?({_DUTY_HEADER}|任职要求|岗位要求|必需项?|必备(?:技能)?|加分项?|优先条件|'
    r'requirements?|required(?: skills)?|must[- ]haves?|preferred(?: qualifications| skills)?|'
    r'nice[- ]to[- ]haves?|bonus|qualifications)\s*(?:[:：]|$)', re.I)
_PREFERRED = re.compile(r'优先|加分|可选|更佳|非必[须需]|\b(?:preferred|preferably|optional|bonus|desirable|'
                        r'(?:a )?plus|nice[- ]to[- ]have|an advantage)\b', re.I | re.ASCII)
_REQUIRED = re.compile(r'必须|必需|必备|要求|掌握|精通|熟悉|熟练|具备|擅长|\b(?:must|requires?|required|'
                       r'requirements?|essential|mandatory|proficient|proficiency)\b', re.I | re.ASCII)
_NEGATIVE = re.compile(r'无需|无须|不(?:要求|需要|涉及|使用)|\b(?:not required|not necessary|no .{0,45}required)\b',
                       re.I | re.ASCII)
_BIAS = re.compile(r'男|女|性别|年龄|岁|婚|生育|户籍|户口|籍贯|民族|种族|肤色|残疾|身高|相貌|长相|颜值|宗教|985|211|'
                   r'\b(?:male|female|men|women|gender|age[ds]?|years? old|under \d+|married|single|'
                   r'ethnicity|race|religion|nationality|disability)\b', re.I | re.ASCII)
_BREAK = re.compile(r'[\r\n]+|(?<=[。！？；;!?])|(?<=\.)(?=\s|$)')
_CLAUSE = re.compile(r'[,，]|\s+(?:and|but|while|whereas)\s+|但(?:是)?|而且?', re.I)
_DUTY = re.compile(r'负责|参与|承担|协助|主导|^为|^(?:开发|设计|搭建|实现|构建|维护|分析|编写|优化|训练|部署|使用|利用)|'
                   r'\b(?:you will|you.ll|responsible for)\b|^(?:build|create|develop|implement|train|design|'
                   r'deploy|maintain|analy[sz]e|use|write|evaluate|optimi[sz]e|manage)\b', re.I | re.ASCII)


def _parts(sentence):
    # 单个限定词可以修饰并列技能，但不能把另一个分句的工作职责变成加分项。
    parts = _CLAUSE.split(sentence)
    cues = sum(_level(part, 'mentioned') != 'mentioned' for part in parts)
    if _BIAS.search(sentence) or cues > 1 or (cues and any(_DUTY.search(p.strip()) for p in parts)):
        return parts
    return [sentence]


def _duties(description):
    duties = []
    in_duties = False
    for sentence in _BREAK.split(description):
        heading = _SECTION.match(sentence)
        if heading:
            in_duties = bool(re.fullmatch(_DUTY_HEADER, heading[1], re.I))
            sentence = sentence[heading.end():]
        # 保留可回查的连续片段，而不是删词后拼成一句新“原文”。
        for part in _parts(sentence):
            part = re.sub(r'^\s*(?:[-*•]|\d+[、.)])?\s*', '', part).strip()
            if not part or _BIAS.search(part) or _level(part, 'mentioned') != 'mentioned':
                continue
            if in_duties or _DUTY.search(part):
                duties.append(part)
    return list(dict.fromkeys(duties))


def _level(text, default):
    if _PREFERRED.search(text):
        return 'preferred'
    if _NEGATIVE.search(text):
        return None
    if _REQUIRED.search(text):
        return 'required'
    return default


def _clauses(text):
    section = 'mentioned'
    for sentence in _BREAK.split(text):
        sentence = sentence.strip()
        heading = _SECTION.match(sentence)
        if heading:
            section = _level(heading[1], 'mentioned')
        if not sentence:
            continue
        for part in _parts(sentence):
            part = part.strip()
            if _BIAS.search(part):
                # 不把人群偏好当成技能偏好，也不把这些条件写入引用。
                yield part, section, True
            else:
                yield part, _level(part, section), False


def _technical(match, clause):
    """排除招聘套话中的普通动词，如 join our team、try、select candidates。"""
    word = match[0].lower()
    if word in {'join', 'select', 'index', 'transaction', 'transactions', '事务'}:
        return match[0].isupper() or re.search(r'sql|database|数据库|查询|隔离|回滚|acid|inner|outer|left|right|group by', clause, re.I)
    if word in {'try', 'except', 'list', 'function', 'generator', '集合', '列表'}:
        return re.search(r'python|try\s*[/…:]?\s*except|dict|tuple|迭代器|数据结构|函数|字典|元组', clause, re.I)
    if word == 'rest':
        return match[0].isupper() or re.search(r'api|http|web|接口', clause, re.I)
    return True


def _point(key, level, quote):
    topic = REGISTRY[key]
    return {'id': key, 'title': topic.title, 'course_ids': list(topic.course_ids),
            'domain': topic.domain, 'has_rubric': topic.has_rubric,
            'requirement_level': level, 'evidence_quote': quote}


class JobAnalyzer:
    def __init__(self, classifier=None):
        self.classifier = classifier

    def analyze_jd(self, *, title: str, description: str, timeout: float) -> dict:
        deadline = monotonic() + timeout

        def check_time():
            if monotonic() >= deadline:
                raise TimeoutError('岗位分析超时')

        check_time()
        if not description.strip():
            raise BusinessError('INVALID_JD', '请补充岗位职责或技能要求。')
        points = {}
        skills = {}
        excluded = set()
        priority = list(LEVELS)
        for is_title, text in ((False, description), (True, title)):
            if is_title and not points:
                break
            for clause, level, sensitive in _clauses(text):
                check_time()
                normalized = normalize('NFKC', clause)
                for match in _MATCH.finditer(normalized):
                    if not _technical(match, normalized):
                        continue
                    key, skill = _ALIASES[_SEPARATORS.sub(' ', match[0].casefold())]
                    if skill in REGISTRY[key].scoped_aliases and not database_context(title + ' ' + clause):
                        continue
                    if not level:
                        excluded.add(key)
                        continue
                    if is_title and key in excluded:
                        continue
                    skills[skill] = None
                    if key not in points or priority.index(level) < priority.index(points[key]['requirement_level']):
                        quote = clause
                        if sensitive or len(clause) > 200:
                            quote = clause[match.start():match.end()] if len(normalized) == len(clause) else ''
                        points[key] = _point(key, level, quote)
        check_time()
        if not points and not excluded and self.classifier is not None:
            key = self.classifier.predict(description)
            check_time()
            if isinstance(key, str) and key in TOPICS:
                points[key] = _point(key, 'inferred', '')
        if not points:
            raise BusinessError('NO_KNOWLEDGE_POINTS', '未匹配到课程知识点，请补充具体的技术职责或技能要求。')

        ordered = sorted(points.values(), key=lambda p: priority.index(p['requirement_level']))
        summary = '\n'.join(f"{LEVELS[p['requirement_level']]}：{p['title']}"
                            + (f"（原文：{p['evidence_quote']}）" if p['evidence_quote'] else '') for p in ordered)
        duties = _duties(description)
        check_time()
        return {'summary': summary, 'skills': list(skills), 'knowledge_points': ordered, 'duties': duties,
                'bias_notice': ('JD 含非技术筛选条件；不用于知识点识别和学习排序，请人工审阅招聘条件。'
                                if _BIAS.search(description) else '')}
