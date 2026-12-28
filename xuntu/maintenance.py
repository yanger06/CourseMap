"""本机 SQLite 维护。整库备份含所有账号的数据；个人导出仅含学习内容。"""
from contextlib import ExitStack, closing, contextmanager
import html
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from unicodedata import normalize
from uuid import uuid4

from .auth_service import AuthenticationError, Permission, utc_now
from .coach_store import decode_state


_SIDECARS = ('-journal', '-wal', '-shm')


def _stamp(service):
    # ApplicationService.bind_call 排队的任务不能改用后来登录的账号。
    return service._stamp() if hasattr(service, '_stamp') else service.session


def _authorize(service, stamp, conn, permission):
    user = service.require_permission(conn, permission)
    if service.session is not stamp or user['username'] != stamp.username:
        raise AuthenticationError('登录状态已改变，请重新登录。')
    return user['id']


_CATALOG = '''SELECT c.*, coalesce((SELECT max(version) FROM course_versions
                                    WHERE course_id=c.id), 1) AS version FROM courses c'''


def _course(conn, course_id):
    if not isinstance(course_id, str) or not course_id.strip():
        raise ValueError('课程不存在，请刷新目录。')
    row = conn.execute(_CATALOG + ' WHERE c.id=?', (course_id,)).fetchone()
    if row is None:
        raise ValueError('课程不存在，请刷新目录。')
    return dict(row)


def _refresh_vectors(service):
    # 词法检索每次根据已发布正文构建；选配的本地编码器另有按正文缓存的页向量。
    modules = getattr(getattr(service, 'gateway', None), 'modules', None)
    encoder = getattr(getattr(modules, 'retriever', None), 'encoder', None)
    clear = getattr(getattr(encoder, 'document', None), 'cache_clear', None)
    if clear:
        clear()


def course_catalog(service, *, refresh=False):
    """只对管理员提供含未发布内容和当前版本号的目录。"""
    stamp = _stamp(service)
    with service.db.transaction() as conn:
        _authorize(service, stamp, conn, Permission.MANAGE_COURSES)
        rows = [dict(r) for r in conn.execute(_CATALOG + ' ORDER BY c.rowid')]
    if refresh:
        _refresh_vectors(service)
    return rows


def course_history(service, course_id):
    """按新到旧返回管理员可见的快照，未变更的老课程不虚构编辑人和时间。"""
    stamp = _stamp(service)
    with service.db.transaction() as conn:
        _authorize(service, stamp, conn, Permission.MANAGE_COURSES)
        current = _course(conn, course_id)
        rows = conn.execute('''SELECT v.course_id AS id, v.title, v.tag, v.summary, v.content, v.published,
                                      v.version, v.action, v.created_at, v.restored_from, u.username AS editor
                               FROM course_versions v LEFT JOIN users u ON u.id=v.editor_id
                               WHERE v.course_id=? ORDER BY v.version DESC''', (course_id,))
        return [dict(r) for r in rows] or [dict(current, action='初始', created_at=None, editor=None, restored_from=None)]


def _page_issues(content, originals=()):
    """与检索器共用页边界；拒绝被静默当作正文、覆盖或丢弃的来源标记。"""
    from .engine.retrieval import _PAGE
    lines = content.split('\n')
    seen, headings, issues = set(), [], []
    for line, text in enumerate(lines, 1):
        if not re.match(r'^\s*##\s*来源(?:\s*[:：]|\s+.*\.(?:pdf|pptx)\b)', text, re.I):
            continue
        match = _PAGE.fullmatch(text)
        if (not match or len(match[2]) > 9 or match[1].startswith(('.', ' '))
                or re.search(r'[\\:\x00-\x1f]', match[1])):
            issues.append((line, '来源格式错误，请用“## 来源：文件.pdf · 第 1 页”，不含路径。'))
            continue
        key = normalize('NFC', match[1]).casefold(), match[2]
        if key in seen:
            issues.append((line, '文件名和页码重复，检索时会丢失此页。'))
        seen.add(key)
        headings.append(line)
    for start, stop in zip(headings, headings[1:] + [len(lines) + 1]):
        if (_PAGE.fullmatch(lines[start - 1])[1] not in originals
                and not any(text.strip() for text in lines[start:stop - 1])):
            issues.append((start, '该来源页没有可检索的正文。'))
    if not content.strip():
        issues.append((1, '课程正文不能为空。'))
    return sorted(issues), headings


