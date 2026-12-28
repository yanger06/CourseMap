"""Build the offline 循图 course set: python -B tools/build_courses.py.

PAGE_MAP maps each persistent topic ID to (path under resources/courses, 1-based
page or slide). Each file starts directly with its first lesson. No cover offset.
PDFs embed subsets of MuPDF's bundled fonts. Slides use editable Office
text and vector shapes, with no installed font or office suite needed to build.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Callable
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pymupdf as pdf
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from xuntu.engine.topics import COURSES, TOPICS

OUTPUT = ROOT / 'resources' / 'courses'
FILES = {cid: f'{cid}/{cid}.{"pptx" if cid == "http" else "pdf"}' for cid in COURSES}
ORDER = {cid: tuple(t for t in TOPICS if t.startswith(cid + '.')) for cid in COURSES}
PAGE_MAP = {tid: (FILES[cid], n) for cid, topics in ORDER.items()
            for n, tid in enumerate(topics, 1)}

# Shared page coordinates in points. Text positions denote baselines.
HANDOUT_SIZE = 710, 1114
SLIDE_SIZE = 1200, 820
INK, BODY, MUTED, RULE = '112936', '233E4B', '506873', 'CFDBDB'
NIGHT, MID, BLUEGREY, PALE = '102D40', '1D4054', '456174', 'C7DFE9'
WHITE, MINT, GOLD = 'FFFFFF', '86E7D3', 'FFD080'
PALETTES = {
    'python': ('006B65', 'E5F5F0'), 'sql': ('2456A7', 'EAF1FD'),
    'http': ('AD4122', 'FFF0E7'), 'ml': ('6247A7', 'F0ECFA'),
    'data': ('186B48', 'E8F4E9'),
}


@dataclass(frozen=True)
class Lesson:
    english: str
    concept: tuple[str, ...]    # section heading followed by typeset lines
    principle: tuple[str, ...]
    warning: tuple[str, ...]
    case: str
    illustrate: Callable[[Sheet], None]
    reading: tuple[str, str]
    question: str


@lru_cache(None)
def font(name):
    return pdf.Font(name)


@lru_cache(None)
def font_buffer(name):
    return font(name).buffer


def rgb(hex_color):
    return tuple(v / 255 for v in bytes.fromhex(hex_color))


class Sheet:
    """Shared drawing primitives. Fail on overflow, never shrink to fit."""

    def __init__(self, page, x=0, y=0):
        self.x, self.y = x, y
        self.page = page
        self.is_pdf = isinstance(page, pdf.Page)
        self.width, self.height = (page.rect.width, page.rect.height) if self.is_pdf else SLIDE_SIZE

    def shape(self, x, y, w, h, color, *, circle=False):
        x, y = x + self.x, y + self.y
        if self.is_pdf:
            draw = self.page.draw_oval if circle else self.page.draw_rect
            draw((x, y, x + w, y + h), color=None, fill=rgb(color))
        else:
            kind = MSO_SHAPE.OVAL if circle else MSO_SHAPE.RECTANGLE
            s = self.page.shapes.add_shape(kind, Pt(x), Pt(y), Pt(w), Pt(h))
            s.fill.solid()
            s.fill.fore_color.rgb = RGBColor.from_string(color)
            s.line.fill.background()
            for effect in s._element.xpath('p:style/a:effectRef'):
                effect.set('idx', '0')

    def dot(self, x, y, r, color):
        self.shape(x - r, y - r, 2 * r, 2 * r, color, circle=True)

    def line(self, x1, y1, x2, y2, color=BLUEGREY, weight=1.5):
        x1, y1 = x1 + self.x, y1 + self.y
        x2, y2 = x2 + self.x, y2 + self.y
        if self.is_pdf:
            self.page.draw_line((x1, y1), (x2, y2), color=rgb(color), width=weight)
        else:
            s = self.page.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Pt(x1), Pt(y1), Pt(x2), Pt(y2))
            s.line.color.rgb = RGBColor.from_string(color)
            s.line.width = Pt(weight)
            for effect in s._element.xpath('p:style/a:effectRef'):
                effect.set('idx', '0')

    def text(self, x, y, width, text, size=20, color=WHITE, *, bold=False, mono=False, center=False):
        x, y = x + self.x, y + self.y
        name = 'cjk' if not text.isascii() else 'cour' if mono else 'hebo' if bold else 'helv'
        f = font(name)
        length = f.text_length(text, fontsize=size)
        if length > width or x < 0 or x + width > self.width or y - size < 0 or y + size * .3 > self.height:
            raise ValueError(f'{text!r} needs {length:.1f} pt in ({x}, {y}, {width})')
        if not all(f.has_glyph(ord(c)) for c in text):
            raise ValueError(f'Unsupported glyph in {text!r}')
        if not self.is_pdf:
            self.slide_text(x, y, width, text, size, color, bold, mono, center)
            return
        if center:
            x += (width - length) / 2
        # Embed even the Base 14 faces: some readers substitute a condensed
        # system font for Courier. MuPDF reuses each font once registered.
        self.page.insert_font(fontname='xt' + name, fontbuffer=font_buffer(name))
        stroke = bold and name == 'cjk'
        self.page.insert_text((x, y), text, fontname='xt' + name,
                              fontsize=size, color=rgb(color), fill=rgb(color),
                              render_mode=2 if stroke or mono else 0, border_width=.026 if stroke else .012)

    def paragraph(self, x, y, width, lines, size, color, step=26):
        if self.is_pdf:
            for i, line in enumerate(lines):
                self.text(x, y + i * step, width, line, size, color)
        else:
            self.slide_text(x, y, width, '\n'.join(lines), size, color, step=step)

    def slide_text(self, x, y, width, text, size, color, bold=False, mono=False, center=False, step=31):
        # Keep paragraphs intact for readers sorting text boxes by (top, left).
        lines = text.splitlines()
        height = size * 1.38 + (len(lines) - 1) * step
        if len(lines) > 1 and any(font('cjk').text_length(line, fontsize=size) > width for line in lines):
            raise ValueError(f'Paragraph wider than {width} pt: {text}')
        box = self.page.shapes.add_textbox(Pt(x), Pt(y - size * 1.12), Pt(width), Pt(height))
        frame = box.text_frame
        frame.word_wrap = False
        frame.auto_size = MSO_AUTO_SIZE.NONE
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        for i, line in enumerate(lines):
            p = frame.add_paragraph() if i else frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if center else PP_ALIGN.LEFT
            p.space_after = p.space_before = Pt(0)
            if len(lines) > 1:
                p.line_spacing = Pt(step)
            run = p.add_run()
            run.text = line
            run.font.name = 'Courier New' if mono else 'Arial'
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.color.rgb = RGBColor.from_string(color)
            props = run._r.get_or_add_rPr()
            props.set('lang', 'zh-CN')
            east_asian = OxmlElement('a:ea')
            east_asian.set('typeface', 'Noto Sans CJK SC')
            props.append(east_asian)

    def code(self, y, lines, *, step=32, size=19):
        for i, line in enumerate(lines):
            self.text(0, y + i * step, 476, line, size, MINT if i == 0 else WHITE, mono=True)

    def table(self, y, widths, rows, *, height=40, highlight=None):
        """Small, ruled data table with a distinct header and optional focus row."""
        if sum(widths) != 476:
            raise ValueError(widths)
        for i, row in enumerate(rows):
            top = y + height * i
            if not i or i == highlight:
                self.shape(0, top, 476, height, MID if not i else MINT)
            elif i > 1 and i - 1 != highlight:
                self.line(0, top, 476, top)
            x = 0
            for w, value in zip(widths, row, strict=True):
                self.text(x + 3, top + height / 2 + 6, w - 6, value, 17 if not i else 19,
                          NIGHT if i == highlight else PALE if not i else WHITE,
                          center=True, bold=i == highlight)
                x += w


# Worked examples. All coordinates are authored in the same 476 pt figure area.
def collections(s):
    s.code(47, ['log = ["A", "B", "A"]', 'people = set(log)', 'count = {}',
                 'for name in log:', '    count[name] = count.get(name, 0) + 1'])
    s.table(216, [176, 150, 150], [('要回答的问题', '表达式', '结果'),
                                 ('借了几次？', 'len(log)', '3'),
                                 ('来了几人？', 'len(people)', '2'),
                                 ('A 借了几次？', 'count["A"]', '2')], height=38)


def exceptions(s):
    s.code(41, ['def days(raw):', '    try:', '        n = int(raw)',
                 '    except ValueError as err:', '        raise ValueError("days") from err',
                 '    if n <= 0:', '        raise ValueError("positive only")',
                 '    return n'], step=30)
    s.table(287, [110, 177, 189], [('输入', '"two"', '"0"'), ('出错处', '整数转换', '正数校验')])


def generator(s):
    s.code(44, ['def late(days):', '    for n in days:', '        if n > 0:',
                 '            yield n', 'g = late([0, 2, -1, 5])'])
    s.table(210, [170, 106, 200], [('依次执行', '结果', '执行位置'),
                                 ('next(g)', '2', '产出 2 后暂停'),
                                 ('list(g)', '[5]', '读到末尾'), ('list(g)', '[]', '仍在末尾')])


def ownership(s):
    s.text(0, 44, 476, 'SQLite  /  当前登录用户：7', 19, PALE)
    s.code(91, ['SELECT item FROM loans', 'WHERE id = ? AND owner_id = ?;'])
    s.text(0, 171, 476, '绑定顺序：(借单编号, 当前用户编号)', 19, WHITE)
    s.table(209, [134, 152, 190], [('单号 id', 'owner_id', '该用户查到的结果'),
                                 ('41', '7', '电钻'), ('42', '9', '空结果')], height=49)


def join(s):
    s.code(40, ['SELECT m.id, COUNT(l.id) AS n', 'FROM members AS m',
                 'LEFT JOIN loans AS l', '  ON l.owner_id = m.id', 'GROUP BY m.id;'], step=31)
    s.table(209, [110, 146, 110, 110], [('m.id', '匹配的 l.id', 'COUNT(*)', 'n'),
                                       ('7', '41, 43', '2', '2'), ('8', 'NULL', '1', '0')],
            height=49, highlight=2)


def index(s):
    s.code(45, ['CREATE INDEX ix_due', 'ON loans(owner_id, due_at);'])
    s.text(0, 127, 476, '索引中的相邻条目，按两列依次排序', 18, PALE)
    s.table(149, [128, 180, 168], [('owner_id', 'due_at', '扫描位置'),
                                 ('7', '2026-05-31', '起点之前'), ('7', '2026-06-08', '命中'),
                                 ('7', '2026-07-01', '到此停止'), ('8', '2026-06-03', '另一用户')],
            height=43, highlight=2)


def transaction(s):
    s.code(42, ['UPDATE stock SET qty = qty - 1', 'WHERE id = 8 AND qty > 0;'])
    s.text(0, 123, 476, 'PostgreSQL  /  读已提交，初始库存为 1', 18, PALE)
    s.table(152, [88, 194, 194], [('顺序', '事务 A', '事务 B'),
                                ('1', '更新 1 行', '等待同一行的锁'),
                                ('2', '写借单并提交', '重新检查条件'),
                                ('3', '已提交，库存为 0', '更新 0 行，回滚')], height=51)


def normalization(s):
    s.text(0, 41, 476, '拆分前：同一件工具的型号写了两遍', 19, PALE)
    s.table(64, [138, 160, 178], [('单号', '工具号', '型号'), ('41', 'D7', 'X2'), ('43', 'D7', 'X2')])
    s.text(0, 231, 476, '拆分后：借单按工具号关联工具表', 19, MINT)
    for x, rows in [(0, [('单号', '工具号'), ('41', 'D7'), ('43', 'D7')]),
                    (252, [('工具号', '型号'), ('D7', 'X2')])]:
        for i, row in enumerate(rows):
            if i == 0:
                s.shape(x, 251, 224, 38, MID)
            for j, val in enumerate(row):
                s.text(x + j * 112, 277 + 38 * i, 112, val, 18,
                       GOLD if val == 'D7' else WHITE, center=True)


def rest(s):
    s.text(0, 45, 476, 'PUT /loans/42/reminder', 23, MINT, mono=True)
    s.text(0, 81, 476, '{"enabled": true}', 21, WHITE, mono=True)
    s.text(0, 138, 476, '同一地址、同一请求体，连续发送两次。', 19, PALE)
    s.table(170, [108, 184, 184], [('请求', '响应状态', '提醒资源'),
                                 ('第一次', '201 Created', '新建并开启'),
                                 ('第二次', '204 No Content', '保持开启')], height=61)


def retries(s):
    s.text(0, 49, 476, 'GET /loans/42    |    总时限 1 000 ms', 20, MINT)
    # The three intervals and remaining budget share one scale: 0.45 pt/ms.
    start = 13
    for elapsed, span, color in [(0, 400, GOLD), (400, 100, BLUEGREY), (500, 300, MINT), (800, 200, MID)]:
        s.shape(start + elapsed * .45, 95, span * .45, 39, color)
    for elapsed in [0, 400, 500, 800, 1000]:
        x = start + elapsed * .45
        s.line(x, 135, x, 143, PALE)
        s.text(x - 22, 165, 44, str(elapsed), 16, PALE, center=True)
    for i, (c, duration, note) in enumerate([(GOLD, '400 ms', '首次请求超时，停止等待'),
                                            (BLUEGREY, '100 ms', '退避，暂不发送新请求'),
                                            (MINT, '300 ms', '第二次请求收到响应')]):
        y = 223 + 57 * i
        s.shape(10, y - 15, 16, 16, c)
        s.text(50, y, 108, duration, 20, WHITE, bold=True)
        s.text(164, y, 310, note)


def svm(s):
    s.text(0, 41, 476, '按重量 x 和长度 y 分类，圆点和方块表示两类。', 19, PALE)
    # Two support vectors have the same ordinate. x=3 bisects their segment.
    def point(x, y):
        return 40 + x * 66, 308 - y * 48

    s.text(19, 81, 16, 'y', 18, PALE)
    s.line(40, 71, 40, 308)
    s.shape(172, 71, 132, 237, MID)
    for x in [2, 3, 4]:
        px, _ = point(x, 0)
        s.line(px, 71, px, 308, GOLD if x == 3 else PALE, 3 if x == 3 else 1)
        s.text(px - 30, 343, 60, f'x = {x}', 19, GOLD if x == 3 else PALE, center=True)
    s.line(40, 308, 460, 308)
    s.text(463, 313, 13, 'x', 18, PALE)
    for x, y in [(.3, 3), (1.1, 1), (1.2, 4.2), (2, 2.5), (4, 2.5), (5.2, 1.4), (4.8, 4), (5.8, 3.3)]:
        px, py = point(x, y)
        if x in (2, 4):
            s.dot(px, py, 17, WHITE)
            s.dot(px, py, 15, NIGHT)
        if x < 3:
            s.dot(px, py, 8, MINT)
        else:
            s.shape(px - 8, py - 8, 16, 16, GOLD)


def evaluation(s):
    s.text(0, 45, 476, '100 笔借单，实际逾期 10 笔。', 20, PALE)
    s.table(71, [146, 165, 165], [('实际 / 预测', '预测逾期', '预测按时'),
                                 ('实际逾期', '8  TP', '2  FN'), ('实际按时', '12  FP', '78  TN')], height=57)
    s.text(0, 296, 476, '精确率 = 8 / (8 + 12) = 40%', 21, MINT, bold=True)
    s.text(0, 344, 476, '召回率 = 8 / (8 + 2) = 80%', 21, GOLD, bold=True)


def cross_validation(s):
    s.text(0, 42, 476, '四折交叉验证：每列是一组不重叠的样本', 19, PALE)
    for i in range(4):
        y = 72 + i * 52
        s.text(0, y + 26, 88, f'第 {i + 1} 轮', 18, PALE)
        for j in range(4):
            x = 93 + j * 97
            held = i == j
            s.shape(x, y, 91, 40, MINT if held else MID)
            s.text(x, y + 27, 91, '验证' if held else '训练', 18, NIGHT if held else WHITE, center=True)
    s.text(0, 320, 476, '验证准确率：70%、80%、65%、85%', 20)
    s.text(0, 362, 476, '四折均值 = (70 + 80 + 65 + 85) / 4 = 75%', 19, MINT)


def regression(s):
    s.text(0, 42, 476, '样本 (x, y) = (2, 6)，模型只学斜率 w。', 19, PALE)
    s.text(0, 86, 476, '损失 L(w) = (2w - 6)²     梯度 = 8(w - 3)', 20, WHITE)
    # Draw the actual loss curve, not a schematic unrelated to the numbers.
    def point(w):
        return 40 + (w - 1) * 97, 322 - 10 * (2 * w - 6) ** 2

    s.line(22, 322, 455, 322)
    curve = [point(1 + i / 25) for i in range(101)]
    s.page.draw_polyline([(s.x + x, s.y + y) for x, y in curve], color=rgb(MINT), width=3.5)
    for w, label, color in [(1, '1', GOLD), (2.6, '2.6', GOLD), (3, '3', MINT), (5, '5', PALE)]:
        x, y = point(w)
        s.text(x - 17, 352, 34, label, 18, color, center=True)
        if w != 5:
            s.dot(x, y, 6, color)
    s.text(450, 352, 26, 'w', 18, PALE)
    s.text(64, 163, 164, '起点 L = 16', 18, GOLD)
    s.text(225, 216, 195, '一步后 L = 0.64', 18, GOLD)
    s.line(211, 224, 195, 302, GOLD)


def cleaning(s):
    s.text(0, 39, 476, '原表 df 已按上报时间升序排列。', 19, PALE)
    s.table(63, [138, 164, 174], [('借单 id', '时长 h', '处理'), ('41', '2', '旧版本'),
                                 ('41', '3', '保留'), ('42', '待查', '转成缺失值')], height=39)
    s.code(267, ['d = df.drop_duplicates("id",', '    keep="last").copy()',
                 'd["h"] = pd.to_numeric(d["h"],', '    errors="coerce")'], step=30)


def charts(s):
    s.text(0, 39, 476, '本月：甲站 20 笔中逾期 6 笔，乙站 50 笔中有 8 笔。', 18, PALE)
    for y, title, values, maximum, unit in [(84, '逾期笔数', [6, 8], 10, ' 笔'),
                                            (241, '逾期率', [30, 16], 40, '%')]:
        s.text(0, y, 176, title, 20, WHITE, bold=True)
        s.text(286, y, 185, f'量程：0 到 {maximum}{unit}', 16, PALE, center=True)
        for i, value in enumerate(values):
            top = y + 23 + i * 43
            w = value / maximum * 340
            s.text(0, top + 19, 62, ['甲站', '乙站'][i], 18, WHITE)
            s.shape(62, top, 340, 23, MID)
            s.shape(62, top, w, 23, [MINT, GOLD][i])
            s.text(410, top + 19, 66, f'{value}{unit}', 18, WHITE, center=True)


LESSONS = {
    'python.collections': Lesson(
        'Built-in collections: list, tuple, dict, set',
        ('记录顺序、成员还是次数？',
         '列表 list 按位置保存元素，能修改，也能保留重复的借阅记录。',
         '元组 tuple 的各位置不能重新赋值，适合表示一条记录，如 (单号, 工具号)。'),
        ('按位置取值，按键查找',
         '集合 set 只保留不同的元素。字典 dict 把键映射到值，可用人名查借阅次数。',
         '查找时，字典和集合先按哈希值定位，再比较键或元素是否相等。',
         '它们要求键或元素可哈希。哈希分布良好时，查找的平均时间为 O(1)。'),
        ('集合不能还原借阅顺序',
         '直接用 set 去重，不保证按首次出现的顺序返回读者。',
         '在 Python 3.7 及以上，可用 list(dict.fromkeys(log)) 得到 ["A", "B"]。'),
        '三次借阅，来了几个人？', collections,
        ('第一次遇到 A，get 用默认值 0 开始计数。',
         '第三条记录仍是 A，同一个键的值从 1 变成 2。'),
        '两位同名读者都叫 A，现有的 count 会如何记录他们？\n怎样改造字典的键，才能分别统计两人的借阅次数？'),

    'python.exceptions': Lesson(
        'Exception handling: try, except, finally',
        ('让调用者知道哪里失败了',
         '异常会打断当前执行路径。Python 先在当前层寻找匹配的 except 子句。',
         '若找不到，异常就沿调用栈向外传。校验借期时应区分格式错误与天数越界。'),
        ('只捕获能够处理的错误',
         '把字符串转整数的操作放进 try，精确捕获 ValueError。',
         '用 raise ... from err 保留原始原因。try 正常执行完毕才进入可选的 else。',
         '离开整个 try 语句前会执行 finally，适合用来释放已经获得的资源。'),
        ('出错不等于借期为零',
         '不要用不指定类型的 except 吞掉所有异常再返回 0。',
         '这样既掩盖了真正的出错原因，又可能让上层把 0 当成合法借期。'),
        '校验用户输入的借期', exceptions,
        ('传入 "3" 会返回整数 3。传入 "0" 时转换成功，',
         '但随后的范围检查仍会拒绝这次输入。'),
        '如果调用者传入 None，int(None) 抛出的是什么异常？\n它会被这里的 except 捕获吗？应该在哪一层检查输入类型？'),

    'python.functions': Lesson(
        'Functions, iterators and generators',
        ('一次只交出一个结果',
         '迭代器 iterator 保存读取进度。next 取下一项，耗尽时抛出 StopIteration。',
         '含 yield 的普通函数是生成器函数，调用它会得到一个生成器 generator。'),
        ('暂停时保留局部变量',
         '调用 late 时先创建生成器，并不立刻遍历列表。第一次 next 才进入循环。',
         '遇到 yield 就交出当前值并暂停。再次取值时，从暂停处继续执行。',
         '这样可以边读边算，不必先存下全部筛选结果。函数结束后迭代器耗尽。'),
        ('已读完的迭代器不会倒带',
         '如果要再遍历一遍，用原列表重新调用 late，创建一个新的生成器。',
         '若输入本身只能读取一次，就要在第一次遍历时缓存需要复用的结果。'),
        '筛出逾期天数为正的借单', generator,
        ('0 和 -1 不满足条件。第一步已经取走 2，',
         '所以第一次 list(g) 只会收集剩余的 5。'),
        '在表中三步之后再调用 next(g, 0)，会返回什么？\n如果省略第二个参数，程序又会怎样？'),

    'sql.ownership': Lesson(
        'SQL: parameter binding and record ownership',
        ('单号定位记录，用户决定范围',
         '一张借单有唯一单号 id，也有记录归属字段 owner_id。',
         '知道单号不代表借单属于本人。查询“我的借单”必须同时匹配两个字段。'),
        ('参数绑定与归属检查各管一件事',
         '参数化查询把 SQL 与输入值分开提交。SQLite 按顺序将值绑定到问号。',
         '第一个参数是要查看的单号；第二个由服务端从已确认的登录身份取得。',
         '两个条件用 AND 连接，只返回单号正确且确实属于当前用户的记录。'),
        ('更新和删除也要限定范围',
         '只按 id 更新会跳过归属检查。写操作也应带上 owner_id 条件。',
         '核对受影响的行数。若没有记录符合条件，不应向用户报告修改成功。'),
        '读者 7 查看自己的借单', ownership,
        ('绑定 (41, 7) 返回电钻；绑定 (42, 7) 返回零行。',
         '零行本身不能区分单号不存在与不属于本人。'),
        '把查询条件改成 WHERE id = ?，保留参数绑定。\n用户 7 查单号 42 时会发生什么？哪一项检查消失了？'),

    'sql.join': Lesson(
        'LEFT JOIN, GROUP BY and COUNT',
        ('先决定哪些人不能漏掉',
         '关联查询用共同的键把多张表的行配对。读者可能有多笔借单或没有借单。',
         '统计全体读者时，用读者表做左表，借单表做右表。'),
        ('先关联，再按读者分组',
         'LEFT JOIN 保留所有左表行。没有匹配时，右表的列用 NULL 补齐。',
         'GROUP BY 按读者编号分组。COUNT(l.id) 只统计非空的借单主键。',
         'COUNT(*) 则把补出来的那一行也算进去，导致零借阅被误记为一次。'),
        ('筛选条件的位置会改变结果',
         '如果只统计未归还的借单，可以在 ON 的连接条件后追加',
         "AND l.status = 'open'。这样只筛选右侧借单，仍保留零借阅的读者。"),
        '没有借单的人也要出现在报表里', join,
        ('读者 7 匹配两张借单，两个计数结果都是 2。',
         '读者 8 没有匹配，COUNT(*) 是 1，实际借阅次数是 0。'),
        "若把 l.status = 'open' 改放到 WHERE 中，\n读者 8 还在结果里吗？请用 NULL 参与比较时的结果解释。"),

    'sql.index': Lesson(
        'B+ tree indexing and query optimization',
        ('让要找的记录在索引中相邻',
         'B+树索引的叶子按键排序。查找时从根逐层缩小范围，定位到起始键。',
         '接着沿叶子顺序读取。复合索引先按首列排序，首列相同再按次列排序。'),
        ('先固定用户，再圈定日期区间',
         '查用户 7 六月到期的借单。先限定 owner_id = 7，再对 due_at 做范围查询：',
         "due_at >= '2026-06-01' AND due_at < '2026-07-01'。",
         '左闭右开的区间覆盖整个六月，也不会把七月的第一笔算进来。'),
        ('索引也要付出维护成本',
         '额外的索引占用空间，插入或更新数据时也要维护索引中的条目。',
         '用 EXPLAIN 看执行计划，再用真实数据比较建索引前后的查询耗时。'),
        '定位一名用户六月到期的工具', index,
        ('从键 (7, 2026-06-01) 开始找，读到 6 月 8 日。',
         '遇到 7 月 1 日即停止，不必继续扫描用户 8 的条目。'),
        '改查所有用户六月到期的借单，目标条目还会相邻吗？\n如果这类查询更频繁，你会怎样排列复合索引的两列？'),

    'sql.transaction': Lesson(
        'Transactions: ACID and isolation levels',
        ('扣库存与写借单是同一件事',
         '事务把多条语句合为一个工作单元。ACID 指原子性、一致性、隔离性',
         '和持久性。其中，原子性让扣库存与写借单一起提交，或一起回滚。'),
        ('并发时让数据库检查余量',
         '隔离级别决定事务能看到哪些并发修改。以 PostgreSQL 的读已提交为例：',
         '两个事务更新同一行时，后者会等待持锁的事务结束。如果前者提交，',
         '后者会用最新版的行重新判断 WHERE 条件，只有满足条件才继续更新。'),
        ('更新零行不是一笔成功借阅',
         '从 BEGIN 开始，只有扣减一行才写借单，写单成功后用 COMMIT 提交。',
         '若扣减零行或写单失败，执行 ROLLBACK 回滚，避免库存和借单不符。'),
        '两个人同时借最后一把电钻', transaction,
        ('A 把库存从 1 减到 0。B 等待结束后看到 0，',
         '不再满足 qty > 0，因此没有第二笔借单。'),
        '如果 A 已扣减库存，却在写借单时失败并回滚，\n等待中的 B 还能借到电钻吗？请逐步说明库存如何变化。'),

    'sql.normalization': Lesson(
        'Database normalization: 3NF and BCNF',
        ('一件事实应该由哪个键决定？',
         '若相同的 X 总对应相同的 Y，就有函数依赖 X → Y。假设每单只借一件工具，',
         '且工具型号固定，则单号决定工具号，工具号又决定型号。'),
        ('用函数依赖判断是否要拆表',
         '超键唯一标识行，不能再删列的超键是候选键。对非平凡依赖 X → A，',
         '第三范式 3NF 要求 X 是超键或 A 属于某个候选键。BCNF 要求 X 是超键。',
         '原表中工具号不是超键，型号也不属于候选键，因此连 3NF 都不满足。'),
        ('先核对业务规则',
         '如果工具会更换型号，而借单必须保留借出时的型号，依赖关系就变了。',
         '这时只查当前工具表会改写历史，需要另存借出时的版本信息。'),
        '同一把电钻，先后借出两次', normalization,
        ('工具号是工具表的主键，也是借单表的外键。',
         '两表按工具号连接，可还原拆分前的两行。'),
        '若一张借单能包含多件工具，单号还能唯一定位明细行吗？\n同一件工具在一张单上只出现一次，可怎样选择明细表的键？'),

    'http.rest': Lesson(
        'HTTP methods and RESTful API design',
        ('先定义资源，再选请求方法',
         'HTTP 是请求与响应的通信协议。REST 是一种',
         '架构风格。设计应用程序接口 API 时，可以把',
         '某张借单的到期提醒看作有独立地址的资源。'),
        ('比较最终状态，而非响应字样',
         '用 GET 读取提醒，用 PUT 把它设为指定状态。',
         '幂等指同一请求执行多次，预期的服务端效果',
         '与执行一次相同。响应的状态码却可以不同。',
         '每次请求都应携带处理它所需的身份信息。'),
        ('设置状态与切换状态不同',
         '“设为开启”重复执行仍是开启；“切换开关”',
         '执行两次会回到原状，不能直接当作幂等操作。'),
        '为借单 42 开启到期提醒', rest,
        ('起初没有提醒，首次创建返回 201。再次提交',
         '后仍只有一条提醒，返回 204 且无响应体。'),
        '如果第一次响应在途中丢失，客户端再次发出同样的 PUT，随后用 GET 应读到什么？'),

    'http.async': Lesson(
        'Asynchronous I/O: timeout and retry',
        ('等待网络时让出执行权',
         '在 asyncio 中，协程用 await 等待未完成的',
         '网络操作，事件循环可转去处理其他就绪任务。',
         '并发请求能重叠等待，但不会缩短单次传输。'),
        ('把退避也算进总时限',
         '先设总截止时间，每次尝试前重新计算余量。',
         '单次超时不能超过余量，重试前的等待也计时。',
         '遇到 503 等暂时故障，可逐次加倍等待时间，',
         '再加随机抖动，避免多个客户端同时重试。'),
        ('超时不代表服务端没有执行',
         '限制并发数与尝试次数。对可能重复创建借单',
         '的请求，先确认服务端支持幂等键再自动重试。'),
        '一秒内能否拿到借单详情？', retries,
        ('第二次请求开始时还剩 500 ms。最终总耗时',
         '为 400 + 100 + 300 = 800 ms，余量 200 ms。'),
        '若退避变成 350 ms，第二次请求最多还能等多久？原来的 300 ms 响应能赶上吗？'),

    'ml.svm': Lesson(
        'Support vector machine: margin and kernel',
        ('能分开的直线不止一条',
         '线性支持向量机用超平面划分两类样本。对线性可分的数据，硬间隔 SVM',
         '让离边界最近的样本到边界的距离尽可能大，这就是最大间隔。'),
        ('少数关键样本决定边界',
         '硬间隔下，贴着间隔带两侧的样本就是支持向量。软间隔允许部分样本',
         '进入间隔带，甚至分错类。惩罚系数 C 越大，违反间隔约束的代价越高。',
         '核函数计算特征空间中的内积，让 SVM 能在原空间构造非线性边界。'),
        ('量纲会改变距离',
         '金额以元还是分计量，会改变特征之间的相对尺度，从而改变距离。',
         '用训练集拟合标准化参数，再用同一组参数变换验证集和测试集。'),
        '两类工具的线性分界', svm,
        ('白圈标出两个支持向量，分别位于 x = 2 和 x = 4。',
         '中线 x = 3 到它们的距离各为 1，间隔带的宽度为 2。'),
        '如果把分界线平移到 x = 3.5，样本仍能分对吗？\n离它最近的样本距离变为多少？为什么原来的分界更合适？'),

    'ml.evaluation': Lesson(
        'Classification: precision, recall and F1',
        ('先说清哪一类是正类',
         '把“逾期”定义为正类。混淆矩阵按实际类别和预测类别交叉计数。',
         'TP 是命中，FP 是误报，FN 是漏报，TN 是正确排除的负例。'),
        ('精确率和召回率的分母不同',
         '精确率 P 问发出的提醒有几成命中；召回率 R 问实际逾期有几成被发现。',
         '二者的调和平均 F1 = 2PR / (P + R)。任一指标很低，F1 都会受影响。',
         '降低分类阈值会把更多借单标为正类，往往能减少漏报，也可能增加误报。'),
        ('别只看准确率',
         '本例若把所有借单都预测为按时，准确率有 90%，却漏掉全部逾期单。',
         '如果任务是提前发现逾期，这个召回率为 0 的模型就没有预警作用。'),
        '逾期提醒发得准不准？', evaluation,
        ('发了 20 次提醒，命中 8 次；10 笔逾期漏了 2 笔。',
         'F1 = 2 × 0.4 × 0.8 / (0.4 + 0.8) ≈ 53.3%。'),
        '若多发 5 次提醒，恰好多发现 1 笔逾期，其余都是误报，\n新的精确率和召回率各是多少？哪个指标变好了？'),

    'ml.overfit': Lesson(
        'Overfitting and cross-validation (CV)',
        ('训练成绩好，不等于会做新题',
         '过拟合是模型把训练数据中的偶然波动也学了进去，在新数据上反而',
         '表现较差。训练分数持续上升、验证分数开始下降，是一个典型信号。'),
        ('让每份数据轮流做验证集',
         '先留出最终测试集。把其余样本分成 K 折，每轮用一折验证，其余折训练。',
         '比较各折均值和波动，选择合适的正则化强度，限制模型的复杂程度。',
         '确定方案后，用全部非测试样本重新训练，最后才用测试集评估泛化表现。'),
        ('每一折都要单独拟合预处理',
         '先用全体样本的均值填补缺失会让验证信息进入训练，造成数据泄漏。',
         '应只用本轮训练折计算均值，用这个均值处理本轮的训练折和验证折。'),
        '固定超参数，换四批验证样本', cross_validation,
        ('均值是 75%，最高与最低相差 20 个百分点。',
         '只报告最好的一轮，会高估模型的典型表现。'),
        '同一读者有多张相似借单。若要评估对新读者的预测效果，\n随机打散借单会带来什么偏差？按读者分组能解决什么问题？'),

    'ml.regression': Lesson(
        'Linear regression and gradient descent',
        ('用一条直线预测连续数值',
         '线性回归用 ŷ = wx + b 预测目标值 y。斜率 w 表示 x 每增加一单位，',
         '预测值改变多少。均方误差 MSE 是所有样本预测误差平方的平均值。'),
        ('沿损失下降的方向走一步',
         '梯度描述参数变化时损失如何变化。沿负梯度方向迈一小步可降低损失。',
         '梯度下降用当前参数减去学习率乘以梯度。本例固定 b = 0，只更新 w。',
         '在 w = 1 时梯度为 -16。取学习率 0.1，新斜率为 1 - 0.1 × (-16) = 2.6。'),
        ('步子大不一定走得快',
         '学习率过小，损失下降缓慢；过大则可能反复越过最低点甚至发散。',
         '更新后重算损失，画出损失随迭代次数变化的曲线，检查是否收敛。'),
        '只用一个样本，手算一次更新', regression,
        ('更新后预测值是 2 × 2.6 = 5.2，离 6 还差 0.8。',
         '平方误差降到 0.64，最低点在 w = 3。'),
        '仍从 w = 1 出发，把学习率改成 0.25。\n一步之后 w 等于多少？损失比原来小吗？再走一步呢？'),

    'data.cleaning': Lesson(
        'Data cleaning with Pandas: NA and duplicates',
        ('先说清一行代表什么',
         '本例的 DataFrame 中每行是一次上报，不一定是独立借单。同一借单可能',
         '更正时长，因此重复的 id 代表多个版本，不能把它们全部计入总时长。'),
        ('先选版本，再转换数值',
         '示例用 pd 表示 Pandas。按上报时间排序，用 drop_duplicates 按 id 去重。',
         'keep="last" 保留每组的最后一条。用 to_numeric 把文本转换为数值时，',
         '指定 errors="coerce" 可把无法解析的时长转成缺失值，方便回查原记录。'),
        ('未知时长并不等于零小时',
         '缺失时长直接填 0 会让本例的平均值从 3 小时降到 1.5 小时。',
         '报告均值时注明有效样本数，同时列出待核对的借单和缺失原因。'),
        '更正过的借单该算几小时？', cleaning,
        ('去重后剩两张借单，只有 41 号的时长有效。',
         '有效均值为 3 小时，缺失比例为 1 / 2。'),
        '假设最新版本的时长缺失、旧版本的时长有效。\n若改成先丢弃无法解析的行再去重，最后保留的是哪个版本？'),

    'data.visualization': Lesson(
        'Data visualization: comparing counts and rates',
        ('先决定要比较什么',
         '逾期笔数反映跟进工作量；逾期率是逾期笔数除以同期到期总笔数，',
         '反映逾期占比。两站规模不同时，两种指标可能给出相反排名。'),
        ('让图形对应阅读任务',
         '比较类别大小，用共用零基线的条形图。条长正比于数值，便于比较差额。',
         '观察连续月份的趋势，用按时间排列的折线图。研究两项数值的关系，',
         '可用散点图。给仪表板上的图表标出单位和分母，方便读者复算结论。'),
        ('不要跨量程比较条长',
         '下方两图的单位不同，条长只在同一图内比较。',
         '样本少时比例波动大，最好同时看几个月的走势，不宜仅凭一个月下结论。'),
        '哪个站点的逾期问题更突出？', charts,
        ('乙站要跟进 8 笔，工作量更大；甲站逾期率',
         '为 6 / 20 = 30%，高于乙站的 8 / 50 = 16%。'),
        '把两站合在一起，整体逾期率是多少？\n为什么不能直接把 30% 和 16% 取平均？应怎样分配权重？'),
}


def masthead(s, tid):
    cid = tid.split('.')[0]
    _, number = PAGE_MAP[tid]
    total = len(ORDER[cid])
    accent, wash = PALETTES[cid]
    x, y = (43, 35) if s.width == HANDOUT_SIZE[0] else (54, 41)
    right = s.width - x
    s.line(x + 5, y + 7, x + 21, y - 9, accent, 3.5)
    s.line(x + 21, y - 9, x + 33, y + 3, accent, 3.5)
    for dx, dy in [(5, 7), (21, -9), (33, 3)]:
        s.dot(x + dx, y + dy, 5.5, accent)
    s.text(x + 48, y + 7, 55, '循图', 20, INK, bold=True)
    s.line(x + 107, y - 11, x + 107, y + 11, RULE, 2)
    s.text(x + 125, y + 6, 240, COURSES[cid], 17, MUTED, bold=True)
    for i in range(total):
        s.shape(right - 96 - (total - i) * 29, y - 2, 23, 4, accent if i == number - 1 else RULE)
    s.text(right - 85, y + 6, 85, f'{number:02d} / {total:02d}', 18, accent, bold=True, center=True)
    s.line(x, 2 * y - 9, right, 2 * y - 9, RULE)
    return accent, wash


def draw_handout(s, tid):
    # Single column: coordinate-sorted PDF extraction must not interleave the
    # example code and the explanation, which are quoted by the learning UI.
    lesson = LESSONS[tid]
    accent, wash = masthead(s, tid)
    s.text(43, 115, 624, TOPICS[tid][0], 38, INK, bold=True)
    s.text(43, 146, 624, lesson.english, 17, accent, bold=True)
    for label, y, section in [('概念', 190, lesson.concept), ('原理', 289, lesson.principle),
                              ('注意点', 414, lesson.warning)]:
        s.text(43, y, 60, label, 16, accent, bold=True)
        s.line(110, y - 15, 110, y + 2, RULE, 2)
        s.text(126, y, 541, section[0], 19, INK, bold=True)
        s.paragraph(43, y + 30, 624, section[1:], 18, BODY)

    s.shape(43, 503, 624, 507, NIGHT)
    s.shape(75, 503, 44, 5, MINT)
    s.text(75, 541, 47, '例子', 17, MINT, bold=True)
    s.text(135, 541, 500, lesson.case, 21, WHITE, bold=True)
    s.line(75, 559, 635, 559)
    lesson.illustrate(Sheet(s.page, 117, 542))
    s.line(75, 925, 635, 925)
    s.paragraph(75, 956, 560, lesson.reading, 18, WHITE, step=28)

    s.shape(0, 1034, s.width, 80, wash)
    s.text(43, 1081, 60, '思考题', 17, accent, bold=True)
    s.line(110, 1054, 110, 1094, accent, 2)
    s.paragraph(126, 1067, 541, lesson.question.splitlines(), 17, INK, step=25)


def draw_slide(s, tid):
    lesson = LESSONS[tid]
    accent, wash = masthead(s, tid)
    s.text(54, 150, 526, TOPICS[tid][0], 44, INK, bold=True)
    s.text(55, 189, 525, lesson.english, 19, accent, bold=True)
    for label, y, section in [('概念', 249, lesson.concept), ('原理', 405, lesson.principle),
                              ('注意点', 592, lesson.warning)]:
        s.text(55, y - 1, 61, label, 18, accent, bold=True)
        s.line(126, y - 18, 126, y + 2, RULE, 2)
        s.text(145, y, 435, section[0], 22, INK, bold=True)
        s.paragraph(55, y + 38, 523, section[1:], 20.5, BODY, step=31)

    s.shape(610, 110, 536, 585, NIGHT)
    s.shape(640, 110, 48, 6, MINT)
    s.text(640, 156, 53, '例子', 18, MINT, bold=True)
    s.text(708, 157, 408, lesson.case, 23, WHITE, bold=True)
    s.line(640, 183, 1116, 183)
    lesson.illustrate(Sheet(s.page, 640, 183))
    s.line(640, 573, 1116, 573)
    s.paragraph(640, 619, 476, lesson.reading, 19.5, WHITE, step=34)

    s.shape(0, 735, s.width, 85, wash)
    s.text(54, 785, 77, '思考题', 21, accent, bold=True)
    s.line(150, 764, 150, 790, accent, 2)
    s.text(177, 785, 969, lesson.question, 20.5, INK)


def render_pdf(cid):
    with pdf.open() as doc:
        doc.set_metadata({'title': COURSES[cid], 'author': '循图'})
        for tid in ORDER[cid]:
            page = doc.new_page(width=HANDOUT_SIZE[0], height=HANDOUT_SIZE[1])
            draw_handout(Sheet(page), tid)
        doc.set_toc([[1, TOPICS[tid][0], PAGE_MAP[tid][1]] for tid in ORDER[cid]])
        doc.subset_fonts()
        return doc.tobytes(garbage=4, deflate=True, no_new_id=True)


def slide_thumbnail(tid):
    # Replace the template's blank file-manager preview. No extra slide or PDF.
    with pdf.open() as preview:
        page = preview.new_page(width=SLIDE_SIZE[0], height=SLIDE_SIZE[1])
        draw_slide(Sheet(page), tid)
        return page.get_pixmap(matrix=pdf.Matrix(.4, .4)).tobytes('jpeg')


def render_pptx(cid):
    deck = Presentation()
    deck.slide_width, deck.slide_height = map(Pt, SLIDE_SIZE)
    deck._element.sldSz.set('type', 'custom')
    props = deck.core_properties
    props.title = COURSES[cid]
    props.author = props.last_modified_by = '循图'
    props.language = 'zh-CN'
    props.comments = ''
    # Drop the historical timestamps inherited from the empty Office template.
    for element in list(props._element):
        if element.tag.endswith(('}created', '}modified')):
            props._element.remove(element)
    for tid in ORDER[cid]:
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.name = TOPICS[tid][0]
        draw_slide(Sheet(slide), tid)
    # Replace stale 4:3 / zero-slide metadata, then normalize ZIP timestamps.
    app_props = ('<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                 f'<Application>python-pptx</Application><Slides>{len(deck.slides)}</Slides>'
                 '<HiddenSlides>0</HiddenSlides></Properties>')
    replacements = {'docProps/app.xml': app_props,
                    'docProps/thumbnail.jpeg': slide_thumbnail(ORDER[cid][0])}
    raw, out = BytesIO(), BytesIO()
    deck.save(raw)
    with ZipFile(raw) as src, ZipFile(out, 'w') as dst:
        for member in src.namelist():
            payload = replacements[member] if member in replacements else src.read(member)
            dst.writestr(ZipInfo(member), payload, compress_type=ZIP_DEFLATED)
    return out.getvalue()


def build():
    if list(PAGE_MAP) != list(TOPICS) or LESSONS.keys() != TOPICS.keys():
        raise ValueError('Course outline and authored lessons differ')
    products = {cid: render_pptx(cid) if name.endswith('.pptx') else render_pdf(cid)
                for cid, name in FILES.items()}
    for cid, content in products.items():
        path = OUTPUT / FILES[cid]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_bytes() != content:
            path.write_bytes(content)
    for tid, (name, page) in PAGE_MAP.items():
        print(f'{name}:{page}  {tid}  {TOPICS[tid][0]}')


if __name__ == '__main__':
    build()
