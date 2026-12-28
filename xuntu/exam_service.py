"""课程试卷与作答。只在完成本地核验后写库，答题期间不返回答案和解析。"""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from .auth_service import Permission, utc_now
from .sqlite_service import encode
from .engine import exam
from .study_materials import pages_for, verify_sources


def now():
    return datetime.now(timezone.utc)


def stamp(t):
    return t.isoformat(timespec='microseconds').replace('+00:00', 'Z')


def status(grades):
    return 'pending_review' if any(g['score'] is None for g in grades.values()) else 'graded'


def load_attempt(conn, uid, aid):
    row = conn.execute('''SELECT a.*,p.items_json,p.course_id,p.settings_json FROM exam_attempts a
        JOIN exam_papers p ON p.id=a.paper_id AND p.user_id=a.user_id WHERE a.id=? AND a.user_id=?''',
                       (aid, uid)).fetchone()
    if not row:
        raise ValueError('找不到该答卷。')
    return dict(row), json.loads(row['items_json']), json.loads(row['answers_json']), json.loads(row['grading_json'])


def finish(conn, row, items, answers, time):
    grades = {i['item_id']: exam.grade(i, answers.get(i['item_id'], {}).get('answer', '')) for i in items}
    row['state'] = status(grades)
    conn.execute("""UPDATE exam_attempts SET state=?, grading_json=?,submitted_at=?
                 WHERE id=? AND user_id=? AND state='in_progress'""",
                 (row['state'], encode(grades), stamp(time), row['id'], row['user_id']))
    return grades


def expire(conn, uid):
    time = now()
    for (aid,) in conn.execute("""SELECT id FROM exam_attempts WHERE user_id=? AND state='in_progress'
                               AND deadline_at<=?""", (uid, stamp(time))).fetchall():
        row, items, answers, _ = load_attempt(conn, uid, aid)
        finish(conn, row, items, answers, time)


