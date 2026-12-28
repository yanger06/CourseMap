"""五个确定性的本地替身，使用同一接口；可按 operation 注入故障。"""
import time
from .gateway import ModuleBundle

POINTS = [
    {'id': 'python.exceptions', 'title': 'Python 异常处理', 'course_ids': ['python']},
    {'id': 'sql.ownership', 'title': 'SQL 查询与记录归属', 'course_ids': ['sql']},
    {'id': 'http.async', 'title': '接口调用与异步交互', 'course_ids': ['http']},
]
QUESTIONS = ['无效输入应如何校验和处理异常？请结合 Python 举例。',
             '如何查询当前用户最近的学习记录，并保证数据归属正确？',
             '模型响应较慢时，如何保持界面响应并处理请求失败？']


class MockModules:
    def __init__(self, faults=None, delay=0.12):
        self.faults = faults or {}
        self.delay = delay
        self.calls = []

    def before(self, name, payload):
        self.calls.append((name, payload))
        time.sleep(self.delay)
        fault = self.faults.get(name)
        if fault == 'failure':
            raise ConnectionError('mock backend failed')
        if fault == 'timeout':
            raise TimeoutError('mock timeout')
        return fault

    def analyze_jd(self, *, title, description, timeout):
        fault = self.before('analyze_jd', {'title': title, 'description': description})
        if fault == 'empty': return None
        if fault == 'invalid': return {'summary': 12}
        if fault == 'no_points': return {'summary': '未识别到可用知识点。', 'skills': [], 'knowledge_points': []}
        selected = [p for p, word in zip(POINTS, ('python', 'sql', 'http')) if word in description.lower()]
        return {'summary': '模拟岗位分析：根据描述匹配学习主题，未调用真实模型。',
                'skills': [p['title'] for p in selected], 'knowledge_points': selected or POINTS[:1]}

    def search(self, *, query, knowledge_point_ids, top_k, catalog, timeout):
        fault = self.before('search', {'query': query, 'knowledge_point_ids': knowledge_point_ids})
        if fault == 'empty': return {'materials': []}
        if fault == 'invalid': return {'materials': 'wrong'}
        ids = {c for p in POINTS if p['id'] in knowledge_point_ids for c in p['course_ids']}
        return {'materials': [{'id': c['id'], 'title': c['title'], 'content': c['content'],
                               'source': '内置课程 / ' + c['title']} for c in catalog if c['id'] in ids][:top_k]}

    def generate(self, *, job, knowledge_point, materials, timeout):
        fault = self.before('generate', {'job_id': job['id'], 'point_id': knowledge_point['id']})
        if fault == 'empty': return None
        if fault == 'invalid': return {'markdown': []}
        return {'markdown': f"# {knowledge_point['title']}：模拟讲义\n\n目标岗位：{job['title']}\n\n"
                + '> 本地接口替身生成，未调用真实 AI。\n\n'
                + '\n\n'.join(m['content'] for m in materials)
                + '\n\n## 练习\n用项目中的一个例子解释本知识点。'}

    def next_turn(self, *, job, knowledge_points, history, turn_index, max_turns, difficulty, timeout):
        fault = self.before('next_turn', {'job_id': job['id'], 'turn_index': turn_index, 'history': history})
        if fault == 'empty': return None
        if fault == 'invalid': return {'done': 'false'}
        if turn_index >= max_turns: return {'done': True, 'question': None}
        point = knowledge_points[turn_index % len(knowledge_points)]
        index = next((i for i, p in enumerate(POINTS) if p['id'] == point['id']), 0)
        return {'done': False, 'question': {'id': f'q{turn_index + 1}', 'text': QUESTIONS[index], 'knowledge_point_id': point['id']}}

    def evaluate(self, *, job, knowledge_points, turns, timeout):
        fault = self.before('evaluate', {'job_id': job['id'], 'turns': turns})
        if fault == 'empty': return None
        if fault == 'invalid': return {'summary': 'x', 'markdown': 'x', 'weak_point_ids': ['unknown']}
        answered = [t for t in turns if t.get('answer')]
        weak = list(dict.fromkeys(t['knowledge_point_id'] for t in answered))[:2]
        return {'summary': '模拟反馈：建议复习本场涉及的知识点，不代表真实能力判断。',
                'markdown': '# 面试评价（模拟）\n\n未评估回答正确性，不提供真实评分。\n\n建议结合项目例子说明概念，并补充异常与权限边界。',
                'weak_point_ids': weak}


def mock_bundle(faults=None, delay=0.12):
    modules = MockModules(faults, delay)
    return ModuleBundle(modules, modules, modules, modules, modules, mode='mock')
