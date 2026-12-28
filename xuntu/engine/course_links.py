"""稳定知识点 ID 与实际入库课程解耦；只用原页中的明确术语建立阅读关联。"""
from copy import deepcopy
from functools import lru_cache
import re

from .retrieval import _materials
from .topic_registry import EXTRA, REGISTRY, normalize_term, pattern
from .teaching import grade


# 候选限制避免把操作系统的索引、数据库的函数依赖等误作其他领域知识。
RULES = {
    'python.collections': (('ml', 'embedded', 'cloud', 'os'), r'\b(?:dict|tuple|list|dictionary)\b|字典|元组|列表'),
    'python.exceptions': (('ml', 'embedded', 'cloud', 'os'), r'\b(?:try|except|ValueError)\b|异常处理'),
    'python.functions': (('ml', 'embedded', 'cloud', 'os'), r'\b(?:yield|generator|iterator|def)\b|迭代器|生成器'),
    'sql.ownership': (('database',), r'\bSQL\b|\bSELECT\s|关系代数|relational\s+algebra'),
    'sql.join': (('database',), r'\bJOIN\b|GROUP\s+BY|关联查询|聚合查询'),
    'sql.index': (('database',), r'\bind(?:ex|ices|exes)\b|B\+\s*tree|索引|查询优化'),
    'sql.transaction': (('database', 'cloud'), r'\btransactions?\b|\bACID\b|isolation\s+level|数据库事务'),
    'sql.normalization': (('database',), r'\bnormali[sz]ation\b|normal\s+form|\bBCNF\b|\b[123]NF\b|函数依赖|范式'),
    'http.rest': (('cloud',), r'\bhttps?\b(?!\s*[:/])|\bRESTful\b|\bREST\s+API\b|REST\s*接口'),
    'http.async': (('cloud', 'os'), r'\basynchronous\b|\btimeout\b|\bretr(?:y|ies)\b|异步|超时|重试'),
    'ml.svm': (('ml',), r'\bSVM\b|support\s+vector\s+machines?|支持向量机'),
    'ml.evaluation': (('ml',), r'confusion\s+matrix|\bprecision\b|\brecall\b|\bF1\b|混淆矩阵|精确率|召回率'),
    'ml.overfit': (('ml',), r'overfitting|cross[\s-]*validation|regulari[sz]ation|过拟合|交叉验证|正则化'),
    'ml.regression': (('ml',), r'linear\s+regression|gradient\s+descent|线性回归|梯度下降'),
    'data.cleaning': (('ml',), r'\bpandas\b|missing\s+(?:values?|data)|data\s+(?:cleaning|preprocessing)|缺失值|数据清洗|数据预处理'),
    'data.visualization': (('ml', 'cloud'), r'\bmatplotlib\b|data\s+visuali[sz]ation|数据可视化|图表选择'),
}
for topic in EXTRA:
    RULES[topic.id] = (topic.course_ids, '|'.join(pattern(w) for w in topic.aliases))
PATTERNS = {key: re.compile(pattern, re.I) for key, (_, pattern) in RULES.items()}


def imported_catalog(catalog, documents):
    names = {(d['course_id'], d['file_name']) for d in documents}
    result = []
    for course in catalog:
        pages = [p for p in _materials(course) if (course['id'], p['file_name']) in names]
        if pages:
            result.append({**course, 'imported_names': sorted({p['file_name'] for p in pages}), 'content': '\n\n'.join(
                f"## 来源：{p['file_name']} · 第 {p['page_number']} 页\n\n{p['content']}" for p in pages)})
    return result


