"""真实业务组件装配；纯离线模式不会初始化网络模型。"""
from .topics import COURSES


def build_engine(settings, base):
    from ..integration import ModuleBundle
    from .classifier import trained
    from .retrieval import load_courses, Retriever
    from .analysis import JobAnalyzer
    from .learning import LearningGenerator
    from .interview import InterviewEngine
    from .provider import LocalModel

    root = base / settings.course_root
    file = base / settings.training_file
    if not file.is_file():
        raise ValueError(f'未找到分类训练语料：{file}。请还原资源或修改 training_file。')
    if not root.is_dir():
        raise ValueError(f'未找到课件目录：{root}。请还原 resources/courses 或修改 course_root。')
    catalog = load_courses(root)
    missing = COURSES.keys() - {c['id'] for c in catalog}
    if missing:
        raise ValueError('缺失或无文本的课件：' + '、'.join(sorted(missing)) + '。请还原相应目录中的 PDF/PPTX。')
    classifier = trained(file, file.stat().st_mtime_ns)
    generator = LearningGenerator()
    interview = InterviewEngine()
    mode = 'real'
    model_status = '未调用 LLM：本地 SVM、检索与规则可独立运行'
    if settings.provider != 'offline':
        import logging
        try:
            LocalModel(settings).check()
        except ValueError:
            model_status = '本机模型不可用，已回退离线；未下载或安装模型'
            logging.getLogger('xuntu').warning('model.startup code=OFFLINE_FALLBACK')
        else:
            mode = settings.provider
            model_status = '本机模型已连接；任务输出仍需独立校验'
    analyzer, evaluator = JobAnalyzer(classifier=classifier), interview
    if mode in ('local-api', 'ollama'):
        from .cloud import CloudTutor, CloudLearning, CloudAnalyzer, CloudInterview
        from .model_transport import LocalTransport
        tutor = CloudTutor(LocalTransport(settings), settings.temperature)
        generator = CloudLearning(generator, tutor)
        analyzer = CloudAnalyzer(analyzer, tutor)
        interview = evaluator = CloudInterview(interview, evaluator, tutor)
    modules = ModuleBundle(analyzer, Retriever(), generator, interview, evaluator, mode=mode, model_status=model_status)
    return modules, catalog
