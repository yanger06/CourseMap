"""备考工作台的领域服务。推理仅返回提案，界面确认上下文仍有效后才提交存档。"""
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

from . import coach_learning, coach_store
from .auth_service import Permission
from .config import ROOT
from .engine import cases, planning
from .engine.agent import run_agent, Tool
from .engine.learning import LearningGenerator
from .engine.topics import TOPICS

ROLES = {'data': '数据分析', 'backend': 'Python 后端', 'ml': '机器学习', 'unknown': '待选方向'}
STATUS = {'pass': '通过', 'incorrect': '存在错误', 'partial': '待补充', 'uncertain': '待确认'}
STAGES = {'first': '首次独答', 'retry': '提示后修正', 'transfer': '换题复测', 'review': '巩固复习', 'practice': '再次练习'}


def _digest(data):
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


def source_catalog(root=ROOT):
    entries = []
    for name in ('jobs', 'interviews'):
        try:
            items = json.loads((root / 'resources' / (name + '.json')).read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError('来源目录读取失败，请还原 resources/' + name + '.json。') from exc
        if not isinstance(items, list) or not items:
            raise ValueError('来源目录为空或格式有误。')
        for item in items:
            if (not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in
                    ('id', 'title', 'role', 'kind', 'platform', 'url', 'date', 'checked', 'note'))
                    or not isinstance(item.get('topics'), list) or not all(isinstance(t, str) for t in item['topics'])):
                raise ValueError('来源目录缺少必要信息。')
            url = urlsplit(item['url'])
            if (not url.hostname or url.scheme not in ('http', 'https') or url.username is not None
                    or item['role'] not in ROLES or not isinstance(item['topics'], list) or not item['note']):
                raise ValueError('无效的资料目录条目。')
            if not item.get('withdrawn'):
                entries.append({**item, 'collection': name})
    if len({i['id'] for i in entries}) != len(entries):
        raise ValueError('来源编号重复。')
    return entries


def _tokens(tags):
    return {part.casefold() for tag in tags for part in re.split('[、/，,（）()]', tag) if len(part.strip()) > 1}


def related(case, sources):
    """只把同方向有共同标签的经历当作问法线索，不据此认定企业原题或出题概率。"""
    tags = _tokens(case['tags'])
    matches = []
    for row in sources:
        if row['role'] != case['role'] and row['kind'] != '技术文档':
            continue
        hit = tags & _tokens(row['topics'])
        if hit:
            matches.append({**row, 'matches': sorted(hit)})
    return sorted(matches, key=lambda item: -len(item['matches']))


def _page_tool(service, case):
    def search():
        topic = case['point']
        linked = service.linked_courses(topic)
        catalog = [c for c in service.learning_catalog() if c['id'] in linked]
        pages = service.gateway.search(TOPICS[topic][0], [topic], catalog)
        for page in pages:
            quote = case.get('quote', '')
            if quote and ''.join(quote.split()) in ''.join(page['content'].split()):
                # 仅发送已验证出现的题包短句。文件名与管理员修改的内容不传出本机。
                return quote, page['source'] + '\n' + quote
        if pages:
            return '找到相关页，未匹配题包引文', pages[0]['source'] + '\n仅作关联阅读，未核实题包引文。'
        return '无可用资料', '课件未覆盖或已撤回，请核对技术文档。'
    return Tool('核对课件原页', search)


def _research_tool(case, sources):
    def search():
        found = related(case, sources)
        selected = [s for s in found if s['collection'] == 'interviews' and s['kind'] == '亲历'][:2]
        selected += [s for s in found if s['kind'] == '招聘'][:1]
        evidence = '\n'.join(f"{s['id']} · {s['title']}：{s['note']}" for s in selected)
        return evidence or '缺少对应样本', evidence or '无合格的同方向标签线索，不推断面试频率。'
    return Tool('查找同岗问法与招聘线索', search)


def _history_tool(history):
    def run():
        counts = Counter(i['status'] for i in history)
        summary = '、'.join(f'{STATUS[k]} {v} 次' for k, v in counts.items()) or '尚未诊断'
        return summary, summary
    return Tool('检查作答与复测记录', run)


def _lab(case):
    def run():
        text = cases.experiment(case) or '本题没有预置数据实验。'
        return text, text
    return Tool('运行固定反例实验', run)


