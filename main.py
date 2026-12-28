"""循图桌面端及资源管理入口。用 python main.py --help 查看参数。"""
import argparse
from contextlib import ExitStack
from dataclasses import replace
from getpass import getpass
import importlib
import logging
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from xuntu.application_service import ApplicationService
from xuntu.config import DEFAULT_CONFIG, ROOT, Settings, enable_logging, load_config, save_config
from xuntu.database import DEFAULT_DB
from xuntu.integration import BusinessGateway, mock_bundle


def arguments():
    parser = argparse.ArgumentParser(description='循图 CourseMap · 岗位学习与面试辅导')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB, help='SQLite 数据库路径')
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG, help='本机 JSON 配置文件')
    parser.add_argument('--backend', default='local', help='local（默认）或 mock（仅临时测试）或可信 module:function')
    parser.add_argument('--demo', action='store_true', help='临时演示账号，退出即清空数据库，仍使用真实引擎')
    parser.add_argument('--showcase', action='store_true', help='内部界面回归：仅临时模拟数据')
    parser.add_argument('--provider', choices=['offline', 'ollama', 'local-api'], help='本次启动使用的本机推理后端')
    parser.add_argument('--model', help='本机模型名')
    parser.add_argument('--top-k', type=int, help='每次检索的资料上限 1～5')
    parser.add_argument('--admin', default='admin', help='用于导入课件的管理员账号')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--save-config', action='store_true', help='保存上述覆盖参数后退出')
    actions.add_argument('--reset-config', action='store_true', help='重置配置为默认值后退出')
    actions.add_argument('--check-gui', action='store_true', help='使用临时库启动并校验 Qt 登录窗口后退出')
    actions.add_argument('--check', action='store_true', help='在临时库校验资源和推理，不更改正式数据')
    actions.add_argument('--import-courses', type=Path, help='按编号子目录向已有课程追加本机授权资料')
    args = parser.parse_args()
    if args.showcase:
        args.demo = True
        args.backend = 'mock'
    if args.backend == 'mock' and not args.demo:
        parser.error('mock 仅可配合 --demo 运行，不得向正式库写入测试结果。')
    if args.import_courses and (args.demo or args.backend != 'local'):
        parser.error('导入课件仅可在正式本机模式下使用。')
    return args


