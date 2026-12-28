"""闭环服务：统一进度、证据核验、限定范围的 RAG 和输入回读。"""
from hashlib import sha256
import json

from .auth_service import Permission
from . import learning_progress, review_service


class LearningLoopMixin:
    def operation_log(self):
        self.require_admin()
        path = self.db.path.parent / 'coursemap.log'
        if not path.is_file():
            return '当前数据库目录尚无运行日志。请从 main.py 启动后执行操作。'
        with path.open('rb') as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 65536))
            content = stream.read().decode('utf-8', errors='replace')
        return '\n'.join(content.splitlines()[-200:])

    def learning_overview(self):
        stamp, job = self._stamp(), self.require_job()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY, job['id'])
            self._sync_attempts(conn, user['id'], job)
            return learning_progress.snapshot(conn, user['id'], job)

    def _sync_attempts(self, conn, uid, job):
        """兼容历史结果并使用稳定事件编号，不重复计数，不重算旧答卷。"""
        allowed = {p['id'] for p in job.get('knowledge_points', [])}
        for entity, payload in conn.execute(
                "SELECT entity_id,payload_json FROM business_artifacts WHERE user_id=? AND kind='interview'", (uid,)):
            native = json.loads(payload)
            if native.get('job_context', {}).get('id') != job['id']:
                continue
            time_row = conn.execute('SELECT created_at FROM interviews WHERE id=? AND user_id=?', (entity, uid)).fetchone()
            for detail in (native.get('evaluation') or {}).get('details', []):
                pid = detail.get('knowledge_point_id')
                if pid not in allowed:
                    continue
                missing = [r['criterion'] for r in detail.get('rubric', []) if r.get('turn') is None]
                learning_progress.record(conn, uid, job['id'], pid, 'attempt', score=detail['score'],
                    event_id=f'interview:{entity}:{pid}', occurred_at=time_row[0] if time_row else None,
                    payload={'source': '普通面试', 'reference': entity,
                    'mistakes': missing, 'critical_missing': any(r.get('critical') and r.get('turn') is None
                                                            for r in detail.get('rubric', []))})
        row = conn.execute('SELECT state_json FROM coach_states WHERE user_id=? AND job_id=?', (uid, job['id'])).fetchone()
        if not row:
            return
        from .engine.cases import load_cases
        from .config import ROOT
        bank = {c['id']: c for c in load_cases(ROOT)}
        for index, item in enumerate(json.loads(row[0]).get('history', [])):
            case = bank.get(item.get('case_id'))
            if not case or not item.get('answer') or case['point'] not in allowed:
                continue
            stage = item.get('stage', '')
            independent = stage == 'transfer' and bool(item.get('variant'))
            score = {'pass': 100, 'partial': 50, 'incorrect': 0, 'uncertain': None}.get(item.get('status'))
            learning_progress.record(conn, uid, job['id'], case['point'], 'retest' if independent else 'attempt', score=score,
                event_id=f"coach:{job['id']}:{index}:{item['case_id']}",
                occurred_at=item.get('date', '') + 'T00:00:00Z' if item.get('date') else None, payload={
                    'source': '情境面试', 'reference': item['case_id'], 'date': item.get('date'),
                    'time_precision': 'day',
                    'mistakes': item.get('mistakes', []), 'due': item.get('due', ''),
                    'independent': independent, 'stage': stage})

    def review_records(self):
        stamp, job = self._stamp(), self.require_job()
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY, job['id'])
            return [dict(r) for r in conn.execute(
                'SELECT id,kind,point_id,mode,state,created_at FROM review_records WHERE user_id=? AND job_id=? ORDER BY rowid DESC',
                (user['id'], job['id']))]

    def review_record(self, record_id):
        stamp = self._stamp()
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY)
            return review_service.load(conn, user['id'], record_id)

    def review_action(self, record_id, action, text='', note=''):
        stamp = self._stamp()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY)
            return review_service.revise(conn, user['id'], record_id, action, text, note)

    def search_knowledge(self, query, *, scope='all', course_id=None, point_id=None,
                         imported_only=False, expand=True, source_key=None, source='all'):
        """岗位模式保留当前目标岗位及知识点的归属校验。"""
        stamp = self._stamp()
        job = self.require_job()
        if scope == 'point':
            self._linked_point(job, course_id, point_id)
        return self._search_pages(query, scope, course_id, source_key, 'imported' if imported_only else source,
                                  expand, stamp, job['id'], point_id)

    def search_study(self, query, *, scope='course', course_id=None, source_key=None, source='all', expand=True):
        if scope not in ('all', 'course', 'chapter'):
            raise ValueError('请选择课程复习的检索范围。')
        return self._search_pages(query, scope, course_id, source_key, source, expand, self._stamp())

    def _search_pages(self, query, scope, course_id, source_key, source, expand, stamp, job_id=None, point_id=None):
        from .course_study import _catalog
        from .engine.course_lexicon import expand_query
        from .engine.retrieval import select_chunks
        from .engine.teaching import grade
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
            raise ValueError('请输入 1～1000 字问题。')
        if scope not in ('all', 'course', 'chapter', 'point') or source not in ('all', 'builtin', 'imported', 'text'):
            raise ValueError('未知检索范围。')
        if scope != 'all' and not course_id or scope == 'chapter' and not source_key:
            raise ValueError('请先选择课程和章节。')
        selected = None if scope == 'all' else course_id
        catalog, refs, versions = {}, {}, {}
        with self.db.transaction() as conn:
            uid = self._guard(stamp, conn, Permission.LEARN, job_id)['id']
            for course, chapter, pages in _catalog(self, conn, uid, selected):
                if source != 'all' and source != chapter['source_kind']:
                    continue
                if scope == 'chapter' and chapter['source_key'] != source_key:
                    continue
                cid = course['id']
                versions[cid] = course['content']
                title = '数据库' if cid == 'database' and course['title'] == 'database' else course['title']
                record = catalog.setdefault(cid, {'id': cid, 'title': title, 'sections': []})
                for n, p in pages.items():
                    refs[p['id']] = chapter
                    if n is None:
                        record['sections'].insert(0, p['content'])
                    else:
                        record['sections'].append(f"## 来源：{p['file_name']} · 第 {n} 页\n\n{p['content']}")
        if selected and not catalog:
            raise ValueError('课程或章节不可用，请重新选择。')
        for record in catalog.values():
            record['content'] = '\n\n'.join(record.pop('sections'))
        plan = expand_query(query, selected, enabled=expand)
        points = [point_id] if scope == 'point' else []
        hits = self.gateway.search(query.strip(), points, list(catalog.values()), expansion=plan)
        materials = []
        seen = set()
        for page in hits:
            ref = refs.get(page['id'])
            if not ref or ref['course_id'] != page.get('course_id'):
                continue
            identity = (ref['source_key'], page['page_number'])
            if identity in seen:
                continue
            seen.add(identity)
            page['imported'] = ref['source_kind'] == 'imported'
            page.update({k: ref[k] for k in ('source_key', 'source_kind', 'digest', 'kind')})
            chunks = select_chunks(page, query, expansion=plan)
            page['chunks'] = chunks
            page['grade'], page['reason'] = grade(page['content'], point_id if points else '')
            if chunks:
                best = chunks[0]
                page.setdefault('matched_terms', best['matched_terms'])
                page.update(chunk_id=best['id'], start=best['start'], end=best['end'], quote=best['content'])
            materials.append(page)
        with self.db.transaction() as conn:
            self._guard(stamp, conn, Permission.LEARN, job_id)
            for cid, record in catalog.items():
                # 查询完成后重新检查发布状态；正文更新时不展示旧的定位链接。
                current = conn.execute('SELECT content FROM courses WHERE id=? AND published=1', (cid,)).fetchone()
                if not current or current[0] != versions[cid]:
                    raise ValueError('课件已更新或下架，请重新检索。')
        return {'query': query, 'scope': scope, 'materials': materials, 'expansion': plan,
                'status': 'found' if materials else 'no_evidence',
                'message': '当前范围无相关依据，请更换关键词或手动切换范围。'}

    def save_interview_draft(self, record_id, text):
        if not isinstance(text, str) or len(text) > 20000:
            raise ValueError('草稿最多 20000 字。')
        stamp = self._stamp()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.INTERVIEW)
            native = self._interview_row(conn, user['id'], record_id)
            if native['status'] != '进行中':
                return
            key = f'draft:{record_id}'
            payload = {'text': text, 'answer_index': len(native['answers'])}
            learning_progress.record(conn, user['id'], native['job_id'], '', 'draft', event_id=key, payload=payload)
            conn.execute('UPDATE learning_events SET payload_json=? WHERE id=? AND user_id=?',
                (json.dumps(payload, ensure_ascii=False), key, user['id']))

    def interview_draft(self, record_id):
        stamp = self._stamp()
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.INTERVIEW)
            native = self._interview_row(conn, user['id'], record_id)
            row = conn.execute('SELECT payload_json FROM learning_events WHERE id=? AND user_id=?',
                               (f'draft:{record_id}', user['id'])).fetchone()
            payload = json.loads(row[0]) if row else {}
            return payload.get('text', '') if payload.get('answer_index') == len(native['answers']) else ''

    @staticmethod
    def input_receipt(text):
        """回读比对凭据；不声称已修复外部输入法或自动输入工具。"""
        return {'characters': len(text), 'sha256': sha256(text.encode()).hexdigest()}
