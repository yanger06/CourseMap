"""GUI 唯一业务入口：协调五个外部模块与 SQLite，不在写事务中等待网络。"""
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
import json
import threading

from .auth_service import Permission, utc_now
from .sqlite_service import SQLiteService, encode
from .integration import BusinessGateway, BusinessError
from .config import DEFAULT_CONFIG, ROOT, load_config
from .loop_service import LearningLoopMixin
from .course_study import CourseStudyMixin
from .exam_service import ExamMixin
from .reading_service import ReadingMixin
from .engine.topic_registry import can_interview, REGISTRY
from . import learning_progress, review_service
from .lecture_format import without_code


class ApplicationService(ExamMixin, ReadingMixin, CourseStudyMixin, LearningLoopMixin, SQLiteService):
    def __init__(self, *args, modules=None, config_path=DEFAULT_CONFIG, settings=None, **kwargs):
        from pathlib import Path
        settings = settings or load_config(config_path)
        self.settings = settings
        self.config_path = Path(config_path)
        catalog = None
        self._originals = {}
        self._page_counts = {}
        if modules is None:
            from .engine import build_engine
            base = ROOT if Path(config_path) == DEFAULT_CONFIG else Path(config_path).resolve().parent
            modules, catalog = build_engine(settings, base)
            # 只给随包原件建立映射。数据库中的文件名和 Markdown 永远不能指定打开的路径。
            from .engine.retrieval import _materials
            from hashlib import sha256
            root = (ROOT / 'resources/courses').resolve()
            if (base / settings.course_root).resolve() == root:
                for course in catalog:
                    cid = course['id']
                    name = cid + ('.pptx' if cid == 'http' else '.pdf')
                    source = (root / cid / name).resolve()
                    if not source.is_relative_to(root) or not source.is_file():
                        continue
                    digest = sha256(source.read_bytes()).digest()
                    for page in _materials(course):
                        if page['file_name'] == name:
                            self._originals[page['id']] = (page, source, digest)
        super().__init__(*args, catalog=catalog, **kwargs)
        self.gateway = BusinessGateway(modules, timeout=settings.timeout, top_k=settings.top_k)
        self.engine_label = {'real': '本地学习引擎 · SVM 与课件检索', 'mock': '接口测试 · 模拟数据',
                             'ollama': '本机 Ollama · 课件增强', 'local-api': '本机 API · 课件增强'}.get(
                                 modules.mode, '外部适配器')
        self.retrieval_label = ('GTE 向量融合' if getattr(modules.retriever, 'encoder', None) is not None
                                else '离线词法增强' if modules.mode in ('real', 'local-api', 'ollama') else '适配器')
        if modules.model_status:
            self.engine_label += ' · ' + modules.model_status
        self._operation_lock = threading.Lock()
        self._request_context = threading.local()
        self._base_modules = modules
        self._base_ai = getattr(modules.generator, 'tutor', None)
        self.ai = self._base_ai

    @property
    def ai_label(self):
        return self.ai.label if self.ai else '云端 AI 未启用'

    @property
    def execution_mode(self):
        return ('模拟业务适配器' if self.mode == 'mock' else self.ai.label if self.ai else
                '本地 SVM / 词法检索 / 抽取与规则（未调用 LLM）')

    def configure_ai(self, remote=None, *, allow_imported=False):
        """切换当前登录的教学 API；仅在内存中持有凭据，不触发网络。"""
        from dataclasses import replace
        from .engine.cloud import CloudAnalyzer, CloudInterview, CloudLearning, CloudTutor
        self._stamp()
        modules = self._base_modules
        tutor = CloudTutor(remote, self.settings.temperature) if remote else None
        if tutor:
            tutor.allow_imported = allow_imported
            # 始终从离线业务核心装配，避免同时调用本地和云端模型。
            if self._base_ai:
                modules = replace(modules, analyzer=modules.analyzer.local, generator=modules.generator.local,
                                  interview=modules.interview.interview, evaluator=modules.evaluator.evaluator)
            interview = CloudInterview(modules.interview, modules.evaluator, tutor)
            modules = replace(modules, analyzer=CloudAnalyzer(modules.analyzer, tutor),
                              generator=CloudLearning(modules.generator, tutor),
                              interview=interview, evaluator=interview)
        self.gateway = BusinessGateway(modules, timeout=self.settings.timeout, top_k=self.settings.top_k)
        self.ai = tutor or self._base_ai

    def check_ai(self):
        """由用户点击后实际发送一次小型 JSON 请求。"""
        from .engine.cloud import ERRORS
        self._stamp()
        tutor = self.ai
        if tutor is None:
            raise ValueError('请先填写 Key 并启用云端 AI。')
        try:
            return tutor.check(self.settings.timeout)
        except ERRORS:
            raise ValueError('连接测试失败，请检查接口地址、模型、Key 和网络。') from None

    def logout(self):
        """恢复原始组件，防止下一账号沿用上一账号的 API 凭据。"""
        self.ai = getattr(self, '_base_ai', None)
        if hasattr(self, '_base_modules'):
            self.gateway = BusinessGateway(self._base_modules, timeout=self.settings.timeout,
                                           top_k=self.settings.top_k)
        super().logout()

    def bind_call(self, function):
        """在 GUI 提交任务时捕获会话，禁止排队任务使用后来登录的账号。"""
        expected = self.session
        def bound():
            self._request_context.expected = expected
            try:
                return function()
            finally:
                del self._request_context.expected
        return bound

    @property
    def mode(self):
        return self.gateway.modules.mode

    def _stamp(self):
        # Session 的对象身份也需保持一致：同账号退出再登录仍视为新会话。
        self.user
        if hasattr(self._request_context, 'expected') and self.session is not self._request_context.expected:
            raise BusinessError('STALE_CONTEXT', '登录状态已改变，本次请求已丢弃。')
        return self.session

    def _guard(self, stamp, conn, permission, job_id=None):
        user = self.require_permission(conn, permission)
        if self.session is not stamp:
            raise BusinessError('STALE_CONTEXT', '登录状态已改变，本次结果已丢弃。')
        if job_id and (self._job(conn, user['id']) or {}).get('id') != job_id:
            raise BusinessError('STALE_CONTEXT', '目标岗位已改变，请重新发起请求。')
        return user

    def _get_artifact(self, conn, user_id, kind, entity_id):
        row = conn.execute('SELECT payload_json FROM business_artifacts WHERE user_id=? AND kind=? AND entity_id=?',
                           (user_id, kind, entity_id)).fetchone()
        return json.loads(row[0]) if row else None

    def _put_artifact(self, conn, user_id, kind, entity_id, payload):
        conn.execute('INSERT INTO business_artifacts VALUES (?, ?, ?, ?) '
                     'ON CONFLICT(user_id,kind,entity_id) DO UPDATE SET payload_json=excluded.payload_json',
                     (user_id, kind, entity_id, encode(payload)))

    def _job(self, conn, user_id):
        job = super()._job(conn, user_id)
        if job:
            artifact = self._get_artifact(conn, user_id, 'analysis', job['id'])
            job.update(artifact or {'summary': '旧版岗位，请重新分析以获取知识点。', 'knowledge_points': [], 'mode': 'legacy'})
        return self._course_links(conn, job) if job else None

    def _course_links(self, conn, job, *, include_published=False):
        from .engine.course_links import relink
        if not job.get('knowledge_points') or self.mode == 'mock':
            return job
        documents = [dict(r) for r in conn.execute(
            'SELECT d.id,d.digest,d.course_id,d.file_name FROM document_sources d '
            'JOIN courses c ON c.id=d.course_id WHERE c.published=1')]
        catalog = [dict(r) for r in conn.execute('SELECT id,title,content FROM courses WHERE published=1')]
        linked = relink(job, catalog, documents, include_published=include_published)
        if not documents or include_published:
            from .course_study import _sources
            docs = {(d['course_id'], d['file_name']): d for d in documents}
            refs = {(c['id'], entry['file_name']): entry for c in catalog for entry, _ in _sources(self, c, docs)}
            for point in linked['knowledge_points']:
                for hit in point.get('course_evidence', []):
                    ref = refs.get((hit['course_id'], hit['file_name']))
                    if ref:
                        hit.update({k: ref[k] for k in ('source_key', 'source_kind', 'digest')})
        return linked

    def learning_catalog(self):
        from .engine.course_links import imported_catalog
        catalog = self.list_courses()
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.LEARN)
            documents = [dict(r) for r in conn.execute('SELECT course_id,file_name FROM document_sources '
                                                      'JOIN courses ON courses.id=course_id WHERE published=1')]
        return imported_catalog(catalog, documents) if documents else catalog

    def linked_courses(self, point_id):
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.LEARN)
            topic = REGISTRY.get(point_id)
            result = self._course_links(conn, {'knowledge_points': [
                {'id': point_id, 'course_ids': list(topic.course_ids) if topic else []}]})
            return result['knowledge_points'][0]['course_ids']

    def get_job(self, job_id):
        with self.db.transaction() as conn:
            user = self.require_user(conn)
            row = conn.execute('SELECT * FROM jobs WHERE id=? AND user_id=?', (job_id, user['id'])).fetchone()
            if row is None:
                raise ValueError('岗位不存在或无权访问。')
            artifact = self._get_artifact(conn, user['id'], 'analysis', job_id) or {}
            return self._course_links(conn, {'id': row['id'], 'title': row['title'], 'description': row['description'],
                    'skills': json.loads(row['skills_json']), 'course_ids': json.loads(row['course_ids_json']), **artifact})

    def select_job(self, job_id):
        """只切换所属岗位指针，不复制 JD，不改写创建时间和历史场次。"""
        stamp = self._stamp()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.ANALYZE)
            if not conn.execute('SELECT 1 FROM jobs WHERE id=? AND user_id=?', (job_id, user['id'])).fetchone():
                raise ValueError('岗位不存在或无权访问。')
            conn.execute('INSERT INTO active_jobs(user_id,job_id) VALUES (?,?) '
                         'ON CONFLICT(user_id) DO UPDATE SET job_id=excluded.job_id', (user['id'], job_id))
            return self._job(conn, user['id'])

    def analyze_job(self, title, description):
        title, description = title.strip(), description.strip()
        if not title or not description:
            raise ValueError('请填写岗位名称和岗位描述。')
        if len(title) > 120 or len(description) > 20000:
            raise ValueError('岗位名最多 120 字，岗位描述最多 20000 字。')
        stamp = self._stamp()
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.ANALYZE)
            previous = self._job(conn, user['id'])
            previous_id = previous['id'] if previous else None
        analysis = self.gateway.analyze(title, description)
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.ANALYZE)
            current = self._job(conn, user['id'])
            if (current['id'] if current else None) != previous_id:
                raise BusinessError('STALE_CONTEXT', '目标岗位已改变，请重新分析。')
            same = current and current['title'] == title and current['description'] == description
            job_id = current['id'] if same else uuid4().hex
            if same and current.get('review_history'):
                analysis['review_history'] = current['review_history']
                self._apply_reviews(analysis)
            # 仅在存在导入资料时把真实课件的证据快照写入分析记录。
            # 随包示例在展示时动态关联，不把未读示例写进个人导出。
            if conn.execute('SELECT 1 FROM document_sources LIMIT 1').fetchone():
                analysis = self._course_links(conn, analysis)
            catalog_ids = {r[0] for r in conn.execute('SELECT id FROM courses WHERE published=1')}
            course_ids = list(dict.fromkeys(c for p in analysis['knowledge_points'] for c in p['course_ids'] if c in catalog_ids))
            if same:
                conn.execute('UPDATE jobs SET skills_json=?,course_ids_json=? WHERE id=? AND user_id=?',
                             (encode(analysis['skills']), encode(course_ids), job_id, user['id']))
            else:
                conn.execute('DELETE FROM active_jobs WHERE user_id=?', (user['id'],))
                conn.execute('INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?)',
                             (job_id, user['id'], title, description, encode(analysis['skills']), encode(course_ids), utc_now()))
            self._put_artifact(conn, user['id'], 'analysis', job_id, {**analysis, 'mode': self.mode})
            review_service.create(conn, user['id'], job_id, '', '岗位分析', analysis,
                                  [{'source': '输入 JD', 'content': description}], self.execution_mode)
            return self._job(conn, user['id'])

    @staticmethod
    def _apply_reviews(analysis):
        from .engine.analysis import LEVELS
        points = analysis['knowledge_points']
        for point in points:
            changes = [item for item in analysis['review_history'] if item['point_id'] == point['id']
                       and item['quote'] == point.get('evidence_quote', '')]
            if changes:
                point.setdefault('initial_level', point['requirement_level'])
                point.update(requirement_level=changes[-1]['after'], review_reason=changes[-1]['reason'])
        points.sort(key=lambda point: list(LEVELS).index(point['requirement_level']))
        analysis['summary'] = '\n'.join(
            f"{LEVELS[p['requirement_level']]}：{p['title']}"
            + (f"（原文：{p['evidence_quote']}）" if p.get('evidence_quote') else '')
            + (f"〔个人复核：{p['review_reason']}〕" if p.get('review_reason') else '') for p in points)

    def review_analysis(self, job_id, point_id, level, reason):
        """只调整当前账号的学习优先级，不改写招聘原文或历史面试快照。"""
        if level not in ('required', 'preferred', 'mentioned') or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300:
            raise ValueError('请选择学习优先级，并填写 1～300 字的复核依据。')
        stamp = self._stamp()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.ANALYZE, job_id)
            analysis = self._get_artifact(conn, user['id'], 'analysis', job_id)
            points = (analysis or {}).get('knowledge_points', [])
            point = next((p for p in points if p['id'] == point_id), None)
            if not point or 'requirement_level' not in point:
                raise ValueError('该岗位不存在此知识点，请重新分析。')
            analysis.setdefault('review_history', []).append({
                'point_id': point_id, 'before': point['requirement_level'], 'after': level,
                'quote': point.get('evidence_quote', ''), 'reason': reason.strip(), 'time': utc_now()})
            self._apply_reviews(analysis)
            self._put_artifact(conn, user['id'], 'analysis', job_id, analysis)
            return self._job(conn, user['id'])

    def imported_documents(self, course_id=None):
        """只列已发布课程中实际入库的 PDF，排除随包示例。"""
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.LEARN)
            return [dict(row) for row in conn.execute(
                'SELECT d.id,d.course_id,d.file_name,d.digest FROM document_sources d '
                'JOIN courses c ON c.id=d.course_id WHERE c.published=1 '
                'AND lower(d.file_name) LIKE ? AND (? IS NULL OR d.course_id=?) '
                'ORDER BY d.rowid', ('%.pdf', course_id, course_id))]

    def imported_pdf(self, document_id):
        from hashlib import sha256
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.LEARN)
            row = conn.execute(
                'SELECT d.original,d.digest FROM document_sources d JOIN courses c ON c.id=d.course_id '
                'WHERE d.id=? AND c.published=1 AND lower(d.file_name) LIKE ?',
                (document_id, '%.pdf')).fetchone()
            if row is None:
                raise ValueError('该 PDF 不存在或课程已下架。')
            data, digest = row
            if sha256(data).hexdigest() != digest:
                raise ValueError('PDF 完整性校验失败，请联系管理员重新导入。')
            return data

    def original_source(self, material):
        from hashlib import sha256
        original = self._originals.get(material.get('id'))
        if original:
            page, path, digest = original
            if all(material.get(k) == v for k, v in page.items()):
                try:
                    if path.resolve() == path and sha256(path.read_bytes()).digest() == digest:
                        return path
                except OSError:
                    pass
        if not material.get('course_id') or not material.get('file_name'):
            return None
        # 导入原件随库保存；只在正文与物理页一致时提供可控缓存路径。
        self.user
        with self.db.transaction() as conn:
            row = conn.execute('SELECT digest,original FROM document_sources WHERE course_id=? AND file_name=?',
                               (material['course_id'], material['file_name'])).fetchone()
        if row:
            digest, data = row
            if sha256(data).hexdigest() != digest:
                return None
            suffix = Path(material['file_name']).suffix.lower()
            cache = self.db.path.parent / 'source-cache'
            cache.mkdir(exist_ok=True)
            path = cache / (digest + suffix)
            if not path.exists() or sha256(path.read_bytes()).hexdigest() != digest:
                path.write_bytes(data)
            from .engine.retrieval import _read_pages, clean_page_text, _PAGE
            pages = list(_read_pages(path))
            page = material.get('page_number')
            if (type(page) is int and 1 <= page <= len(pages)
                    and _PAGE.sub(r'> \g<0>', clean_page_text(pages[page - 1])) == material['content'].strip()):
                return path
        return None

    def search_materials(self, point_id):
        stamp = self._stamp()
        job = self.require_job()
        point = next((p for p in job['knowledge_points'] if p['id'] == point_id), None)
        if point is None:
            raise ValueError('知识点不属于当前岗位，请重新选择。')
        materials = self.gateway.search(point['title'], [point_id], [c for c in self.learning_catalog()
                                                           if c['id'] in point['course_ids']])
        with self.db.transaction() as conn:
            self._guard(stamp, conn, Permission.LEARN, job['id'])
        return {'job_id': job['id'], 'point': point, 'materials': materials}

    @staticmethod
    def _linked_point(job, course_id, point_id):
        for point in job['knowledge_points']:
            if point['id'] == point_id and course_id in point['course_ids']:
                return point
        raise BusinessError('NO_COURSE', '课程与岗位知识点不匹配，请重新选择。')

    def open_course(self, course_id, point_id=None):
        """课程共享完成状态，讲义按知识点分开；旧调用仍可查看最后一篇。"""
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.LEARN)
            record = self._ensure_learning(conn, user['id'], course_id)
            if point_id:
                self._linked_point(self._job(conn, user['id']), course_id, point_id)
                row = conn.execute('SELECT lecture FROM point_lectures WHERE learning_id=? AND point_id=?',
                                   (record['id'], point_id)).fetchone()
                record['lecture'] = row[0] if row else ''
            # 课程页读最新已发布正文；历史页保留首次访问时的课程快照。
            current = conn.execute('SELECT title,content FROM courses WHERE id=?', (course_id,)).fetchone()
            record.update(title=current[0], content=current[1], time=utc_now())
            conn.execute('UPDATE learning_records SET last_accessed_at=? WHERE id=?', (record['time'], record['id']))
            return record

    def _source_pages(self, course_id, point, query):
        if self.mode == 'mock':
            materials = self.gateway.search(query, [point['id']], [c for c in self.learning_catalog() if c['id'] == course_id])
        else:
            materials = self.search_knowledge(query, course_id=course_id, point_id=point['id'], scope='point')['materials']
            if point.get('has_rubric') is False:
                materials = [m for m in materials if m['grade'] == '直接讲解']
        if not materials:
            raise BusinessError('NO_MATERIALS', '没有检索到该知识点的资料，可更换知识点或联系资料负责人。')
        return materials

    def generate_lecture(self, course_id, point_id=None, *, lesson_id=None):
        stamp = self._stamp()
        job = self.require_job()
        point = next((p for p in job['knowledge_points'] if p['id'] == point_id), None) if point_id else next(
            (p for p in job['knowledge_points'] if course_id in p['course_ids']), None)
        if point is None:
            raise ValueError('这门课程未关联当前岗位知识点，请选择知识点或重新分析岗位。')
        if course_id not in point['course_ids']:
            if not any(c['id'] == course_id for c in self.list_courses()):
                raise BusinessError('NO_MATERIALS', '没有检索到该课程，课程可能已下架。')
            raise BusinessError('NO_COURSE', '当前课程不属于所选知识点，请选择对应课程后生成讲义。')
        materials = self._source_pages(course_id, point, point['title'])
        from .coach import Coach, ROLES
        from .engine.planning import profile
        role = profile(job['title'] + '\n' + job['description'])['role']
        context = {'role': ROLES[role] if role != 'unknown' else ''}
        if lesson_id:
            _, lesson = Coach(self).learning_item(job['id'], lesson_id)
            if lesson['point_id'] != point['id']:
                raise ValueError('学习目标与当前知识点不一致，请返回今日计划重新选择。')
            context.update(goal=lesson['objective'], scenario=lesson['title'])
        result = self.gateway.generate_result(job, {**point, 'teaching_context': context}, materials)
        lecture = result['markdown']
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.LEARN, job['id'])
            record = self._ensure_learning(conn, user['id'], course_id)
            now = utc_now()
            conn.execute('UPDATE learning_records SET lecture=?, last_accessed_at=? WHERE id=? AND user_id=?',
                         (lecture, now, record['id'], user['id']))
            conn.execute('INSERT INTO point_lectures VALUES (?,?,?,?) ON CONFLICT(learning_id,point_id) '
                         'DO UPDATE SET lecture=excluded.lecture, created_at=excluded.created_at',
                         (record['id'], point['id'], lecture, now))
            learning_progress.record(conn, user['id'], job['id'], point['id'], 'lecture')
            review_service.create(conn, user['id'], job['id'], point['id'], '学习讲义', result, materials, self.execution_mode)
        return lecture

    def lecture_previews(self, course_id, point_id, markdown):
        """用讲义实际保存的资料版本渲染原页；不重新检索，也不发送页面图片。"""
        import re
        import pymupdf
        from .engine.learning import _citation

        stamp = self._stamp()
        job = self.require_job()
        self._linked_point(job, course_id, point_id)
        cited = list(dict.fromkeys(re.findall(r'^来源：([^\n]+)$', without_code(markdown), re.M)))
        if not cited:
            return []
        with self.db.transaction() as conn:
            uid = self._guard(stamp, conn, Permission.LEARN, job['id'])['id']
            row = conn.execute(
                "SELECT evidence_json FROM review_records WHERE user_id=? AND job_id=? AND point_id=? "
                "AND kind='学习讲义' AND original_text=? ORDER BY rowid DESC LIMIT 1",
                (uid, job['id'], point_id, markdown)).fetchone()
        materials = json.loads(row[0]) if row else []
        sources = {label: m for m in materials if m.get('course_id') == course_id
                   for label in (m['source'], _citation(m))}
        chapters = {}
        previews = []
        for source in cited[:8]:
            preview = {'source': source, 'image': None}
            material = sources.get(source)
            if material and material.get('digest') and material.get('source_key'):
                key, digest = material['source_key'], material['digest']
                page_number = material.get('page_number')
                try:
                    if key not in chapters:
                        chapters[key] = self.open_chapter(key, page_number, digest=digest, course_id=course_id)
                    chapter = chapters[key]
                    if chapter['digest'] != digest:
                        raise ValueError('课件版本已变化。')
                    preview.update({k: chapter[k] for k in ('course_id', 'source_kind', 'source_key', 'digest', 'kind')},
                                   page_number=page_number)
                    if chapter['kind'] == 'pdf' and type(page_number) is int:
                        with pymupdf.open(stream=chapter['data'], filetype='pdf') as doc:
                            page = doc[page_number - 1]
                            scale = 1400 / max(page.rect.width, page.rect.height)
                            preview['image'] = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale),
                                                               colorspace=pymupdf.csRGB, alpha=False).tobytes('png')
                except (ValueError, OSError, RuntimeError, IndexError, ZeroDivisionError):
                    pass
            previews.append(preview)
        with self.db.transaction() as conn:
            self._guard(stamp, conn, Permission.LEARN, job['id'])
        return previews

    def _history_qa(self, conn, uid, job_id, course_id, point_id):
        rows = conn.execute('SELECT question,answer FROM qa_messages WHERE user_id=? AND job_id=? '
                            'AND course_id=? AND point_id=? ORDER BY id', (uid, job_id, course_id, point_id))
        return [dict(row) for row in rows]

    def qa_history(self, course_id, point_id):
        with self.db.transaction() as conn:
            user = self.require_permission(conn, Permission.LEARN)
            job = self._job(conn, user['id'])
            if not job or not point_id:
                return []
            self._linked_point(job, course_id, point_id)
            return self._history_qa(conn, user['id'], job['id'], course_id, point_id)

    def ask_question(self, course_id, point_id, question, *, scope='point', expand=True, source_key=None, source='all'):
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 1000:
            raise ValueError('请输入 1～1000 字的课程问题。')
        question = question.strip()
        stamp = self._stamp()
        job = self.require_job()
        point = self._linked_point(job, course_id, point_id)
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.LEARN, job['id'])
            history = self._history_qa(conn, user['id'], job['id'], course_id, point_id)
            # 旧问答可能跨课引用导入内容，历史表不含逐轮来源标记。
            # 有导入资料且未授权时，历史只参与本地检索，不送给模型。
            private_history = (self.ai and self.ai.is_cloud and not self.ai.allow_imported
                               and conn.execute('SELECT 1 FROM document_sources LIMIT 1').fetchone())
        if scope == 'point' and self.mode == 'mock':
            pages = self._source_pages(course_id, point, point['title'] + ' ' + question)
        else:
            from .engine.learning import _MORE, _terms
            query = question
            if history and (_MORE.search(question) or not _terms(question, question=True)):
                query = history[-1]['question'] + ' ' + question
            pages = self.search_knowledge(query, scope=scope, course_id=course_id, point_id=point_id,
                                          expand=expand, source_key=source_key, source=source)['materials']
        result = self.gateway.answer_result(job, point, pages, question, [] if private_history else history[-4:])
        answer = result['markdown']
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.LEARN, job['id'])
            self._ensure_learning(conn, user['id'], course_id)
            if len(history) != len(self._history_qa(conn, user['id'], job['id'], course_id, point_id)):
                raise BusinessError('STALE_CONTEXT', '该对话已更新，请重新打开知识点后提问。')
            conn.execute('INSERT INTO qa_messages(user_id,job_id,course_id,point_id,question,answer,created_at) '
                         'VALUES(?,?,?,?,?,?,?)', (user['id'], job['id'], course_id, point_id, question, answer, utc_now()))
            learning_progress.record(conn, user['id'], job['id'], point_id, 'qa', payload={'scope': scope})
            review_service.create(conn, user['id'], job['id'], point_id, '课件问答', result, pages, self.execution_mode)
        return answer

    def import_courses(self, directory, *, authorization=''):
        """授权说明、正文与原件在同一事务导入；重复同批导入保持幂等。"""
        from hashlib import sha256
        from .engine.retrieval import load_courses
        stamp = self._stamp()
        self.require_admin()
        if not isinstance(authorization, str) or not 4 <= len(authorization.strip()) <= 1000:
            raise ValueError('请提供资料来源及获准共享的说明（4～1000 字）；未授权资料不能导入共享课程。')
        directory = Path(directory)
        courses = load_courses(directory, keep_images=True)
        if not courses:
            raise ValueError('未找到课件：请按课程编号建子目录并放入 PDF 或 PPTX。')
        originals = []
        for course in courses:
            for path in sorted((directory / course['id']).iterdir()):
                if path.is_file() and not path.is_symlink() and path.suffix.lower() in ('.pdf', '.pptx'):
                    if path.stat().st_size > 12 * 1024 * 1024:
                        raise ValueError('单个导入文件最多 12 MB，请先拆分资料。')
                    data = path.read_bytes()
                    originals.append((course['id'], path.name, sha256(data).hexdigest(), data))
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.MANAGE_COURSES)
            for c in courses:
                row = conn.execute('SELECT content FROM courses WHERE id=?', (c['id'],)).fetchone()
                if not row:
                    raise ValueError('本机课程编号不存在。')
                if c['content'] in row[0]:
                    continue
                import re
                markers = re.findall(r'^## 来源：.*$', c['content'], re.M)
                if any(marker in row[0] for marker in markers):
                    raise ValueError('来源文件名已使用，请重命名新课件再导入。')
                conn.execute('UPDATE courses SET content=content || ? WHERE id=?', ('\n\n' + c['content'], c['id']))
            for cid, name, digest, data in originals:
                old = conn.execute('SELECT digest FROM document_sources WHERE course_id=? AND file_name=?', (cid, name)).fetchone()
                if old and old[0] != digest:
                    raise ValueError('同名原件已变化，请重命名新课件。')
                conn.execute('INSERT OR IGNORE INTO document_sources VALUES (?,?,?,?,?,?,?,?)',
                    (cid + ':' + name + ':' + digest, cid, name, digest, data, authorization.strip(), user['id'], utc_now()))
        return [c['id'] for c in courses]

    def _interview_row(self, conn, user_id, record_id):
        record = super()._interview_row(conn, user_id, record_id)
        artifact = self._get_artifact(conn, user_id, 'interview', record_id)
        if artifact:
            record.update(artifact)
        return record

    def _history(self, record):
        return [{'question_id': q['id'], 'question': q['text'], 'knowledge_point_id': q['knowledge_point_id'], 'answer': answer}
                for q, answer in zip(record['question_meta'], record['answers'])]

    def start_interview(self, difficulty, count, *, point_id=None):
        if difficulty != '基础' or type(count) is not int or not 1 <= count <= 3:
            raise ValueError('请选择支持的难度与 1～3 题。')
        stamp = self._stamp()
        job = self.require_job()
        job = deepcopy(job)
        job['knowledge_points'] = [p for p in job['knowledge_points']
                                   if (not point_id or p['id'] == point_id) and can_interview(p)]
        if not job['knowledge_points']:
            raise BusinessError('NO_KNOWLEDGE_POINTS', '暂无配套面试题和评分量表，请先阅读课程。')
        turn = self.gateway.next_turn(job, job['knowledge_points'], [], 0, count, difficulty)
        if turn['done']:
            raise BusinessError('EMPTY_RESPONSE', '面试模块没有提供首题，请重试。')
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.INTERVIEW, job['id'])
            record_id = uuid4().hex
            conn.execute('INSERT INTO interviews(id,user_id,job_id,difficulty,questions_json,created_at) VALUES (?,?,?,?,?,?)',
                         (record_id, user['id'], job['id'], difficulty, encode([turn['question']['text']]), utc_now()))
            self._put_artifact(conn, user['id'], 'interview', record_id,
                               {'max_turns': count, 'question_meta': [turn['question']], 'job_context': job, 'mode': self.mode,
                                'evaluation': None, 'weak_points': [], 'evaluation_pending': False})
            return self._interview_row(conn, user['id'], record_id)

    def advance_interview(self, session, answer):
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 20_000:
            raise ValueError('请输入 1～20000 字的回答。')
        stamp = self._stamp()
        # 同一服务实例不并发提交回答，外部客户端仍需由服务器实现幂等保护。
        with self._operation_lock:
            with self.db.transaction() as conn:
                user = self._guard(stamp, conn, Permission.INTERVIEW)
                record = self._interview_row(conn, user['id'], session['id'])
            if record['status'] != '进行中':
                raise ValueError('本场面试已结束。')
            if len(session['answers']) != len(record['answers']):
                raise BusinessError('STALE_CONTEXT', '回答状态已更新，请重新打开面试。')
            if len(record['answers']) >= min(record['max_turns'], len(record['questions'])):
                raise ValueError('当前题目已全部作答，请生成评价。')
            draft = deepcopy(record)
            draft['answers'].append(answer.strip())
            job = record['job_context']
            if len(draft['answers']) < record['max_turns']:
                turn = self.gateway.next_turn(job, job['knowledge_points'], self._history(draft), len(draft['answers']),
                                              record['max_turns'], record['difficulty'])
                if not turn['done']:
                    if turn['question']['id'] in {q['id'] for q in draft['question_meta']}:
                        raise BusinessError('INVALID_RESPONSE', '面试模块返回了重复题目编号。')
                    draft['questions'].append(turn['question']['text'])
                    draft['question_meta'].append(turn['question'])
            # next_turn 失败时不会提交这次回答；GUI 保留草稿以便重试。
            with self.db.transaction(write=True) as conn:
                user = self._guard(stamp, conn, Permission.INTERVIEW, record['job_id'])
                latest = self._interview_row(conn, user['id'], record['id'])
                if latest['status'] != '进行中' or latest['answers'] != record['answers'] or latest['questions'] != record['questions']:
                    raise BusinessError('STALE_CONTEXT', '本场面试已由其他窗口更新，请重新打开。')
                conn.execute('UPDATE interviews SET answers_json=?,questions_json=? WHERE id=? AND user_id=?',
                             (encode(draft['answers']), encode(draft['questions']), record['id'], user['id']))
                artifact = {k: draft[k] for k in ('max_turns','question_meta','job_context','mode','evaluation','weak_points','evaluation_pending')}
                self._put_artifact(conn, user['id'], 'interview', record['id'], artifact)
                return self._interview_row(conn, user['id'], record['id'])

    def finish_interview(self, session):
        stamp = self._stamp()
        with self._operation_lock:
            with self.db.transaction() as conn:
                user = self._guard(stamp, conn, Permission.INTERVIEW)
                record = self._interview_row(conn, user['id'], session['id'])
            if record.get('evaluation'):
                return record
            if not record.get('job_context'):
                return super().finish_interview(session)  # 旧版场次可继续阅读/结束。
            # 兼容既有同步测试调用，但拒绝修改已保存的回答前缀。
            answers = session.get('answers')
            if not isinstance(answers, list) or len(answers) > len(record['questions']) or any(
                not isinstance(a, str) or not a.strip() or len(a) > 20_000 for a in answers
            ) or answers[:len(record['answers'])] != record['answers']:
                raise ValueError('回答格式或保存版本不正确。')
            record['answers'] = deepcopy(answers)
            job = record['job_context']
            # 先存问答和评价待生成状态；评价失败后可以重试，不丢已提交回答。
            with self.db.transaction(write=True) as conn:
                user = self._guard(stamp, conn, Permission.INTERVIEW, record['job_id'])
                artifact = {k: record[k] for k in ('max_turns','question_meta','job_context','mode','evaluation','weak_points','evaluation_pending')}
                artifact['evaluation_pending'] = True
                self._put_artifact(conn, user['id'], 'interview', record['id'], artifact)
                conn.execute('UPDATE interviews SET answers_json=?,status=? WHERE id=? AND user_id=?',
                             (encode(answers), '已完成' if len(answers) >= record['max_turns'] else '提前结束', record['id'], user['id']))
            evaluation = self.gateway.evaluate(job, job['knowledge_points'], self._history(record))
            weak_points = [p for p in job['knowledge_points'] if p['id'] in evaluation['weak_point_ids']]
            with self.db.transaction(write=True) as conn:
                user = self._guard(stamp, conn, Permission.INTERVIEW, record['job_id'])
                artifact.update(evaluation=evaluation, weak_points=weak_points, evaluation_pending=False)
                self._put_artifact(conn, user['id'], 'interview', record['id'], artifact)
                conn.execute('UPDATE interviews SET report=? WHERE id=? AND user_id=?',
                             (evaluation['markdown'], record['id'], user['id']))
                self._sync_attempts(conn, user['id'], job)
                review_service.create(conn, user['id'], job['id'], '', '普通面试点评', evaluation,
                    [{'source': '已提交回答与本地量表', 'content': json.dumps(self._history(record), ensure_ascii=False)
                      + '\n' + json.dumps(evaluation.get('details', []), ensure_ascii=False)}], self.execution_mode)
                return self._interview_row(conn, user['id'], record['id'])

    def review_target(self, interview_id, point_id):
        record = self.get_interview_record(interview_id)
        point = next((p for p in record.get('weak_points', []) if p['id'] == point_id), None)
        if point is None:
            raise ValueError('该知识点不属于本次评价的复习建议。')
        job = self.require_job()
        if job['id'] != record['job_id']:
            raise BusinessError('STALE_CONTEXT', '当前岗位与面试记录不一致，请使用本岗位的面试反馈。')
        catalog = {c['id'] for c in self.list_courses()}
        course_id = next((c for c in point['course_ids'] if c in catalog), None)
        return {'job_id': record['job_id'], 'knowledge_point_id': point_id,
                'course_id': course_id, 'interview_id': interview_id, 'review_title': point['title']}
