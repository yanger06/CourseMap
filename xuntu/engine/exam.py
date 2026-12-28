"""章节组卷、证据快照和确定性判分。学生 SQL 永远只作为文本。"""
from collections import Counter
from contextlib import closing
from functools import lru_cache
import sqlite3
from random import SystemRandom
import re
from uuid import uuid4

from .exam_bank import BANK
from .course_bank import available
from .cloud import ERRORS

POINTS = {'choice': 4, 'short': 10, 'sql': 15}
TYPES = {'choice': '单选', 'short': '简答', 'sql': 'SQL'}
PRESETS = {'随堂 3 题': (3, 0, 0, 5), '60 分钟模拟卷': (10, 3, 2, 60)}
FIXTURE = 'Users(id): 1, 2, 3  ·  Records(id, uid): (10,1), (11,1), (12,3)'
LEFT = ('SELECT u.id, COUNT(r.id) FROM Users u LEFT JOIN Records r ON u.id = r.uid '
        'GROUP BY u.id ORDER BY u.id')
SUBQUERY = ('SELECT u.id, (SELECT COUNT(*) FROM Records r WHERE r.uid = u.id) '
            'FROM Users u ORDER BY u.id')
WRONG = LEFT.replace('r.uid', 'r.id')


@lru_cache(maxsize=1)
def fixture_results():
    # 只在临时内存库执行这三个程序常量。用户答案不会传入 SQLite。
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('''CREATE TABLE Users(id INTEGER PRIMARY KEY);
            CREATE TABLE Records(id INTEGER PRIMARY KEY, uid INTEGER);
            INSERT INTO Users VALUES(1),(2),(3);
            INSERT INTO Records VALUES(10,1),(11,1),(12,3);''')
        return {query: tuple(n for _, n in db.execute(query)) for query in (LEFT, SUBQUERY, WRONG)}


def fixed_result(sql):
    # 只识别经过核对的固定文本。其他写法（包括等价变体）留给人工复核。
    def key(s):
        return re.sub(r'\s*([(),.=])\s*', r'\1', ' '.join(s.strip().removesuffix(';').lower().split()))
    return next((result for query, result in fixture_results().items() if key(query) == key(sql)), None)


def validate_settings(cfg):
    keys, counts = cfg['keys'], cfg['counts']
    if (set(cfg) - {'keys','counts','language','minutes','difficulty','ai','exclude','page'}
            or not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys)
            or not isinstance(cfg.get('exclude', []), list) or not all(map(valid_text, cfg.get('exclude', [])))
            or type(cfg.get('ai', False)) is not bool
            or len(keys) != len(set(keys)) or not isinstance(counts, dict) or set(counts) != set(POINTS)
            or any(type(n) is not int or n < 0 for n in counts.values()) or not 1 <= sum(counts.values()) <= 50
            or type(cfg['minutes']) is not int or not 1 <= cfg['minutes'] <= 180
            or cfg['language'] not in ('中文', 'English') or cfg['difficulty'] not in range(4)):
        raise ValueError('请选择章节、题型和 1～50 道题，时长 1～180 分钟。')


def evidence(page, quote):
    start = page['content'].find(quote)
    if start < 0 or not 6 <= len(quote.strip()) <= 600:
        raise ValueError('引文与指定页不符。')
    return {**{k: page[k] for k in ('course_id', 'source_key', 'digest', 'file_name', 'page_number', 'source_kind')},
            'start': start, 'end': start + len(quote), 'quote': quote, 'grade': '直接讲解',
            'reason': '原句匹配，答案仍可申请复核'}


def valid_text(s):
    return isinstance(s, str) and 0 < len(s.strip()) <= 2000