def inspect_course(service, course):
    """校验编辑中的文本。只复用随包原件的可信映射，不打开正文提供的路径。"""
    from .engine.retrieval import _materials
    stamp = _stamp(service)
    with service.db.transaction() as conn:
        _authorize(service, stamp, conn, Permission.MANAGE_COURSES)
        originals = {r[0] for r in conn.execute('SELECT file_name FROM document_sources WHERE course_id=?',
                                                (course.get('id'),))}
    content = course['content'].replace('\r\n', '\n').replace('\r', '\n')
    issues, lines = _page_issues(content, originals)
    pages, verified = [], 0
    if not issues:
        verify = getattr(service, 'original_source', None)
        if not lines or any(s.strip() for s in content.split('\n')[:lines[0] - 1]):
            lines.insert(0, 1)
        for line, page in zip(lines, _materials(course, include_empty=True), strict=True):
            if not page['content']:
                detail = f"{page['file_name']} · 原件无可检索文字"
            elif not page['file_name']:
                detail = '手写正文 · 无物理页码'
            else:
                if verify and verify(page):
                    verified += 1
                    status = '已核对随包原件'
                else:
                    status = '仅本地文本，原件未核验'
                detail = f"{page['file_name']} · 第 {page['page_number']} 页 · {status}"
            pages.append((line, detail))
    with service.db.transaction() as conn:
        _authorize(service, stamp, conn, Permission.MANAGE_COURSES)
    return {'issues': issues, 'pages': pages, 'verified': verified}


def _commit_course(service, course_id, expected_version, *, changes=None, restore=None):
    stamp = _stamp(service)
    with service.db.transaction(write=True) as conn:
        uid = _authorize(service, stamp, conn, Permission.MANAGE_COURSES)
        creating = course_id is None and changes is not None and expected_version is None
        current = None if creating else _course(conn, course_id)
        if current and (type(expected_version) is not int or current['version'] != expected_version):
            raise ValueError('该课程已有新版本，请刷新后重试。')
        if restore is not None:
            saved = conn.execute('SELECT * FROM course_versions WHERE course_id=? AND version=? AND version<?',
                                 (course_id, restore, expected_version)).fetchone()
            if saved is None:
                raise ValueError('请选择本课程的历史版本。')
            new = dict(saved)
        elif changes is not None:
            new = {**(current or {'summary': '管理员维护的课程'}), **changes}
        else:
            # 撤回不应被旧资料的格式问题阻止。
            new = dict(current, published=0)
        if (new['published'] or changes is not None) and (not new['title'].strip() or not new['content'].strip()):
            raise ValueError('课程名称和正文不能为空。')
        if new['published']:
            originals = {r[0] for r in conn.execute('SELECT file_name FROM document_sources WHERE course_id=?',
                                                    (course_id,))}
            issues, _ = _page_issues(new['content'].replace('\r\n', '\n').replace('\r', '\n'), originals)
            if issues:
                raise ValueError(f'第 {issues[0][0]} 行：{issues[0][1]}')
        fields = ('title', 'tag', 'summary', 'content', 'published')
        values = tuple(new[k] for k in fields)
        if current is None:
            course_id = uuid4().hex
            conn.execute('INSERT INTO courses VALUES (?,?,?,?,?,?)', (course_id, *values))
            conn.execute('''INSERT INTO course_versions(course_id,version,title,tag,summary,content,published,
                            action,created_at,editor_id) VALUES (?,1,?,?,?,?,?,'新增',?,?)''',
                         (course_id, *values, utc_now(), uid))
        elif values == tuple(current[k] for k in fields):
            return current
        else:
            # 触发器统一归档；仅给本事务新产生的版本标注操作人和回滚来源。
            conn.execute('UPDATE courses SET title=?,tag=?,summary=?,content=?,published=? WHERE id=?',
                         (*values, course_id))
            updated = conn.execute('''UPDATE course_versions SET editor_id=?, restored_from=?,
                                      action=CASE WHEN ? IS NULL THEN action ELSE '回滚' END
                                      WHERE course_id=? AND version=?''',
                                   (uid, restore, restore, course_id, expected_version + 1))
            if updated.rowcount != 1:
                raise ValueError('课程版本未能保存，请检查数据库。')
        result = _course(conn, course_id)
    _refresh_vectors(service)
    return result


