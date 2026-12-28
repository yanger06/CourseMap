"""备考教练：计划、练习、复盘、资料。所有模型提案都在会话与岗位复核后才展示。"""
from copy import deepcopy
from html import escape
from threading import Event
from PySide6.QtCore import QSignalBlocker, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QInputDialog,
    QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QSizePolicy, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .. import coach_learning, coach_store
from ..coach import Coach, ROLES, STAGES, STATUS, related
from ..engine import planning
from ..engine.agent import DecisionAPI
from ..example_jds import EXAMPLE_JOBS
from ..tasks import AsyncTask
from ..icons import glyph
from ..widgets import Page, TrailBanner, button, card, feedback, label
from ._reading import Reader, text_html
from .coach_review import ReviewSheet


DIVIDER = '<hr style="background-color:#dfe8e5;">'


def row(layout, *widgets):
    line = QHBoxLayout()
    for item in widgets:
        if item is None:
            line.addStretch()
        else:
            line.addWidget(item)
    layout.addLayout(line)
    return line


def action(text, callback, icon, style=''):
    w = button(text, callback, style == 'primary')
    if style and style != 'primary':
        w.setObjectName(style)
    w.setIcon(glyph(icon, '#ffffff' if style == 'primary' else '#647873' if style == 'quietButton' else '#087963'))
    return w


def panel():
    frame, box = card()
    box.setContentsMargins(18, 16, 18, 16)
    box.setSpacing(10)
    return frame, box


def mark(name):
    icon = label('', wrap=False)
    icon.setPixmap(glyph(name).pixmap(20, 20))
    return icon


def banner(title, text, *actions):
    frame = TrailBanner()
    frame.setMinimumHeight(180)
    frame.setMaximumHeight(230)
    box = QVBoxLayout(frame)
    box.setContentsMargins(26, 20, 26, 20)
    box.setSpacing(10)
    box.addStretch()
    heading = label(title, wrap=False)
    heading.setStyleSheet('color:#162e2c; font-size:23px; font-weight:600;')
    box.addWidget(heading)
    box.addWidget(label(text, 'muted', False))
    box.addSpacing(4)
    row(box, *actions, None)
    box.addStretch()
    return frame


def combo(*options):
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(5)
    box.addItems(options)
    return box


def detail(parent, title, text):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(640, 450)
    layout = QVBoxLayout(dialog)
    output = Reader()
    output.setPlainText(text)
    layout.addWidget(output)
    layout.addWidget(button('关闭', dialog.accept))
    dialog.exec()


class _Cancellable:
    def __init__(self, api, stopped):
        self.api, self.stopped, self.label = api, stopped, api.label

    def choose(self, *args):
        if self.stopped.is_set():
            raise InterruptedError
        return self.api.choose(*args)


