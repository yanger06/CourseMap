"""先修层级只使用已配置的有向边；其他课程不从相似词推断关系。"""
import json

from ..config import ROOT
from ..course_study import _catalog
from ..auth_service import Permission
from ..exam_service import expire
from .exam import local_items
from .course_bank import chapters as bank_chapters
from .teaching import grade


def layers(nodes, edges):
    ids = [n['id'] for n in nodes]
    if len(ids) != len(set(ids)):
        raise ValueError('节点 ID 重复')
    parents = {k: [] for k in ids}
    for edge in edges:
        a, b = edge['from'], edge['to']
        if a not in parents or b not in parents:
            raise ValueError(f'未知节点：{a} → {b}')
        if edge['type'] == 'related':
            continue
        if edge['type'] != 'prerequisite' or a == b:
            raise ValueError(f'无效先修关系：{a} → {b}')
        parents[b].append(a)
    depth, path = {}, []

    def visit(k):
        if k in path:
            raise ValueError('循环依赖：' + ' → '.join(path[path.index(k):] + [k]))
        if k not in depth:
            path.append(k)
            depth[k] = 1 + max((visit(p) for p in parents[k]), default=-1)
            path.pop()
        return depth[k]

    for k in ids:
        visit(k)
    return depth, parents


def course_map(service, cid, path=ROOT / 'resources/course_graph.json'):
    session = service._stamp()
    with service.db.transaction(write=True) as conn:
        uid = service._guard(session, conn, Permission.LEARN)['id']
        expire(conn, uid)
        attempts = conn.execute("""SELECT a.id,a.submitted_at,a.grading_json,p.items_json
            FROM exam_attempts a JOIN exam_papers p ON a.paper_id=p.id AND a.user_id=p.user_id
            WHERE a.user_id=? AND p.course_id=? AND a.state!='in_progress' ORDER BY a.submitted_at DESC""",
            (uid, cid)).fetchall()
    with service.db.transaction() as conn:
        service._guard(session, conn, Permission.LEARN)
        chapters = [(e, g) for _, e, g in _catalog(service, conn, uid, cid)]
    warning, data = '', None
    if cid == 'database':
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if data['course_id'] != cid:
                raise ValueError('地图与课程不符')
            depth, parents = layers(data['nodes'], data['edges'])
        except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
            warning, data = f'{exc}，已切回章节列表。', None
    bank = bank_chapters(cid)
    if bank:
        nodes = []
        edges = []
        for entry, _ in chapters:
            file = entry['file_name']
            group = bank.get(file)
            nodes.append(dict(id=group['id'] if group else entry['source_key'],
                              title=group['title'] if group else entry['title'],
                              en=group['en'] if group else file, source_key=entry['source_key'],
                              chapters=[], topics=[]))
        ids = {n['id'] for n in nodes}
        for group in bank.values():
            if group['id'] in ids and group['parent'] in ids:
                edges.append({'from': group['parent'], 'to': group['id'], 'type': 'prerequisite'})
        try:
            depth, parents = layers(nodes, edges)
            data = dict(nodes=nodes, edges=edges)
        except ValueError as exc:
            warning = f'{exc}，已切回章节列表。'
    directory = not data or not data['edges']
    if not data:
        nodes = [dict(id=e['source_key'], title=e['title'], en=e['file_name'], chapters=[], topics=[])
                 for e, _ in chapters]
        data = dict(nodes=nodes, edges=[])
        depth, parents = layers(nodes, [])
    for node in data['nodes']:
        k = node['id']
        entries = [(e, g) for e, g in chapters if e['source_key'] == node.get('source_key', k)
                   or e['file_name'].split(' ', 1)[0] in node['chapters']]
        refs, practice, read = [], [], False
        for entry, group in entries:
            read |= bool(entry['updated_at'])
            for n, p in group.items():
                page = {**entry, **p}
                if node.get('anchor') and node['anchor'] not in p['content']:
                    continue
                level, reason = grade(p['content'])
                if node.get('anchor'):
                    level, reason = '直接讲解', '命中章节定义或示例'
                has_item = (entry['kind'] != 'text' and len(''.join(p['content'].split())) >= 45
                            and any(local_items(page, {'difficulty': 0, 'language': '中文'})))
                refs.append({**entry, 'page_number': n, 'grade': level, 'reason': reason, 'has_item': has_item})
                if has_item:
                    practice.append(n)
        refs.sort(key=lambda r: (bool(bank) and not r['has_item'], r['grade'] != '直接讲解'))
        node.update(depth=depth[k], parents=parents[k], refs=refs, practice=bool(practice),
                    state='学习中' if read else '未诊断', evidence='暂无已确认答题记录')
        valid = {(e['source_key'], e['digest']) for e, _ in entries}
        for row in attempts:
            grades = json.loads(row['grading_json'])
            results = []
            for item in json.loads(row['items_json']):
                ref = item['source_refs'][0]
                if (ref['source_key'], ref['digest']) not in valid:
                    continue
                if node['chapters'] and item['point_id'] not in [k, *node['topics']]:
                    continue
                score = grades[item['item_id']]['score']
                if score is not None:
                    results.append((score, item['points']))
            if results:
                got, total = map(sum, zip(*results))
                node.update(state='待复测' if got / total >= .75 else '薄弱', attempt_id=row['id'],
                            evidence=f"{row['submitted_at'][:10]} · 已确认 {got}/{total} 分")
                break
    index = {n['id']: n for n in data['nodes']}
    for n in sorted(index.values(), key=lambda v: v['depth']):
        missing = next((index[p] for p in n['parents'] if index[p]['state'] in ('薄弱', '未诊断')), None)
        n['next'] = (missing['next'] or missing['id']) if missing else None
    return {**data, 'warning': warning, 'directory': directory}
