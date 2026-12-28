"""本地中文课程术语对照，帮助检索英文讲义；不向正文补写事实。"""
import re
from .topic_registry import EXTRA, database_context, normalize_term, pattern

TERMS = {
    '虚拟内存': 'virtual memory', '进程调度': 'process scheduling', '线程': 'thread',
    '死锁': 'deadlock', '页置换': 'page replacement', '分页': 'paging', '文件系统': 'file system',
    '操作系统': 'operating system', '云计算': 'cloud computing', '虚拟化': 'virtualization',
    '服务等级协议': 'service level agreement', '分布式计算': 'distributed computing',
    '嵌入式系统': 'embedded systems', '中断': 'interrupt', '定时器': 'timer',
    '串行通信': 'serial communication', '串口': 'usart', '密码学': 'cryptography',
}


# 只合并同一个概念的译名。内置知识点的技能列表不是同义词表。
_GROUPS = {t.id: t.aliases for t in EXTRA}
_GROUPS.update({zh: (zh, en) for zh, en in TERMS.items()
                if zh not in {w for t in EXTRA for w in t.aliases}})
_LOOKUP = {normalize_term(w): key for key, words in _GROUPS.items() for w in words}
_SCOPED = {normalize_term(w): t.id for t in EXTRA for w in t.scoped_aliases}
_PHRASES = re.compile('|'.join(pattern(w) for w in sorted({**_LOOKUP, **_SCOPED}, key=len, reverse=True)))


def expand_query(text, course_id=None, *, enabled=True):
    normalized = normalize_term(text)
    concepts, aliases, hints, canonical, original = [], [], [], [], []
    for match in _PHRASES.finditer(normalized):
        word = match[0]
        if word in _SCOPED and not database_context(text, course_id):
            hints.append(f'{word.upper()} 含义不明确，请选择数据库课程或补充语境。')
            continue
        key = _LOOKUP.get(word) or _SCOPED[word]
        if key in concepts:
            continue
        concepts.append(key)
        words = _GROUPS[key]
        original.append(next((w for w in words if normalize_term(w) == word), word.upper()))
        canonical.append(words[0])
        if enabled:
            aliases.extend([w for w in words if normalize_term(w) != word][:4])
    return {'original': text, 'canonical': canonical, 'aliases': aliases, 'hints': hints,
            'concepts': concepts, 'terms': original + aliases}


def canonical_terms(text):
    def translate(match):
        key = _LOOKUP.get(match[0])
        if not key:
            return match[0]
        words = _GROUPS[key]
        english = next((w for w in words if w.isascii()), words[0])
        return ' ' + english + ' '
    return _PHRASES.sub(translate, normalize_term(text))
