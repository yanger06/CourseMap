-- 循图 SQLite 协议 v1。UTC 时间；用户 id 永久稳定；不包含明文密码。
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK(length(username) BETWEEN 3 AND 24),
    password_hash TEXT NOT NULL,
    nickname TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    font_size INTEGER NOT NULL DEFAULT 15 CHECK(font_size BETWEEN 13 AND 22),
    auth_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS courses (
    id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    tag TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    published INTEGER NOT NULL DEFAULT 1 CHECK(published IN (0, 1))
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    skills_json TEXT NOT NULL,
    course_ids_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(id, user_id)
);

CREATE TABLE IF NOT EXISTS learning_records (
    id TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    job_id TEXT NOT NULL,
    course_id TEXT NOT NULL REFERENCES courses(id) ON DELETE RESTRICT,
    title_snapshot TEXT NOT NULL,
    content_snapshot TEXT NOT NULL,
    lecture TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '学习中' CHECK(status IN ('学习中', '已完成')),
    last_accessed_at TEXT NOT NULL,
    FOREIGN KEY(job_id, user_id) REFERENCES jobs(id, user_id) ON DELETE RESTRICT,
    UNIQUE(user_id, job_id, course_id)
);
CREATE INDEX IF NOT EXISTS idx_learning_user_time
    ON learning_records(user_id, last_accessed_at DESC);

