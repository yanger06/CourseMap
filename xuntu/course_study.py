"""独立课程复习。目录只读取索引与已发布正文；读取原件时才加载该文件。"""
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re

import pymupdf
from pptx import Presentation

from .auth_service import Permission, utc_now
from .engine.retrieval import _materials

_DB_TITLES = dict(zip(('1.1', '1.2', '1.3', '1.4', '2.1', '2.2', '2.3', '2.4'),
                      ('导论', '关系模型与关系代数', 'ER 建模', '逻辑设计', 'SQL', 'SQL JOIN', '设计方法', '规范化')))


def natural_key(name):
    return [int(v) if v.isdigit() else v.casefold() for v in re.split(r'(\d+)', name)]


def _chapter_title(cid, name):
    if not name:
        return '课程正文'
    from .engine.course_bank import chapters
    chapter = chapters(cid).get(name)
    if chapter:
        return chapter['title']
    number = name.split()[0]
    if cid == 'database' and number in _DB_TITLES:
        return f'{number}  {_DB_TITLES[number]}'
    return Path(name).stem


def _sources(service, course, documents):
    """已撤回的页不能靠残留的原件记录重新出现在目录中。"""
    cid = course['id']
    pages = defaultdict(dict)
    for p in _materials(course, include_empty=True):
        if p['content']:
            pages[p['file_name']][p['page_number']] = p
        elif (cid, p['file_name']) in documents:
            pages.setdefault(p['file_name'], {})
    for name in sorted(pages, key=natural_key):
        group = pages[name]
        doc = documents.get((cid, name))
        original = service._originals.get(next(iter(group.values()))['id']) if not doc else None
        if doc:
            source, key, digest = 'imported', 'imported:' + doc['id'], doc['digest']
        elif original and all(service._originals.get(p['id'], (None,))[0] == p for p in group.values()):
            source, key, digest = 'builtin', f'builtin:{cid}/{name}', original[2].hex()
        else:
            source, key = 'text', f'text:{cid}:{name or "body"}'
            digest = sha256(repr([(n, p['content']) for n, p in group.items()]).encode()).hexdigest()
        kind = Path(name).suffix[1:].lower() if source != 'text' else 'text'
        yield {'course_id': cid, 'source_key': key, 'source_kind': source, 'digest': digest,
               'file_name': name, 'kind': kind, 'title': _chapter_title(cid, name),
               'page_count': max(group, default=1) if name else 1}, group


def _catalog(service, conn, uid, course_id=None):
    docs = {(r['course_id'], r['file_name']): r for r in conn.execute(
        'SELECT id,course_id,file_name,digest FROM document_sources WHERE (? IS NULL OR course_id=?)',
        (course_id, course_id))}
    saved = {(r['course_id'], r['source_key'], r['digest']): r for r in conn.execute(
        'SELECT * FROM study_positions WHERE user_id=?', (uid,))}
    for course in conn.execute('SELECT id,title,tag,content FROM courses WHERE published=1 '
                               'AND (? IS NULL OR id=?) ORDER BY rowid', (course_id, course_id)):
        for entry, group in _sources(service, course, docs):
            row = saved.get((entry['course_id'], entry['source_key'], entry['digest']))
            entry.update(last_page=row['last_page'] if row else 1, completed=bool(row and row['completed']),
                         updated_at=row['updated_at'] if row else '')
            yield course, entry, group


def _resolve(service, conn, uid, key, digest=None, course_id=None):
    if not isinstance(key, str):
        raise ValueError('请选择章节。')
    if key.startswith('imported:'):
        row = conn.execute('SELECT course_id FROM document_sources WHERE id=?', (key[9:],)).fetchone()
        if not row or course_id and row[0] != course_id:
            raise ValueError('原件不存在或不属于当前课程。')
        course_id = row[0]
    for _, entry, group in _catalog(service, conn, uid, course_id):
        if entry['source_key'] == key:
            if digest is not None and digest != entry['digest']:
                raise ValueError('课件版本已变化，请重新打开章节。')
            return entry, group
    raise ValueError('章节不存在、课程已下架或来源已变化。')


def _read(service, conn, entry, group):
    if entry['source_kind'] == 'text':
        return None
    if entry['source_kind'] == 'imported':
        data = conn.execute('SELECT original FROM document_sources WHERE id=? AND course_id=?',
                            (entry['source_key'][9:], entry['course_id'])).fetchone()[0]
    else:
        path = service._originals[next(iter(group.values()))['id']][1]
        if path.resolve() != path:
            raise ValueError('内置课件路径已改变。')
        data = path.read_bytes()
    if sha256(data).hexdigest() != entry['digest']:
        raise ValueError('原件完整性校验失败，请重新导入。')
    return data


