"""情境面试复盘：用提交时的判定组织反馈，不在打开页面时重新评分。"""
from html import escape
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from ..coach import _digest
from ..icons import glyph
from ..widgets import label, button, card
from ._reading import Reader, text_html


# 状态既有文字也有颜色，未提及与明确错误分开。
RESULT = {
    'uncertain': ('还无法判断', '这次回答没有说清下面的要点，暂不判错。', 'amber'),
    'partial': ('需要补充', '下一次重点补充黄色标记的内容。', 'amber'),
    'incorrect': ('需要纠正', '请先修改标红的说法，再检查是否有遗漏。', 'red'),
    'pass': ('本次通过', '这次回答覆盖了关键要点。', 'green'),
}
MARKS = {'pass': ('已答对', 'green'), 'missing': ('待补充', 'amber'), 'incorrect': ('需纠正', 'red')}


def _checks(item, case):
    if 'checks' in item:
        return item['checks']
    # 旧记录只有判定原文。仅在题卡版本相同时，用原题卡补充缺项的解释。
    if not case or item.get('version') != _digest(case) or not item['answer']:
        return []
    rules = case['rubric']
    if item.get('variant') and case.get('transfer_rubric'):
        rules = [rule | patch for rule, patch in zip(rules, case['transfer_rubric'])]
    lines = item['feedback'].split('\n\n', 1)[0].splitlines()
    results = []
    for rule in rules:
        name = rule['name']
        line = next((s for s in lines if s.startswith(('【' + name + '】', '【' + name + '·'))), '')
        tag, _, detail = line.partition('】')
        if tag == '【' + name and detail == '未找到明确判断，请补充。':
            verdict = 'missing'
        elif tag.endswith(('·错句', '·错句·矛盾')):
            verdict = 'incorrect'
        elif tag.endswith('·正确'):
            verdict = 'pass'
        else:
            return []
        results.append(dict(name=name, status=verdict, reason=rule['reason'],
                            evidence=re.findall('“([^”]+)”', detail.split('。依据：')[0]),
                            conflict=tag.endswith('·矛盾')))
    return results


def _copy(text, role='', wrap=True):
    w = label(text, role, wrap)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if wrap:
        w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return w


def _badge(text, tone):
    w = label(text, 'reviewBadge', False)
    w.setProperty('tone', tone)
    w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return w


def _row(box, *children):
    line = QHBoxLayout()
    line.setSpacing(10)
    for w in children:
        if w is None:
            line.addStretch()
        else:
            line.addWidget(w)
    box.addLayout(line)
    return line


def _panel(name='card'):
    frame, box = card()
    frame.setObjectName(name)
    frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
    box.setContentsMargins(22, 19, 22, 20)
    box.setSpacing(12)
    return frame, box


def _heading(box, icon, text):
    mark = label('', wrap=False)
    mark.setPixmap(glyph(icon).pixmap(19, 19))
    _row(box, mark, label(text, 'reviewHeading', False), None)


