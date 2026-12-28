"""唯一的外部模块调用边界：复制参数、验证结果、归一化异常。"""
from copy import deepcopy
from dataclasses import dataclass
import json
import logging
from time import perf_counter

from .contracts import JobAnalyzer, RAGRetriever, LearningGenerator, MockInterview, AnswerEvaluator


class BusinessError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def malformed():
    raise BusinessError('INVALID_RESPONSE', '模块返回格式错误，请联系接口负责人。')


def text(value, allow_empty=False):
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        malformed()
    return value


def objects(value):
    if not isinstance(value, list) or any(not isinstance(v, dict) for v in value):
        malformed()
    return value


def points(value):
    values = objects(value)
    seen = set()
    for point in values:
        key = text(point.get('id'))
        text(point.get('title'))
        if not isinstance(point.get('course_ids'), list) or any(not isinstance(c, str) for c in point['course_ids']):
            malformed()
        if key in seen:
            malformed()
        seen.add(key)
    return values


@dataclass(frozen=True)
class ModuleBundle:
    analyzer: JobAnalyzer
    retriever: RAGRetriever
    generator: LearningGenerator
    interview: MockInterview
    evaluator: AnswerEvaluator
    mode: str = 'real'
    model_status: str = ''


class BusinessGateway:
    def __init__(self, modules, timeout=60.0, top_k=5):
        if not isinstance(modules, ModuleBundle):
            raise ValueError('业务工厂必须返回 ModuleBundle。')
        for component, method in (('analyzer', 'analyze_jd'), ('retriever', 'search'),
                                  ('generator', 'generate'), ('interview', 'next_turn'), ('evaluator', 'evaluate')):
            if not callable(getattr(getattr(modules, component), method, None)):
                raise ValueError(f'业务模块缺少方法：{component}.{method}')
        self.modules = modules
        self.timeout = timeout
        self.top_k = top_k

    def call(self, component, method, **kwargs):
        started = perf_counter()
        status = 'OK'
        try:
            return self._invoke(component, method, **kwargs)
        except BusinessError as exc:
            status = exc.code
            raise
        finally:
            logging.getLogger('xuntu').info('%s.%s code=%s duration_ms=%.2f', component, method,
                                            status, 1000 * (perf_counter() - started))

    def _invoke(self, component, method, **kwargs):
        try:
            result = getattr(getattr(self.modules, component), method)(**deepcopy(kwargs), timeout=self.timeout)
            if result is None or result == {}:
                raise BusinessError('EMPTY_RESPONSE', '模块未返回结果，请重试。')
            if not isinstance(result, dict):
                malformed()
            # 拒绝 SDK 响应对象、NaN、协程或不可持久化的数据。
            json.dumps(result, ensure_ascii=False, allow_nan=False)
            return deepcopy(result)
        except BusinessError:
            raise
        except TimeoutError as exc:
            raise BusinessError('TIMEOUT', '请求超时，请稍后重试。') from exc
        except (TypeError, ValueError) as exc:
            raise BusinessError('INVALID_RESPONSE', '接口参数或返回数据不符合约定，请联系模块负责人。') from exc
        except Exception as exc:
            # 原始 SDK 异常可能包含请求和密钥，不直接显示给用户。
            raise BusinessError('REQUEST_FAILED', '模块请求失败，请检查服务配置后重试。') from exc

    def analyze(self, title, description):
        result = self.call('analyzer', 'analyze_jd', title=title, description=description)
        text(result.get('summary'))
        if not isinstance(result.get('skills'), list) or any(not isinstance(s, str) or not s.strip() for s in result['skills']):
            malformed()
        points(result.get('knowledge_points'))
        return result

    def search(self, query, knowledge_point_ids, catalog, *, expansion=None):
        from ..engine.retrieval import Retriever
        options = {'expansion': expansion} if expansion and isinstance(self.modules.retriever, Retriever) else {}
        result = self.call('retriever', 'search', query=query, knowledge_point_ids=knowledge_point_ids,
                           top_k=self.top_k, catalog=catalog, **options)
        materials = objects(result.get('materials'))
        seen = set()
        for item in materials:
            key = text(item.get('id'))
            for field in ('title', 'content', 'source'):
                text(item.get(field))
            if key in seen:
                malformed()
            seen.add(key)
        return materials[:self.top_k]

    def generate(self, job, point, materials):
        return self.generate_result(job, point, materials)['markdown']

    def generate_result(self, job, point, materials):
        result = self.call('generator', 'generate', job=job, knowledge_point=point, materials=materials)
        text(result.get('markdown'))
        return result

    def answer(self, job, point, materials, question, history):
        return self.answer_result(job, point, materials, question, history)['markdown']

    def answer_result(self, job, point, materials, question, history):
        if not callable(getattr(self.modules.generator, 'answer', None)):
            raise BusinessError('UNSUPPORTED', '当前测试适配器不支持问答，请使用离线引擎。')
        result = self.call('generator', 'answer', job=job, knowledge_point=point, materials=materials,
                           question=question, history=history)
        text(result.get('markdown'))
        return result

    def next_turn(self, job, knowledge_points, history, turn_index, max_turns, difficulty):
        result = self.call('interview', 'next_turn', job=job, knowledge_points=knowledge_points,
                           history=history, turn_index=turn_index, max_turns=max_turns, difficulty=difficulty)
        if type(result.get('done')) is not bool:
            malformed()
        if result['done'] and result.get('question') is not None:
            malformed()
        if not result['done']:
            question = result.get('question')
            if not isinstance(question, dict):
                malformed()
            text(question.get('id'))
            text(question.get('text'))
            if question.get('knowledge_point_id') not in {p['id'] for p in knowledge_points}:
                malformed()
        return result

    def evaluate(self, job, knowledge_points, turns):
        result = self.call('evaluator', 'evaluate', job=job, knowledge_points=knowledge_points, turns=turns)
        text(result.get('summary'))
        text(result.get('markdown'))
        weak = result.get('weak_point_ids')
        if not isinstance(weak, list) or any(not isinstance(p, str) or p not in {k['id'] for k in knowledge_points} for p in weak):
            malformed()
        return result
