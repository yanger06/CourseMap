"""对备份中冻结的历史快照做结构核验，不要求旧版原件仍在架。"""
import json

from .engine.exam import validate_item, validate_settings
from .exam_service import status

FEATURES = (
    (('table', 'study_notes'), ('index', 'idx_study_bookmark'),
     ('table', 'study_dialogues'), ('index', 'idx_study_dialogue')),
    (('table', 'exam_papers'), ('table', 'exam_attempts'),
     ('index', 'idx_exam_time'), ('table', 'exam_reviews')),
)


def check(value):
    if not value:
        raise ValueError('个人复习或试卷数据不完整。')


def check_grade(g, item):
    check(isinstance(g, dict) and isinstance(g['reason'], str))
    score = g['score']
    check(score is None or type(score) is int and 0 <= score <= item['points'])


def validate(conn, db, schema):
    try:
        if ('table', 'study_dialogues') in schema:
            for answer, payload in conn.execute(f'SELECT answer,evidence_json FROM {db}.study_dialogues'):
                parts = json.loads(payload)
                check(isinstance(parts, list) and parts and answer == '\n'.join(p['answer'] for p in parts))
                for p in parts:
                    check(isinstance(p['quote'], str) and p['start'] >= 0 and
                          p['end'] - p['start'] == len(p['quote']) and p['answer'].strip())
        if ('table', 'exam_papers') not in schema:
            return
        papers, attempts = {}, {}
        for pid, cid, settings, payload in conn.execute(
                f'SELECT id,course_id,settings_json,items_json FROM {db}.exam_papers'):
            cfg, items = json.loads(settings), json.loads(payload)
            validate_settings(cfg)
            check(isinstance(items, list) and items)
            papers[pid] = {i['item_id']: i for i in items}
            check(len(papers[pid]) == len(items))
            for item in items:
                validate_item(item)
                ref, = item['source_refs']
                check(ref['source_key'] in cfg['keys'] and ref['course_id'] == cid)
            for kind, count in cfg['counts'].items():
                check(sum(i['type'] == kind for i in items) <= count)
        for aid, pid, state, draft, grading in conn.execute(
                f'SELECT id,paper_id,state,answers_json,grading_json FROM {db}.exam_attempts'):
            items = attempts[aid] = papers[pid]
            answers, grades = json.loads(draft), json.loads(grading)
            check(isinstance(answers, dict) and isinstance(grades, dict))
            for k, value in answers.items():
                opts = items[k]['options']
                check(isinstance(value['answer'], str) and type(value['marked']) is bool
                      and (not opts or not value['answer'] or value['answer'] in opts))
            check(not grades if state == 'in_progress' else grades.keys() == items.keys() and status(grades) == state)
            for k, g in grades.items():
                check_grade(g, items[k])
        for aid, key, before, after in conn.execute(
                f'SELECT attempt_id,item_id,before_json,after_json FROM {db}.exam_reviews'):
            for value in (before, after):
                check_grade(json.loads(value), attempts[aid][key])
    except (ValueError, KeyError, AttributeError, TypeError, IndexError, RecursionError):
        raise ValueError('阅读记录、试卷或复核快照格式不正确。') from None