def validate_item(item, pages=None):
    kind, opts, key = item['type'], item['options'], item['answer_key']
    if (kind not in POINTS or item['points'] != POINTS[kind]
            or not all(valid_text(item[k]) for k in ('item_id', 'point_id', 'stem', 'explanation', 'answer_key'))
            or not isinstance(item['rubric'], list) or not item['rubric'] or not all(map(valid_text, item['rubric']))
            or not isinstance(opts, dict) or (kind == 'choice' and not opts) or (kind == 'short' and opts)
            or opts and (not 2 <= len(opts) <= 6 or list(opts) != list('ABCDEF'[:len(opts)])
                         or not all(map(valid_text, opts.values())) or key not in opts
                         or len({' '.join(o.casefold().split()) for o in opts.values()}) != len(opts))
            or not isinstance(item['source_refs'], list) or len(item['source_refs']) != 1):
        raise ValueError('题目、选项或答案无效。')
    ref, = item['source_refs']
    if (not all(valid_text(ref[k]) for k in ('course_id', 'digest', 'source_key', 'source_kind', 'quote'))
            or type(ref['page_number']) is not int or ref['page_number'] < 1 or ref['start'] < 0
            or ref['end'] - ref['start'] != len(ref['quote'])):
        raise ValueError('来源页码或引文无效。')
    if pages is not None:
        page = pages.get((ref['source_key'], ref['page_number']))
        if not page or evidence(page, ref['quote']) != ref:
            raise ValueError('试题来源不属于本次选章或已发生变化。')


def make_item(page, quote, point, kind, stem, choices, key, explanation, rubric, mode):
    opts = dict(zip('ABCDEF', choices))
    item = dict(item_id=uuid4().hex, type=kind, point_id=point, stem=stem, options=opts,
                answer_key=key, rubric=rubric, points=POINTS[kind], source_refs=[evidence(page, quote)],
                explanation=explanation, mode=mode)
    validate_item(item)
    return item


def local_items(page, cfg):
    if page['course_id'] != 'database':
        for q in available(page, cfg['difficulty']):
            options = q['options'].copy()
            SystemRandom().shuffle(options)
            key = 'ABCDEF'[options.index(q['options'][0])] if options else q['explanation']
            yield make_item(page, q['quote'], q['id'], 'choice' if options else 'short',
                            q['zh' if cfg['language'] == '中文' else 'en'], options, key,
                            q['explanation'], q['explanation'].split('；'), 'local')
        return
    for section, num, anchor, topic, level, zh, en, answers, explanation in BANK:
        if (not page['file_name'].startswith(section + ' ') or page['page_number'] != num
                or anchor not in page['content'] or cfg['difficulty'] not in (0, level)):
            continue
        stem = zh if cfg['language'] == '中文' else en
        kind = 'sql' if topic in ('group', 'counts', 'query') else 'choice' if answers else 'short'
        mode = {'group': 'fill', 'query': 'fixed'}.get(topic, 'local')
        if topic in ('query', 'counts'):
            stem += '\n' + FIXTURE
        if topic == 'group':
            stem += '\nSELECT dept, COUNT(*) FROM Staff ___ dept;'
        choices = answers[:] if isinstance(answers, list) else []
        SystemRandom().shuffle(choices)
        key = 'ABCDEF'[choices.index(answers[0])] if choices else answers or (LEFT if mode == 'fixed' else explanation)
        yield make_item(page, anchor, 'db.' + topic, kind, stem, choices, key,
                        explanation, explanation.split('；'), mode)