@lru_cache(maxsize=3)
def _evidence(catalog, imported=True):
    result = {key: [] for key in RULES}
    for cid, title, content in catalog:
        relevant = [key for key, (candidates, _) in RULES.items()
                    if cid in (candidates if imported else REGISTRY[key].course_ids)]
        if not relevant:
            continue
        for page in _materials({'id': cid, 'title': title, 'content': content}):
            raw = page['content']
            text = normalize_term(raw)
            name = page['file_name']
            for key in relevant:
                if key.startswith('python.') and not re.search(r'\bPython\b', text, re.I):
                    continue
                if key == 'http.async' and not re.search(r'network|request|response|server|client|I/O|网络|请求|超时|异步', text, re.I):
                    continue
                regex = PATTERNS[key]
                matches = list(regex.finditer(text))
                if not matches:
                    continue
                grade_name, reason = grade(raw, key)
                if not imported and REGISTRY[key].title in raw and '原理' in raw and '例子' in raw:
                    grade_name, reason = '直接讲解', '内置示例包含该知识点的原理和例子'
                # 人工核验的定义、引脚说明和反例依据正文特征标注，不依赖文件页序。
                if key == 'embedded.spi' and 'miso: master in / slave out' in text:
                    grade_name, reason = '直接讲解', '逐项解释 SPI 引脚与数据方向'
                if key == 'db.functional_dependency' and 'functional dependency describes relationship' in text:
                    grade_name, reason = '直接讲解', '给出了函数依赖的定义'
                original = regex.search(raw)
                start = max(0, original.start() - 45) if original else 0
                end = min(len(raw), (original.end() if original else 45) + 100)
                score = (grade_name == '直接讲解', '逐项解释' in reason or '给出了' in reason,
                         bool(regex.search(normalize_term(name))), matches[0].start() < 50,
                         min(5, len(matches)))
                result[key].append((score, {'course_id': cid, 'file_name': name,
                    'page_number': page['page_number'], 'chunk_id': f"{page['id']}:chunk:{start}", 'start': start, 'end': end,
                    'quote': raw[start:end], 'grade': grade_name, 'reason': reason}))
    for key, items in result.items():
        items.sort(key=lambda pair: (pair[1]['course_id'], pair[1]['file_name'], pair[1]['page_number'] or 0))
        items.sort(key=lambda pair: pair[0], reverse=True)
        result[key] = [item for _, item in items[:4]]
    return result


def relink(job, catalog, documents, *, include_published=False):
    # 只更新展示副本，不改写历史原句或答卷。
    job = deepcopy(job)
    docs = {(d['course_id'], d['file_name']): d for d in documents}
    current = imported_catalog(catalog, documents) if documents else catalog
    index = _evidence(tuple((c['id'], c['title'], c['content']) for c in current), bool(documents))
    fallback = {}
    if documents and include_published:
        remaining = []
        for c in catalog:
            blocks = [p['content'] if not p['file_name'] else
                      f"## 来源：{p['file_name']} · 第 {p['page_number']} 页\n\n{p['content']}"
                      for p in _materials(c) if (c['id'], p['file_name']) not in docs]
            if blocks:
                remaining.append((c['id'], c['title'], '\n\n'.join(blocks)))
        fallback = _evidence(tuple(remaining), False)
    published = {c['id'] for c in catalog}
    for point in job.get('knowledge_points', []):
        key = point['id']
        if key not in REGISTRY:
            continue
        evidence = deepcopy(index.get(key, []) + fallback.get(key, []))
        evidence.sort(key=lambda item: item['grade'] != '直接讲解')
        for item in evidence:
            cid, name = item['course_id'], item['file_name']
            doc = docs.get((cid, name))
            if doc and 'id' in doc:
                item.update(source_key='imported:' + doc['id'], source_kind='imported', digest=doc['digest'])
        direct = [p for p in evidence if p['grade'] == '直接讲解']
        point['course_ids'] = list(dict.fromkeys(p['course_id'] for p in direct))
        if not documents and REGISTRY[key].has_rubric and not evidence:
            # 保留原内置课程目录映射，课程已撤回时不再出现在学习入口。
            point['course_ids'] = [cid for cid in REGISTRY[key].course_ids if cid in published]
        point['course_evidence'] = evidence
        point['course_link_note'] = evidence[0]['grade'] if evidence else '暂无资料'
    job['course_ids'] = list(dict.fromkeys(cid for p in job.get('knowledge_points', []) for cid in p['course_ids']))
    job['course_link_version'] = 'teaching-v2'
    return job