class CoachPage(Page):
    def __init__(self, service):
        super().__init__(service, '备考教练', '从岗位要求定下学习目标，先读课件或课外讲解，再用练习验证。')
        self.body.setSpacing(10)
        self.title = self.page_title
        self.subtitle = self.page_hint
        self.task = AsyncTask(self)
        self.stopped = Event()
        self.task.settled.connect(self.unlock)
        self.engine = self.view = self.api = None
        self.draft_timer = QTimer(self, singleShot=True, interval=480)
        self.draft_timer.timeout.connect(self.save_draft)
        self.mode = label('', 'badge', False)
        self.config = action('教练设置', self.configure, 'settings')
        self.config.setToolTip('配置云端 AI 接口')
        self.cancel = button('取消请求', self.cancel_request)
        self.cancel.hide()
        for w in self.mode, self.cancel, self.config:
            self.tools.addWidget(w)
        self.notice = label('', 'feedback')
        self.body.addWidget(self.notice)
        self.tabs = QTabWidget()
        self.tabs.setObjectName('coachTabs')
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.tabs.setMinimumHeight(360)
        self.body.addWidget(self.tabs, 1)
        self._plan_tab()
        self._practice_tab()
        self._review_tab()
        self._search_tab()
        self._source_tab()
        for reader in self.findChildren(Reader):
            doc = reader.document()
            doc.setDefaultStyleSheet(doc.defaultStyleSheet() + '''
                a {color:#087963; text-decoration:none;}
                h3 {margin:12px 0 5px; color:#087963;}
                .meta {font-size:13px; color:#647873; margin:3px 0 5px; line-height:130%;}
                .entry {color:#162e2c; font-weight:600; margin:3px 0; line-height:125%;}
                .lead {font-size:18px; color:#162e2c; font-weight:600; margin:0 0 9px;}
            ''')
        for reader in (self.plan, self.links):
            doc = reader.document()
            doc.setDefaultStyleSheet(doc.defaultStyleSheet() + 'p {margin:3px 0; line-height:130%;}')
        self.topic.currentIndexChanged.connect(self.on_topic)
        self.reset_session()

    def heightForWidth(self, width):
        # QScrollArea 否则会把所有页签的编辑器按首选高度相加，令提交按钮落到屏外。
        wrapped = (self.subtitle, self.notice)
        extra = sum(max(0, w.heightForWidth(max(100, width-52))-w.minimumSizeHint().height())
                    for w in wrapped if not w.isHidden())
        return self.minimumSizeHint().height() + extra

    def on_topic(self):
        self.topic.setToolTip(self.topic.currentText())
        if self.filter.currentIndex() == 4:
            self.sources()

    def tab(self, name):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 12, 0, 0)
        box.setSpacing(10)
        self.tabs.addTab(page, name)
        return box

    def _plan_tab(self):
        box = self.tab('今日计划')
        self.sample = button('试用数据分析样例', self.sample_job)
        self.welcome = banner('你想准备什么岗位？', '贴入招聘要求，按你的时间安排学习和练习。',
                              action('添加目标岗位', lambda: self.go('job'), 'job', 'primary'), self.sample,
                              action('学习资料库', self.show_study_library, 'search', 'textButton'))
        box.addWidget(self.welcome, 3)
        self.guide, guide = panel()
        steps = QHBoxLayout()
        guide.addStretch()
        guide.addLayout(steps)
        guide.addStretch()
        for icon, title, text in [('calendar', '先完成今日学习', '从岗位要求和同岗面经拆解学习目标。'),
                                  ('interview', '独立回答', '先说出你的判断，再对照原句和数据反例。'),
                                  ('history', '换题复测', '到期后换道题，看看能否独立解决。')]:
            step = QVBoxLayout()
            step.setContentsMargins(8, 0, 8, 0)
            step.setSpacing(12)
            row(step, mark(icon), label(title, 'sectionTitle', False), None)
            step.addWidget(label(text, 'muted'))
            steps.addLayout(step, 1)
        box.addWidget(self.guide, 2)

        self.agenda, main = panel()
        self.budget, side = panel()
        self.budget.setFixedWidth(222)
        row(box, self.agenda, self.budget).setStretch(0, 1)
        self.summary = label('', 'sectionTitle', False)
        self.duration = label('', 'muted', False)
        row(main, mark('calendar'), self.summary, None, mark('time'), self.duration)
        self.plan = Reader()
        self.plan.anchorClicked.connect(self.pick)
        main.addWidget(self.plan, 1)
        self.recommend = action('教练选题', self.suggest, 'spark', 'textButton')
        self.begin = action('开始今日学习', self.begin_today, 'play', 'primary')
        library = action('学习资料库', self.show_study_library, 'search', 'textButton')
        row(main, library, self.recommend, None, self.begin)

        self.compare = button('对比岗位', self.compare_jobs)
        self.switch = button('切换岗位', self.switch_job)
        more = action('岗位管理', None, 'job', 'quietButton')
        more.setStyleSheet('QPushButton::menu-indicator {image:none; width:0px;}')
        menu = QMenu(more)
        menu.addAction('编辑岗位', lambda: self.go('job'))
        for w in (self.switch, self.compare):
            w.setParent(self.budget)
            w.hide()
            menu.addAction(w.text(), w.click)
        more.setMenu(menu)
        row(side, label('计划设置', 'sectionTitle', False), None, more)
        side.addSpacing(6)
        self.role = combo()
        for key, name in ROLES.items():
            self.role.addItem(name, key)
        side.addWidget(label('备考方向', 'smallMuted'))
        side.addWidget(self.role)
        self.days, self.minutes = QSpinBox(), QSpinBox()
        for spin, name, suffix, limit, start in [(self.days, '剩余', ' 天', 90, 1), (self.minutes, '每天', ' 分钟', 180, 5)]:
            spin.setRange(start, limit)
            spin.setSuffix(suffix)
            spin.setMinimumWidth(118)
            row(side, label(name, 'muted', False), None, spin)
        side.addSpacing(4)
        self.replan = button('更新计划', self.apply)
        side.addWidget(self.replan)
        side.addStretch()
        self.plan_index = QWidget()
        index = QVBoxLayout(self.plan_index)
        index.setContentsMargins(0, 0, 0, 0)
        index.setSpacing(3)
        index.addWidget(label('快速查看', 'smallMuted', False))
        for title, icon, target in [('能力记录', 'history', 'record')]:
            jump = action(title, lambda checked=False, key=target: self.plan.scrollToAnchor(key), icon, 'textButton')
            jump.setStyleSheet('text-align:left;')
            index.addWidget(jump)
        side.addWidget(self.plan_index)
        self.budget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is getattr(self, 'budget', None) and event.type() == event.Type.Resize:
            self.plan_index.setVisible(obj.height() >= 430)
        return super().eventFilter(obj, event)

    def _practice_tab(self):
        box = self.tab('情境面试')
        self.setup, form = panel()
        form.setContentsMargins(26, 22, 26, 22)
        self.topic, self.level, self.count = combo(), combo('基础', '进阶', '综合'), combo()
        self.start_button = action('出题', self.start, 'play', 'primary')
        self.setup_title = label('准备一场情境面试', 'sectionTitle', False)
        row(form, mark('interview'), self.setup_title, None)
        self.setup_hint = label('', 'muted')
        form.addWidget(self.setup_hint)
        form.addSpacing(18)
        self.choices = QWidget()
        fields = QVBoxLayout(self.choices)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(12)
        fields.addWidget(label('起始考点', 'smallMuted'))
        fields.addWidget(self.topic)
        for line in (row(fields, label('难度', 'smallMuted'), label('题量', 'smallMuted')),
                     row(fields, self.level, self.count)):
            line.setStretch(0, 1)
            line.setStretch(1, 1)
        form.addWidget(self.choices)
        form.addSpacing(10)
        self.back_plan = button('设置练习方向', lambda: self.tabs.setCurrentIndex(0), True)
        self.rules = label('自编情境题，到期优先复测。', 'smallMuted', False)
        row(form, self.rules, None, self.back_plan, self.start_button)
        self.setup.setMaximumHeight(390)
        box.addWidget(self.setup, 0, Qt.AlignmentFlag.AlignTop)

        self.exam, exam = panel()
        self.progress = label('', 'accent', False)
        self.finish = button('结束本场', self.end)
        self.finish.setObjectName('quietButton')
        row(exam, mark('interview'), self.progress, None, self.finish)
        self.prompt = Reader()
        self.prompt.setMinimumHeight(92)
        exam.addWidget(self.prompt, 5)
        self.answer = QPlainTextEdit()
        self.answer.setPlaceholderText('先说明你的判断，再说理由与边界。')
        self.answer.setMinimumHeight(88)
        self.answer.textChanged.connect(self.queue_draft)
        exam.addWidget(self.answer, 5)
        self.submit = action('提交回答', self.send_answer, 'check', 'primary')
        self.draft_note = label('', 'smallMuted', False)
        row(exam, self.draft_note, None, self.submit)
        box.addWidget(self.exam, 1)

    def _review_tab(self):
        box = self.tab('复盘与复测')
        self.no_review = banner('从第一道题开始复盘', '提交后，对照原答、错因和反例，再试一道追问。',
                                action('去练习', lambda: self.tabs.setCurrentIndex(1), 'play', 'primary'))
        box.addWidget(self.no_review)
        self.review_card = QWidget()
        body = QVBoxLayout(self.review_card)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(13)
        self.history = combo()
        self.history.setAccessibleName('选择作答记录')
        self.history.currentIndexChanged.connect(self.review)
        self.retry = action('重新作答', self.revise, 'edit', 'primary')
        self.review_due = action('开始复测', self.retest, 'play', 'primary')
        self.dispute = action('写复核意见', self.appeal, 'edit', 'quietButton')
        self.open_course = action('查看相关课程', self.course, 'learning', 'textButton')
        more = action('更多', None, 'more', 'quietButton')
        menu = QMenu(more)
        self.clear_progress = menu.addAction('清除本岗位的备考记录…', self.delete_progress)
        more.setMenu(menu)
        row(body, mark('history'), label('作答记录', 'fieldTitle', False), self.history, more).setStretch(2, 1)
        self.report = ReviewSheet(self.retry, self.review_due, self.open_course, self.dispute, self.open_source)
        body.addWidget(self.report, 1)
        box.addWidget(self.review_card, 1)

    def _search_tab(self):
        box = self.tab('查课件 / 项目')
        entry, form = panel()
        self.purpose = combo('跨课程提问', '项目深挖')
        self.purpose.setMinimumWidth(155)
        self.scope_hint = label('', 'smallMuted')
        row(form, self.purpose, None, self.scope_hint)
        self.purpose.currentIndexChanged.connect(self.update_scope)
        self.question = QPlainTextEdit()
        self.question.setPlaceholderText('例如：LEFT JOIN 为什么能保留没有订单的用户？')
        self.purpose.currentIndexChanged.connect(lambda index: self.question.setPlaceholderText(
            '写下你真实完成的工作，例如负责的模块、做过的取舍和验证方式。' if index else '例如：LEFT JOIN 为什么能保留没有订单的用户？'))
        self.question.setFixedHeight(84)
        form.addWidget(self.question)
        self.reply_hint = label('', 'smallMuted')
        row(form, self.reply_hint, None, action('询问教练', self.ask, 'spark', 'primary'))
        box.addWidget(entry)
        result, output = panel()
        row(output, mark('book'), label('教练回复', 'sectionTitle', False), None)
        self.reply = Reader()
        self.reply.setPlaceholderText('有依据才引用；项目追问不会替你编造指标。')
        output.addWidget(self.reply, 1)
        box.addWidget(result, 1)

    def _source_tab(self):
        box = self.tab('来源库')
        library, body = panel()
        self.filter = combo('全部来源', '面试经历', '招聘岗位', '技术文档', '当前题线索', '岗位学习卡')
        self.filter.setMinimumWidth(150)
        self.keyword = QLineEdit()
        self.keyword.addAction(glyph('search', '#647873'), QLineEdit.ActionPosition.LeadingPosition)
        self.keyword.setClearButtonEnabled(True)
        self.keyword.setPlaceholderText('搜平台、方向、技能或标题')
        self.filter.currentIndexChanged.connect(self.sources)
        self.keyword.textChanged.connect(self.sources)
        self.total = label('', 'badge', False)
        row(body, self.keyword, self.filter, self.total).setStretch(0, 1)
        self.links = Reader()
        self.links.anchorClicked.connect(self.open_source)
        body.addWidget(self.links, 1)
        body.addWidget(label('面经是个人回忆，并非企业题库。点击标题在浏览器打开公开原页。', 'smallMuted'))
        box.addWidget(library, 1)

    def reset_session(self):
        self.stopped.set()
        self.task.invalidate()
        self.draft_timer.stop()
        self.view = None
        self.api = None
        if getattr(self.service, 'mode', '') in ('local-api', 'ollama'):
            self.api = DecisionAPI(self.service.settings)
        self.mode.setText(self.api.label if self.api else '离线策略')
        self.mode.setMaximumWidth(240)
        for field in (self.history, self.topic, self.question, self.reply, self.answer, self.prompt, self.plan,
                      self.notice, self.report, self.keyword, self.subtitle, self.progress, self.draft_note):
            field.clear()
        self.tabs.tabBar().show()
        self.tabs.setCurrentIndex(0)
        self.filter.setCurrentIndex(0)
        self.purpose.setCurrentIndex(0)
        self.level.setCurrentIndex(0)
        self.links.clear()
        self.total.clear()
        self.cancel.hide()

    def configure(self):
        self.navigate.emit('settings', {})

    def refresh(self, payload=None):
        self.update_scope()
        if self.service.ai and self.service.ai.is_cloud:
            self.api = DecisionAPI(self.service.settings, self.service.ai.remote)
        elif self.service.mode not in ('local-api', 'ollama'):
            self.api = None
        else:
            self.api = DecisionAPI(self.service.settings)
        name = self.service.ai_label if self.service.ai else (self.api.label if self.api else '离线策略')
        self.mode.setToolTip(name)
        self.mode.setText(self.mode.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 210))
        job = self.service.job
        if self.task.busy and job and self.view and self.view['job_id'] == job['id']:
            return
        if not self.engine:
            self.engine = Coach(self.service)
        previous = self.view
        if not job or not previous or previous['job_id'] != job['id']:
            self.stopped.set()
            self.task.invalidate()
            self.draft_timer.stop()
            self.question.clear()
            self.reply.clear()
            self.keyword.clear()
            self.tabs.setCurrentIndex(0)
        elif previous:
            self.save_draft()
        self.view = self.engine.view(job['id']) if job else None
        self.subtitle.setText(('目标岗位  /  ' + job['title']) if job else '先添加目标岗位，或通过公开资料了解不同方向。')
        self.notice.clear()
        self.review_size = self.service.user['font_size']
        for reader in self.findChildren(Reader):
            reader.set_size(self.review_size)
        self.paint_state()
        if payload and payload.get('point_id') and self.view:
            match = next((key for key in self.view['available']
                          if self.engine.bank[key]['point'] == payload['point_id']), None)
            if match:
                self.topic.setCurrentIndex(self.topic.findData(match))
            else:
                feedback(self.notice, '此知识点暂未配置情境题；可到面试练习进行定向练习。')
        if self.view and self.view['state'].get('session'):
            self.tabs.setCurrentIndex(1)
        elif payload and payload.get('plan'):
            self.tabs.setCurrentIndex(0)
        elif payload and payload.get('practice') and self.view:
            self.tabs.setCurrentIndex(1)

    def paint_state(self):
        v = self.view
        state = v['state'] if v else {}
        session = state.get('session')
        ids = v['available'] if v else []
        for i in range(self.tabs.count()):
            self.tabs.setTabEnabled(i, i == 1 if session else (i in (0, 4) or bool(v)))
        for field in (self.role, self.days, self.minutes, self.replan, self.compare):
            field.setEnabled(bool(v))
        self.welcome.setVisible(not v)
        self.guide.setVisible(not v)
        self.agenda.setVisible(bool(v))
        self.budget.setVisible(bool(v))
        self.switch.setEnabled(bool(v))
        self.sample.setVisible(not v)
        learning = v['learning'] if v else []
        pending = [item for item in learning if not item['done']]
        schedule = [i for i in v['plan'] if i['day'] == 1] if v else []
        self.begin.setVisible(bool(pending or ids))
        self.begin.setEnabled(bool(pending or ids))
        self.recommend.setVisible(bool(schedule and not pending))
        self.recommend.setEnabled(bool(schedule and not pending))
        self.summary.setText(f'今日计划 · {len(learning)-len(pending)}/{len(learning)} 学习 · {len(schedule)} 待练')
        reserved = sum(i['minutes'] for i in pending + schedule)
        self.duration.setText(f'剩余约 {reserved} 分钟' if reserved else '暂无待办')
        self.begin.setText(('继续今日学习' if any(i['done'] for i in learning) else '开始今日学习')
                           if pending else '开始今日练习' if schedule else '手动选题')
        self.days.setValue(state.get('days', 7))
        self.minutes.setValue(state.get('minutes', 30))
        self.role.setCurrentIndex(self.role.findData(state.get('role', 'unknown')))
        self.plan.setHtml(self.plan_html())
        order = list(dict.fromkeys([p['case_id'] for p in v['plan']] + ids)) if v else []
        self.topic.clear()
        for cid in order:
            self.topic.addItem(self.engine.bank[cid]['title'], cid)
        self.count.clear()
        for n in range(1, len(order) + 1):
            self.count.addItem('单题练习' if n == 1 else f'模拟 · {n} 题', n)
        self.practice()
        with QSignalBlocker(self.history):
            self.history.clear()
            for i, record in reversed(list(enumerate(state.get('history', [])))):
                self.history.addItem(f"{record['date']} · {STAGES[record['stage']]} · {STATUS[record['status']]} · {record['title']}", i)
        self.review()
        self.sources()

    def plan_html(self):
        v = self.view
        if not v:
            return ('<h2>你想准备什么岗位？</h2><p>粘贴招聘要求，或先试一个数据分析案例。</p>'
                    '<h3>01　安排当天学习</h3><p>根据岗位方向和可用时间安排学习，再做配套练习。</p>'
                    '<h3>02　说出思路，核对错句</h3><p>独立回答后再看数据反例、课件与追问。</p>'
                    '<h3>03　隔天换一道题</h3><p>区分首次独答、提示后修正和独立迁移。</p>')
        state = v['state']
        plan = v['plan']
        today = [i for i in plan if i['day'] == 1]
        last = {i['case_id']: i for i in state['history']}
        parts = []
        spent = v['profile']['spent']
        if spent:
            parts.append(f'<p>今日已练约 {spent} 分钟（按每题预算估算，追问不重复计时）。</p>')
        for cid in state['deferred']:
            if cid in v['available']:
                parts.append(f'<p>今日已跳过：{escape(self.engine.bank[cid]["title"])}　<a href="defer:{cid}">重新安排</a></p>')
        learning = v['learning']
        pairs = {i['case_id'] for i in learning if i['case_id']}
        parts.append('<h3>01　先学习</h3>')
        if not learning:
            parts.append('<p class="meta">暂无今日学习目标，可调整右侧备考方向和时间后更新计划。</p>')
        for item in learning:
            kind = {'extension': '课外拓展', 'direct': '课内学习'}[item['kind']]
            status = '已完成' if item['done'] else f'{item["minutes"]} 分钟'
            parts.append(f'<p class="entry"><a href="study:{escape(item["id"])}">{escape(item["title"])}</a>'
                         f'　<span class="meta">{kind} · {status}</span></p>'
                         f'<p>{escape(item["objective"])}</p>'
                         f'<p class="meta">{escape(item["reason"])}</p>')
        parts.append('<h3>02　再练习</h3>')
        if any(not i['done'] for i in learning) and today:
            parts.append('<p class="meta">完成上方学习目标后，即可开始今日练习。</p>')
        if not today:
            if not v['available']:
                parts.append('<h3>先选一个练习方向</h3><p>在右侧选择方向并更新计划，即可查看相关考点。</p>')
            elif not state['history'] and not state['deferred']:
                parts.append('<p>未找到足够明确且有对应题卡的需求。可手动选题做方向诊断，不计作招聘方硬要求。</p>')
            else:
                parts.append('<p>没有待安排的今日任务。请核对方向、预算与到期时间，或手动选题。</p>')
        for index, item in enumerate(today, 1):
            key = item['case_id']
            record = last.get(key)
            hint = '未诊断' if not record else '到期复测' if self.engine.due(state, key) else STATUS[record['status']]
            case = self.engine.bank[key]
            paired = ' · 配套练习' if key in pairs else ''
            parts.append(f'<p class="entry"><span style="color:#e56839">{index:02}</span>　'
                         f'<a href="planned:{key}">{escape(case["title"])}</a>&nbsp;&nbsp;'
                         f'<span class="meta" style="font-weight:400">{item["minutes"]} 分钟 · {hint}{paired}'
                         f'&nbsp;&nbsp;<a href="defer:{key}">跳过</a></span></p>'
                         f'<p>{text_html(item["reason"])}</p>')
            match = next((s for s in related(case, self.engine.sources) if s['kind'] == '亲历'), None)
            if match:
                parts.append(f'<p class="meta">同岗问法　<a href="source:{escape(match["id"])}">'
                             f'{escape(match["platform"])} / {escape(match["title"])}</a>　'
                             f'关联：{escape("、".join(match["matches"]))}（非企业原题）</p>')
            parts.append(DIVIDER)
        if len(plan) > len(today):
            parts.append('<h3>后续安排</h3>')
            for item in plan[len(today):]:
                key = item['case_id']
                parts.append(f'<p>第 {item["day"]} 天　<a href="case:{key}">{escape(self.engine.bank[key]["title"])}</a>　{item["minutes"]} 分钟 · {text_html(item["reason"])}</p>')
        parts.append('<h3><a name="record"></a>能力记录 · 点击考点练习</h3>')
        for stage in ('first', 'retry', 'transfer', 'review'):
            attempts = [i for i in state['history'] if i['stage'] == stage and i['case_id'] in v['available']]
            if attempts:
                passed = sum(i['status'] == 'pass' for i in attempts)
                parts.append(f'<span>{STAGES[stage]}通过 {passed}/{len(attempts)}　</span>')
        for key in v['available']:
            item = last.get(key)
            text = '未诊断'
            if item:
                text = STAGES[item['stage']] + ' · ' + STATUS[item['status']]
                if item['due']:
                    text += '　复测 ' + item['due']
            parts.append(f'<p><a href="case:{key}">{escape(self.engine.bank[key]["title"])}</a>　{text}</p>')
        return ''.join(parts)

    def _safe(self, action):
        try:
            action()
        except ValueError as exc:
            feedback(self.notice, str(exc), 'error')

    def run(self, operation, success, *, new_job=False):
        if self.task.busy:
            return
        snapshot = deepcopy(self.view)
        self.stopped = Event()
        api = _Cancellable(self.api, self.stopped) if self.api else None
        def deliver(result):
            def commit():
                if snapshot and not new_job:
                    self.engine._current(snapshot['job_id'])
                self.notice.clear()
                success(result)
            self._safe(commit)
        def failed(code, message):
            if new_job and code == 'NO_KNOWLEDGE_POINTS':
                message = '暂未覆盖此岗位的具体技能，未更改原计划。可在「岗位分析」粘贴完整的技术要求重新核对。'
            feedback(self.notice, message, 'error')
        self.tabs.setEnabled(False)
        self.config.setEnabled(False)
        self.cancel.setVisible(not new_job)
        feedback(self.notice, '正在核对上下文与可用依据…')
        self.task.start(lambda: operation(snapshot, api), deliver, failed, self.unlock)

    def cancel_request(self):
        self.stopped.set()
        self.task.invalidate()
        self.cancel.hide()
        feedback(self.notice, '已取消接收结果，不写入作答；正在等待已发请求结束。')

    def unlock(self):
        self.tabs.setEnabled(True)
        self.config.setEnabled(True)
        self.cancel.hide()

    def sample_job(self):
        self.run(lambda v, a: self.service.analyze_job('数据分析实习 · 自编示例',
                 EXAMPLE_JOBS[0]['description']),
                 lambda job: self.refresh(), new_job=True)

    def apply(self):
        def update():
            view = self.engine.view(self.view['job_id'], role=self.role.currentData(),
                                    days=self.days.value(), minutes=self.minutes.value())
            self.engine.save(view)
            self.view = view
            self.paint_state()
            feedback(self.notice, '计划已更新。手动选择的方向不改变原岗位分析。', 'success')
        self._safe(update)

    def switch_job(self):
        def switch():
            jobs = self.engine.jobs()
            choices = [f'{i+1}　{j["title"]}' for i, j in enumerate(jobs)]
            current = next(i for i, j in enumerate(jobs) if self.view['job_id'] == j['id'])
            selected, ok = QInputDialog.getItem(self, '切换岗位', '恢复此岗位的计划与练习记录', choices, current, False)
            if ok:
                self.service.select_job(jobs[choices.index(selected)]['id'])
                self.refresh()
        self._safe(switch)

    def compare_jobs(self):
        previous = [p for p in self.engine.jobs() if p['id'] != self.view['job_id']]
        if not previous:
            feedback(self.notice, '请先分析第二个岗位，保留两份 JD 后即可对比。')
            return
        titles = [f'{n + 1}　{p["title"]}' for n, p in enumerate(previous)]
        choice, ok = QInputDialog.getItem(self, '岗位对比', '与当前岗位对比', titles, editable=False)
        if ok:
            job = previous[titles.index(choice)]
            profile = planning.profile(job['title'] + '\n' + job['description'])
            detail(self, 'A · 当前岗位　 B · ' + job['title'], planning.compare(self.view['profile'], profile))

    def suggest(self):
        def ok(result):
            self.pick(QUrl('case:' + result['action']))
            feedback(self.notice, '建议：' + result['suggestion'])
            self.notice.setToolTip(result['mode'] + ' · ' + ' → '.join(result['trace']))
        self.run(self.engine.recommend, ok)

    def pick(self, url):
        if url.scheme() == 'study':
            self.open_study(url.path())
            return
        if url.scheme() == 'planned':
            pending = next((item for item in self.view['learning'] if not item['done']), None)
            if pending:
                self.open_study(pending['id'])
                return
        if url.scheme() == 'defer':
            def change():
                self.view = self.engine.defer(deepcopy(self.view), url.path())
                self.paint_state()
                feedback(self.notice, '已重新排程；不改变作答结果和原复测日期。')
            self._safe(change)
            return
        if url.scheme() == 'source':
            self.filter.setCurrentIndex(0)
            self.keyword.setText(url.path())
            self.tabs.setCurrentIndex(4)
            return
        index = self.topic.findData(url.path())
        if url.scheme() in ('case', 'planned') and index >= 0:
            self.topic.setCurrentIndex(index)
            if url.scheme() == 'planned':
                item = next((i for i in self.view['plan'] if i['day'] == 1 and i['case_id'] == url.path()), None)
                if item:
                    self.count.setCurrentIndex(0)
                    self.start(planned_minutes=item['minutes'])
                    return
            self.tabs.setCurrentIndex(1)

    def open_study(self, lesson_id):
        if self.view:
            self.go('learning', {'job_id': self.view['job_id'], 'coach_lesson_id': lesson_id})

    def begin_today(self):
        pending = next((item for item in self.view['learning'] if not item['done']), None)
        if pending:
            self.open_study(pending['id'])
            return
        if self.view['plan'] and self.view['plan'][0]['day'] == 1:
            self.pick(QUrl('planned:' + self.view['plan'][0]['case_id']))
        else:
            self.tabs.setCurrentIndex(1)

    def practice(self):
        session = self.view and self.view['state'].get('session')
        enabled = bool(session)
        for w in self.start_button, self.level, self.topic, self.count:
            w.setEnabled(not enabled and self.topic.count() > 0)
        for w in self.finish, self.answer, self.submit:
            w.setEnabled(enabled)
        self.tabs.tabBar().setVisible(not enabled)
        self.setup.setVisible(not enabled)
        self.exam.setVisible(enabled)
        self.choices.setVisible(bool(self.topic.count()))
        self.start_button.setVisible(bool(self.topic.count()))
        self.back_plan.setVisible(not self.topic.count())
        self.draft_note.setText('草稿自动保存在本机' if enabled else '')
        with QSignalBlocker(self.answer):
            self.answer.setPlainText(session.get('draft', '') if session else '')
        if session:
            n, total = session['index'], len(session['queue'])
            item = session['queue'][n]
            self.topic.setCurrentIndex(self.topic.findData(item['case_id']))
            self.level.setCurrentIndex(item['level'])
            self.count.setCurrentIndex(self.count.findData(total))
            mode = '模拟 · 结束后讲评' if total > 1 else '练习 · 提交后讲评'
            self.progress.setText(f'{mode}　｜　{n+1} / {total}　·　{STAGES[item["stage"]]}')
            title = '换一个场景，独立作答' if item['stage'] == 'transfer' else item['title']
            self.prompt.setHtml('<p class="lead">' + escape(title) + '</p><p>' + text_html(item['question']) + '</p>')
            self.answer.setFocus()
        else:
            self.progress.clear()
            self.prompt.clear()
            self.setup_hint.setText('单题提交后即时讲评，模拟面试在整场结束后统一讲评。' if self.topic.count()
                                    else '请先在今日计划选择方向并更新计划，再回来选择考点。')

    def start(self, checked=False, *, retry=None, planned_minutes=None):
        def begin():
            v = deepcopy(self.view)
            self.engine.start(v, self.topic.currentData(), self.level.currentIndex(), self.count.currentData(),
                              retry=retry, planned_minutes=planned_minutes)
            self.view = v
            self.notice.clear()
            self.tabs.setCurrentIndex(1)
            self.paint_state()
        self._safe(begin)

    def queue_draft(self):
        if self.view and self.view['state'].get('session'):
            self.draft_timer.start()
            self.draft_note.setText(f'{len(self.answer.toPlainText())} / 4000 字')

    def save_draft(self):
        self.draft_timer.stop()
        if self.view and self.view['state'].get('session'):
            value = self.answer.toPlainText()
            if len(value) > 4000:
                feedback(self.notice, '回答超过 4000 字，未保存新草稿。', 'error')
                return
            if self.view['state']['session'].get('draft') != value:
                def write():
                    v = deepcopy(self.view)
                    v['state']['session']['draft'] = value
                    self.engine.save(v)
                    self.view = v
                    self.draft_note.setText('草稿已保存 · ' + str(len(value)) + ' / 4000 字')
                self._safe(write)

    def end(self):
        if QMessageBox.question(self, '结束本场', '保留已提交的回答，放弃草稿并结束本场？已看的复测题不再计作新题。') != QMessageBox.StandardButton.Yes:
            return
        def finish():
            self.draft_timer.stop()
            self.engine.end(deepcopy(self.view))
            self.view = None
            self.refresh()
            self.tabs.setCurrentIndex(2)
        self._safe(finish)

    def send_answer(self):
        text = self.answer.toPlainText()
        self.save_draft()
        def received(result):
            v = deepcopy(self.view)
            self.engine.record(v, result)
            self.view = self.engine.view(v['job_id'])
            self.paint_state()
            if not self.view['state'].get('session'):
                self.tabs.setCurrentIndex(2)
                if result['agent']['fallback']:
                    feedback(self.notice, 'API 不可用，本次使用离线规则；原答与依据已保存。')
        self.run(lambda v, api: self.engine.assess(v, text, api), received)

    def selected(self):
        idx = self.history.currentData()
        if idx is not None and self.view:
            return self.view['state']['history'][idx]

    def review(self):
        item = self.selected()
        self.review_card.setVisible(bool(item))
        self.no_review.setVisible(not item)
        self.history.setToolTip(self.history.currentText())
        if not item:
            self.report.clear()
            return
        case = self.engine.bank.get(item['case_id'])
        current = bool(case and item.get('pack', self.engine.version) == self.engine.version)
        state = self.view['state']
        latest = not any(i['case_id'] == item['case_id']
                         for i in state['history'][self.history.currentData()+1:])
        available = latest and item['case_id'] in self.view['available']
        due = available and self.engine.due(state, item['case_id'])
        retry = available and not due and current and bool((item.get('agent') or {}).get('suggestion'))
        self.report.present(item, case, current=current, due=due, retry=retry, latest=latest,
                            font_size=self.review_size)

    def appeal(self):
        text, ok = QInputDialog.getMultiLineText(self, '复核本题', '写下不同判断、原句或参考依据（不覆盖原判）：')
        if ok and 1 <= len(text.strip()) <= 500:
            def write():
                v = deepcopy(self.view)
                v['state']['history'][self.history.currentData()].setdefault('appeals', []).append(text.strip())
                self.engine.save(v)
                self.view = v
                self.review()
            self._safe(write)
        elif ok:
            feedback(self.notice, '请输入 1～500 字复核意见。', 'error')

    def revise(self):
        item = self.selected()
        self.topic.setCurrentIndex(self.topic.findData(item['case_id']))
        self.level.setCurrentIndex(item['level'])
        self.count.setCurrentIndex(0)
        self.start(retry=item)

    def retest(self):
        self.topic.setCurrentIndex(self.topic.findData(self.selected()['case_id']))
        self.count.setCurrentIndex(0)
        self.start()

    def course(self):
        point = self.engine.bank[self.selected()['case_id']]['point']
        target = {'job_id': self.view['job_id']}
        linked = self.service.linked_courses(point)
        if linked:
            target['course_id'] = linked[0]
        if any(p['id'] == point for p in self.service.require_job()['knowledge_points']):
            target['point_id'] = point
        self.go('learning', target)

    def delete_progress(self):
        if QMessageBox.question(self, '删除本岗位的备考记录', '将清除当前岗位在备考教练中的计划、学习完成状态和情境作答，不可撤销。确定删除？',
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            def remove():
                coach_store.clear(self.service, self.view['job_id'])
                self.view = None
                self.refresh()
            self._safe(remove)

    def update_scope(self):
        cloud = self.service.ai and self.service.ai.is_cloud
        if self.purpose.currentIndex():
            hint = '项目原文在本机分析，请去除个人与团队机密。'
        elif cloud:
            hint = '云端问答会发送问题和已授权的课件片段。'
        else:
            hint = '从本地课件中查找答案和出处。'
        self.reply_hint.setText('根据项目描述提出追问' if self.purpose.currentIndex() else
                                '本地检索 · 云端讲解' if cloud else '本地检索与摘录')
        self.scope_hint.setText(hint)

    def ask(self):
        text = self.question.toPlainText()
        fn = self.engine.project if self.purpose.currentIndex() else self.engine.ask
        self.run(lambda v, api: fn(v['job_id'], text, api), self.reply.show_lesson)

    def show_study_library(self):
        self.keyword.clear()
        self.filter.setCurrentIndex(5)
        self.tabs.setCurrentIndex(4)

    def sources(self):
        if self.engine is None:
            return
        key, mode = self.keyword.text().strip().casefold(), self.filter.currentIndex()
        if mode == 5:
            cards = []
            for item in coach_learning.library(self.service):
                role = ROLES[item['role']]
                if key and key not in (role + str(item)).casefold():
                    continue
                source = item['source']
                kind = '课外拓展' if item['kind'] == 'extension' else '课内学习'
                cards.append(f'<h3>{escape(item["title"])}</h3><p class="meta">{role} · {kind}</p>'
                             f'<p>{text_html(item["objective"])}</p><p>{text_html(item["lesson"])}</p>'
                             f'<p>自检：{text_html(item["check"])}</p>'
                             f'<p class="meta">面经线索：<a href="{escape(source["url"], quote=True)}">'
                             f'{escape(source["platform"])} · {escape(source["title"])} ↗</a></p>')
            self.total.setText(f'{len(cards)} 张')
            self.links.setHtml(DIVIDER.join(cards) or '<p>未找到学习卡，试试岗位方向或技术关键词。</p>')
            return
        case = self.engine.bank.get(self.topic.currentData())
        source = self.engine.sources if mode != 4 else (related(case, self.engine.sources) if case else [])
        html = []
        for idx, item in enumerate(source):
            if mode == 1 and item['collection'] != 'interviews' or mode == 2 and item['kind'] != '招聘' or mode == 3 and item['kind'] != '技术文档':
                continue
            if key and key not in str(item).casefold():
                continue
            tags = ' · '.join(item.get('matches', item['topics']))
            title = escape(item['title'])
            link = escape(item['url'], quote=True)
            meta = '　'.join((item['platform'], item['date'] or '日期不详', item['id'], '查阅 ' + item['checked']))
            trial = (f'　<a href="job:{escape(item["id"])}">用摘要试练</a>' if item['kind'] == '招聘' else '')
            html.append(f'<p class="meta"><b style="color:#087963">{escape(item["kind"])}</b>　{escape(meta)}</p>'
                        f'<p class="entry"><a href="{link}" style="color:#162e2c">{title} ↗</a></p>'
                        f'<p>{text_html(item["note"])}</p><p class="meta">{escape(tags)}{trial}</p>')
        self.total.setText(f'{len(html)} 条')
        if not html:
            html.append('<h3>没有匹配到来源</h3><p>清空关键词或切换筛选条件，再试一次。</p>')
        if mode == 4 and case:
            html.insert(0, '<h3>' + escape(case['title']) + '</h3><p>以下仅按同方向、共同标签关联，不代表原帖问过本题。</p>')
        self.links.setHtml(DIVIDER.join(html))

    def open_source(self, url):
        if url.scheme() == 'job':
            item = next((s for s in self.engine.sources if s['id'] == url.path() and s['kind'] == '招聘'), None)
            if item and QMessageBox.question(self, '用公开摘要练习', '将根据已核验的中文摘要创建目标岗位。摘要不是招聘原文，可能遗漏条件。原岗位记录仍可切回，是否继续？') == QMessageBox.StandardButton.Yes:
                title = ROLES[item['role']] + ' · 摘要 ' + item['id'] + ' · ' + item['title']
                self.run(lambda v, a: self.service.analyze_job(title[:120], item['note']),
                         lambda job: self.refresh(), new_job=True)
            return
        if url.scheme() in ('http', 'https') and (any(QUrl(i['url']) == url for i in self.engine.sources)
                or any(QUrl(u) == url for c in self.engine.bank.values() for u in [c['reference'], *c.get('references', [])])):
            QDesktopServices.openUrl(url)