def save_course(service, course_id, title, tag, content, published, *, expected_version=None):
    if (not all(isinstance(value, str) for value in (title, tag, content))
            or type(published) not in (bool, int) or published not in (0, 1)):
        raise ValueError('课程内容或发布状态格式不正确。')
    return _commit_course(service, course_id, expected_version, changes={
        'title': title.strip(), 'tag': tag.strip(), 'content': content, 'published': int(published)})


def withdraw_course(service, course_id, *, expected_version):
    return _commit_course(service, course_id, expected_version)


def rollback_course(service, course_id, version, *, expected_version):
    if type(version) is not int or version < 1:
        raise ValueError('请选择要恢复的版本。')
    return _commit_course(service, course_id, expected_version, restore=version)


def _check_standalone(path):
    if path.name.lower().endswith(_SIDECARS) or any(os.path.lexists(str(path) + s) for s in _SIDECARS):
        raise ValueError('请使用独立文件，不要选择 SQLite 日志或带有日志的数据库。')


@contextmanager
def _output(service, destination, permission):
    """先在同一文件系统生成私有文件，复核会话后以不覆盖的方式发布。"""
    try:
        stamp = _stamp(service)
        with ExitStack() as cleanup:
            with service.db.transaction() as conn:
                uid = _authorize(service, stamp, conn, permission)
                if os.path.lexists(destination):
                    raise ValueError('目标文件已存在，请选择新文件名。')
                _check_standalone(destination)
                destination.parent.mkdir(parents=True, exist_ok=True)
                directory = cleanup.enter_context(TemporaryDirectory(dir=destination.parent, prefix='.xuntu-'))
                temp = Path(directory) / 'output'
                temp.touch(mode=0o600)
                yield conn, uid, temp
            # 长操作期间其他窗口可能已停用账号、变更角色或切换登录。
            with service.db.transaction() as conn:
                _authorize(service, stamp, conn, permission)
                _check_standalone(destination)
                os.link(temp, destination)  # 即使检查后出现同名文件，也不替换它。
    except FileExistsError as exc:
        raise ValueError('目标文件已存在，请选择新文件名。') from exc
    except (OSError, sqlite3.Error) as exc:
        raise ValueError('文件保存失败，请检查数据库、目录权限和磁盘空间。') from exc


def _schema(conn, db):
    return {(kind, name): ' '.join((sql or '').split()) for kind, name, sql in conn.execute(
        f"SELECT type, name, sql FROM {db}.sqlite_schema WHERE name NOT GLOB 'sqlite_*' ORDER BY rowid"
    )}


def _decode(value, expected_type):
    try:
        data = json.loads(value)
        if not isinstance(data, expected_type):
            raise ValueError
        if isinstance(data, list) and not all(isinstance(item, str) for item in data):
            raise ValueError
        return data
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError('数据库中的学习数据格式不正确。') from exc


def _has_admin(conn, db):
    # 只检查 security.py 可识别的账号与密码存储格式，不需要也不尝试验证备份密码。
    for username, encoded in conn.execute(
        f"SELECT username, password_hash FROM {db}.users WHERE role='admin' AND is_active=1"
    ):
        if not isinstance(username, str) or not re.fullmatch(r'[a-zA-Z0-9_]{3,24}', username):
            continue
        if isinstance(encoded, str):
            match = re.fullmatch(r'pbkdf2_sha256\$([0-9]{6,7})\$[\da-fA-F]{32}\$[\da-fA-F]{64}', encoded)
            if match and 600_000 <= int(match[1]) <= 2_000_000:
                return True
    return False


