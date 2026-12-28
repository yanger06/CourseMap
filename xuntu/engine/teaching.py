"""对原文做短语排序与教学依据分级，索引只用于定位，不改写引文。"""
from functools import lru_cache
import re

from .topic_registry import normalize_term, pattern


@lru_cache(maxsize=512)
def matcher(term):
    return re.compile(pattern(term))


def grade(text, key=''):
    value = normalize_term(text)
    if re.search(r'learning (outcomes|objectives)|syllabus|outline|agenda|what have we learned|目录|学习目标', value[:110]):
        return '相关提及', '学习目标、目录或回顾，需继续查正文'
    if key == 'http.rest' and not re.search(r'\brest(?:ful)?\b|资源路径|接口设计', value):
        return '相关提及', '只涉及 HTTP 或网络请求，未说明 REST 接口'
    if key == 'data.cleaning' and not re.search(r'缺失|去重|清洗|missing (?:values?|data)|dropna|fillna|drop_duplicates|data cleaning', value):
        return '相关提及', '只提到工具或环境，未讲解清洗操作'
    if len(value) < 55 and not re.search(r'定义|是指|例如|步骤', value):
        return '相关提及', '仅有标题或少量文字，请核对原页图示'
    if re.search(r'\b(?:example|exercise|step[s]?|consider|suppose|select .+ from|solution)\b|例题|例如|步骤|示例', value):
        return '直接讲解', '正文包含例题、操作步骤或示例'
    if re.search(r'\b(?:is (?:a|an|the|used)|are (?:a|the|used)|refers to|means|defined|describes|consists of|'
                 r'can be|allows?|enables?|provides?|designed to|used to|requires?)\b|定义|是指|原理|用于|指的是', value):
        return '直接讲解', '正文包含定义、原理或用法说明'
    return '相关提及', '命中术语，未确认有完整讲解'


def phrase_hits(pages, plan, check_time):
    terms = [(word, matcher(word)) for word in plan['terms']]
    originals = set(plan['terms'][:len(plan['concepts'])])
    ranked = []
    for item in pages:
        check_time()
        text = normalize_term(item['content'])
        hits = [(word, list(regex.finditer(text))) for word, regex in terms if regex.search(text)]
        if not hits:
            continue
        level, reason = grade(text)
        direct = level == '直接讲解'
        count = sum(len(ms) for _, ms in hits)
        chapter = normalize_term(item['file_name'])
        heading = min(ms[0].start() for _, ms in hits)
        # 兼顾讲解、例题和图示标题。图示只作为阅读入口，不能升级为讲解。
        illustration = len(text) < 55 and bool(re.search(r'example|decomposition|diagram|示例|图示', text))
        score = (3 * direct + 2 * (heading < 55) + min(count, 4) * .45
                 + 2 * any(regex.search(chapter) for _, regex in terms)
                 + .6 * any(w in originals for w, _ in hits))
        ranked.append((score, illustration, {**item, 'grade': level, 'reason': reason,
                       'matched_terms': [w for w, _ in hits], 'similarity': min(1., (score+1)/11)}))
    ranked.sort(key=lambda r: (-r[0], r[2]['course_id'], r[2]['file_name'], r[2]['page_number'] or 0))
    if len(ranked) > 2:
        example = next((i for i, r in enumerate(ranked) if r[1]), None)
        if example is not None and example > 2:
            ranked.insert(2, ranked.pop(example))
    return [item for _, _, item in ranked]
