"""面经学习卡、今日学习目标和课件入口。"""
from datetime import date
import json

from .auth_service import Permission
from .config import ROOT
from .engine import planning
from .engine.topic_registry import REGISTRY


def install(conn):
    sources = {s['id']: s for s in json.loads((ROOT / 'resources/interviews.json').read_text(encoding='utf-8'))}
    lessons = json.loads((ROOT / 'resources/coach_learning.json').read_text(encoding='utf-8'))
    ids = set()
    for lesson in lessons:
        key, role = lesson['id'], lesson['role']
        source = sources[lesson['source_id']]
        if (key in ids or role not in {'data', 'backend', 'ml'} or source['role'] != role
                or source['kind'] != '亲历' or lesson['kind'] not in {'direct', 'extension'}
                or lesson['point_id'] not in REGISTRY or not source['url'].startswith('https://')):
            raise ValueError('岗位学习资料的来源、方向或知识点配置无效。')
        if source.get('withdrawn'):
            continue
        ids.add(key)
        payload = dict(lesson, source={k: source[k] for k in ('title', 'platform', 'url', 'date', 'checked', 'note')})
        conn.execute(
            'INSERT INTO coach_learning_catalog(id, role, payload_json) VALUES (?, ?, ?) '
            'ON CONFLICT(id) DO UPDATE SET role=excluded.role, payload_json=excluded.payload_json '
            'WHERE role<>excluded.role OR payload_json<>excluded.payload_json',
            (key, role, json.dumps(payload, ensure_ascii=False)))
    for (key,) in conn.execute('SELECT id FROM coach_learning_catalog').fetchall():
        if key not in ids:
            conn.execute('DELETE FROM coach_learning_catalog WHERE id=?', (key,))


def library(service, role=None):
    with service.db.transaction() as conn:
        service.require_permission(conn, Permission.LEARN)
        return [json.loads(row[0]) for row in conn.execute(
            'SELECT payload_json FROM coach_learning_catalog WHERE (? IS NULL OR role=?) ORDER BY rowid',
            (role, role))]


def _candidates(service, job, profile):
    role = profile['role']
    items = library(service, role)
    with service.db.transaction() as conn:
        service.require_permission(conn, Permission.LEARN)
        point_ids = {item['point_id'] for item in items}
        point_ids.update(p['id'] for p in job['knowledge_points'])
        points = {p['id']: p for p in service._course_links(conn, {'knowledge_points': [
            {'id': pid, 'course_ids': list(REGISTRY[pid].course_ids)}
            for pid in sorted(point_ids & REGISTRY.keys())]}, include_published=True)['knowledge_points']}

    job_points = {p['id']: p for p in job['knowledge_points']}
    required, preferred, inferred, excluded = (
        {planning._canonical(t) for t in profile.get(k, [])}
        for k in ('required', 'preferred', 'inferred', 'excluded'))
    general = {'Python', 'SQL', '数据库', '数据分析', '机器学习', 'HTTP'}
    curated = set()
    rows = []
    for item in items:
        pid = item['point_id']
        tags = {planning._canonical(t) for t in item['skills']}
        tags |= set(planning._terms('；'.join(item['skills'])))
        extension = item['kind'] == 'extension'
        # 课外卡只凭具体场景词匹配；会 SQL 不等于岗位要求懂 A/B 实验。
        words = tags if extension else planning._case_words(pid, tags) if REGISTRY[pid].has_rubric else tags
        foundation = planning._case_words(pid, set()) if REGISTRY[pid].has_rubric else set()
        if excluded.intersection(words | foundation | {pid}):
            continue
        hits = [sorted(keys & words) for keys in (required, inferred, preferred)]
        manual = profile.get('reviews', {}).get(pid) if not extension else None
        if manual:
            tier = {'必需': 0, '加分': 3, '了解': 5}[manual]
            reason = '按个人复核：' + manual
        elif hits[0]:
            tier, reason = 0, '岗位要求：' + '、'.join(hits[0])
        elif hits[1]:
            tier, reason = 2, '岗位职责或先修推断：' + '、'.join(hits[1])
        elif hits[2]:
            tier, reason = 3, '岗位加分：' + '、'.join(hits[2])
        else:
            tier, reason = 5, '同岗面经补充'
        weak = profile.get('external_states', {}).get(pid, {}).get('state') == '薄弱'
        if weak and tier < 5:
            reason += ' · 有薄弱项记录'
        specificity = len(set(hits[0]) - general)
        rank = (tier, not weak, -specificity, 0 if not extension else 1)
        rows.append((rank, dict(item, reason=reason)))
        if not extension:
            curated.add(pid)
    for pid, p in job_points.items():
        if (pid in curated or pid not in points or
                not any(e.get('grade') == '直接讲解' for e in points[pid].get('course_evidence', []))):
            continue
        tier = {'required': 0, 'preferred': 3, 'mentioned': 5}.get(p.get('requirement_level'), 5)
        topic = REGISTRY[pid]
        words = {planning._canonical(t) for t in topic.aliases}
        if excluded & (words | {pid}):
            continue
        label = {0: '岗位要求', 3: '岗位加分', 5: '岗位提及'}[tier]
        rows.append(((tier, True, 0, 2), dict(
            id='jd-' + pid, point_id=pid, kind='direct', role=role, case_id='',
            title=topic.title, reason=label + '：' + topic.title,
            objective='读完原页后，用自己的话解释这个概念、一个用途和一个适用条件。',
            lesson='先找课件给出的定义，再对照原页例子复述它解决了什么问题。',
            check='换一组输入或改变一个条件，原例子的结论还成立吗？')))
    for _, item in sorted(rows, key=lambda pair: pair[0]):
        point = points.get(item['point_id'], {})
        evidence = [e for e in point.get('course_evidence', []) if e.get('source_key')]
        direct = next((e for e in evidence if e['grade'] == '直接讲解'), None)
        hit = direct or (evidence[0] if evidence else None)
        target = ({k: hit[k] for k in ('course_id', 'source_key', 'source_kind', 'digest', 'page_number')}
                  if hit else None)
        yield dict(item, foundation=REGISTRY[item['point_id']].title, course=target,
                   coverage='direct' if direct else 'related' if hit else 'missing',
                   course_name=hit.get('file_name', '') if hit else '')


def today_plan(service, job, profile, state, today: date):
    done = state.get('learning_done', {})
    today_key = today.isoformat()
    minutes = state['minutes']
    spent = sum(r['minutes'] for r in done.values() if r['date'] == today_key)
    capacity = max(0, min(20, minutes // 2) - spent)
    capacity = min(capacity, max(0, minutes - profile['spent'] - spent))
    choices = list(_candidates(service, job, profile))
    completed = [dict(item, done=True, minutes=done[item['id']]['minutes'])
                 for item in choices if item['id'] in done and done[item['id']]['date'] == today_key]
    slots = 2 if minutes >= 24 else 1
    pending = [item for item in choices if item['id'] not in done]
    count = min(max(0, slots - len(completed)), len(pending), capacity // 2)
    if not count:
        return completed, spent
    each, extra = divmod(capacity, count)
    selected = [dict(item, done=False, minutes=each + (i < extra)) for i, item in enumerate(pending[:count])]
    return completed + selected, spent + capacity