def _model_schema():
    with closing(sqlite3.connect(':memory:')) as model:
        model.executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
        return _schema(model, 'main')


def _validate(conn, db='main'):
    # 旧快照可缺少完整的新增功能，但不能只缺版本触发器或带有未知 DDL。
    expected = _model_schema()
    actual = _schema(conn, db)
    from . import study_backup
    for feature in (*study_backup.FEATURES, (('table', 'study_positions'),),
                    (('table', 'coach_states'),), (('table', 'active_jobs'),),
                    (('table', 'coach_learning_catalog'), ('index', 'idx_coach_learning_role')),
                    (('table', 'course_versions'), ('trigger', 'record_course_version')),
                    (('table', 'learning_events'),),
                    (('table', 'review_records'), ('table', 'review_steps')),
                    (('table', 'document_sources'),)):
        if not any(key in actual for key in feature):
            for key in feature:
                del expected[key]
    if actual != expected:
        raise ValueError('数据库结构与当前版本的循图不一致。')
    if conn.execute(f'PRAGMA {db}.integrity_check').fetchone()[0] != 'ok':
        raise ValueError('数据库完整性检查失败。')
    if conn.execute(f'PRAGMA {db}.foreign_key_check').fetchone():
        raise ValueError('数据库中存在无效的记录归属或引用。')
    if not _has_admin(conn, db):
        raise ValueError('数据库中没有有效管理员。')
    # SQLite 完整性检查不覆盖业务层按列表/字典读取的 JSON。
    for table, fields, expected_type in (
        ('jobs', 'skills_json, course_ids_json', list),
        ('interviews', 'questions_json, answers_json', list),
        ('business_artifacts', 'payload_json', dict),
    ):
        for row in conn.execute(f'SELECT {fields} FROM {db}.{table}'):
            for value in row:
                _decode(value, expected_type)
    if ('table', 'coach_states') in expected:
        for (payload,) in conn.execute(f'SELECT state_json FROM {db}.coach_states'):
            decode_state(payload)
    for table, fields, value_type in (
            ('learning_events', ['payload_json'], dict),
            ('review_records', ['raw_json', 'evidence_json'], list),
            ('review_records', ['verified_json'], dict)):
        if ('table', table) in expected:
            for row in conn.execute(f"SELECT {','.join(fields)} FROM {db}.{table}"):
                for value in row:
                    try:
                        parsed = json.loads(value)
                        if (not isinstance(parsed, value_type)
                                or isinstance(parsed, list) and not all(isinstance(item, dict) for item in parsed)):
                            raise ValueError
                        json.dumps(parsed, allow_nan=False)
                    except (ValueError, TypeError, RecursionError):
                        raise ValueError('闭环事件或核验记录格式不正确。') from None
    if ('table', 'document_sources') in expected:
        from hashlib import sha256
        for digest, data, note in conn.execute(f'SELECT digest,original,authorization FROM {db}.document_sources'):
            if not isinstance(data, bytes) or sha256(data).hexdigest() != digest or not note.strip():
                raise ValueError('导入原件的摘要或授权说明不正确。')
    if ('table', 'course_versions') in expected:
        # 版本必须从 1 连续递增；末版必须与当前目录完全相同。
        if conn.execute(f'''WITH heads AS (
                SELECT course_id, max(version) AS last, count(*) AS n
                FROM {db}.course_versions GROUP BY course_id)
                SELECT 1 FROM heads h JOIN {db}.courses c ON c.id=h.course_id
                JOIN {db}.course_versions v ON v.course_id=h.course_id AND v.version=h.last
                WHERE h.last<>h.n OR (v.title,v.tag,v.summary,v.content,v.published)
                                  <> (c.title,c.tag,c.summary,c.content,c.published) LIMIT 1''').fetchone():
            raise ValueError('课程版本历史与当前目录不一致。')
        # 不能仅凭范围正确的版本号接受回滚；快照也必须对应同一门课程的原版本。
        if conn.execute(f'''SELECT 1 FROM {db}.course_versions v
                LEFT JOIN {db}.course_versions src ON src.course_id=v.course_id AND src.version=v.restored_from
                WHERE typeof(v.version)<>'integer' OR (v.action='回滚' AND
                    (src.version IS NULL OR (src.title,src.tag,src.summary,src.content,src.published)
                                         <> (v.title,v.tag,v.summary,v.content,v.published))) LIMIT 1''').fetchone():
            raise ValueError('课程版本历史或回滚来源不正确。')
    study_backup.validate(conn, db, expected)
    return [name for kind, name in expected if kind == 'table']


