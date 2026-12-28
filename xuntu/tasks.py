"""每页一个串行后台任务，主线程派发结果；失效任务不更新页面。"""
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from .integration import BusinessError


class CallThread(QThread):
    def __init__(self, function, parent):
        super().__init__(parent)
        self.function = function
        self.value = None
        self.error = None

    def run(self):
        try:
            self.value = self.function()
        except BusinessError as exc:
            self.error = (exc.code, str(exc))
        except ValueError as exc:
            self.error = ('VALIDATION', str(exc))
        except Exception:
            self.error = ('REQUEST_FAILED', '操作失败，请检查模块或数据库后重试。')
        finally:
            self.function = None


class AsyncTask(QObject):
    settled = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.thread = None
        self.version = 0

    @property
    def busy(self):
        return self.thread is not None

    def invalidate(self):
        self.version += 1

    def start(self, function, success, failure, cleanup):
        if self.busy:
            return False
        self.version += 1
        self.token = self.version
        self.callbacks = success, failure, cleanup
        service = getattr(self.parent(), 'service', None)
        self.thread = CallThread(service.bind_call(function) if hasattr(service, 'bind_call') else function, self)
        self.thread.finished.connect(self.deliver)
        self.thread.start()
        return True

    @Slot()
    def deliver(self):
        if not self.thread.wait(0):
            QTimer.singleShot(10, self.deliver)
            return
        thread = self.thread
        valid = self.token == self.version
        success, failure, cleanup = self.callbacks
        self.callbacks = ()
        self.thread = None
        thread.deleteLater()
        if valid:
            cleanup()
            if thread.error:
                failure(*thread.error)
            else:
                success(thread.value)
        self.settled.emit()
