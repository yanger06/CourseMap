import sqlite3
import sys

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QCheckBox, QInputDialog, QFrame, QHBoxLayout, QLineEdit, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from ..icons import glyph
from ..widgets import TrailBanner, brand, button, divider, feedback, label


class _Forms(QStackedWidget):
    def sizeHint(self):
        return self.currentWidget().sizeHint()

    def minimumSizeHint(self):
        return self.currentWidget().minimumSizeHint()


class AuthPage(QWidget):
    authenticated = Signal()

    def __init__(self, service):
        super().__init__()
        self.service = service
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scene = TrailBanner(portrait=True)
        intro = QVBoxLayout(scene)
        intro.setContentsMargins(50, 44, 24, 0)
        intro.setSpacing(0)
        intro.addLayout(brand())
        intro.addStretch(1)
        intro.addWidget(label('从一门课开始，\n或为面试做准备。', 'coverTitle', False))
        intro.addSpacing(16)
        intro.addWidget(label('阅读课件，按章测验，跟着计划练习。', 'coverDetail'))
        intro.addStretch(7)
        outer.addWidget(scene, 53)
        panel = QFrame()
        panel.setObjectName('account')
        outer.addWidget(panel, 47)
        center = QVBoxLayout(panel)
        center.setContentsMargins(30, 20, 30, 20)
        form = self.form = QWidget()
        form.setFixedWidth(360)
        content = QVBoxLayout(form)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        self.heading = label('', 'authTitle')
        content.addWidget(self.heading)
        content.addSpacing(7)
        self.hint = label('', 'muted')
        content.addWidget(self.hint)
        content.addSpacing(18)
        self.tabs = _Forms()
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        login = self._form()
        self.username = self._field(login, '账号', '请输入账号')
        self.password = self._field(login, '密码', '请输入密码', True)
        self._submit(login, '进入演示空间' if service.demo else '登录并进入首页', self.login)
        self.password.returnPressed.connect(self.login)
        self.username.returnPressed.connect(self.password.setFocus)
        if service.demo:
            self._examples(login)
        reg = self._form()
        self.reg_username = self._field(reg, '账号', '3～24 位字母、数字或下划线')
        self.reg_password = self._field(reg, '密码', '8～128 个字符', True)
        self.reg_confirmation = self._field(reg, '确认密码', '请再次输入密码', True)
        self._submit(reg, '创建账号并进入首页', self.register)
        self.reg_confirmation.returnPressed.connect(self.register)
        content.addWidget(self.tabs)
        self.feedback = label('', 'feedback')
        content.addWidget(self.feedback)
        content.addSpacing(12)
        switch = QHBoxLayout()
        switch.addStretch()
        self.prompt = label('', 'muted', False)
        switch.addWidget(self.prompt)
        self.toggle = button('', lambda: self.tabs.setCurrentIndex(1 - self.tabs.currentIndex()))
        self.toggle.setObjectName('registerSwitch')
        switch.addWidget(self.toggle)
        switch.addStretch()
        content.addLayout(switch)
        self.use_ai = QCheckBox("登录后启用 DeepSeek")
        self.key_button = button("填写密钥", self.enter_key)
        self.key_button.setObjectName("textButton")
        self.ai_available = sys.platform == 'win32' and service.mode == 'real'
        if self.ai_available:
            content.addSpacing(12)
            content.addWidget(divider())
            ai_bar = QHBoxLayout()
            ai_bar.addWidget(self.use_ai)
            ai_bar.addStretch()
            ai_bar.addWidget(self.key_button)
            content.addLayout(ai_bar)
            self.ai_hint = label('', 'smallMuted')
            content.addWidget(self.ai_hint)
            self.sync_key()
        center.addStretch()
        center.addWidget(form, 0, Qt.AlignmentFlag.AlignHCenter)
        center.addStretch()
        note = '演示空间  ·  关闭应用后清空数据' if service.demo else '个人空间  ·  学习记录保存在本机'
        if '模拟数据' in service.engine_label:
            note += '  ·  模拟数据'
        footer = label(note, 'smallMuted')
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.setToolTip(service.engine_label)
        center.addWidget(footer)
        self.tabs.currentChanged.connect(self._switch)
        self._switch(0)

    def sync_key(self):
        if not self.ai_available:
            return
        from ..deepseek_credentials import load_key
        try:
            present = bool(load_key())
        except (ValueError, OSError):
            present = False
        self.use_ai.setEnabled(present)
        self.use_ai.setChecked(present)
        self.key_button.setText('更换密钥' if present else '填写密钥')
        self.ai_hint.setText('AI 会将提问、岗位与练习内容发送给 DeepSeek。' if present else
                             '可选。没有密钥也可以离线学习。')

    def enter_key(self):
        from ..engine.agent import Remote, PRESETS
        from ..deepseek_credentials import save_key
        key, ok = QInputDialog.getText(
            self, '启用 DeepSeek', '粘贴你收到的 DeepSeek API Key。\n'
            '密钥保存在此 Windows 用户的凭据管理器，供本机登录使用。\n'
            '使用云端功能会消耗该密钥的额度，导入课件需另行授权。',
            QLineEdit.EchoMode.Password)
        if not ok:
            return
        try:
            api = Remote(*PRESETS['DeepSeek'], key.strip())
            if not api.key.startswith('sk-') or len(api.key) < 12:
                raise ValueError('请检查密钥格式。')
            save_key(api.key)
        except ValueError:
            feedback(self.feedback, '密钥格式不正确，请粘贴完整的 DeepSeek API Key。', 'error')
            return
        except OSError:
            feedback(self.feedback, '无法写入 Windows 凭据管理器，可登录后在用户设置中临时启用。', 'error')
            return
        self.sync_key()
        feedback(self.feedback, '已保存。登录后可在用户设置中测试连接。', 'success')

    def _form(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.tabs.addWidget(page)
        return box

    @staticmethod
    def _field(box, name, hint, secret=False):
        field = QLineEdit()
        field.setPlaceholderText(hint)
        field.setAccessibleName(name)
        if secret:
            field.setEchoMode(QLineEdit.EchoMode.Password)
        icon = glyph('lock' if secret else 'user', '#7d9790')
        field.addAction(icon, QLineEdit.ActionPosition.LeadingPosition)
        box.addWidget(label(name, 'fieldTitle', False))
        box.addSpacing(8)
        box.addWidget(field)
        box.addSpacing(14)
        return field

    @staticmethod
    def _submit(box, title, action):
        submit = button(title, action, True)
        submit.setObjectName('submit')
        box.addSpacing(6)
        box.addWidget(submit)
        box.addSpacing(12)

    def _examples(self, box):
        def fill(admin=False):
            self.username.setText('admin' if admin else 'student')
            self.password.setText('Admin12345!' if admin else 'Demo12345!')
            self.feedback.clear()
        self.username.setText('student')
        self.password.setText('Demo12345!')
        box.addSpacing(8)
        box.addWidget(divider())
        box.addSpacing(11)
        examples = QHBoxLayout()
        examples.addWidget(label('填入演示账号', 'smallMuted'))
        examples.addStretch()
        for text, admin in [('学生', False), ('管理员', True)]:
            choose = button(text, lambda checked=False, mode=admin: fill(mode))
            choose.setObjectName('textButton')
            examples.addWidget(choose)
        box.addLayout(examples)

    def _switch(self, register):
        self.heading.setText('创建账号' if register else '体验循图' if self.service.demo else '登录循图')
        self.hint.setText('设置账号和密码，开始学习。' if register else
                          '已填好演示账号，点击下方按钮即可体验。' if self.service.demo else
                          '首次使用请先注册，已有账号可直接登录。')
        self.prompt.setText('已有账号？' if register else '还没有账号？')
        self.toggle.setText('返回登录' if register else '立即注册')
        self.feedback.clear()
        self.tabs.updateGeometry()
        (self.reg_username if register else self.username).setFocus()

    def login(self):
        try:
            self.service.login(self.username.text(), self.password.text())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        except sqlite3.Error:
            feedback(self.feedback, "数据库暂时不可用，请稍后重试或联系管理员。", "error")
            return
        if self.ai_available and self.use_ai.isChecked():
            from ..engine.agent import Remote
            try:
                self.service.configure_ai(Remote.saved_deepseek())
            except (ValueError, OSError):
                self.service.configure_ai()
        self.feedback.clear()
        self.password.clear()
        self.reg_password.clear()
        self.reg_confirmation.clear()
        self.authenticated.emit()

    def register(self):
        try:
            self.service.register(self.reg_username.text(), self.reg_password.text(), self.reg_confirmation.text())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        except sqlite3.Error:
            feedback(self.feedback, "数据库暂时不可用，请稍后重试或联系管理员。", "error")
            return
        self.username.setText(self.reg_username.text().strip())
        self.password.setText(self.reg_password.text())
        self.reg_password.clear()
        self.reg_confirmation.clear()
        self.tabs.setCurrentIndex(0)
        self.login()
