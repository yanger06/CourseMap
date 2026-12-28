"""为模型去掉课件页边装饰，保留存档原文、代码和公式。"""
import re


_PAGE_MARK = re.compile(r'(?:\d{1,3}\.(?:\d{1,3}|\*)|第\s*\d+\s*页|(?:slide|page)\s+\d+(?:\s*/\s*\d+)?)', re.I)
_FOOTER = re.compile(
    r'(?:.{0,80}©\s*(?:19|20)\d{2}(?:\s*(?:[-–]\s*)?(?:all rights reserved\.?|版权所有[。.]?))?'
    r'|(?:copyright\s+(?:©\s*)?(?:19|20)\d{2}).{0,70}'
    r'|.{3,95}\s+[–—-]\s+\d+(?:st|nd|rd|th)\s+edition'
    r'|all rights reserved\.?)', re.I)
_DECORATIVE = frozenset('•●○■□▪▫►▸▶◆◇➤➢↘↗↙↖÷')


def clean_source_text(text):
    lines = text.splitlines(keepends=True)
    result = []
    for i, line in enumerate(lines):
        token = line.strip()
        at_margin = i < 3 or i >= len(lines) - 3
        if (_FOOTER.fullmatch(token) or (at_margin and _PAGE_MARK.fullmatch(token))
                or (token and all(ch in _DECORATIVE or ch.isspace() for ch in token)
                    and token != '÷')):
            continue
        # 部分课件会将列表字形误提取为单独的 ÷。紧邻文本行时才视为列表标记。
        if token == '÷' and any(c.isalpha() for c in (lines[i+1] if i+1 < len(lines) else '')):
            continue
        result.append(line)
    return ''.join(result).strip('\r\n')