def _count(data, entry):
    if data is None:
        return entry['page_count']
    if entry['kind'] == 'pdf':
        with pymupdf.open(stream=data, filetype='pdf') as doc:
            return doc.page_count
    return len(Presentation(BytesIO(data)).slides)


class CourseStudyMixin:
    def list_study_courses(self, source='all'):
        if source not in ('all', 'imported', 'builtin', 'text'):
            raise ValueError('未知的课程来源。')
        stamp = self._stamp()
        with self.db.transaction() as conn:
            uid = self._guard(stamp, conn, Permission.LEARN)['id']
            groups = {}
            for course, entry, _ in _catalog(self, conn, uid):
                cid, origin = course['id'], entry['source_kind']
                if source != 'all' and origin != source:
                    continue
                item = groups.setdefault((cid, origin), {
                    'id': cid, 'title': '数据库' if cid == 'database' and course['title']=='database' else course['title'],
                    'tag': course['tag'], 'source_kind': origin, 'counts': Counter(), 'source_count': 0,
                    'completed': 0, 'updated_at': ''})
                item['counts'][entry['kind']] += 1
                item['source_count'] += 1
                item['completed'] += entry['completed']
                item['updated_at'] = max(item['updated_at'], entry['updated_at'])
            for item in groups.values():
                item['summary'] = ' · '.join(f"{n} 份 {k.upper() if k != 'text' else '正文'}"
                                              for k, n in sorted(item['counts'].items()))
            return sorted(groups.values(), key=lambda c: ('imported','text','builtin').index(c['source_kind']))

    def list_chapters(self, course_id, source='all'):
        stamp = self._stamp()
        with self.db.transaction() as conn:
            uid = self._guard(stamp, conn, Permission.LEARN)['id']
            return [entry for _, entry, _ in _catalog(self, conn, uid, course_id)
                    if source == 'all' or entry['source_kind'] == source]

    def open_chapter(self, source_key, page=None, *, digest=None, course_id=None):
        stamp = self._stamp()
        with self.db.transaction() as conn:
            uid = self._guard(stamp, conn, Permission.LEARN)['id']
            entry, group = _resolve(self, conn, uid, source_key, digest, course_id)
            data = _read(self, conn, entry, group)
        total = _count(data, entry)
        number = page if page is not None else min(entry['last_page'], total)
        if type(number) is not int or not 1 <= number <= total:
            raise ValueError('页码超出课件范围。')
        self._page_counts[entry['digest']] = total
        return {**entry, 'page': number, 'page_number': number if entry['file_name'] else None,
                'page_count': total, 'data': data, 'pages': {n or 1: p['content'] for n, p in group.items()} or {1: ''}}

    def save_position(self, source_key, page, *, digest=None, course_id=None):
        if type(page) is not int or page < 1:
            raise ValueError('页码无效。')
        return self._save_reading(source_key, digest, course_id, page, None)

    def set_read_complete(self, source_key, done=True, *, digest=None, course_id=None):
        if type(done) is not bool:
            raise ValueError('完成状态无效。')
        return self._save_reading(source_key, digest, course_id, None, done)

    def _save_reading(self, key, digest, course_id, page, done):
        stamp = self._stamp()
        with self.db.transaction(write=True) as conn:
            uid = self._guard(stamp, conn, Permission.LEARN)['id']
            entry, group = _resolve(self, conn, uid, key, digest, course_id)
            if page is not None:
                total = self._page_counts.get(entry['digest'])
                if total is None:
                    total = _count(_read(self, conn, entry, group), entry)
                if page > total:
                    raise ValueError('页码超出课件范围。')
                entry['last_page'] = page
            if done is not None:
                entry['completed'] = done
            entry['updated_at'] = utc_now()
            conn.execute('''INSERT INTO study_positions(user_id,course_id,source_key,digest,last_page,completed,updated_at)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,course_id,source_key,digest) DO UPDATE SET
                last_page=excluded.last_page,completed=excluded.completed,updated_at=excluded.updated_at''',
                (uid, entry['course_id'], key, entry['digest'], entry['last_page'], entry['completed'], entry['updated_at']))
            return entry
