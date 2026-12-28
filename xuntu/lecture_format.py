"""讲义示例的 Markdown 排版；引文和来源解析会避开围栏代码。"""
import re


_FENCE_LINE = re.compile(r'(?m)^ {0,3}(\x60{3,}|~{3,})([^\r\n]*)')
_LABELS = {'python': 'Python', 'py': 'Python', 'sql': 'SQL', 'sqlite': 'SQLite',
           'javascript': 'JavaScript', 'bash': 'Bash', 'pseudocode': '伪代码'}


def without_code(text):
    """遮住围栏中的内容，同时保留行和索引，便于在原文中截取引文。"""
    parts = []
    start = previous = 0
    opened = None
    for match in _FENCE_LINE.finditer(text):
        fence, tail = match.groups()
        if opened:
            if fence[0] == opened[0] and len(fence) >= len(opened) and not tail.strip():
                parts.append(re.sub(r'[^\r\n]', ' ', text[start:match.end()]))
                previous = match.end()
                opened = None
        elif fence[0] != chr(96) or chr(96) not in tail:
            start = match.start()
            parts.append(text[previous:start])
            opened = fence
    rest = text[start:] if opened else text[previous:]
    parts.append(re.sub(r'[^\r\n]', ' ', rest) if opened else rest)
    return ''.join(parts)


def _code_block(text, language):
    mark = chr(96)
    width = max(3, 1 + max((len(run) for run in re.findall(r'\x60+', text)), default=0))
    fence = mark * width
    return f"{fence}{language}\n{text.strip(chr(10) + chr(13))}\n{fence}"


def example_markdown(example):
    language = example['language'].lower()
    label = _LABELS.get(language, language.upper())
    title = ' '.join(example['title'].split())
    return '\n\n'.join((
        f'### 代码示例：{title}',
        example['setup'],
        f'**示例代码 · {label}**',
        _code_block(example['code'], language),
        '**预期输出**',
        _code_block(example['output'], 'text'),
        '**关键步骤**',
        example['explanation'],
    ))