def backup_database(service, destination: Path) -> Path:
    """管理员在线备份，返回新建的独立 SQLite 文件路径。"""
    destination = Path(destination).expanduser().absolute()
    with _output(service, destination, Permission.MANAGE_USERS) as (conn, _, temp):
        with closing(sqlite3.connect(temp)) as snapshot:
            conn.backup(snapshot)  # 同一读事务，包含已提交但未 checkpoint 的 WAL 内容。
            snapshot.execute('PRAGMA trusted_schema=OFF')
            snapshot.execute('PRAGMA journal_mode=DELETE')
            _validate(snapshot)
    return destination


def _replace_rows(conn, tables):
    # 仅从已验证的临时副本复制数据，绝不在工作库上执行备份提供的 SQL。
    # schema.sql 先定义父表；保持 rowid 顺序，以免改变「最近岗位」的语义。
    version = conn.execute('SELECT max(auth_version) FROM main.users').fetchone()[0]
    # CLI 可以打开未升级的库。仅在已备份的事务中逐条执行随包 DDL，避免隐式提交。
    model, live = _model_schema(), _schema(conn, 'main')
    for key, ddl in model.items():
        if key not in live:
            conn.execute(ddl)
    # 清空工作库所有业务表，再仅复制来源中存在的表，不残留其他快照的选择、进度或版本。
    for kind, table in reversed(model):
        if kind == 'table':
            conn.execute(f'DELETE FROM main."{table}"')
    for table in tables:
        conn.execute(f'INSERT INTO main."{table}" SELECT * FROM incoming."{table}" ORDER BY rowid')
    # 不重用恢复前的账号 ID，也不让任一旧窗口的会话版本重新生效。
    conn.execute('''UPDATE main.sqlite_sequence AS live SET seq=max(seq, coalesce(
                    (SELECT seq FROM incoming.sqlite_sequence WHERE name=live.name), 0))''')
    conn.execute('UPDATE main.users SET auth_version=max(auth_version, ?) + 1', (version,))


def restore_database(service, source: Path) -> Path:
    """仅供退出 GUI 后的管理员 CLI 调用。成功注销会话，返回恢复前的回退副本路径。"""
    try:
        stamp = _stamp(service)
        path = service.db.path
        with (TemporaryDirectory(dir=path.parent, prefix='.xuntu-') as directory,
              closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=10)) as conn, conn):
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA trusted_schema=OFF')
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('BEGIN IMMEDIATE')  # 从授权、保留原库到最终校验，全程阻止其他写入。
            _authorize(service, stamp, conn, Permission.MANAGE_USERS)
            source = Path(source).expanduser()
            if source.is_symlink() or not source.is_file() or source.samefile(path) or path.stat().st_nlink != 1:
                raise ValueError('请选择与工作库不同的常规备份文件，不能使用链接。')
            _check_standalone(source)
            # 某些 SQLite 版本在只读模式下会跳过 CHECK 校验。仅对离线单文件做私有
            # 拷贝，在可写副本上校验与读取同一份内容，始终不打开原备份进行写入。
            staged = Path(directory) / 'incoming.db'
            shutil.copyfile(source, staged)
            conn.execute('ATTACH DATABASE ? AS incoming', (staged.as_uri() + '?mode=rw',))
            pages = conn.execute('PRAGMA incoming.page_count').fetchone()[0]
            size = conn.execute('PRAGMA incoming.page_size').fetchone()[0]
            if staged.stat().st_size != pages * size:
                raise ValueError('备份文件长度与数据库页数不一致。')
            tables = _validate(conn, 'incoming')
            # 写事务所在连接不能对自己调用 backup；另开读连接，读取锁定的原状态。
            fallback = backup_database(service, path.with_name(f'{path.stem}.before-restore-{uuid4().hex}.sqlite3'))
            _authorize(service, stamp, conn, Permission.MANAGE_USERS)
            _replace_rows(conn, tables)
            from .coach_learning import install
            install(conn)
            _validate(conn)  # 任一步失败都由同一 SQLite 事务回滚，包括提交失败。
        service.logout()
        return fallback
    except (OSError, sqlite3.Error) as exc:
        raise ValueError('恢复失败，请退出界面并检查备份是否完整、数据库是否被占用。') from exc