def launch(args):
    if args.reset_config:
        save_config(Settings(), args.config)
        print('已恢复默认配置。')
        return 0
    settings = load_config(args.config)
    overrides = {k: v for k, v in vars(args).items() if k in ('provider', 'model', 'top_k') and v is not None}
    settings = replace(settings, **overrides)
    if args.save_config:
        save_config(settings, args.config)
        print('配置已保存：', args.config)
        return 0
    modules = None
    if args.backend == 'mock':
        modules = mock_bundle()
    elif args.backend != 'local':
        try:
            module, factory = args.backend.split(':', 1)
            modules = getattr(importlib.import_module(module), factory)()
            BusinessGateway(modules)
        except Exception as exc:
            raise ValueError('无法载入指定业务工厂，请检查 --backend。') from exc
    with TemporaryDirectory(prefix='coursemap_') as directory, ExitStack() as cleanup:
        path = Path(directory) / 'temporary.sqlite3' if args.demo or args.check or args.check_gui else args.db.expanduser().resolve()
        log_handler = enable_logging(path.parent)
        # Release the log before TemporaryDirectory removes it on Windows.
        cleanup.callback(log_handler.close)
        cleanup.callback(logging.getLogger('xuntu').removeHandler, log_handler)
        service = ApplicationService(path, demo=args.demo or args.check or args.check_gui, modules=modules,
                                     settings=settings, config_path=args.config)
        if args.check:
            service.login('student', 'Demo12345!')
            job = service.analyze_job('应用开发', 'Python SQL HTTP')
            first = job['knowledge_points'][0]
            pages = service.search_materials(first['id'])['materials']
            if not pages:
                raise ValueError('测试查询未获得课程来源，请检查课件。')
            if service.mode == 'real' and modules is None:
                # 用独立临时库实测业务，而不是只校验文件存在或界面能绘制。
                report = service.start_interview('基础', 1)
                report = service.finish_interview(service.advance_interview(report, '不会。'))
                if not report['weak_points']:
                    raise ValueError('面试自检未得到复习目标。')
                service.review_target(report['id'], report['weak_points'][0]['id'])
                preview = service.original_source(pages[0])
                print('通过：面试、评价与复习；原件：', preview.name if preview else '仅文字来源')
            if modules is None:
                from xuntu.coach import Coach
                from xuntu.engine.agent import DecisionAPI
                coach = Coach(service)
                base = ROOT if args.config == DEFAULT_CONFIG else args.config.resolve().parent
                if (base / settings.course_root).resolve() == (ROOT / 'resources/courses').resolve():
                    answer = coach.ask(job['id'], 'LEFT JOIN 为什么能保留没有订单的用户？')
                    if 'sql.pdf' not in answer or '第 2 页' not in answer:
                        raise ValueError('跨课件检索未找到预期原页。')
                    print('通过：自由检索 /', service.retrieval_label, '/ sql.pdf 第 2 页')
                view = coach.view(job['id'], role='data')
                coach.start(view, 'conversion')
                api = DecisionAPI(settings) if service.mode in ('local-api', 'ollama') else None
                result = coach.assess(view, '用 LEFT JOIN 保留用户，在 WHERE 里筛已支付订单，COUNT(订单号) 就是付费人数。', api)
                if result['status'] != 'incorrect' or '1/3' not in result['agent']['details']['lab']:
                    raise ValueError('备考教练反例自检失败。')
                if result['agent']['fallback']:
                    raise ValueError('模型决策失败，已退回离线策略。请核查本机服务。')
                coach.record(view, result)
                print(f'通过：{len(coach.bank)} 张题卡 / {len(coach.sources)} 条来源 / SQL 实算与存档 /',
                      result['agent']['mode'], ' → '.join(result['agent']['trace']))
            print(f'通过：{service.engine_label} / {len(service.list_courses())} 门课 / {pages[0]["source"]}')
            return 0
        if args.import_courses:
            service.login(args.admin, getpass('管理员密码：'))
            service.require_admin()
            if input('资料将保存在本机并向课程用户开放。确认有权使用并导入？[y/N] ').strip().lower() != 'y':
                print('未导入。')
                return 0
            note = input('请填写资料来源及共享授权说明：').strip()
            print('已处理课程：', ', '.join(service.import_courses(args.import_courses, authorization=note)))
            return 0
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QIcon
        from xuntu.main_window import MainWindow
        app = QApplication(sys.argv[:1])
        app.setApplicationName('循图 CourseMap')
        app.setWindowIcon(QIcon(str(ROOT / 'resources/icon.png')))
        app.setOrganizationName('CourseMap')
        app.setStyle('Fusion')
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
        app.setAttribute(Qt.ApplicationAttribute.AA_DontShowIconsInMenus, True)
        if args.showcase:
            from xuntu.showcase import seed_showcase
            seed_showcase(service)
        window = MainWindow(service)
        if args.showcase:
            service.login('student', 'Demo12345!')
            window.on_login()
        bounds = app.primaryScreen().availableGeometry()
        window.resize(min(settings.window_width, bounds.width()), min(settings.window_height, bounds.height()))
        window.show()
        if args.check_gui:
            app.processEvents()
            if not window.isVisible() or window.grab().isNull():
                raise ValueError('窗口未成功显示。')
            if modules is None:
                if not args.showcase:
                    service.login('student', 'Demo12345!')
                    window.on_login()
                window.navigate('coach')
                app.processEvents()
                if window.current_page != 'coach' or not window.pages['coach'].engine.bank:
                    raise ValueError('备考教练窗口或题包不可用。')
                print('通过：备考工作台与来源库')
            print('通过：Qt 窗口 /', service.engine_label, '/', window.size().toTuple())
            window.close()
            return 0
        return app.exec()


def main():
    if sys.argv[1:2] in (['admin-init'], ['maintain']):
        if sys.argv.pop(1) == 'admin-init':
            from setup_admin import main as command
        else:
            from maintain import main as command
        return command()
    args = arguments()
    try:
        return launch(args)
    except (ValueError, OSError, sqlite3.Error, ImportError, EOFError) as exc:
        message = str(exc)
        if isinstance(exc, sqlite3.Error):
            message = '数据库无法读写，请检查文件和目录权限，或使用已验证的备份恢复。'
        if isinstance(exc, ImportError):
            message = f'缺少依赖 {exc.name}，请按 README 安装 requirements-lock.txt。'
        print('循图启动失败：' + message, file=sys.stderr)
        if getattr(sys, 'frozen', False) and len(sys.argv) == 1:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication([])
            QMessageBox.critical(None, '循图启动失败', message)
        return 1


if __name__ == '__main__':
    sys.exit(main())
