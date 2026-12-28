from pathlib import Path

from PySide6.QtCore import QCoreApplication, QDir, QLibraryInfo, QSize, Qt, QTimer, QTranslator
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QMainWindow, QMessageBox, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from .pages.admin import AdminPage
from .pages.auth import AuthPage
from .pages.coach import CoachPage
from .pages.dashboard import DashboardPage
from .pages.history import HistoryPage
from .pages.exam import ExamPage
from .pages.interview import InterviewPage
from .pages.job import JobPage
from .pages.learning import LearningPage
from .pages.settings import SettingsPage
from .pages.progress import ProgressPage
from .application_service import ApplicationService
from .auth_service import Permission, AuthenticationError
from .widgets import brand, button, divider, feedback, label
from .icons import glyph, navigation_icon


class MainWindow(QMainWindow):
    def __init__(self, service=None):
        super().__init__()
        from .font_setup import ensure_fonts
        ensure_fonts()
        self.service = service or ApplicationService()
        self.translator = QTranslator(self)
        if self.translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            QCoreApplication.installTranslator(self.translator)
        self.setWindowTitle("循图——岗位学习与面试辅导系统")
        self.resize(1280, 900)
        self.setMinimumSize(960, 680)
        QDir.setSearchPaths('cm', [str(Path(__file__).resolve().parents[1] / 'resources')])
        self.base_style = (Path(__file__).parent / "styles.qss").read_text(encoding="utf-8")
        self.wide_style = (Path(__file__).parent / "wide.qss").read_text(encoding="utf-8")
        self.setStyleSheet(self.base_style)
        self.wide = False
        self.root_stack = QStackedWidget()
        self.setCentralWidget(self.root_stack)
        self.auth = AuthPage(self.service)
        self.root_stack.addWidget(self.auth)
        shell = QWidget()
        outer = QHBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        sidebar = self.sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(202)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 18, 14, 14)
        side.setSpacing(3)
        logo = brand()
        logo.setContentsMargins(3, 0, 0, 0)
        side.addLayout(logo)
        side.addSpacing(14)
        self.pages = {
            "dashboard": DashboardPage(self.service), "job": JobPage(self.service),
            "coach": CoachPage(self.service), "learning": LearningPage(self.service), "interview": InterviewPage(self.service),
            "progress": ProgressPage(self.service), "history": HistoryPage(self.service), "settings": SettingsPage(self.service),
            "exam": ExamPage(self.service), "admin": AdminPage(self.service),
        }
        self.page_stack = QStackedWidget()
        self.page_stack.setObjectName("pages")
        self.nav = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.containers = {}
        names = {"dashboard": "首页", "learning": "课程学习", "exam": "课程测验", "progress": "地图与进度",
                 "job": "岗位分析", "coach": "备考教练", "interview": "面试练习",
                 "history": "历史记录", "settings": "用户设置", "admin": "管理中心"}
        self.names = names
        self.trail = []
        self.header_bar = QFrame()
        self.header_bar.setObjectName("routeBar")
        strip = QHBoxLayout(self.header_bar)
        strip.setContentsMargins(0, 0, 0, 0)
        self.toolbar = QWidget()
        strip.addWidget(self.toolbar)
        strip.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        from PySide6.QtWidgets import QSizePolicy
        self.toolbar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(22, 12, 22, 12)
        bar.setSpacing(16)
        self.back = button("返回首页", self.go_back)
        self.back.setIcon(glyph("back"))
        self.back.setObjectName("routeBack")
        self.back.setToolTip("返回上一页  ·  Alt + ←")
        bar.addWidget(self.back)
        line = QFrame()
        line.setObjectName("routeLine")
        line.setFixedSize(1, 28)
        bar.addWidget(line)
        self.headers = QStackedWidget()
        bar.addWidget(self.headers, 1)
        self.back_key = QShortcut(QKeySequence("Alt+Left"), self)
        self.back_key.activated.connect(self.go_back)
        sections = {"learning": "自主学习", "job": "求职备考", "history": "个人"}
        for key in names:
            page = self.pages[key]
            if key != 'dashboard':
                self.headers.addWidget(page.header)
            if key in sections:
                side.addWidget(label(sections[key], "navSection", False))
            nav = button("  " + names[key], lambda checked=False, k=key: self.open_section(k))
            nav.setObjectName("navButton")
            nav.setCheckable(True)
            nav.setIcon(navigation_icon({'exam':'edit', 'dashboard':'home', 'progress':'map'}.get(key, key)))
            nav.setIconSize(QSize(20, 20))
            self.group.addButton(nav)
            self.nav[key] = nav
            side.addWidget(nav)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            # 宽屏上限制长文和表单行宽；PDF 与地图仍可并排展开。
            page.setMaximumWidth({'learning': 1840, 'dashboard': 1216, 'progress': 1440, 'settings': 1060,
                                  'interview': 1160, 'exam': 1024, 'job': 1280}.get(key, 1320))
            if key != 'learning':
                page.setMaximumHeight(920 if key != 'dashboard' else 824)
            scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            scroll.setWidget(page)
            if key == 'dashboard':
                scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.containers[key] = scroll
            self.page_stack.addWidget(scroll)
            page.navigate.connect(self.navigate)
            page.changed.connect(self.sync_header)
            page.message.connect(lambda text: self.statusBar().showMessage(text, 5000))
        side.addStretch()
        self.engine_label = label(self.service.engine_label.split(" · ")[0], "smallMuted", False)
        self.engine_label.setToolTip(self.service.engine_label)
        engine = QHBoxLayout()
        engine.setContentsMargins(11, 0, 0, 7)
        dot = label("", wrap=False)
        dot.setPixmap(glyph("spark").pixmap(16, 16))
        engine.addWidget(dot)
        engine.addWidget(self.engine_label, 1)
        side.addLayout(engine)
        side.addWidget(divider())
        identity = QHBoxLayout()
        identity.setContentsMargins(6, 10, 0, 0)
        identity.setSpacing(9)
        self.avatar = label("", "avatar", False)
        self.avatar.setFixedSize(36, 36)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        identity.addWidget(self.avatar)
        details = QVBoxLayout()
        details.setSpacing(2)
        self.user_label = label("", "userIdentity", False)
        self.role = label("", "smallMuted", False)
        details.addWidget(self.user_label)
        details.addWidget(self.role)
        identity.addLayout(details, 1)
        exit_button = button("", self.logout)
        exit_button.setObjectName("quietButton")
        exit_button.setIcon(glyph("logout", "#617973"))
        exit_button.setIconSize(QSize(18, 18))
        exit_button.setAccessibleName("退出登录")
        exit_button.setToolTip("退出登录")
        identity.addWidget(exit_button)
        side.addLayout(identity)
        outer.addWidget(sidebar)
        content = QVBoxLayout()
        content.setSpacing(0)
        content.addWidget(self.header_bar)
        content.addWidget(self.page_stack, 1)
        outer.addLayout(content, 1)
        self.root_stack.addWidget(shell)
        self.auth.authenticated.connect(self.on_login)
        self.current_page = "dashboard"
        self.session_timer = QTimer(self)
        self.session_timer.setInterval(1500)
        self.session_timer.timeout.connect(self.check_session)
        self.close_pending = False
        self.reader_task = self.pages['learning'].assistant.task
        self.reader_task.settled.connect(self.try_pending_close)
        for page in self.pages.values():
            if hasattr(page, "task"):
                page.task.settled.connect(self.try_pending_close)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().hide()
        self.statusBar().messageChanged.connect(lambda message: self.statusBar().setVisible(bool(message)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, 'current_page'):
            return
        wide = self.width() >= 1580 and self.height() >= 880
        if self.wide == wide:
            return
        self.wide = wide
        self.sidebar.setFixedWidth(238 if wide else 202)
        self.setStyleSheet(self.base_style + (self.wide_style if wide else ''))
        self.auth.form.setFixedWidth(430 if wide else 360)
        home = self.pages['dashboard']
        home.setMaximumSize(1472 if wide else 1216, 986 if wide else 824)
        home.banner.setMaximumHeight(308 if wide else 256)
        home.body.setContentsMargins(*((30, 36, 30, 24) if wide else (22, 18, 22, 20)))
        self.pages['job'].setMaximumWidth(1440 if wide else 1280)
        self.toolbar.setMaximumWidth(1840)

    def sync_header(self):
        engine = self.service.ai.label if self.service.ai else self.service.engine_label.split(' · ')[0]
        if self.service.ai and self.service.ai.is_cloud and self.service.ai.remote.base == 'https://api.deepseek.com':
            engine = 'DeepSeek · 已启用'
        self.engine_label.setText(self.engine_label.fontMetrics().elidedText(engine, Qt.TextElideMode.ElideRight, 140))
        self.engine_label.setToolTip(self.service.ai_label if self.service.ai else self.service.engine_label)
        if self.service.current_user is None:
            return
        user = self.service.user
        admin = user["role"] == "admin"
        nickname = user["nickname"]
        self.user_label.setText(self.user_label.fontMetrics().elidedText(nickname, Qt.TextElideMode.ElideRight, 80))
        self.avatar.setText(nickname[:1].upper())
        role = "管理员" if admin else "用户"
        self.role.setText(role + (" · 演示" if self.service.demo else " · 本机"))
        self.user_label.setToolTip(user["nickname"])
        if not admin and not self.nav["admin"].isHidden():
            self.pages["admin"].reset_session()
        self.nav["admin"].setVisible(admin)

    def on_login(self):
        self.pages["interview"].reset()
        self.pages["job"].reset_session()
        self.sync_header()
        self.root_stack.setCurrentIndex(1)
        self.trail.clear()
        self.current_page = "dashboard"
        self.navigate("dashboard")
        self.session_timer.start()

    def check_session(self):
        try:
            self.service.user  # 重新读取账号状态和会话版本。
        except AuthenticationError:
            self.end_session("登录已失效，请重新登录。")
            return
        self.sync_header()
        if self.current_page == "admin" and not self.service.is_admin:
            self.navigate("dashboard")
            self.statusBar().showMessage("管理权限已变更，已返回主页。", 5000)

    def can_leave_interview(self, on_done=None):
        interview = self.pages["interview"]
        if interview.task.busy:
            self.statusBar().showMessage("面试请求仍在执行，请稍候。", 4000)
            return False
        if not interview.active:
            return True
        if interview.session.get("evaluation_pending"):
            interview.reset()
            return True
        try:
            self.service.user
        except AuthenticationError:
            self.end_session("登录已失效，未提交内容已清除。")
            return True
        choice = QMessageBox.question(
            self, "面试尚未结束", "是否结束面试并离开？已提交回答将保存，未提交内容不会保存。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return False
        interview.finish(on_done)
        return False

    def open_section(self, key):
        # 再点当前栏目不应清除试卷、搜索结果或正在输入的内容。
        if key == self.current_page and not (key == 'learning' and self.pages[key].mode != 'course'):
            return
        self.navigate(key, {'mode': 'course'} if key == 'learning' else None)

    def location(self):
        key = self.current_page
        page = self.pages[key]
        data = {}
        name = self.names[key]
        if key == 'learning':
            data = page.reading_location()
            name = '岗位学习' if page.mode == 'job' else '课程学习'
        elif key == 'exam':
            if page.view:
                data = {'attempt_id': page.view['id'], 'index': page.index}
            else:
                data = {'setup': page.setup_state()}
        elif key == 'progress':
            course = bool(page.mode.currentIndex())
            data = {'course_view': course}
            if course:
                data.update(course_id=page.course_map.course.currentData(), node=page.course_map.selector.currentData())
                name = '知识地图'
        elif key == 'job':
            data['preserve_draft'] = True
        elif key == 'history':
            data['search'] = page.search.text()
            name = ('学习记录', '面试记录', '试卷记录')[page.tabs.currentIndex()]
        elif key == 'interview' and page.last_result and page.stack.currentIndex() == 2:
            data['report_id'] = page.last_result['id']
            name = '面试评价'
        elif key == 'coach' and page.tabs.currentIndex() == 0:
            name = '今日计划'
        if hasattr(page, 'tabs'):
            data['_tab'] = page.tabs.currentIndex()
        return key, data, name, self.containers[key].verticalScrollBar().value()

    def go_back(self):
        if self.service.current_user is None or self.current_page == 'dashboard':
            return
        if not self.trail:
            self.navigate('dashboard')
            return
        key, data, _, _ = self.trail[-1]
        self.navigate(key, data, returning=True)

    def navigate(self, key, payload=None, *, returning=False):
        if self.service.current_user is None or key not in self.pages:
            return
        permission = {
            "dashboard": Permission.OWN_HISTORY, "job": Permission.ANALYZE,
            "coach": Permission.LEARN, "learning": Permission.LEARN, "interview": Permission.INTERVIEW,
            "history": Permission.OWN_HISTORY, "settings": Permission.SETTINGS,
            "progress": Permission.OWN_HISTORY,
            "exam": Permission.LEARN,
            "admin": Permission.MANAGE_USERS,
        }[key]
        if not self.service.can(permission):
            self.nav[self.current_page].setChecked(True)
            self.statusBar().showMessage("当前账号没有访问此页面的权限。", 5000)
            if self.service.current_user is None:
                self.end_session("登录已失效，请重新登录。")
            return
        if key != "interview" and not self.can_leave_interview(lambda: self.navigate(key, payload, returning=returning)):
            self.nav[self.current_page].setChecked(True)
            return
        previous = self.location() if not returning and key != 'dashboard' else None
        if key != self.current_page:
            self.statusBar().clearMessage()
        if self.current_page == 'coach' and key != 'coach':
            self.pages['coach'].save_draft()
        if self.current_page == 'learning':
            if key != 'learning' and self.pages['learning'].coach_context:
                self.pages['learning'].task.invalidate()
            self.pages['learning'].assistant.save()
            self.pages['learning'].assistant.invalidate()
            self.pages['learning'].flush_position()
        if self.current_page == 'exam' and key != 'exam':
            self.pages['exam'].leave()
        if key == 'learning':
            payload = dict(payload or {})
            if 'mode' not in payload:
                payload['mode'] = 'job' if self.service.job else 'course'
        try:
            self.pages[key].refresh(payload)
        except AuthenticationError:
            self.end_session("登录已失效，请重新登录。")
            return
        except ValueError as exc:
            self.nav[self.current_page].setChecked(True)
            self.statusBar().showMessage(str(exc), 5000)
            return
        page = self.pages[key]
        scroll = 0
        if returning:
            _, data, _, scroll = self.trail.pop()
            if key == 'history':
                page.search.setText(data['search'])
            tab = data.get('_tab')
            if tab is not None and page.tabs.isTabEnabled(tab) and page.tabs.isTabVisible(tab):
                page.tabs.setCurrentIndex(tab)
        elif key == 'dashboard':
            self.trail.clear()
        elif self.current_page != key or (key == 'learning' and previous[1]['mode'] != page.mode):
            # 完成教练任务后回到计划，不再退回已完成的任务。
            if key == 'coach' and (payload or {}).get('plan') and self.trail and self.trail[-1][0] == 'coach':
                self.trail.pop()
            else:
                self.trail.append(previous)
                del self.trail[:-24]
        self.header_bar.setVisible(key != 'dashboard')
        if key != 'dashboard':
            self.headers.setCurrentWidget(page.header)
            self.back.setText('返回' + (self.trail[-1][2] if self.trail else '首页'))
        self.page_stack.setCurrentWidget(self.containers[key])
        self.containers[key].verticalScrollBar().setValue(scroll)
        if not self.isActiveWindow() or any(item.hasFocus() for item in self.nav.values()):
            self.nav[key].setFocus()
        self.nav[key].setChecked(True)
        self.current_page = key

    def logout(self):
        if not self.can_leave_interview(self.logout):
            return
        self.end_session("已退出登录。")

    def end_session(self, message):
        self.session_timer.stop()
        self.trail.clear()
        self.pages["job"].reset_session()
        self.pages["interview"].reset()
        self.pages["coach"].save_draft()
        self.pages['learning'].flush_position()
        if self.service.current_user:
            self.pages['learning'].assistant.save()
            self.pages['exam'].leave()
        self.pages['exam'].reset_session()
        self.service.logout()
        self.user_label.clear()
        self.nav["admin"].hide()
        # 清除上一用户的缓存展示，返回登录后不留个人记录或密码。
        self.user_label.setToolTip("")
        for key in ("coach", "learning", "progress", "history", "settings", "admin"):
            self.pages[key].reset_session()
        job = self.pages["job"]
        job.snapshot = None
        job.title.clear()
        job.description.clear()
        job.result.clear()
        self.avatar.clear()
        self.role.clear()
        self.pages["dashboard"].reset_session()
        self.auth.sync_key()
        self.auth.tabs.setCurrentIndex(0)
        self.auth.username.clear()
        self.auth.reg_username.clear()
        self.auth.password.clear()
        self.auth.reg_password.clear()
        self.auth.reg_confirmation.clear()
        feedback(self.auth.feedback, message)
        self.statusBar().clearMessage()
        self.root_stack.setCurrentIndex(0)

    def try_pending_close(self):
        if self.close_pending and not self.reader_task.busy and not any(getattr(p, "task", None) and p.task.busy for p in self.pages.values()):
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.reader_task.busy or any(getattr(p, "task", None) and p.task.busy for p in self.pages.values()):
            self.close_pending = True
            self.statusBar().showMessage("正在等待后台请求结束，随后关闭窗口。")
            event.ignore()
        elif self.can_leave_interview(self.close):
            self.session_timer.stop()
            self.pages["coach"].save_draft()
            self.pages['learning'].flush_position()
            self.pages['learning'].assistant.save()
            self.pages['exam'].leave()
            event.accept()
        else:
            event.ignore()
