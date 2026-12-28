"""选择新文件后在页面的后台任务中导出，权限和最终写入均由维护服务校验。"""
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from ..maintenance import backup_database, export_learning
from ..widgets import feedback


def save_file(page, *, backup=False):
    if page.task.busy:
        return
    service = page.service
    session = service.session
    if not session or (backup and not service.is_admin):
        feedback(page.file_feedback, "当前账号没有执行此操作的权限。", "error")
        return
    if backup:
        title, suffix, file_type, action = "备份数据库", ".sqlite3", "SQLite 数据库 (*.sqlite3 *.db)", backup_database
    else:
        title, suffix, file_type, action = "导出学习记录", ".md", "Markdown 文档 (*.md)", export_learning
    name = f"循图-{title}-{datetime.now():%Y%m%d-%H%M%S}{suffix}"
    path, _ = QFileDialog.getSaveFileName(page, title, str(Path.home() / name), file_type,
                                          options=QFileDialog.Option.DontConfirmOverwrite)
    if not path or service.session is not session:
        return
    destination = Path(path)
    if not destination.suffix:
        destination = destination.with_suffix(suffix)
    page.file_button.setEnabled(False)
    feedback(page.file_feedback, f"正在{title}，请稍候…")

    def saved(result):
        feedback(page.file_feedback, f"已保存到：{result or destination}", "success")
        page.message.emit(f"{title}成功。")

    page.task.start(lambda: action(service, destination), saved,
                    lambda code, text: feedback(page.file_feedback, text, "error"),
                    lambda: page.file_button.setEnabled(True))
