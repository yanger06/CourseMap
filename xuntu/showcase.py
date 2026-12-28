"""丰富展示数据，只供独立临时演示库使用，不访问正式数据库。"""
from datetime import datetime, timedelta, timezone

from .data import SAMPLE_JD

EXTRA_COURSES = [
    ('python.functions', 'Python 函数与模块设计', 'Python', '从单一职责到可维护的业务模块',
     '函数应接收明确输入、返回稳定结构。把数据校验、业务处理和界面展示分开。',
     'def build_profile(name, skills):\n    return {"name": name, "skills": list(skills)}',
     '把岗位描述校验封装为函数，并编写三种边界输入。'),
    ('python.testing', '单元测试与异常边界', 'Python', '为真实场景设计可靠的验证',
     '采用正常输入、空输入、错误类型和外部服务失败四类场景。测试行为与输出，不依赖界面内部实现。',
     'def test_empty_description():\n    assert validate_description("") is False',
     '为模型超时设计一条测试，确认输入内容能够保留。'),
    ('sql.join', '多表关联与查询优化', 'SQL', '从关系模型理解 JOIN 和索引',
     '用户、课程和学习记录通过稳定 ID 关联。先保证关联条件正确，再根据查询模式添加索引。',
     'SELECT c.title, r.status\nFROM learning_records r\nJOIN courses c ON c.id = r.course_id\nWHERE r.user_id = ?;',
     '说明为什么不能使用昵称作为用户关联字段。'),
    ('sql.transactions', '事务与数据一致性', 'SQL', '保证多步骤写入成功或共同回滚',
     '事务定义一次完整业务变更。网络调用放在事务之外，写入结果前再次校验身份和数据版本。',
     'with database.transaction(write=True) as conn:\n    conn.execute("UPDATE users SET nickname=? WHERE id=?", (name, user_id))',
     '设计“保存问答成功、评价失败”的可恢复流程。'),
    ('http.api', 'REST API 与请求错误处理', 'HTTP', '清晰定义输入、响应和失败语义',
     '区分输入错误、权限不足、服务不可用与超时。设置有限超时，对安全的请求采用受控重试。',
     'response = client.analyze(description=text, timeout=60)\ncontent = response["summary"]',
     '为岗位分析接口列出请求字段与响应示例。'),
    ('http.qt', 'PySide6 异步任务实践', 'HTTP', '保持窗口响应并处理后台结果',
     '主线程读取输入快照，工作线程执行请求，通过 Signal 将结果交回主线程。退出时丢弃过期回调。',
     'worker.succeeded.connect(window.show_result)\nworker.failed.connect(window.show_error)\nthread.start()',
     '解释为什么 QTimer 回调中直接请求模型仍会卡顿。'),
]