class ExamMixin:
    def exam_chapters(self, course_id):
        """用已发布正文预览题量；正式组卷时才逐个读取并核对原件。"""
        from .course_study import _catalog
        session = self._stamp()
        result = []
        with self.db.transaction() as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            for _, entry, group in _catalog(self, conn, uid, course_id):
                counts = {kind: 0 for kind in exam.TYPES}
                if entry['kind'] != 'text':
                    for p in group.values():
                        if len(''.join(p['content'].split())) >= 45:
                            for i in exam.local_items({**entry, **p}, {'difficulty': 0, 'language': '中文'}):
                                counts[i['type']] += 1
                result.append({**entry, 'counts': counts})
        return result

    def prepare_exam(self, course_id, settings, active=lambda: True):
        cfg = json.loads(encode(settings))
        exam.validate_settings(cfg)
        if course_id not in ('database', 'sql') and cfg['counts']['sql']:
            raise ValueError('当前课程支持单选和简答，请把 SQL 题数设为 0。')
        session, tutor = self._stamp(), self.ai

        def current():
            return self.session is session and self.ai is tutor and active()

        pages = pages_for(self, course_id, cfg['keys'], cfg.get('page'))
        pages = {key: p for key, p in pages.items() if len(''.join(p['content'].split())) >= 45}
        items, message = exam.build(cfg, pages, tutor, self.settings.timeout, current)
        total = sum(i['points'] for i in items)
        pid = uuid4().hex
        with self.db.transaction(write=True) as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            if not current():
                raise ValueError('组卷已取消。')
            if items:
                verify_sources(self, conn, uid, course_id, items)
                conn.execute('INSERT INTO exam_papers VALUES (?,?,?,?,?,?)',
                             (pid, uid, course_id, encode(cfg), encode(items), utc_now()))
        return {'paper_id': pid if items else None, 'available': len(items), 'requested': sum(cfg['counts'].values()),
                'total': total, 'message': message,
                'counts': {k: sum(i['type'] == k for i in items) for k in exam.POINTS}}

    def start_exam(self, paper_id, confirmed_total):
        session = self._stamp()
        with self.db.transaction(write=True) as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            row = conn.execute('SELECT * FROM exam_papers WHERE id=? AND user_id=?', (paper_id, uid)).fetchone()
            if not row:
                raise ValueError('试卷不存在。')
            cfg, items = json.loads(row['settings_json']), json.loads(row['items_json'])
            if sum(i['points'] for i in items) != confirmed_total:
                raise ValueError('请重新确认试卷分值。')
            verify_sources(self, conn, uid, row['course_id'], items)
            time, aid = now(), uuid4().hex
            deadline = time + timedelta(minutes=cfg['minutes'])
            conn.execute("INSERT INTO exam_attempts VALUES (?,?,?,'in_progress',?,?,'{}','{}',NULL)",
                         (aid, paper_id, uid, stamp(time), stamp(deadline)))
        return self.exam_attempt(aid)

    def save_exam_answer(self, aid, item_id, answer, marked=False):
        session = self._stamp()
        with self.db.transaction(write=True) as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            row, items, answers, _ = load_attempt(conn, uid, aid)
            if row['state'] != 'in_progress':
                return False
            time = now()
            if stamp(time) >= row['deadline_at']:
                finish(conn, row, items, answers, time)
                return False
            item = next((i for i in items if i['item_id'] == item_id), None)
            if (not item or not isinstance(answer, str) or len(answer) > 10000
                    or item['options'] and answer and answer not in item['options']):
                raise ValueError('请检查题号、选项或答案长度（最多 10000 字）。')
            answers[item_id] = {'answer': answer, 'marked': bool(marked)}
            conn.execute("UPDATE exam_attempts SET answers_json=? WHERE id=? AND user_id=? AND state='in_progress'",
                         (encode(answers), aid, uid))
            return True

    def exam_attempt(self, aid, *, submit=False):
        session = self._stamp()
        with self.db.transaction(write=True) as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            row, items, answers, grades = load_attempt(conn, uid, aid)
            time = now()
            if row['state'] == 'in_progress' and (submit or stamp(time) >= row['deadline_at']):
                grades = finish(conn, row, items, answers, time)
            view = {k: row[k] for k in ('id', 'paper_id', 'course_id', 'state', 'deadline_at')}
            view['answers'] = answers
            if row['state'] == 'in_progress':
                view['items'] = [{k: i[k] for k in ('item_id', 'type', 'stem', 'options', 'points')} for i in items]
            else:
                view.update(items=items, grades=grades, summary=exam.totals(items, grades))
                view['reviews'] = [dict(r) for r in conn.execute(
                    'SELECT item_id,reason,created_at FROM exam_reviews WHERE attempt_id=? AND user_id=? ORDER BY id',
                    (aid, uid))]
            return view

    def review_exam_item(self, aid, item_id, score, reason):
        session = self._stamp()
        with self.db.transaction(write=True) as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            row, items, _, grades = load_attempt(conn, uid, aid)
            item = next((i for i in items if i['item_id'] == item_id), None)
            if (not item or item_id not in grades or not exam.valid_text(reason)
                    or score is not None and (type(score) is not int or not 0 <= score <= item['points'])):
                raise ValueError('请检查题号、得分并填写复核依据。')
            after = {'score': score, 'reason': ('争议待复核：' if score is None else '个人复核：') + reason.strip()}
            conn.execute('''INSERT INTO exam_reviews
                (attempt_id,user_id,item_id,before_json,after_json,reason,created_at) VALUES (?,?,?,?,?,?,?)''',
                (aid, uid, item_id, encode(grades[item_id]), encode(after), reason, utc_now()))
            grades[item_id] = after
            conn.execute('UPDATE exam_attempts SET grading_json=?,state=? WHERE id=? AND user_id=?',
                         (encode(grades), status(grades), aid, uid))
        return self.exam_attempt(aid)

    def exam_advice(self, aid, item_id, active=lambda: True):
        from .engine.cloud import ERRORS
        session, tutor = self._stamp(), self.ai
        if not tutor:
            raise ValueError('请先在用户设置启用 AI。')
        with self.db.transaction() as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            row, items, answers, grades = load_attempt(conn, uid, aid)
            item = next((i for i in items if i['item_id'] == item_id and not i['options']), None)
            answer = answers.get(item_id, {}).get('answer', '')
            if not item or not answer.strip() or item_id not in grades:
                raise ValueError('请先完成主观题作答并交卷。')
            verify_sources(self, conn, uid, row['course_id'], [item])
        ref = item['source_refs'][0]

        def current():
            return self.session is session and self.ai is tutor and active()

        rubric = {f'R{i}': text for i, text in enumerate(item['rubric'], 1)}
        template = {k: {'quote': '', 'comment': '该项评价'} for k in rubric}

        def validate(result):
            rows = result.get('feedback')
            if isinstance(rows, dict) and rows.keys() == rubric.keys():
                rows = result['feedback'] = [rows[k] for k in rubric]
            if not isinstance(rows, list) or len(rows) != len(item['rubric']):
                raise ValueError
            for r in rows:
                if (not isinstance(r, dict) or not isinstance(r.get('quote'), str) or r['quote'] not in answer
                        or not exam.valid_text(r.get('comment'))):
                    raise ValueError

        try:
            result = tutor.study_request('exam_advice',
                '逐项核对学生答案，每一个评分点必须单独返回，不得合并。quote 必须为学生答句的连续原文，'
                '未覆盖该项时为空字符串。comment 用中文说明对应缺失项。不打分，不声称执行过 SQL。'
                '严格填充下列 JSON 的每个编号：' + encode({'feedback': template}),
                {'stem': item['stem'], 'answer': answer, 'rubric': rubric, 'source': ref['quote']},
                self.settings.timeout, validate, imported=ref['source_kind'] == 'imported', active=current)
        except ERRORS:
            raise ValueError('无法获取建议，请检查模型连接和导入课件授权。') from None
        with self.db.transaction() as conn:
            self._guard(session, conn, Permission.LEARN)
            verify_sources(self, conn, uid, row['course_id'], [item])
            if not current():
                raise ValueError('复核请求已过期。')
        return '\n'.join(f"{point} · {r['quote'] or '未找到答句'}：{r['comment']}"
                         for point, r in zip(item['rubric'], result['feedback']))

    def exam_history(self):
        session = self._stamp()
        with self.db.transaction(write=True) as conn:
            uid = self._guard(session, conn, Permission.LEARN)['id']
            expire(conn, uid)
            records = []
            for row in conn.execute('''SELECT a.id,a.state,a.started_at,a.grading_json,p.items_json,c.title
                    FROM exam_attempts a JOIN exam_papers p ON p.id=a.paper_id AND p.user_id=a.user_id
                    JOIN courses c ON c.id=p.course_id WHERE a.user_id=? ORDER BY a.started_at DESC''', (uid,)):
                items = json.loads(row['items_json'])
                result = '继续答题' if row['state'] == 'in_progress' else exam.totals(items, json.loads(row['grading_json']))
                records.append(dict(id=row['id'], time=row['started_at'], title=row['title'],
                                    count=len(items), result=result))
            return records
