"""离线课程题库：只从随包目录加载，题目须与已发布版本的文件、页码及引文一致。"""
from functools import lru_cache
import json

from ..config import ROOT

BANKS = frozenset(('cloud', 'embedded', 'os', 'cryptography', 'ml', 'python', 'sql', 'http', 'data'))


@lru_cache(maxsize=len(BANKS))
def chapters(course_id):
    if course_id not in BANKS:
        return {}
    path = ROOT / 'resources' / 'exam' / (course_id + '.json')
    data = json.loads(path.read_text(encoding='utf8'))
    ids = set()
    for name, chapter in data.items():
        for q in chapter['items']:
            options = q['options']
            if (q['id'] in ids or not q['id'].startswith(chapter['id'] + '.')
                    or q['page'] < 1 or len(q['quote'].strip()) < 6
                    or q['difficulty'] not in (1, 2, 3) or not q['zh'] or not q['en']
                    or not q['explanation'] or options and (not 2 <= len(options) <= 6
                    or len(set(options)) != len(options))):
                raise ValueError(f'题库配置错误：{course_id} / {name} / {q["id"]}')
            ids.add(q['id'])
    return data


def available(page, difficulty=0):
    chapter = chapters(page['course_id']).get(page['file_name'])
    if chapter:
        for q in chapter['items']:
            if (q['page'] == page['page_number'] and difficulty in (0, q['difficulty'])
                    and q['quote'] in page['content']):
                yield q
