"""建议审计：保留原始输出，独立检查引用，追加人工修订和复核差异。"""
from difflib import unified_diff
from hashlib import sha256
import json
import re
from uuid import uuid4

from .auth_service import utc_now
from .lecture_format import without_code


def verification(text, evidence):
    """核验引文是否存在于此次检索快照；不把语义正确性伪装成字符串校验。"""
    blocks = [block for block, visible in zip(text.split('\n\n'), without_code(text).split('\n\n'))
              if visible.startswith('> ')]
    quotes = ['\n'.join(line[2:] if line.startswith('> ') else line for line in b.splitlines()).strip()
              for b in blocks]
    normalize = lambda s: ' '.join(s.split())
    results = []
    for quote in quotes:
        matches = [m.get('source', m.get('id', '量表')) for m in evidence
                   if normalize(quote) in normalize(m.get('content', ''))]
        results.append({'quote': quote, 'matched': bool(matches), 'sources': matches})
    return {'method': 'Python 原文匹配与快照摘要，非模型自评', 'quotes': results,
            'citation_valid': bool(results) and all(r['matched'] for r in results),
            'evidence': [{'source': m.get('source', m.get('id', '量表')),
                          'sha256': sha256(m.get('content', '').encode()).hexdigest()}
                         for m in evidence],
            'requires_human': '请人工判断讲解与引文是否相符；面试点评需对照实际回答和量表。'}


def create(conn, uid, job_id, point_id, kind, result, evidence, mode):
    """只保存任务结果与证据，不接受 HTTP 头或凭据作为审计字段。"""
    record_id = uuid4().hex
    text = result.get('markdown', result.get('ai_explanation', result.get('summary', '')))
    original = result.get('raw_outputs') or [{'mode': mode, 'content': text,
                                            'structured_result': {k: v for k, v in result.items() if k != 'raw_outputs'},
                                            'origin': '程序实际返回，非云端运行证明'}]
    checked = verification(text, evidence)
    conn.execute('INSERT INTO review_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (record_id, uid, job_id, point_id or '', kind, mode, text,
         json.dumps(original, ensure_ascii=False), json.dumps(evidence, ensure_ascii=False),
         json.dumps(checked, ensure_ascii=False), '', '待核验', utc_now()))
    return record_id


def load(conn, uid, record_id):
    row = conn.execute('SELECT * FROM review_records WHERE id=? AND user_id=?', (record_id, uid)).fetchone()
    if row is None:
        raise ValueError('核验记录不存在或无权访问。')
    result = dict(row)
    for field in ('raw_json', 'evidence_json', 'verified_json'):
        result[field[:-5]] = json.loads(result.pop(field))
    result['steps'] = [dict(r) for r in conn.execute(
        'SELECT * FROM review_steps WHERE record_id=? ORDER BY id', (record_id,))]
    result['diff'] = '\n'.join(unified_diff(result['original_text'].splitlines(),
        (result['revised_text'] or result['original_text']).splitlines(), fromfile='原始建议', tofile='人工修正', lineterm=''))
    return result


def revise(conn, uid, record_id, action, text='', note=''):
    before = load(conn, uid, record_id)
    if action not in ('独立核验', '人工修正', '复核'):
        raise ValueError('未知复核操作。')
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 2000:
        raise ValueError('请填写核验依据、修改理由或复核结论（1～2000 字）。')
    after = before['revised_text'] or before['original_text']
    if action == '人工修正':
        if not any(s['action'] == '独立核验' for s in before['steps']):
            raise ValueError('请先独立核验，再进行人工修正。')
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 30000:
            raise ValueError('修正文本须为 1～30000 字。')
        after = text.strip()
        state = '已修正待复核'
        conn.execute('UPDATE review_records SET revised_text=?,state=? WHERE id=?', (after, state, record_id))
    elif action == '复核':
        if not before['steps'] or before['steps'][-1]['action'] != '人工修正':
            raise ValueError('请先完成人工修正再复核。')
        state = '已复核'
    else:
        state = '已核验待修正'
    checked = verification(after, before['evidence'])
    conn.execute('UPDATE review_records SET state=?,verified_json=? WHERE id=?',
                 (state, json.dumps(checked, ensure_ascii=False), record_id))
    conn.execute('INSERT INTO review_steps(record_id,action,before_text,after_text,note,created_at) VALUES (?,?,?,?,?,?)',
        (record_id, action, before['revised_text'] or before['original_text'], after, note.strip(), utc_now()))
    return load(conn, uid, record_id)
