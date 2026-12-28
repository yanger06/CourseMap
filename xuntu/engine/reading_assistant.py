"""双语阅读：保留原文偏移，模型只负责本次选区的译文或说明。"""
import re

from .cloud import ERRORS
from .source_text import clean_source_text
from .course_lexicon import expand_query
from .topic_registry import REGISTRY

GLOSSARY = {'transitive dependency': '传递依赖', 'primary key': '主键', 'foreign key': '外键',
            'attribute': '属性', 'relation': '关系', 'inner join': '内连接', 'outer join': '外连接',
            'natural join': '自然连接', 'cartesian product': '笛卡尔积', 'redundancy': '冗余',
            'partial dependency': '部分依赖', 'second normal form': '第二范式'}


def extract_terms(text, course_id):
    terms = {}
    plan = expand_query(text, course_id)
    for key, title in zip(plan['concepts'], plan['canonical']):
        topic = REGISTRY.get(key)
        if topic and course_id not in topic.course_ids:
            continue
        aliases = topic.aliases if topic else plan['terms']
        english = next((a for a in aliases if a.isascii() and a != title), '')
        if english:
            terms[english] = topic.title if topic else title
    if course_id in ('database', 'sql'):
        terms.update({k: v for k, v in GLOSSARY.items() if k in text.casefold()})
    return terms


def limited(text):
    return len(''.join(clean_source_text(text).split())) < 45


def chunks(text, start, end):
    if not (type(start) is int and type(end) is int and 0 <= start < end <= len(text)):
        raise ValueError('请在原文区重新选取文字。')
    while start < end:
        stop = min(end, start + 1200)
        if stop < end:
            split = text.rfind('\n', start + 500, stop)
            if split > start:
                stop = split + 1
        if text[start:stop].strip():
            yield {'start': start, 'end': stop, 'quote': text[start:stop]}
        start = stop


def process(tutor, task, text, start, end, question, imported, timeout, active, *, focus=''):
    if limited(text):
        raise ValueError('本页可读文字有限，请核对图示；仍可收藏或记笔记。')
    if tutor is None:
        raise ValueError('离线模式下不能翻译或讲解，可查本地术语、收藏和记笔记。')
    if tutor.is_cloud and imported and not tutor.allow_imported:
        raise ValueError('未授权发送导入课件。可在用户设置中为本次会话授权。')
    parts = list(chunks(text, start, end))
    if not parts or len(parts) > 12:
        raise ValueError('请选择一段较短的有效原文。')
    instruction = {
        'translate': ('把和本页主题相关的教学内容译成自然的中文，按原有标题和条目组织。'
                      '若给了 focus，以它为优先，同时保留理解正文所需的定义、条件、步骤、因果、例子和图表标签。'
                      '略去页码、版权页脚、课件模板文字、重复标题、孤立箭头或列表符号及明显的识别乱码。'
                      '不要朗读杂字符；断行明确时可合并，不确定的残缺内容不猜译。只给译文，不额外发散。'),
        'explain': '用中文说明本页文字和术语，忽略页码、页眉页脚和明显乱码。',
        'question': '只依据所给文字用中文回答问题，忽略页码、页眉页脚和明显乱码。',
    }[task]

    def validate(data):
        if (set(data) != {'answer'} or not isinstance(data['answer'], str)
                or not 1 <= len(data['answer'].strip()) <= 6000):
            raise ValueError('回答为空或结构有误。')

    requests = [(part, clean_source_text(part['quote'])) for part in parts]
    requests = [(part, clean) for part, clean in requests if clean.strip()]
    if not requests:
        raise ValueError('所选文字没有可翻译或讲解的正文，请对照原页重新选择。')
    try:
        for part, clean in requests:
            data = tutor.study_request('reading_' + task, instruction +
                '保留有意义的代码、变量名、表名、公式、单位和运算符。没有依据时直说。仅返回 {"answer":"中文内容"}。',
                {'source': clean, 'question': question, 'focus': focus[:150]}, timeout, validate,
                imported=imported, active=active)
            part['answer'] = data['answer']
    except ERRORS:
        raise ValueError('模型请求未完成或回复无效，请检查授权和连接后重试。') from None
    return [part for part, _ in requests]


def translate_selection(tutor, text, start, end, *, imported, timeout, active):
    return process(tutor, 'translate', text, start, end, '', imported, timeout, active)


def explain_page(tutor, text, *, imported, timeout, active):
    return process(tutor, 'explain', text, 0, len(text), '', imported, timeout, active)
