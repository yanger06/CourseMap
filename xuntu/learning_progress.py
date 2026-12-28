"""共享学习事件与可解释状态。无 GUI、模型和网络依赖，供服务层事务调用。"""
from datetime import date
import json
from uuid import uuid4

from .auth_service import utc_now

STATES = ('未诊断', '学习中', '薄弱', '待复测', '已巩固')


def record(conn, uid, job_id, point_id, kind, *, score=None, payload=None, event_id=None, occurred_at=None):
    """同一次交卷使用固定 event_id，重复生成报告不会重复计数。"""
    conn.execute('INSERT OR IGNORE INTO learning_events VALUES (?,?,?,?,?,?,?,?)',
                 (event_id or uuid4().hex, uid, job_id, point_id, kind, score,
                  json.dumps(payload or {}, ensure_ascii=False, allow_nan=False), occurred_at or utc_now()))


def snapshot(conn, uid, job):
    """按账号和岗位聚合，两套练习共享知识点；阅读不会自动成为掌握。"""
    events = [dict(r) for r in conn.execute(
        'SELECT rowid AS sequence,* FROM learning_events WHERE user_id=? AND job_id=? ORDER BY created_at,rowid',
        (uid, job['id']))]
    grouped = {}
    for event in events:
        event['payload'] = json.loads(event.pop('payload_json'))
        grouped.setdefault(event['point_id'], []).append(event)
    points, mistakes, attempts = [], {}, []
    for point in job.get('knowledge_points', []):
        history = grouped.get(point['id'], [])
        trials = [e for e in history if e['kind'] in ('attempt', 'retest')]
        state, reason, score = '未诊断', '尚无练习证据，先做一次诊断。', None
        due = ''
        if history:
            state, reason = '学习中', '已有阅读或问答记录，尚未通过练习验证。'
        if trials:
            last = trials[-1]
            score = last['score']
            payload = last['payload']
            due = payload.get('due', '')
            passed = score is not None and score >= 75 and not payload.get('critical_missing', False)
            if passed and last['kind'] == 'retest' and payload.get('independent', False):
                state, reason = '已巩固', '已通过独立换题复测；可查看对应答卷。'
            elif passed:
                state, reason = '待复测', '本轮要点达标；尚需独立换题验证。'
            else:
                state, reason = '薄弱', '最近一次练习仍有缺失项，优先复习对应原页。'
            if score is None:
                state, reason = '待复测', '回答证据不足，先澄清或再诊断，不按错误作答处理。'
            after = [e for e in history if (e['created_at'], e['sequence']) > (last['created_at'], last['sequence'])]
            if not passed and any(e['kind'] in ('lecture', 'qa') for e in after):
                state, reason = '待复测', '薄弱项后已有复习记录，请换题验证是否掌握。'
        for trial in trials:
            attempts.append({'point_id': point['id'], 'title': point['title'],
                             'score': trial['score'], 'kind': trial['kind'], 'time': trial['created_at'],
                             'source': trial['payload'].get('source', ''),
                             'reference': trial['payload'].get('reference', ''),
                             'sequence': trial['sequence']})
            for mistake in trial['payload'].get('mistakes', []):
                mistakes[mistake] = mistakes.get(mistake, 0) + 1
        if point.get('has_rubric') is False and not trials:
            reason = '暂无配套面试量表，先核对课件。'
        points.append({**point, 'state': state, 'reason': reason, 'score': score,
                       'attempts': len(trials), 'due': due, 'events': len(history)})
    # 任务由实际状态和 JD 优先级决定；附可复查理由，不由 LLM 改写。
    rank = {'薄弱': 0, '待复测': 1, '未诊断': 2, '学习中': 3, '已巩固': 4}
    level = {'required': 0, 'preferred': 2, 'mentioned': 3, 'inferred': 4}
    actions = {'薄弱': '核对课件并复习', '待复测': '独立练习与复测', '未诊断': '开始诊断',
               '学习中': '完成一轮练习', '已巩固': '查看巩固证据'}
    plan = sorted(points, key=lambda p: (rank[p['state']], level.get(p.get('requirement_level'), 4)))
    counts = {state: sum(p['state'] == state for p in points) for state in STATES}
    return {'job_id': job['id'], 'title': job['title'], 'points': points, 'counts': counts,
            'mastered': counts['已巩固'], 'total': len(points), 'attempts': sorted(attempts, key=lambda e: (e['time'], e['sequence'])),
            'mistakes': mistakes, 'plan': [{**p, 'action': ('查看课件' if p.get('has_rubric') is False else actions[p['state']])} for p in plan],
            'events': events, 'today': date.today().isoformat(),
            'measurement': '课程完成是阅读状态；分数为要点覆盖；掌握以独立复测证据为准。'}
