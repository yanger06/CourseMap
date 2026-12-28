"""课程扩展只参与明确匹配，不改变分类器或面试题库的标签。"""
from dataclasses import dataclass
import json
from types import MappingProxyType
import re
import unicodedata

from ..config import ROOT
from .topics import TOPICS


@dataclass(frozen=True)
class Topic:
    id: str
    title: str
    domain: str
    aliases: tuple
    course_ids: tuple
    has_rubric: bool
    scoped_aliases: tuple = ()


def normalize_term(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    text = re.sub(r'(?<=[一-鿿])\s+(?=[一-鿿])', '', text)
    return re.sub(r'[\s_‐‑‒–—-]+', ' ', text).strip()


def pattern(word):
    value = normalize_term(word)
    left = r'(?<![a-z0-9])' if value[0].isascii() else ''
    right = r'(?![a-z0-9])' if value[-1].isascii() else ''
    return left + re.escape(value) + right


def load_topics(path=ROOT / 'resources/course_topics.json'):
    registry = {}
    for key, (title, words) in TOPICS.items():
        domain = key.split('.')[0]
        registry[key] = Topic(key, title, domain, tuple(words), (domain,), True)
    for row in json.loads(path.read_text(encoding='utf-8')):
        key = row['id']
        if not isinstance(key, str) or not key.strip() or key in registry:
            raise ValueError(f'无效或重复的知识点 ID：{key}')
        scoped = row.get('scoped_aliases', [])
        for group in (row['aliases'], scoped, row['course_ids']):
            if not isinstance(group, list) or any(not isinstance(w, str) or not normalize_term(w) for w in group):
                raise ValueError(f'{key} 含无效别名或课程')
        words = row['aliases'] + scoped
        if (not row['aliases'] or not row['course_ids'] or not row['title'].strip() or not row['domain'].strip()
                or len(set(map(normalize_term, words))) != len(words) or row['has_rubric'] is not False):
            raise ValueError(f'{key} 的别名、领域、课程或量表配置无效')
        registry[key] = Topic(key, row['title'], row['domain'], tuple(row['aliases']),
                              tuple(row['course_ids']), False, tuple(scoped))
    return MappingProxyType(registry)


REGISTRY = load_topics()
EXTRA = tuple(t for t in REGISTRY.values() if t.id not in TOPICS)


def database_context(text, course_id=None):
    return course_id in ('database', 'sql') or bool(re.search(
        r'数据库|函数依赖|范式|实体关系|(?<![a-z0-9])(?:database|sql|3nf|bcnf|relational)(?![a-z0-9])',
        normalize_term(text)))


def can_interview(point):
    # 旧版/外部适配器的点没有 has_rubric，保留适配器自己的出题契约。
    topic = REGISTRY.get(point['id'])
    return topic.has_rubric if topic else point.get('has_rubric', True)
