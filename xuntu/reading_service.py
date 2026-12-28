"""阅读助手按会话、课件版本和页码保存个人数据。"""
import json
import pymupdf

from .auth_service import Permission, utc_now
from .course_study import _resolve
from .engine import reading_assistant as assistant
from .sqlite_service import encode


def scope(service, conn, session, ref):
    uid = service._guard(session, conn, Permission.LEARN)['id']
    key, digest, cid, page = (ref[k] for k in ('source_key', 'digest', 'course_id', 'page_number'))
    entry, _ = _resolve(service, conn, uid, key, digest, cid)
    if (not digest or cid != entry['course_id'] or entry['kind'] != 'pdf'
            or type(page) is not int or not 1 <= page <= service._page_counts.get(digest, entry['page_count'])):
        raise ValueError('无效的 PDF 页码或版本。')
    return uid, cid, key, digest, page


class ReadingMixin:
    def reading_records(self, ref):
        session = self._stamp()
        with self.db.transaction() as conn:
            params = scope(self, conn, session, ref)
            where = ' WHERE user_id=? AND course_id=? AND source_key=? AND digest=? AND page_number=? ORDER BY id DESC'
            notes = [dict(r) for r in conn.execute('SELECT * FROM study_notes' + where, params)]
            dialogues = [dict(r) for r in conn.execute('SELECT * FROM study_dialogues' + where, params)]
            for row in dialogues:
                row['evidence'] = json.loads(row['evidence_json'])
            return notes, dialogues

    def save_study_note(self, ref, body='', quote='', *, bookmark=False):
        session = self._stamp()
        if (not bookmark and not body.strip()) or len(body) > 20000:
            raise ValueError('请填写 1～20000 字的笔记。')
        with self.db.transaction(write=True) as conn:
            params = scope(self, conn, session, ref)
            conn.execute('''INSERT INTO study_notes
                (user_id,course_id,source_key,digest,page_number,kind,quote,body,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING''',
                (*params, 'bookmark' if bookmark else 'note', quote, body, utc_now()))

    def delete_study_note(self, ref, note_id):
        session = self._stamp()
        with self.db.transaction(write=True) as conn:
            params = scope(self, conn, session, ref)
            conn.execute('''DELETE FROM study_notes WHERE user_id=? AND course_id=? AND source_key=?
                         AND digest=? AND page_number=? AND id=?''', (*params, note_id))

    def reading_request(self, ref, task, selection=None, question='', active=lambda: True, *, focus=''):
        session, tutor = self._stamp(), self.ai
        if task not in ('translate', 'explain', 'question') or (task == 'question' and not 1 <= len(question.strip()) <= 1000):
            raise ValueError('请输入不超过 1000 字的本页问题。')
        with self.db.transaction() as conn:
            params = scope(self, conn, session, ref)
        chapter = self.open_chapter(params[2], params[4], digest=params[3], course_id=params[1])
        with pymupdf.open(stream=chapter['data'], filetype='pdf') as doc:
            text = doc[params[4]-1].get_text('text')
        start, end, quote = selection or (0, len(text), text)
        if text[start:end] != quote:
            raise ValueError('选区与原文不一致，请重新选择。')

        def current():
            return self.session is session and self.ai is tutor and active()

        parts = assistant.process(tutor, task, text, start, end, question, chapter['source_kind'] == 'imported',
                                  self.settings.timeout, current, focus=focus)
        with self.db.transaction(write=True) as conn:
            if scope(self, conn, session, ref) != params or not current():
                raise ValueError('页面或会话已切换。')
            conn.execute('''INSERT INTO study_dialogues
                (user_id,course_id,source_key,digest,page_number,task,question,answer,evidence_json,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (*params, task, question, '\n'.join(p['answer'] for p in parts), encode(parts), utc_now()))
        return parts