def _result_date(history, today, stage, status):
    # 唯一的封存变式第一次见到才计迁移。此后 3/7 日复习不能再次计入独立迁移。
    if history and stage in ('practice', 'retry') and status == 'pass':
        return history[-1]['due'], history[-1].get('streak', 0)
    passes = 0
    if stage in ('transfer', 'review') and status == 'pass':
        passes = min(3, (history[-1].get('streak', 0) if history else 0) + 1)
    interval = (1, 3, 7, None)[passes]
    due = (today + timedelta(days=interval)).isoformat() if interval else ''
    return due, passes


class Coach:
    def __init__(self, service, root=ROOT):
        self.service = service
        try:
            self.bank = {c['id']: c for c in cases.load_cases(root) if not c.get('withdrawn')}
        except OSError as exc:
            raise ValueError('题包缺失或不可读，请还原 resources/cases.json。') from exc
        self.sources = source_catalog(root)
        self.version = _digest([self.bank, self.sources])

    def jobs(self):
        with self.service.db.transaction() as conn:
            user = self.service.require_permission(conn, Permission.OWN_HISTORY)
            return [dict(row) for row in conn.execute('SELECT id,title,description FROM jobs WHERE user_id=? ORDER BY rowid DESC', (user['id'],))]

    def _current(self, job_id):
        job = self.service.require_job()
        if job_id != job['id']:
            raise ValueError('目标岗位已变更，请重新进入备考工作台。')
        return job

    def view(self, job_id, *, role=None, days=None, minutes=None):
        job = self._current(job_id)
        stored = coach_store.load(self.service, job_id)
        state = deepcopy(stored)
        profile = planning.profile(job['title'] + '\n' + job['description'])
        overview = self.service.learning_overview()
        profile['external_states'] = {p['id']: {'state': p['state'], 'reason': p['reason']}
                                      for p in overview['points']}
        levels = {'required': '必需', 'preferred': '加分', 'mentioned': '了解'}
        profile['reviews'] = {p['id']: levels[p['requirement_level']] for p in job['knowledge_points'] if p.get('review_reason')}
        role = role or state.get('role') or profile['role']
        if role not in ROLES:
            raise ValueError('未支持的练习方向。')
        state.setdefault('history', [])
        if days is None:
            days = max(1, (date.fromisoformat(state['target']) - date.today()).days) if state.get('target') else 7
        minutes = minutes or state.get('minutes', 30)
        if not (1 <= days <= 90 and 5 <= minutes <= 180):
            raise ValueError('请选择 1～90 天、每天 5～180 分钟。')
        state.update(days=days, minutes=minutes, role=role, target=(date.today() + timedelta(days=days)).isoformat())
        bank = [c for c in self.bank.values() if planning.eligible({**profile, 'role': role}, c)]
        today = date.today().isoformat()
        state['deferred'] = {k: v for k, v in state.get('deferred', {}).items() if v == today}
        profile['deferred'] = list(state['deferred'])
        profile['reserved_transfers'] = sorted(coach_store.reserved_transfers(self.service, job_id))
        profile['spent'] = sum(i.get('minutes', 0) for i in state['history'] if i['date'] == today)
        profile['role'] = role
        learning, reserved = coach_learning.today_plan(self.service, job, profile, state, date.today())
        profile['learning_minutes'] = reserved
        profile['paired_cases'] = [item['case_id'] for item in learning if item['case_id']]
        plan = planning.schedule(profile, bank, state['history'], days, minutes) if bank else []
        return {'job_id': job_id, 'state': state, 'stored': stored, 'profile': profile, 'plan': plan,
                'learning': learning, 'available': [c['id'] for c in bank]}

    def learning_item(self, job_id, lesson_id):
        view = self.view(job_id)
        item = next((item for item in view['learning'] if item['id'] == lesson_id), None)
        if not item:
            raise ValueError('该学习目标已更新，请返回今日计划重新选择。')
        return view, item

    def complete_learning(self, job_id, lesson_id):
        view, item = self.learning_item(job_id, lesson_id)
        if not item['done']:
            view['state'].setdefault('learning_done', {})[lesson_id] = {
                'date': date.today().isoformat(), 'minutes': item['minutes'], 'title': item['title']}
            self.save(view)

    def explain_extension(self, job_id, lesson_id):
        from .engine.cloud import ERRORS, _text
        stamp = self.service._stamp()
        _, item = self.learning_item(job_id, lesson_id)
        api = self.service.ai
        if item['kind'] != 'extension' or not api:
            raise ValueError('当前目标没有可用的 AI 课外讲解。')

        def active():
            with self.service.db.transaction() as conn:
                self.service._guard(stamp, conn, Permission.LEARN, job_id)
                return self.service.ai is api

        def validate(result):
            if set(result) != {'explanation', 'example', 'check'}:
                raise ValueError('课外讲解字段不完整。')
            for key in result:
                _text(result[key], 1500)

        try:
            result = api.study_request('coach_extension',
                '从给定课内概念过渡到课外应用。返回 JSON：explanation（过渡原理与边界）、'
                'example（明确为自拟的逐步例子）、check（一个自检问题）。用中文。'
                '不要声称是课程原文、面试原题或真实公司的做法，不提供虚构的引用。',
                {k: item[k] for k in ('title', 'foundation', 'objective', 'lesson')},
                self.service.settings.timeout, validate, imported=False, active=active)
        except ERRORS:
            if not active():
                raise ValueError('目标岗位或 AI 设置已改变，请重新打开今日学习。') from None
            return None
        if not active():
            raise ValueError('目标岗位或 AI 设置已改变，请重新打开今日学习。')
        return result

    def save(self, view, *, audit=None):
        coach_store.save(self.service, view['job_id'], view['state'], expected=view['stored'], audit=audit)
        view['stored'] = deepcopy(view['state'])

    def defer(self, view, cid):
        if view['state'].get('session') or cid not in view['available']:
            raise ValueError('请先结束当前练习，或重新选择任务。')
        state = view['state']
        if cid in state['deferred']:
            del state['deferred'][cid]
        else:
            state['deferred'][cid] = date.today().isoformat()
        self.save(view)
        return self.view(view['job_id'])

    def recommend(self, view, api=None):
        self._current(view['job_id'])
        state = view['state']
        ids = list(dict.fromkeys(row['case_id'] for row in view['plan'] if row['day'] == 1))
        if not ids:
            raise ValueError('今天没有可排的任务，请查看复测日期或调整方向与时间。')
        first = self.bank[ids[0]]
        due = [key for key in ids if self.due(state, key)]
        options = {cid: self.bank[cid]['title'] for cid in (due or ids)[:6]}
        # JD 原文不发给模型：仅投影到题包预定义标签。
        requirements = {w.casefold() for w in view['profile']['required']}
        labels = [s for cid in ids for s in self.bank[cid]['tags'] if s.casefold() in requirements]
        context = dict(role=ROLES[state['role']], minutes=state['minutes'], required=sorted(set(labels))[:10],
                       due=bool(due), first_candidate=first['title'])
        tools = {'history': _history_tool([r for r in state['history'] if r['case_id'] in ids]), 'sources': _research_tool(first, self.sources),
                 'course': _page_tool(self.service, first)}
        return run_agent('在今天预算内优先安排到期复测和岗位必需弱项。', context, tools, options,
                         api=api, timeout=self.service.settings.timeout)

    @staticmethod
    def due(state, cid):
        latest = next((i for i in reversed(state['history']) if i['case_id'] == cid), None)
        return bool(latest and latest.get('due') and latest['due'] <= date.today().isoformat())

    def start(self, view, cid, level=0, count=1, *, retry=None, planned_minutes=None):
        # 有活动场次时只允许恢复或明确结束；避免重复触发把新题变成已见题。
        state = view['state']
        if state.get('session'):
            raise ValueError('请先完成或结束当前练习。')
        if cid not in view['available'] or level not in range(3) or not 1 <= count <= 8:
            raise ValueError('请选择有效的考点、难度与题量。')
        order = list(dict.fromkeys([cid] + [p['case_id'] for p in view['plan']] + view['available']))
        queue = []
        if count > len(order):
            raise ValueError('可用题卡不足，请减少题量。')
        reserved = coach_store.reserved_transfers(self.service, view['job_id'])
        for key in order[:count]:
            case = self.bank[key]
            previous = [i for i in state['history'] if i['case_id'] == key]
            stage = 'first' if not previous else 'practice'
            chosen_level = level
            question = case['questions'][level]
            transfer = False
            if retry is not None:
                if (count != 1 or not previous or retry != previous[-1] or self.due(state, key)):
                    raise ValueError('仅能修正本轮最新回答；到期请先无提示复测。')
                stage, transfer = 'retry', retry.get('variant', False)
                question = retry.get('original', retry['question'])
            elif self.due(state, key):
                if key not in reserved and not any(i['stage'] == 'transfer' for i in previous):
                    stage, transfer, question = 'transfer', True, case['transfer']
                else:
                    stage = 'review'
                    chosen_level = (previous[-1].get('level', 0) + 1) % len(case['questions'])
                    question = case['questions'][chosen_level]
            prompt = question
            if retry is not None:
                prompt += '\n\n追问：' + retry['agent']['suggestion'] + '\n请结合追问重新给出完整方案。'
            queue.append(dict(case_id=key, title=case['title'], stage=stage, variant=transfer,
                              original=question, question=prompt, level=chosen_level, version=_digest(case)))
        if planned_minutes is not None:
            queue[0]['planned_minutes'] = planned_minutes
        state['session'] = dict(queue=queue, index=0, since=len(state['history']), draft='')
        self.save(view)

    def assess(self, view, answer, api=None):
        self._current(view['job_id'])
        state = view['state']
        session = state['session']
        item = session['queue'][session['index']]
        case = self.bank.get(item['case_id'])
        if not case or item['version'] != _digest(case):
            raise ValueError('本题已撤回或更新。请结束旧练习后重选；已存结果不会被重算。')
        answer = answer.strip()
        if not 1 <= len(answer) <= 4000:
            raise ValueError('请输入 1～4000 字回答。')
        diag = cases.diagnose(case, answer, transfer=item['variant'])
        history = [i for i in state['history'] if i['case_id'] == case['id']]
        tools = {'lab': _lab(case), 'course': _page_tool(self.service, case),
                 'history': _history_tool(history), 'sources': _research_tool(case, self.sources)}
        followups = diag['followups'] or ['如果改变一个边界条件，你会怎样用反例验证结论？']
        # 远程模型仅看到受控题包语句、局部判断与汇总，不得把回答片段放入候选动作。
        allowed = case.get('transfer_followups', case['followups']) if item['variant'] else case['followups']
        errors = [d['name'] for d in diag['details'] if d['status'] == 'incorrect']
        if errors:
            followups = followups[:len(errors)]
        choices = {f'ask_{i}': q for i, q in enumerate(followups) if q in allowed}
        if not choices:
            choices = {'clarify': '请给出一个最小样例，逐步验证你的判断。'}
        context = dict(topic=case['title'], stage=STAGES[item['stage']], verdict=STATUS[diag['status']],
                       issues=errors, missing=[d['name'] for d in diag['details'] if d['status'] == 'missing'])
        agent = run_agent('只选择最能区分理解与背诵的下一条追问。', context, tools, choices,
                          api=api, timeout=self.service.settings.timeout)
        # 证据底线独立于 Agent 的选项：模型停得早也不能绕过原页检查、复测日期和演算。
        for name in ('course', 'lab', 'sources'):
            if name not in agent['details']:
                agent['details'][name] = tools[name].call()[1]
                agent['trace'].append('本地补查：' + tools[name].name)
        tutor = self.service.ai
        ai_feedback = ''
        if tutor:
            from .engine.cloud import ERRORS
            try:
                review = tutor.review(turns=[{'question': item['question'], 'answer': answer}],
                    rubric=diag['feedback'] + '\n' + str(case['lesson']) + '\n' + agent['details'].get('course', ''),
                    timeout=self.service.settings.timeout)
                ai_feedback = '\n\n' + review['markdown']
                agent['suggestion'] = review['followup']
                agent['details']['ai_feedback'] = review['markdown']
                agent['raw_outputs'] = tutor.outputs()
                agent['trace'].append('AI 阅读回答并点评')
                agent['mode'] = tutor.label
            except ERRORS:
                ai_feedback = '\n\n云端点评未完成，本次保留本地反馈。'
                agent['fallback'] = True
        today = date.today()
        due, streak = _result_date(history, today, item['stage'], diag['status'])
        return {**item, 'answer': answer, 'date': today.isoformat(), 'due': due, 'streak': streak,
                'minutes': 0 if item['stage'] == 'retry' else item.get('planned_minutes', min(state['minutes'], 10)),
                'checks': diag['details'],
                'status': diag['status'], 'feedback': re.split(r'\n(?:配套|相关)课件：', diag['feedback'], 1)[0] + ai_feedback, 'mistakes': diag['mistakes'],
                'lesson': case['lesson'], 'rubric_version': case['version'], 'agent': agent, 'reference': case['reference'], 'pack': self.version}

    def record(self, view, result):
        session = view['state']['session']
        expected = session['queue'][session['index']]
        if any(result.get(k) != v for k, v in expected.items()):
            raise ValueError('题目已发生变化，请重新打开练习。')
        view['state']['history'].append(result)
        session.update(index=session['index'] + 1, draft='')
        if session['index'] == len(session['queue']):
            del view['state']['session']
        self.save(view, audit=result)

    def end(self, view):
        state = view['state']
        session = state.pop('session')
        current = session['queue'][session['index']]
        if current['stage'] == 'transfer':
            # 已展示而主动退出的迁移题不能再冒充“未见新题”。
            state['history'].append({**current, 'answer': '', 'date': date.today().isoformat(),
                'due': (date.today() + timedelta(days=1)).isoformat(), 'status': 'uncertain',
                'feedback': '已看题后主动结束，未作答，不计独立通过。', 'mistakes': []})
        self.save(view)

    def ask(self, job_id, question, api=None):
        """自由提问先经过无知识点提示的检索与抽取，API 只能在有原文的候选中选取。"""
        self._current(job_id)
        question = question.strip()
        if not 1 <= len(question) <= 500:
            raise ValueError('请输入 1～500 字问题。')
        pages = self.service.gateway.search(question, [], self.service.list_courses())
        if self.service.ai:
            answer = self.service.gateway.answer(self.service.get_job(job_id), {}, pages, question, [])
            self._current(job_id)
            return answer
        options, evidence, tools = {}, {}, {}
        for index, page in enumerate(pages[:3]):
            result = LearningGenerator().answer(job={}, knowledge_point={}, materials=[page], question=question,
                                                history=[], timeout=self.service.settings.timeout)
            if result['grounded']:
                key = f'page_{index}'
                evidence[key] = result['markdown']
                # 无论出处或文件是否被修改，外发信息只从固定术语表中选；不转发生成的段落。
                options[key] = '已核对候选页 ' + str(index + 1)
                def inspect(content=page['content'], local=result['markdown']):
                    tags = [name for name, words in TOPICS.values()
                            if any(word.casefold() in content.casefold() for word in words)]
                    return '页面涉及：' + ('、'.join(tags[:6]) or '未归类'), local
                tools[key] = Tool('检查' + options[key], inspect)
        if not options:
            return '没有找到可以逐字核对的答案。请换个具体问法，或请管理员补充获得授权的课件。'
        # 目标仅用规范知识点名表示，不将原始问题传给外部服务。
        labels = [name for name, words in TOPICS.values() if any(w.lower() in question.lower() for w in words)]
        result = run_agent('选择最能直接回答目标的课件依据，相关性相同则取排序靠前的。', labels[:3],
                           tools, options, api=api, timeout=self.service.settings.timeout)
        self._current(job_id)
        return evidence[result['action']] + '\n\n' + result['mode'] + ' · ' + ' → '.join(result['trace'])

    def project(self, job_id, description, api=None):
        self._current(job_id)
        text = description.strip()
        if not 4 <= len(text) <= 2000:
            raise ValueError('请简述项目事实与个人贡献（4～2000 字）。')
        sections = [('owner', '我负责|我实现|我设计|本人|独立完成', '请具体说明你本人提交的模块、接口和可以核实的交付物。'),
                    ('tradeoff', '相比|替代|而不是|权衡|对比', '有哪些替代方案？哪项约束让你选择了现在的实现？'),
                    ('error', '失败|误判|故障|异常|漏检', '讲一次实际失败：最小输入是什么，如何定位和复现？'),
                    ('measure', r'\d+(?:[./]\d+)?\s*(?:%|条|秒|次|ms|个|份)', '用了什么测试集、分母和对照组？没有测过的部分请明确说明。')]
        options = {key: prompt for key, pattern, prompt in sections if not re.search(pattern, text)}
        if not options:
            options = {'verify': '改用一份没见过的样本，你会怎样请另一位同学复核结论？'}
        tools = {'gaps': Tool('检查项目证据缺口', lambda: (','.join(options), '按叙述线索提示，不替代真实性核验。')),
                 'history': _history_tool(coach_store.load(self.service, job_id).get('history', []))}
        result = run_agent('选择一条需要补证的项目追问。', list(options), tools, options, api=api,
                           timeout=self.service.settings.timeout)
        return result['suggestion'] + '\n\n' + result['mode'] + ' · ' + ' → '.join(result['trace'])
