"""共用课程目录的版本与归属校验。组卷只读取本次选中的原件。"""
from io import BytesIO

import pymupdf
from pptx import Presentation

from .auth_service import Permission
from .course_study import _catalog, _read
from .engine.retrieval import clean_page_text, _slide_lines
from .engine.exam import validate_item


def pages_for(service, course_id, keys, page=None):
    session = service._stamp()
    result = {}
    selected = set(keys)
    if page is not None and (len(selected) != 1 or type(page) is not int or page < 1):
        raise ValueError('随堂题限当前章节的指定页。')
    with service.db.transaction() as conn:
        uid = service._guard(session, conn, Permission.LEARN)['id']
        for _, entry, group in _catalog(service, conn, uid, course_id):
            key = entry['source_key']
            if key not in selected:
                continue
            selected.remove(key)
            if entry['kind'] == 'text':
                continue  # 纯正文没有可复核的物理页
            data = _read(service, conn, entry, group)
            if entry['kind'] == 'pdf':
                with pymupdf.open(stream=data, filetype='pdf') as doc:
                    raw = {n: doc[n-1].get_text('text') for n in group if 1 <= n <= len(doc)
                           and page in (None, n)}
            else:
                raw = {i: '\n'.join(_slide_lines(s.shapes))
                       for i, s in enumerate(Presentation(BytesIO(data)).slides, 1) if i in group}
            for n, body in raw.items():
                if page in (None, n) and clean_page_text(body) == group[n]['content']:
                    result[key, n] = {**entry, 'page_number': n, 'content': group[n]['content'],
                                      'imported': entry['source_kind'] == 'imported'}
    if selected:
        raise ValueError('选章不属于当前课程或已下架。')
    return result


def verify_sources(service, conn, uid, course_id, items):
    required = {i['source_refs'][0]['source_key'] for i in items}
    pages = {}
    for _, entry, group in _catalog(service, conn, uid, course_id):
        if entry['source_key'] in required:
            for n, p in group.items():
                pages[entry['source_key'], n] = {**entry, 'page_number': n, 'content': p['content']}
    for item in items:
        validate_item(item, pages)