def _label(value):
    return html.escape(' '.join(value.split()), quote=False).replace('[', r'\[')


def _block(text):
    # 将自由文本保留为字面内容，防止 Markdown 阅读器加载外部图片、HTML 等。
    longest = max((len(s) for s in re.findall(r'`+', text)), default=0)
    fence = '`' * max(3, longest + 1)
    return f'{fence}text\n{text}\n{fence}'


def _evidence_text(record, fields):
    # 扩展字段可能来自旧版或第三方，不能把字典、列表连同内部信息转成字符串。
    if isinstance(record, dict):
        for key, label in fields:
            value = record.get(key)
            if key in ('case_id', 'pack', 'rubric_version') and type(value) in (int, float):
                value = str(value)
            if isinstance(value, str) and value.strip():
                yield f'{label}：{value}'


def _coach_markdown(conn, uid):
    # 只导出学习字段，不把草稿、界面配置或其他内部状态整包写入 Markdown。
    stages = {'first': '首次独答', 'retry': '提示后修正', 'transfer': '换题复测',
              'review': '巩固复习', 'practice': '再次练习'}
    results = {'pass': '通过', 'partial': '待补充', 'incorrect': '存在错误', 'uncertain': '待确认'}
    rows = conn.execute('''
        SELECT j.title, c.updated_at, c.state_json FROM coach_states c
        JOIN jobs j ON j.id=c.job_id AND j.user_id=c.user_id
        WHERE c.user_id=? ORDER BY j.created_at, j.rowid''', (uid,))
    for index, (job, updated, payload) in enumerate(rows):
        if index == 0:
            yield '## Agent 工作台'
        state = decode_state(payload)
        yield f'### {_label(job)} · {_label(updated)}'
        plan = [f'{label}：{state[key]}{unit}' for key, label, unit in (
            ('role', '方向', ''), ('days', '计划', ' 天'), ('minutes', '每天', ' 分钟'))
            if type(state.get(key)) in (str, int)]
        if plan:
            yield _block('　'.join(plan))
        if state.get('learning_done'):
            yield '#### 已完成的今日学习目标'
            for lesson_id, entry in sorted(state['learning_done'].items(), key=lambda pair: pair[1]['date']):
                name = entry.get('title') or lesson_id
                yield _block(f"{entry['date']} · {name} · 约 {entry['minutes']} 分钟")
        for number, item in enumerate(state.get('history', []), 1):
            stage, status = item.get('stage', ''), item.get('status', '')
            summary = f"日期：{item.get('date', '')}　阶段：{stages.get(stage, stage)}　结果：{results.get(status, status)}"
            if not item.get('answer', '').strip():
                # 主动结束的迁移题也可能留在 history；不随记录输出题面、提示或未公布的证据。
                yield f'#### 第 {number} 次练习 · 未作答'
                yield _block(summary + (f"\n复测日期：{item['due']}" if item.get('due') else ''))
                continue
            title = _label(item.get('title', ''))
            yield f'#### 第 {number} 次练习' + (f' · {title}' if title else '')
            lines = list(_evidence_text(item, (('case_id', '题号'), ('pack', '题包标识'), ('rubric_version', '量表版本'))))
            lines.append(summary)
            lines.append(f"问题：{item.get('question', '')}")
            lines.append(f"回答：{item.get('answer', '')}")
            lines.append(f"反馈：{item.get('feedback', '')}")
            if item.get('mistakes'):
                lines.append('错因：' + '；'.join(item['mistakes']))
            if item.get('due'):
                lines.append('复测日期：' + item['due'])
            lines.extend(_evidence_text(item, (('lesson', '纠错卡'), ('reference', '技术依据'))))
            appeals = item.get('appeals')
            if isinstance(appeals, list):
                lines.extend(f'个人复核 {i}（不更改原判）：{note}' for i, note in enumerate(appeals, 1)
                             if isinstance(note, str) and note.strip())
            agent = item.get('agent')
            if agent:
                lines.append(f"Agent 模式：{agent.get('mode', '')}")
                lines.append(f"建议：{agent.get('suggestion', '')}")
                lines.extend(f'步骤 {i}：{step}' for i, step in enumerate(agent.get('trace', []), 1))
                lines.extend(_evidence_text(agent.get('details'), (('course', '课件核对'), ('lab', '预置反例'),
                                                                   ('sources', '问法线索（不是标准答案）'))))
            yield _block('\n'.join(lines))