def ai_items(tutor, batch, kind, count, cfg, timeout, active):
    sources = {f'S{i}': p for i, p in enumerate(batch)}
    candidates = []

    def validate(data):
        candidates.clear()
        if set(data) != {'items'} or not isinstance(data['items'], list) or not 1 <= len(data['items']) <= count:
            raise ValueError('生成题数不符。')
        for row in data['items']:
            if not isinstance(row, dict) or set(row) != {
                    'source_id', 'quote', 'topic', 'stem', 'options', 'answer_key', 'explanation', 'rubric'}:
                raise ValueError('题目结构错误。')
            page = sources[row['source_id']]
            if (not valid_text(row['quote']) or row['quote'] not in page['content'][:1400]
                    or not valid_text(row['topic']) or not isinstance(row['options'], list)
                    or len(row['options']) > 6 or (kind != 'choice' and row['options'])):
                raise ValueError('题目选项错误。')
            candidates.append(make_item(page, row['quote'], page['course_id'] + ':' + row['topic'].strip().casefold(),
                                        kind, row['stem'], row['options'], row['answer_key'],
                                        row['explanation'], row['rubric'], 'ai'))

    tutor.study_request('exam', '仅按给定片段出不同考点的题，中文解析。返回 {"items":[{"source_id":"S0",'
                        '"quote":"6到600字连续原句","topic":"考点","stem":"题干","options":["选项一","选项二"],'
                        '"answer_key":"A","explanation":"解析","rubric":["评分点"]}]}。'
                        '单选2到6项、答案为唯一大写字母；简答或SQL的options为空，answer_key为参考答案。'
                        '不返回文件、页码或分数。', {
                            'type': TYPES[kind], 'count': count, 'language': cfg['language'],
                            'difficulty': ['混合', '基础', '进阶', '挑战'][cfg['difficulty']],
                            'sources': {k: p['content'][:1400] for k, p in sources.items()}},
                        timeout, validate, imported=any(p['imported'] for p in batch), active=active)
    return candidates


def build(cfg, pages, tutor, timeout, active):
    validate_settings(cfg)
    counts = Counter(cfg['counts'])
    pool = [item for page in pages.values() for item in local_items(page, cfg)]
    # 同等章节配额时随机抽取，避免长课程每次只考前几章。重做使用已冻结的试卷。
    if pool and pool[0]['source_refs'][0]['course_id'] != 'database':
        SystemRandom().shuffle(pool)
    used, stems, per_key, result = set(), set(cfg.get('exclude', [])), Counter(), []

    def take(kind):
        options = [i for i in pool if i['type'] == kind and i['point_id'] not in used
                   and i['stem'] not in stems]
        if not options:
            return False
        item = min(options, key=lambda i: per_key[i['source_refs'][0]['source_key']])
        validate_item(item, pages)
        used.add(item['point_id'])
        stems.add(item['stem'])
        per_key[item['source_refs'][0]['source_key']] += 1
        result.append(item)
        counts[kind] -= 1
        return True

    for kind in POINTS:
        while counts[kind] and take(kind):
            pass
    message = ''
    if tutor and cfg.get('ai') and sum(counts.values()):
        # 每批只发至多三个短片段。离线及被拒授权时不会进入传输层。
        available = [p for p in pages.values() if not p['imported'] or tutor.allow_imported or not tutor.is_cloud]
        if not available:
            message = '没有可发送的资料，请检查导入材料授权。'
        try:
            for kind in POINTS:
                for offset in range(0, min(12, len(available)), 3):
                    if not counts[kind] or not active():
                        break
                    pool.extend(ai_items(tutor, available[offset:offset+3], kind, min(3, counts[kind]),
                                         cfg, timeout, active))
                    while counts[kind] and take(kind):
                        pass
        except ERRORS:
            message = '模型超时或题目未通过校验，已保留可用题。'
    elif cfg.get('ai') and not tutor:
        message = '尚未启用模型，已使用离线题库。'
    return result, message


def grade(item, answer):
    key, mode = item['answer_key'], item['mode']
    if not item['source_refs']:
        return {'score': None, 'reason': '缺少依据'}
    if item['options']:
        correct = answer == key
    elif mode == 'fill':
        correct = ' '.join(answer.upper().split()) == key
    elif mode == 'fixed' and fixed_result(answer) is not None:
        result = fixed_result(answer)
        return {'score': item['points'] if result == (2, 0, 1) else 0,
                'reason': '固定查询对照：' + str(result)}
    else:
        return {'score': None, 'reason': '请逐项对照答句与量表，人工确认得分和缺失项。'}
    return {'score': item['points'] if correct else 0,
            'reason': '正确' if correct else '未作答' if not answer else '与标准答案不符'}


def totals(items, grades):
    earned = confirmed = pending = 0
    for item in items:
        score = grades[item['item_id']]['score']
        if score is None:
            pending += item['points']
        else:
            earned += score
            confirmed += item['points']
    return f'已确认 {earned}/{confirmed} · 待评 {pending} 分' if pending else f'总分 {earned}/{confirmed}'