class ReviewSheet(QScrollArea):
    """一条滚动轴。宽屏并排展示原答和行动，窄屏按阅读顺序排列。"""
    def __init__(self, retry, retest, open_course, dispute, open_source):
        super().__init__()
        self.setObjectName('reviewSheet')
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.open_source = open_source
        self.retry, self.retest = retry, retest
        self.retry.setIcon(glyph('edit', '#104c42'))
        self.retest.setIcon(glyph('play', '#104c42'))
        self.open_course, self.dispute = open_course, dispute
        self.canvas = QWidget()
        self.grid = QGridLayout(self.canvas)
        self.grid.setContentsMargins(0, 0, 5, 8)
        self.grid.setSpacing(16)
        self.setWidget(self.canvas)
        self.cards = []
        self.clear()

    def clear(self):
        self.item = self.case = None
        for b in (self.retry, self.retest, self.open_course, self.dispute):
            b.hide()
            b.setParent(self.canvas)
        for frame in self.cards:
            self.grid.removeWidget(frame)
            frame.hide()
            frame.setParent(None)
            frame.deleteLater()
        self.cards.clear()
        self.layout_key = None

    def toPlainText(self):
        return '\n'.join(w.text() for f in self.cards for w in f.findChildren(QLabel))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        width = self.width()
        compact = width < 880
        extra = 4 if width >= 1700 else 2 if width >= 1250 else 0
        if self.layout_key == (compact, extra) or not self.cards:
            return
        self.layout_key = (compact, extra)
        size = self.font_size + extra
        self.canvas.setStyleSheet(
            f'QLabel#reviewBody {{font-size:{size}px; color:#243f3b;}}'
            f'QLabel#reviewQuestion {{font-size:{size+3}px; font-weight:700; color:#142f2b;}}'
            f'QLabel#reviewFocus {{font-size:{size+5}px; font-weight:700; color:#ffffff;}}'
            f'QLabel#reviewPoint, QLabel#reviewTitle {{font-size:{size+1}px; font-weight:700;}}'
            f'QLabel#reviewHeading {{font-size:{size+4}px;}}'
            f'QLabel#reviewHint, QLabel#reviewWrong, QLabel#reviewCaption, QLabel#reviewSchedule, '
            f'QLabel#muted, QLabel#reviewActionTitle {{font-size:{size-1}px;}}'
            f'QLabel#reviewBadge {{font-size:{max(13, size-2)}px;}}')
        self.grid.setColumnStretch(0, 1 if compact else 11)
        self.grid.setColumnStretch(1, 0 if compact else 9)
        for frame in self.cards:
            self.grid.removeWidget(frame)
        for i, frame in enumerate(self.cards):
            r, c = (i, 0) if compact else divmod(i, 2)
            self.grid.addWidget(frame, r, c, Qt.AlignmentFlag.AlignTop)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.grid.invalidate()

    def present(self, item, case, *, current, due, retry, latest, font_size):
        self.clear()
        self.item, self.case = item, case
        self.font_size = font_size
        agent = item.get('agent') or {}
        checks = _checks(item, case)
        result, note, tone = RESULT[item['status']]
        if not item['answer']:
            result, note = '未作答', '你在提交前结束了练习，这次不计为通过。'
        original, left = _panel()
        title = _copy(item['title'], 'reviewTitle')
        _row(left, title, _badge(result, tone)).setStretch(0, 1)
        left.addWidget(_copy(item.get('original') or item['question'], 'reviewQuestion'))
        if item.get('original') and item['original'] != item['question']:
            prompt = item['question'].removeprefix(item['original']).strip()
            left.addWidget(_copy(prompt.removesuffix('请结合追问重新给出完整方案。').strip(), 'muted'))
        answer, body = _panel('reviewAnswer')
        body.setContentsMargins(15, 12, 15, 13)
        body.setSpacing(6)
        body.addWidget(label('你的回答', 'reviewCaption', False))
        response = item['answer'] or '未提交回答'
        if len(response) > 240 or response.count('\n') > 4:
            body.addWidget(_copy('\n'.join(response[:220].splitlines()[:4]) + '…', 'reviewBody'))
            body.addWidget(button('查看完整回答', lambda: self._dialog('你的回答', text_html(response))),
                           0, Qt.AlignmentFlag.AlignLeft)
        else:
            body.addWidget(_copy(response, 'reviewBody'))
        left.addWidget(answer)
        if not current:
            left.addWidget(_copy('题目已更新或撤回。这里保留的是当时的回答和评价。', 'muted'))

        action, right = _panel('reviewAction')
        followup = agent.get('suggestion')
        if not latest:
            heading, focus = '历史记录', '你后来又答过这道题。'
            hint = '请切换到最近一次作答，查看当前的复测安排。'
        elif due:
            heading, focus = '今天可以复测了', '换一道题，看看自己能否独立答对。'
            hint = '本次不提供追问提示，交卷后再对照反馈。'
        elif retry:
            heading = '拓展追问' if item['status'] == 'pass' else '下一步：回答追问'
            focus = followup
            hint = '把这个问题的答案补进原题，重新答一次。原回答会保留。'
        else:
            heading, focus = '练习安排', '本次记录仅供回看。'
            hint = '可在情境面试中选择其他练习。'
        right.addWidget(label(heading, 'reviewActionTitle'))
        right.addWidget(_copy(focus, 'reviewFocus'))
        right.addWidget(_copy(hint, 'reviewHint'))
        self.retry.setEnabled(retry)
        self.retest.setEnabled(due)
        for b in (self.retry, self.retest):
            right.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        self.retry.setVisible(retry)
        self.retest.setVisible(due)
        if latest and current:
            schedule = ('复测日期：' + item['due'] if item['due'] else '本轮复习已完成')
            right.addWidget(label(schedule, 'reviewSchedule'))
        points, box = _panel()
        _heading(box, 'check', '答题要点')
        if checks:
            good = sum(x['status'] == 'pass' for x in checks)
            if item['status'] != 'uncertain':
                note = f'答对 {good} / {len(checks)} 个要点。' + (note if good != len(checks) else '')
            box.addWidget(_copy(note, 'muted'))
            order = {'incorrect': 0, 'missing': 1, 'pass': 2}
            probes = []
            if case and item.get('version') == _digest(case):
                probes = case.get('transfer_followups', case['followups']) if item.get('variant') else case['followups']
            for index, check in sorted(enumerate(checks), key=lambda pair: order[pair[1]['status']]):
                mark, color = MARKS[check['status']]
                if check.get('conflict'):
                    mark = '前后矛盾'
                line, rows = _panel('reviewCheck')
                line.setProperty('tone', color)
                rows.setContentsMargins(14, 10, 14, 12)
                rows.setSpacing(6)
                _row(rows, _badge(mark, color), _copy(check['name'], 'reviewPoint')).setStretch(1, 1)
                if check['status'] == 'incorrect' and check['evidence']:
                    quote = '、'.join('“' + s + '”' for s in check['evidence'][:2])
                    rows.addWidget(_copy('你写的是：' + quote, 'reviewWrong'))
                explanation = check['reason']
                if check['status'] == 'missing' and index < len(probes) and probes[index] != followup:
                    explanation = probes[index]
                rows.addWidget(_copy(explanation, 'reviewBody'))
                box.addWidget(line)
        else:
            box.addWidget(_copy(item['feedback'].split('\n\n## AI 面试点评')[0] or note, 'reviewBody'))
        if item.get('appeals'):
            box.addWidget(label('你的复核意见（不改变原判）', 'reviewCaption'))
            box.addWidget(_copy('\n'.join(item['appeals']), 'reviewBody'))
        more = button('判断依据与来源', self.show_evidence)
        more.setObjectName('textButton')
        _row(box, more, self.dispute, None)
        self.dispute.show()

        lesson, tips = _panel()
        _heading(tips, 'book', '参考思路')
        details = agent.get('details', {})
        lab = details.get('lab')
        switch = (item['case_id'] == 'idempotency' and 'enabled=true' in (lab or '')
                  and not item.get('variant') and current)
        if switch:
            tips.addWidget(_copy('直接指定开关的最终状态。', 'reviewPoint'))
            tips.addWidget(_copy('例如，用 PUT 把同一个开关设为 enabled=true。即使第一次的响应丢了，重发也不会把它关掉。', 'reviewBody'))
        elif item.get('lesson'):
            for part in re.split(r'\s*(?=[②③④⑤])', item['lesson']):
                if part.strip():
                    tips.addWidget(_copy(part.strip(), 'reviewBody'))
        else:
            tips.addWidget(_copy('本次没有保存参考思路。', 'muted'))
        if lab and lab != '本题没有预置数据实验。':
            example, inner = _panel('reviewExample')
            inner.setContentsMargins(15, 13, 15, 14)
            inner.setSpacing(8)
            if switch:
                inner.addWidget(label('假设开关最初关闭，连续发两次相同请求：', 'reviewPoint'))
                for command, state, color in [('设为开启', '关   →   开   →   开', 'green'),
                                               ('切换一次', '关   →   开   →   关', 'red')]:
                    _row(inner, _badge(command, color), _copy(state, 'reviewPoint')).setStretch(1, 1)
                inner.addWidget(_copy('两次状态码可以不同。判断是否幂等，要看重复请求对开关的影响是否和一次相同。', 'reviewBody'))
            else:
                inner.addWidget(label('举个例子', 'reviewPoint'))
                inner.addWidget(_copy(lab, 'reviewBody'))
            tips.addWidget(example)
        ai_review = details.get('ai_feedback') or item['feedback'].partition('\n\n## AI 面试点评')[2]
        if ai_review:
            ai = button('查看 AI 详细点评', lambda: self._dialog('AI 点评', ai_review, markdown=True))
            ai.setIcon(glyph('spark'))
            tips.addWidget(ai)
        elif agent.get('fallback'):
            tips.addWidget(_copy('本次使用本地规则点评。', 'muted'))
        tips.addWidget(self.open_course, 0, Qt.AlignmentFlag.AlignLeft)
        self.open_course.setVisible(bool(case))
        self.cards = [original, action, points, lesson]
        self._arrange()
        self.verticalScrollBar().setValue(0)

    def _dialog(self, title, content, *, markdown=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(700, 525)
        layout = QVBoxLayout(dialog)
        reader = Reader()
        reader.set_size(self.font_size)
        reader.anchorClicked.connect(self.open_source)
        if markdown:
            reader.show_markdown(content)
        else:
            reader.setHtml(content)
        layout.addWidget(reader)
        layout.addWidget(button('关闭', dialog.accept), 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()
        dialog.deleteLater()

    def show_evidence(self):
        item, case = self.item, self.case
        agent = item.get('agent') or {}
        details = agent.get('details', {})
        parts = []
        for heading, text in (
            ('当时的判断记录', item['feedback'].split('\n\n## AI 面试点评')[0]),
            ('当时的追问', agent.get('suggestion')),
            ('题卡原解', item.get('lesson')),
            ('示例的运行结果', details.get('lab')),
            ('课件出处', details.get('course')),
            ('同类岗位与面试资料（仅供参考）', details.get('sources')),
            ('处理记录', ' → '.join(agent.get('trace', []))),
        ):
            if text:
                parts.append(f'<h3>{heading}</h3><p>{text_html(text)}</p>')
        if case and item.get('reference') == case['reference']:
            parts.append('<h3>技术文档</h3>')
            for url in dict.fromkeys([case['reference'], *case.get('references', [])]):
                ref = escape(url, quote=True)
                parts.append(f'<p><a href="{ref}">{ref}</a></p>')
        parts.append('<p class="source">' + escape(agent.get('mode', '未调用')) +
                     ' · 题包版本 ' + escape(item.get('pack', '未记录')) + '</p>')
        self._dialog('判断依据与来源', ''.join(parts))