CREATE TABLE IF NOT EXISTS interviews (
    id TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    job_id TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    questions_json TEXT NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '[]',
    report TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '进行中' CHECK(status IN ('进行中', '已完成', '提前结束')),
    created_at TEXT NOT NULL,
    FOREIGN KEY(job_id, user_id) REFERENCES jobs(id, user_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_interview_user_time ON interviews(user_id, created_at DESC);

-- 接口集成 v1：新增表，不修改既有 users / records 字段。
CREATE TABLE IF NOT EXISTS business_artifacts (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL CHECK(kind IN ('analysis', 'interview')),
    entity_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY(user_id, kind, entity_id)
);

-- v2 按知识点隔离讲义与对话；保留 learning_records.lecture 作为历史列表最近一次快照。
CREATE TABLE IF NOT EXISTS point_lectures (
    learning_id TEXT NOT NULL REFERENCES learning_records(id) ON DELETE CASCADE,
    point_id TEXT NOT NULL,
    lecture TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(learning_id, point_id)
);
CREATE TABLE IF NOT EXISTS qa_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    job_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id, job_id, course_id) REFERENCES learning_records(user_id, job_id, course_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_qa_context ON qa_messages(user_id,job_id,course_id,point_id,id);

-- 每个账号的每个岗位独立保存一份工作台快照，换岗不覆盖历史练习。
CREATE TABLE IF NOT EXISTS coach_learning_catalog (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK(role IN ('data','backend','ml')),
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_coach_learning_role ON coach_learning_catalog(role);

CREATE TABLE IF NOT EXISTS coach_states (
    user_id INTEGER NOT NULL,
    job_id TEXT NOT NULL,
    state_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(user_id, job_id),
    FOREIGN KEY(job_id, user_id) REFERENCES jobs(id, user_id) ON DELETE RESTRICT
);

-- 未修改的旧课程以 courses 本身为 v1。首次修改时再归档原文，避免升级时重写全部课件。
CREATE TABLE IF NOT EXISTS course_versions (
    course_id TEXT NOT NULL REFERENCES courses(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL CHECK(version >= 1),
    title TEXT NOT NULL,
    tag TEXT NOT NULL,
    summary TEXT NOT NULL,
    content TEXT NOT NULL,
    published INTEGER NOT NULL CHECK(published IN (0, 1)),
    action TEXT NOT NULL CHECK(action IN ('初始', '新增', '编辑', '发布', '撤回', '回滚')),
    created_at TEXT,
    editor_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    restored_from INTEGER,
    CHECK((action = '回滚' AND restored_from IS NOT NULL AND restored_from BETWEEN 1 AND version - 1)
          OR (action <> '回滚' AND restored_from IS NULL)),
    PRIMARY KEY(course_id, version)
);

-- GUI、旧服务和命令行导入共用一个版本序列。只在实际内容或发布状态变化时留档。
CREATE TRIGGER IF NOT EXISTS record_course_version AFTER UPDATE ON courses
WHEN OLD.title <> NEW.title OR OLD.tag <> NEW.tag OR OLD.summary <> NEW.summary
     OR OLD.content <> NEW.content OR OLD.published <> NEW.published
BEGIN
    INSERT INTO course_versions(course_id, version, title, tag, summary, content, published, action)
        SELECT OLD.id, 1, OLD.title, OLD.tag, OLD.summary, OLD.content, OLD.published, '初始'
        WHERE NOT EXISTS (SELECT 1 FROM course_versions WHERE course_id = OLD.id);
    INSERT INTO course_versions(course_id, version, title, tag, summary, content, published, action, created_at)
        SELECT NEW.id, max(version) + 1, NEW.title, NEW.tag, NEW.summary, NEW.content, NEW.published,
               CASE WHEN OLD.published = NEW.published THEN '编辑' WHEN NEW.published THEN '发布' ELSE '撤回' END,
               strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
        FROM course_versions WHERE course_id = NEW.id;
END;

CREATE TABLE IF NOT EXISTS active_jobs (
    user_id INTEGER PRIMARY KEY NOT NULL,
    job_id TEXT NOT NULL,
    FOREIGN KEY(job_id, user_id) REFERENCES jobs(id, user_id) ON DELETE CASCADE
);

-- v3 学习闭环：原始事件不因人工修正而覆盖，状态由事件聚合得出。
CREATE TABLE IF NOT EXISTS learning_events (
    id TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL,
    job_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    score REAL CHECK(score IS NULL OR score BETWEEN 0 AND 100),
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(job_id, user_id) REFERENCES jobs(id, user_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS review_records (
    id TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL,
    job_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    mode TEXT NOT NULL,
    original_text TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    verified_json TEXT NOT NULL,
    revised_text TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '待核验',
    created_at TEXT NOT NULL,
    FOREIGN KEY(job_id, user_id) REFERENCES jobs(id, user_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS review_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id TEXT NOT NULL REFERENCES review_records(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK(action IN ('独立核验', '人工修正', '复核')),
    before_text TEXT NOT NULL,
    after_text TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- 导入原件与授权说明纳入数据库备份；不依赖导入时的外部路径。
CREATE TABLE IF NOT EXISTS document_sources (
    id TEXT PRIMARY KEY NOT NULL,
    course_id TEXT NOT NULL REFERENCES courses(id) ON DELETE RESTRICT,
    file_name TEXT NOT NULL,
    digest TEXT NOT NULL,
    original BLOB NOT NULL,
    authorization TEXT NOT NULL,
    imported_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    UNIQUE(course_id, file_name)
);

CREATE TABLE IF NOT EXISTS study_positions (
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id TEXT NOT NULL REFERENCES courses(id),
    source_key TEXT NOT NULL CHECK(length(source_key)>0),
    digest TEXT NOT NULL CHECK(length(digest)=64 AND digest NOT GLOB '*[^a-f0-9]*'),
    last_page INTEGER NOT NULL CHECK(typeof(last_page)='integer' AND last_page>=1),
    completed INTEGER NOT NULL CHECK(completed IN (0,1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(user_id,course_id,source_key,digest)
);

-- 课程复习独立于岗位。笔记与出处按来源版本隔离。
CREATE TABLE IF NOT EXISTS study_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id TEXT NOT NULL REFERENCES courses(id),
    source_key TEXT NOT NULL, digest TEXT NOT NULL,
    page_number INTEGER NOT NULL CHECK(page_number >= 1),
    kind TEXT NOT NULL CHECK(kind IN ('bookmark','note')),
    quote TEXT NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_study_bookmark
    ON study_notes(user_id,course_id,source_key,digest,page_number) WHERE kind='bookmark';
CREATE TABLE IF NOT EXISTS study_dialogues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id TEXT NOT NULL REFERENCES courses(id),
    source_key TEXT NOT NULL, digest TEXT NOT NULL,
    page_number INTEGER NOT NULL CHECK(page_number >= 1),
    task TEXT NOT NULL CHECK(task IN ('translate','explain','question')),
    question TEXT NOT NULL, answer TEXT NOT NULL, evidence_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_study_dialogue
    ON study_dialogues(user_id,course_id,source_key,digest,page_number);

CREATE TABLE IF NOT EXISTS exam_papers (
    id TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id TEXT NOT NULL REFERENCES courses(id),
    settings_json TEXT NOT NULL, items_json TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(id,user_id)
);
CREATE TABLE IF NOT EXISTS exam_attempts (
    id TEXT PRIMARY KEY NOT NULL, paper_id TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id),
    state TEXT NOT NULL CHECK(state IN ('in_progress','pending_review','graded')),
    started_at TEXT NOT NULL, deadline_at TEXT NOT NULL CHECK(deadline_at > started_at),
    answers_json TEXT NOT NULL, grading_json TEXT NOT NULL, submitted_at TEXT,
    CHECK((state='in_progress')=(submitted_at IS NULL)),
    FOREIGN KEY(paper_id,user_id) REFERENCES exam_papers(id,user_id),
    UNIQUE(id,user_id)
);
CREATE INDEX IF NOT EXISTS idx_exam_time ON exam_attempts(user_id,started_at DESC);
CREATE TABLE IF NOT EXISTS exam_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id TEXT NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id),
    item_id TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(length(trim(reason))>0), created_at TEXT NOT NULL,
    FOREIGN KEY(attempt_id,user_id) REFERENCES exam_attempts(id,user_id)
);
