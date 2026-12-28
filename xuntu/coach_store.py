"""Agent 工作台：按当前会话和目标岗位保存完整的 JSON 快照。"""
import json
import math

from .auth_service import Permission, utc_now


def _check_json(value):
    # 允许 UI 状态和建议等扩展字段，但不存储 API 密钥或会被 JSON 隐式改写的类型。
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError('工作台状态的字段名必须是字符串。')
            if key.lower().replace('_', '').replace('-', '') == 'apikey':
                raise ValueError('工作台状态不能包含 API 密钥。')
            _check_json(item)
    elif isinstance(value, list):
        for item in value:
            _check_json(item)
    elif value is not None and not isinstance(value, (str, int)):
        if not isinstance(value, float) or not math.isfinite(value):
            raise ValueError('工作台状态必须是有效的 JSON 数据。')


def _strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _check_state(state):
    if not isinstance(state, dict):
        raise ValueError('工作台状态必须是字典。')
    history = state.get('history', [])
    if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
        raise ValueError('工作台练习历史格式不正确。')
    for item in history:
        for key in ('title', 'question', 'answer', 'stage', 'status', 'feedback', 'date', 'due'):
            if key in item and not isinstance(item[key], str):
                raise ValueError('工作台练习内容格式不正确。')
        if not _strings(item.get('mistakes', [])):
            raise ValueError('工作台错因格式不正确。')
        agent = item.get('agent')
        if agent is not None and (not isinstance(agent, dict) or not _strings(agent.get('trace', []))
                                  or not all(isinstance(agent.get(k, ''), str) for k in ('mode', 'suggestion'))):
            raise ValueError('工作台 Agent 记录格式不正确。')
    learning_done = state.get('learning_done', {})
    if not isinstance(learning_done, dict) or any(
            not isinstance(item, dict) or not isinstance(item.get('date'), str)
            or not isinstance(item.get('title', ''), str)
            or type(item.get('minutes')) is not int or not 1 <= item['minutes'] <= 20
            for item in learning_done.values()):
        raise ValueError('今日学习记录格式不正确。')
    _check_json(state)


def decode_state(payload: str) -> dict:
    """读档、备份校验及个人导出使用相同的格式检查，不把坏档当作新进度。"""
    try:
        state = json.loads(payload)
        _check_state(state)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError('数据库中的工作台状态格式不正确。') from exc
    return state


def _owner(service, stamp, conn, job_id):
    # _guard 的 job_id 是可选参数；工作台不允许空值跳过当前岗位检查。
    if not isinstance(job_id, str) or not job_id.strip():
        raise ValueError('请先设置目标岗位。')
    return service._guard(stamp, conn, Permission.LEARN, job_id)['id']


def _read(conn, uid, job_id):
    row = conn.execute('SELECT state_json FROM coach_states WHERE user_id=? AND job_id=?',
                       (uid, job_id)).fetchone()
    return decode_state(row[0]) if row else {}


def load(service, job_id: str) -> dict:
    stamp = service._stamp()
    with service.db.transaction() as conn:
        uid = _owner(service, stamp, conn, job_id)
        return _read(conn, uid, job_id)


def reserved_transfers(service, job_id: str) -> set[str]:
    """相同账号的其他岗位只贡献变式编号，不共享答卷、表现、排程或草稿。

    进行中的场次也预留题号，避免换岗重复领取。未展示的后续题随场次结束释放。
    """
    stamp = service._stamp()
    reserved = set()
    with service.db.transaction() as conn:
        uid = _owner(service, stamp, conn, job_id)
        for row in conn.execute('SELECT state_json FROM coach_states WHERE user_id=? AND job_id<>?', (uid, job_id)):
            other = decode_state(row[0])
            for entries in (other.get('history', []), other.get('session', {}).get('queue', [])):
                for item in entries:
                    if item.get('stage') == 'transfer' and item.get('case_id'):
                        reserved.add(item['case_id'])
    return reserved


def save(service, job_id: str, state: dict, *, expected: dict | None = None, audit=None) -> None:
    """指定 expected 时，在写锁内比较原快照，避免覆盖其他窗口的新进度。"""
    stamp = service._stamp()
    if expected is not None and not isinstance(expected, dict):
        raise ValueError('工作台原状态必须是字典。')
    try:
        _check_state(state)
        payload = json.dumps(state, ensure_ascii=False, allow_nan=False)
    except RecursionError as exc:
        raise ValueError('工作台状态嵌套过深。') from exc
    with service.db.transaction(write=True) as conn:
        uid = _owner(service, stamp, conn, job_id)
        if expected is not None and _read(conn, uid, job_id) != expected:
            raise ValueError('工作台进度已改变，请刷新后重试。')
        conn.execute('''INSERT INTO coach_states(user_id, job_id, state_json, updated_at) VALUES (?, ?, ?, ?)
                        ON CONFLICT(user_id, job_id) DO UPDATE SET
                        state_json=excluded.state_json, updated_at=excluded.updated_at''',
                     (uid, job_id, payload, utc_now()))
        if audit is not None:
            from . import review_service
            agent = audit.get('agent', {})
            review_service.create(conn, uid, job_id, '', '情境面试点评',
                {'markdown': audit['feedback'], 'raw_outputs': agent.get('raw_outputs', [])},
                [{'source': '题目与已提交回答', 'content': audit['question'] + '\n' + audit['answer']},
                 {'source': '本地课件核对', 'content': str(agent.get('details', {}).get('course', ''))}],
                getattr(service, 'execution_mode', '本地规则'))
            service._sync_attempts(conn, uid, service._job(conn, uid))


def clear(service, job_id: str) -> None:
    """只清除当前账号、当前岗位的工作台快照。"""
    stamp = service._stamp()
    with service.db.transaction(write=True) as conn:
        uid = _owner(service, stamp, conn, job_id)
        conn.execute('DELETE FROM coach_states WHERE user_id=? AND job_id=?', (uid, job_id))
