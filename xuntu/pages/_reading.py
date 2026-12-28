"""课件、问答与面试记录共用的只读排版。"""
from html import escape
import re

from PySide6.QtCore import QUrl
from PySide6.QtGui import (QColor, QFontDatabase, QImage, QTextBlockFormat, QTextCharFormat, QTextCursor,
                           QTextDocument, QTextFormat, QTextImageFormat, QTextOption)
from PySide6.QtWidgets import QTextBrowser

from ..lecture_format import without_code


def text_html(text):
    return escape(text).replace("\n", "<br>")


def show_report(tabs, report, advice, text):
    """同一份已存评价：分开显示量表和教学建议，原始记录不变。"""
    local, marker, ai = text.rpartition('\n\n## AI 面试点评\n\n')
    report.show_markdown(local if marker else text)
    advice.clear()
    tabs.setTabVisible(tabs.indexOf(advice), bool(marker))
    if marker:
        ai = re.sub(r'(?m)^\*\*(回答亮点|错误与遗漏|改进建议|针对性追问)\*\*\n', r'### \1\n\n', ai)
        advice.show_markdown(ai)
    tabs.setCurrentWidget(advice if marker else report)


class Reader(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultStyleSheet("""
            a { color: #087963; }
            h2 { color: #162e2c; font-size: 125%; margin: 16px 0 8px; }
            h3 { color: #087963; font-size: 100%; margin: 18px 0 6px; }
            p { line-height: 145%; margin: 5px 0 10px; }
            .source { color: #647873; font-size: 90%; }
        """)

    def loadResource(self, resource_type, url):
        # 课件、回答中可能有图片链接；只展示文本，不访问本地文件或网络。
        return None

    def set_size(self, pixels):
        self.setStyleSheet(f"QTextBrowser {{ font-size: {pixels}px; }}")
        self.ensurePolished()
        self.document().setDefaultFont(self.font())

    markdown_features = (QTextDocument.MarkdownFeature.MarkdownDialectGitHub |
                         QTextDocument.MarkdownFeature.MarkdownNoHTML)

    @staticmethod
    def fallback_first(text):
        notice = '> 模型增强未完成，本次保留本地结果。'
        if text.endswith(notice):
            return '### 本次使用本地结果 · AI 未完成\n\n' + text[:-len(notice)].rstrip()
        return text

    def show_markdown(self, text):
        self.document().setMarkdown(self.fallback_first(text), self.markdown_features)
        self.format_blocks()

    @staticmethod
    def paragraph(cursor):
        # 新段落不能继承上个标题或引文的字号、颜色和缩进。
        cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())

    def format_blocks(self):
        # Qt 的 Markdown 导入器不使用 HTML 样式表。只调整文本块格式，
        # 保留原有的列表、代码、链接和可复制的原文。
        doc = self.document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        block = doc.begin()
        fence = QTextFormat.Property.BlockCodeFence
        fixed_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        while block.isValid():
            fmt = block.blockFormat()
            level = fmt.headingLevel()
            cursor.setPosition(block.position())
            code = fmt.hasProperty(fence)
            if code:
                prev, nxt = block.previous(), block.next()
                fmt.setTopMargin(4 if not prev.isValid() or not prev.blockFormat().hasProperty(fence) else 0)
                fmt.setBottomMargin(9 if not nxt.isValid() or not nxt.blockFormat().hasProperty(fence) else 0)
                fmt.setLeftMargin(12)
                fmt.setRightMargin(12)
                fmt.setTextIndent(10)
                is_output = fmt.property(QTextFormat.Property.BlockCodeLanguage) == 'text'
                fmt.setBackground(QColor('#f1f3f5' if is_output else '#edf4f2'))
            else:
                fmt.setTopMargin(15 if level and block.position() else 2)
                fmt.setBottomMargin(7 if level else 5)
            fmt.setLineHeight(100 if code else 134, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            cursor.setBlockFormat(fmt)
            if code and block.length() > 1:
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                ink = QTextCharFormat()
                ink.setFontFamilies([fixed_font.family()])
                ink.setForeground(QColor('#233f39'))
                cursor.mergeCharFormat(ink)
            elif level:
                caption = block.text().strip()
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                title = QTextCharFormat()
                title.setProperty(QTextFormat.Property.FontSizeAdjustment, 2 if level == 1 else 1)
                title.setForeground(QColor('#a74320' if caption == '错误与遗漏' else
                                           '#162e2c' if level <= 2 else '#087963'))
                cursor.mergeCharFormat(title)
            block = block.next()
        cursor.endEditBlock()
        self.moveCursor(QTextCursor.MoveOperation.Start)

    @staticmethod
    def _quoted_answer(text):
        # PDF 图例轴标不应拆成孤立段落。只在阅读视图排版，原始引文和导出不变。
        parts = []
        for block in text.strip().split('\n\n'):
            if block.startswith('> '):
                block = re.sub(r'(?m)^> ', '', block)
                block = re.sub(r'(?m)^([xy](?: = [0-9]+)?) +\n(?=[xy](?: = [0-9]+)? +\n)', r'\1  ·  ', block)
                parts.append(f"<p>{text_html(block)}</p>")
            elif block.startswith(('来源：', '依据：')):
                parts.append(f"<p class='source'>{text_html(block)}</p>")
            elif block.startswith('### '):
                parts.append(f'<h3>{text_html(block[4:])}</h3>')
            else:
                parts.append(f'<p>{text_html(block)}</p>')
        return ''.join(parts)

    def insert_teaching(self, cursor, text):
        # 只有明确标注的段首才升为小标题，保留代码块的原样内容。
        if not re.search(r'(?m)^ *(?:~~~|\x60\x60\x60)', text):
            text = re.sub(r'(?m)^((?:\d+[.、] *)?(?:核心概念|概念|原理|注意点|例子|自拟示例|思考题|练习|总结))：',
                          r'### \1\n\n', text)
        cursor.insertMarkdown(text, self.markdown_features)

    def show_lesson(self, text):
        if text.startswith(('## AI 学习讲义\n', '## AI 课件问答\n')):
            self.show_turns([{'question': '', 'answer': text}])
        else:
            self.show_markdown(text)

    def _lesson(self, cursor, text, *, show_citations=True):
        """保留每段与原句的对应编号，让讲解连续可读；引文只按纯文本插入。"""
        title, model, body = text.split('\n\n', 2)
        cursor.insertHtml(f'<p class="source"><b>{text_html(title[3:])}</b>　{text_html(model)}</p>')
        citations, position = [], 0

        def insert_prose(value):
            if value.strip():
                self.paragraph(cursor)
                self.insert_teaching(cursor, value.strip())

        for match in re.finditer(r'\n\n> (.*?)\n\n来源：([^\n]+)(?:\n\n|\Z)', without_code(body), re.S):
            insert_prose(body[position:match.start()])
            quote = re.sub(r'(?m)^> ', '', body[match.start(1):match.end(1)])
            source = match[2]
            existing = next((n for n, (_, link) in enumerate(citations, 1) if link == source), None)
            if show_citations or existing is None:
                citations.append((quote, source))
                existing = len(citations)
            if cursor.blockFormat().hasProperty(QTextFormat.Property.BlockCodeFence):
                self.paragraph(cursor)
            cursor.insertHtml(f'<span style="color:#087963">  [{existing}]</span>')
            position = match.end()
        insert_prose(body[position:])
        if citations and show_citations:
            self.paragraph(cursor)
            cursor.insertHtml('<h3>课件原文</h3>')
            for i, (quote, source) in enumerate(citations, 1):
                self.paragraph(cursor)
                cursor.insertHtml(f'<p class="source"><b>[{i}]　{text_html(source)}</b></p>'
                                  f'<p style="color:#526765">{text_html(quote)}</p>')

    def insert_page_image(self, cursor, image, name, *, max_width=830):
        if image.isNull():
            return
        uri = QUrl('coursemap:preview-' + name)
        self.document().addResource(QTextDocument.ResourceType.ImageResource, uri, image)
        fmt = QTextImageFormat()
        fmt.setName(uri.toString())
        width = min(max_width, max(220, self.viewport().width() - 28), image.width())
        fmt.setWidth(width)
        fmt.setHeight(width * image.height() / image.width())
        cursor.insertImage(fmt)

    def show_course_lecture(self, markdown, previews=None):
        """讲义阅读页以原页图作为依据；检索原文仍留在核验存档。"""
        if markdown.startswith('## AI 学习讲义\n') and markdown.count('\n\n') >= 2:
            self.clear()
            self._lesson(QTextCursor(self.document()), markdown, show_citations=False)
        else:
            source = re.search(r'(?ms)^## 课件原文[ \t]*\n.*?(?=^## |\Z)', without_code(markdown))
            reading = markdown[:source.start()] + markdown[source.end():] if source else markdown
            self.show_markdown(reading)
        if re.search(r'^来源：', without_code(markdown), re.M):
            cursor = QTextCursor(self.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.paragraph(cursor)
            cursor.insertHtml('<h3>课件原页</h3>')
            if previews is None:
                self.paragraph(cursor)
                cursor.insertText('正在加载课件原页…')
            elif not previews:
                self.paragraph(cursor)
                cursor.insertText('未找到此讲义的原页记录，可在课件原页标签查看。')
            for i, preview in enumerate(previews or (), 1):
                uri = f'coursemap:lecture-{i}'
                source = f'[{i}] {preview["source"]}'
                heading = (f'<a href="{uri}">{text_html(source)} · 定位原页</a>'
                           if preview.get('source_key') else text_html(source))
                self.paragraph(cursor)
                cursor.insertHtml(f'<p class="source"><b>{heading}</b></p>')
                self.paragraph(cursor)
                if preview['image']:
                    self.insert_page_image(cursor, QImage.fromData(preview['image']), str(i))
                else:
                    cursor.insertText('此材料没有可显示的 PDF 原页，或原页版本已变化。')
        self.format_blocks()

    def show_turns(self, turns, *, interview=False):
        if not turns:
            self.setPlainText("本场没有已提交的回答。" if interview else "还没有问答记录。可以针对上方知识点提问，也可以继续追问。")
            return
        self.clear()
        cursor = QTextCursor(self.document())
        # 先看到最新一问的开头；逐题回顾仍按出题顺序。
        items = list(enumerate(turns, 1))
        for index, turn in (items if interview else reversed(items)):
            if cursor.position():
                self.paragraph(cursor)
                cursor.insertHtml('<hr>')
                self.paragraph(cursor)
            if turn['question']:
                heading = f"第 {index} 题" if interview else f"第 {index} 轮提问"
                cursor.insertHtml(f'<h3>{heading}</h3><h2>{text_html(turn["question"])}</h2>')
                self.paragraph(cursor)
            answer = turn['answer']
            if interview:
                cursor.insertHtml(f'<p>{text_html(answer)}</p>')
            elif answer.startswith(('## AI 课件问答\n', '## AI 学习讲义\n')) and answer.count('\n\n') >= 2:
                self._lesson(cursor, answer)
            else:
                cursor.insertHtml(self._quoted_answer(self.fallback_first(answer)))
        self.format_blocks()

    def show_interview(self, record):
        self.show_turns([{"question": q, "answer": a} for q, a in zip(record["questions"], record["answers"])],
                        interview=True)