def _markdown(conn, uid):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    yield '# 循图 · 学习记录'
    if 'study_notes' in tables:
        yield '## 阅读笔记、收藏与双语问答'
        for table, columns in (('study_notes', 'kind,quote,body,updated_at'),
                               ('study_dialogues', 'task,question,answer,evidence_json,created_at')):
            for row in conn.execute(f'SELECT course_id,source_key,digest,page_number,{columns} FROM {table} '
                                    'WHERE user_id=? ORDER BY id', (uid,)):
                yield _block('\n'.join(map(str, row)))
    if 'exam_attempts' in tables:
        yield '## 课程测验与复核'
        for row in conn.execute("""SELECT p.course_id,a.id,a.state,a.started_at,a.deadline_at,
                a.answers_json,a.grading_json,p.settings_json,
                CASE WHEN a.state!='in_progress' THEN p.items_json ELSE '答题中' END
                FROM exam_attempts a JOIN exam_papers p ON p.id=a.paper_id AND p.user_id=a.user_id
                WHERE a.user_id=? ORDER BY a.started_at""", (uid,)):
            yield _block('\n'.join(row))
            for review in conn.execute('SELECT item_id,before_json,after_json,reason,created_at FROM exam_reviews '
                                       'WHERE attempt_id=? AND user_id=? ORDER BY id', (row[1], uid)):
                yield _block('\n'.join(review))
    if 'study_positions' in tables:
        yield '## 课程复习 · 阅读进度'
        for title, key, digest, page, done, updated in conn.execute('''
                SELECT c.title,p.source_key,p.digest,p.last_page,p.completed,p.updated_at
                FROM study_positions p JOIN courses c ON c.id=p.course_id
                WHERE p.user_id=? ORDER BY p.updated_at DESC''', (uid,)):
            yield _block(f"{title} · {key} · 第 {page} 页 · {'已读完' if done else '阅读中'} · {updated}\n版本：{digest}")
    yield '## 岗位 JD'
    for title, description, time, payload in conn.execute('''
        SELECT j.title, j.description, j.created_at, a.payload_json FROM jobs j
        LEFT JOIN business_artifacts a ON a.user_id=j.user_id AND a.kind='analysis' AND a.entity_id=j.id
        WHERE j.user_id=? ORDER BY j.created_at, j.rowid''', (uid,)):
        yield f'### {_label(title)} · {_label(time)}'
        yield _block(description)
        analysis = _decode(payload, dict) if payload else {}
        summary = analysis.get('summary')
        if isinstance(summary, str) and summary.strip():
            yield '#### 岗位分析摘要'
            yield _block(summary)
        for item in analysis.get('review_history', []):
            from .engine.analysis import LEVELS
            yield '#### 个人复核记录'
            yield _block(f"{item['time']}  {item['point_id']}  {LEVELS[item['before']]} → {LEVELS[item['after']]}\n"
                         f"原文：{item['quote'] or '无明确原文'}\n理由：{item['reason']}")

    yield '## 学习讲义'
    for record in conn.execute('''
        SELECT r.id, j.title, r.title_snapshot, r.status, r.lecture FROM learning_records r
        JOIN jobs j ON j.id=r.job_id AND j.user_id=r.user_id
        WHERE r.user_id=? ORDER BY r.last_accessed_at, r.rowid''', (uid,)):
        yield f"### {_label(record['title'])} · {_label(record['title_snapshot'])}（{record['status']}）"
        points = []
        if 'point_lectures' in tables:
            points = conn.execute('''SELECT point_id, lecture FROM point_lectures
                                     WHERE learning_id=? ORDER BY created_at, point_id''', (record['id'],)).fetchall()
        if points:
            for point, lecture in points:
                yield f'#### {_label(point)}'
                yield _block(lecture)
        elif record['lecture']:
            yield _block(record['lecture'])
        else:
            yield '尚未生成讲义。'

    yield '## 面试结果'
    for job, time, difficulty, status, questions, answers, report in conn.execute('''
        SELECT j.title, i.created_at, i.difficulty, i.status, i.questions_json, i.answers_json, i.report
        FROM interviews i
        JOIN jobs j ON j.id=i.job_id AND j.user_id=i.user_id
        WHERE i.user_id=? ORDER BY i.created_at, i.rowid''', (uid,)):
        yield f'### {_label(job)} · {_label(time)} · {_label(difficulty)}（{status}）'
        replies = _decode(answers, list)
        for number, question in enumerate(_decode(questions, list), 1):
            yield f'#### 第 {number} 题'
            yield _block(question)
            yield '回答：\n\n' + _block(replies[number - 1]) if number <= len(replies) else '未回答。'
        yield '#### 面试评价'
        yield _block(report) if report else '暂无评价。'

    yield '## 问答历史'
    if 'qa_messages' in tables:
        for job, course, point, time, question, answer in conn.execute('''
            SELECT j.title, r.title_snapshot, q.point_id, q.created_at, q.question, q.answer FROM qa_messages q
            JOIN learning_records r ON r.user_id=q.user_id AND r.job_id=q.job_id AND r.course_id=q.course_id
            JOIN jobs j ON j.id=q.job_id AND j.user_id=q.user_id
            WHERE q.user_id=? ORDER BY q.created_at, q.id''', (uid,)):
            yield f'### {_label(job)} · {_label(course)} · {_label(point)} · {_label(time)}'
            yield '问：\n\n' + _block(question)
            yield '答：\n\n' + _block(answer)

    if 'coach_states' in tables:
        yield from _coach_markdown(conn, uid)
    if 'learning_events' in tables:
        yield '## 知识点学习事件（阅读、练习、复测分别记录）'
        for point, kind, score, payload, time in conn.execute(
                "SELECT point_id,kind,score,payload_json,created_at FROM learning_events WHERE user_id=? AND kind<>'draft' ORDER BY rowid", (uid,)):
            yield _block(f'{time} · {point} · {kind} · 要点覆盖：{score if score is not None else "未评分"}\n{payload}')
    if 'review_records' in tables:
        from .review_service import load
        yield '## 建议 → 独立核验 → 人工修正 → 复核'
        for (record_id,) in conn.execute('SELECT id FROM review_records WHERE user_id=? ORDER BY rowid', (uid,)):
            record = load(conn, uid, record_id)
            yield f"### {_label(record['kind'])} · {_label(record['mode'])} · {_label(record['state'])}"
            yield '原始输出：\n\n' + _block(json.dumps(record['raw'], ensure_ascii=False, indent=2))
            yield '独立核验：\n\n' + _block(json.dumps(record['verified'], ensure_ascii=False, indent=2))
            for step in record['steps']:
                yield _block(f"{step['created_at']} · {step['action']}\n依据/理由：{step['note']}\n{step['after_text']}")
            if record['diff']:
                yield '修正差异：\n\n' + _block(record['diff'])


def export_learning(service, destination: Path) -> Path:
    """导出当前账号的学习记录到新建的 UTF-8 Markdown 文件，返回其路径。"""
    destination = Path(destination).expanduser().absolute()
    with _output(service, destination, Permission.OWN_HISTORY) as (conn, uid, temp):
        with temp.open('w', encoding='utf-8') as out:
            for part in _markdown(conn, uid):
                out.write(part + '\n\n')
    return destination