def seed_showcase(service):
    if not service.demo:
        raise ValueError('丰富数据仅能写入独立演示库。')
    service.login('admin', 'Admin12345!')
    for username, nickname in [('lin_yue', '林悦'), ('chen_yu', '陈宇'), ('wang_nan', '王楠')]:
        service.register(username, 'Demo12345!', 'Demo12345!')
        with service.db.transaction(write=True) as conn:
            conn.execute('UPDATE users SET nickname=? WHERE username=?', (nickname, username))
    for course_id, title, tag, summary, concept, code, exercise in EXTRA_COURSES:
        content = (f'# {title}\n\n{summary}\n\n## 学习目标\n- 理解核心概念与应用场景。\n'
                   f'- 结合循图项目解释实现方式。\n- 识别输入、权限与异常边界。\n\n## 核心知识\n{concept}\n\n'
                   f'## 代码示例\n```python\n{code}\n```\n\n## 场景练习\n{exercise}\n\n'
                   '## 自查清单\n- [ ] 能用自己的话解释概念\n- [ ] 能完成一个小例子\n- [ ] 能说明常见错误与改进方式\n\n'
                   '> 展示用课程资料，内容为本地虚拟数据。')
        with service.db.transaction(write=True) as conn:
            conn.execute('INSERT OR IGNORE INTO courses VALUES (?,?,?,?,?,1)', (course_id,title,tag,summary,content))
    # 为演示知识点扩充课程映射；只改变该实例，不影响默认 mock 与测试。
    analyzer = service.gateway.modules.analyzer
    original = analyzer.analyze_jd
    def rich_analysis(**kwargs):
        result = original(**kwargs)
        for point in result['knowledge_points']:
            prefix = point['course_ids'][0]
            point['course_ids'] += [c[0] for c in EXTRA_COURSES if c[0].startswith(prefix + '.')]
        result['summary'] = ('目标岗位重视 Python 编程、SQL 数据处理与 HTTP 接口协作。建议先掌握异常与模块设计，'
                             '再练习数据查询、事务和异步交互，最后通过面试对话检验理解。\n'
                             '这是虚拟岗位分析，仅用于展示页面与交互。')
        return result
    analyzer.analyze_jd = rich_analysis
    service.login('student', 'Demo12345!')
    service.update_profile('小循同学', 15)
    # 保留一个旧岗位，展示跨岗位历史。
    service.analyze_job('数据分析实习生', 'Python SQL 数据分析，负责数据清洗与报表查询。')
    service.open_course('sql')
    service.complete_course('sql')
    old = service.start_interview('基础', 1)
    old = service.advance_interview(old, '我会先确认数据范围和缺失值，再编写带参数的 SQL 查询核对结果。')
    service.finish_interview(old)
    service.analyze_job('Python 后端开发工程师', SAMPLE_JD)
    for course_id in ('python','python.functions','python.testing','sql','sql.join','http','http.api'):
        service.open_course(course_id)
        service.generate_lecture(course_id)
        if course_id in ('python','python.functions','sql','sql.join'):
            service.complete_course(course_id)
    answers = [
        '我会先检查输入是否为空、长度和类型是否符合要求。在类型转换边界捕获具体异常，向用户返回明确提示，同时保留原输入方便重试。',
        '从登录会话获取稳定的 user_id，使用参数绑定查询本人记录，再按时间排序。查看单条详情也需要同时限制记录 ID 和用户 ID。',
        '把网络调用放入工作线程，主线程显示加载状态并禁止重复提交。设置连接和读取超时，通过信号返回结果，退出登录后丢弃过期结果。',
    ]
    for count in (2,3,3,1):
        session = service.start_interview('基础', count)
        for index in range(count):
            session = service.advance_interview(session, answers[index])
        result = service.finish_interview(session)
        evaluation = result['evaluation']
        evaluation['summary'] = '展示评价：回答已包含基本思路，建议增加具体实现与边界情况的说明。'
        evaluation['markdown'] = ('# 面试复盘 · 展示样例\n\n> 以下是虚拟评价，不代表模型对能力的真实判断。\n\n'
             '## 回答亮点\n- 能结合项目说明输入校验与异常处理。\n- 理解用户记录的归属边界。\n'
             '- 知道通过后台任务保持界面响应。\n\n## 可以补充的内容\n'
             '1. 为异常分类举一个代码例子。\n2. 说明事务失败后的回滚与恢复。\n3. 区分超时、失败重试与任务取消。\n\n'
             '## 复习建议\n先复习 Python 异常处理和 SQL 查询，再用一个小项目串联知识点。')
        with service.db.transaction(write=True) as conn:
            artifact = service._get_artifact(conn,service.user['id'],'interview',result['id'])
            artifact['evaluation'] = evaluation
            service._put_artifact(conn,service.user['id'],'interview',result['id'],artifact)
            conn.execute('UPDATE interviews SET report=? WHERE id=?',(evaluation['markdown'],result['id']))
    # 分散时间，形成真实感的近期活动；均保留虚拟数据含义。
    with service.db.transaction(write=True) as conn:
        user_id = service.user['id']
        for index,row in enumerate(conn.execute('SELECT id FROM learning_records WHERE user_id=? ORDER BY rowid',(user_id,)).fetchall()):
            date = datetime.now(timezone.utc) - timedelta(days=7-index, hours=2)
            conn.execute('UPDATE learning_records SET last_accessed_at=? WHERE id=?',(date.isoformat().replace('+00:00','Z'),row['id']))
        for index,row in enumerate(conn.execute('SELECT id FROM interviews WHERE user_id=? ORDER BY rowid',(user_id,)).fetchall()):
            date = datetime.now(timezone.utc) - timedelta(days=5-index, hours=1)
            conn.execute('UPDATE interviews SET created_at=? WHERE id=?',(date.isoformat().replace('+00:00','Z'),row['id']))
    service.logout()
