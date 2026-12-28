"""SQLite 业务门面：认证和记录持久化；旧版测试使用本类，正式推理入口在 ApplicationService。"""
import json
from uuid import uuid4

from .auth_service import AuthService, Permission, utc_now
from .database import Database, DEFAULT_DB
from .data import COURSES, QUESTIONS


def encode(value):
    return json.dumps(value, ensure_ascii=False)


class SQLiteService(AuthService):
    def __init__(self, path=DEFAULT_DB, demo=False, catalog=None):
        super().__init__(Database(path))
        self.demo = demo
        with self.db.transaction(write=True) as conn:
            for course in (COURSES if catalog is None else catalog):
                # 升级只替换内容与标题都未经修改的旧演示课程，保留用户编辑与发布状态。
                if catalog is not None:
                    for legacy in COURSES:
                        if legacy['id'] == course['id']:
                            conn.execute('UPDATE courses SET title=?,tag=?,summary=?,content=? '
                                         'WHERE id=? AND title=? AND content=? AND tag=?',
                                         (course['title'], course['tag'], course['summary'], course['content'],
                                          legacy['id'], legacy['title'], legacy['content'], legacy['tag']))
                conn.execute("INSERT OR IGNORE INTO courses VALUES (?, ?, ?, ?, ?, ?)",
                             (course["id"], course["title"], course["tag"], course["summary"], course["content"], 1))
        if demo:
            self.bootstrap_admin("admin", "Admin12345!")
            self.register("student", "Demo12345!", "Demo12345!")

    def _job(self, conn, user_id):
        row = conn.execute("""SELECT j.* FROM jobs j LEFT JOIN active_jobs a
                            ON a.job_id = j.id AND a.user_id = j.user_id WHERE j.user_id = ?
                            ORDER BY (a.job_id IS NOT NULL) DESC, j.rowid DESC LIMIT 1""", (user_id,)).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "title": row["title"], "description": row["description"],
                "skills": json.loads(row["skills_json"]), "course_ids": json.loads(row["course_ids_json"]),
                "time": row["created_at"]}

    @property
    def job(self):
        with self.db.transaction() as conn:
            user = self.require_user(conn)
            return self._job(conn, user["id"])

    @property
    def is_admin(self):
        return self.can(Permission.MANAGE_USERS)

    def require_admin(self):
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.MANAGE_USERS)

    def require_job(self):
        job = self.job
        if job is None:
            raise ValueError("请先在岗位分析中设置目标岗位。")
        return job

    def analyze_job(self, title, description):
        title, description = title.strip(), description.strip()
        if not title or not description:
            raise ValueError("请填写岗位名称和岗位描述。")
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.ANALYZE)
            current = self._job(conn, user["id"])
            if current and (title, description) == (current["title"], current["description"]):
                return current
            lowered = description.lower()
            skills = [k for k in ("Python", "SQL", "HTTP", "Java", "Excel", "沟通", "数据分析") if k.lower() in lowered]
            courses = [c["id"] for c in conn.execute("SELECT id, tag FROM courses WHERE published = 1")
                       if c["tag"] and c["tag"].lower() in lowered]
            conn.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (uuid4().hex, user["id"], title, description, encode(skills), encode(courses), utc_now()))
            return self._job(conn, user["id"])

    def list_courses(self):
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.LEARN)
            return [dict(row) for row in conn.execute('''SELECT c.*,
                (SELECT count(*) FROM document_sources d WHERE d.course_id=c.id) AS source_count
                FROM courses c WHERE published=1 ORDER BY c.rowid''')]

    def admin_courses(self):
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.MANAGE_COURSES)
            return [dict(row) for row in conn.execute("SELECT * FROM courses ORDER BY rowid")]

    def save_course(self, course_id, title, tag, content, published):
        if not title.strip() or not content.strip():
            raise ValueError("课程名称和正文不能为空。")
        with self.db.transaction(write=True) as conn:
            self.require_permission(conn, Permission.MANAGE_COURSES)
            if course_id is None:
                conn.execute("INSERT INTO courses VALUES (?, ?, ?, ?, ?, ?)",
                             (uuid4().hex, title.strip(), tag.strip(), "管理员维护的课程", content.strip(), int(published)))
            else:
                cursor = conn.execute("UPDATE courses SET title = ?, tag = ?, content = ?, published = ? WHERE id = ?",
                                      (title.strip(), tag.strip(), content.strip(), int(published), course_id))
                if not cursor.rowcount:
                    raise ValueError("课程不存在。")

    def _learning_row(self, conn, user_id, record_id):
        # 即使知道他人的记录 ID，也必须同时匹配登录用户 ID。
        row = conn.execute(
            "SELECT r.*, j.title AS job FROM learning_records r JOIN jobs j ON r.job_id = j.id "
            "WHERE r.id = ? AND r.user_id = ?", (record_id, user_id),
        ).fetchone()
        if row is None:
            raise ValueError("记录不存在或无权访问。")
        return {"id": row["id"], "user_id": row["user_id"], "job_id": row["job_id"], "job": row["job"],
                "course_id": row["course_id"], "title": row["title_snapshot"], "content": row["content_snapshot"],
                "lecture": row["lecture"], "status": row["status"], "time": row["last_accessed_at"]}

    def _ensure_learning(self, conn, user_id, course_id):
        job = self._job(conn, user_id)
        if not job:
            raise ValueError("请先在岗位分析中设置目标岗位。")
        course = conn.execute("SELECT * FROM courses WHERE id = ? AND published = 1", (course_id,)).fetchone()
        if course is None:
            raise ValueError("课程不存在或已下架。")
        conn.execute(
            "INSERT INTO learning_records(id, user_id, job_id, course_id, title_snapshot, content_snapshot, last_accessed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, job_id, course_id) DO NOTHING",
            (uuid4().hex, user_id, job["id"], course_id, course["title"], course["content"], utc_now()),
        )
        record_id = conn.execute("SELECT id FROM learning_records WHERE user_id = ? AND job_id = ? AND course_id = ?",
                                 (user_id, job["id"], course_id)).fetchone()[0]
        return self._learning_row(conn, user_id, record_id)

    def open_course(self, course_id):
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.LEARN)
            record = self._ensure_learning(conn, user["id"], course_id)
            conn.execute("UPDATE learning_records SET last_accessed_at = ? WHERE id = ? AND user_id = ?",
                         (utc_now(), record["id"], user["id"]))
            return self._learning_row(conn, user["id"], record["id"])

    def generate_lecture(self, course_id):
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.LEARN)
            record = self._ensure_learning(conn, user["id"], course_id)
            lecture = (f"# {record['title']}：模拟讲义\n\n目标岗位：{record['job']}\n\n"
                       "> 本文来自本地模板，没有调用 AI 服务。\n\n" + record["content"]
                       + "\n\n## 面试练习\n请解释本节知识如何应用到循图项目。")
            conn.execute("UPDATE learning_records SET lecture = ? WHERE id = ? AND user_id = ?",
                         (lecture, record["id"], user["id"]))
            return lecture

    def complete_course(self, course_id):
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.LEARN)
            record = self._ensure_learning(conn, user["id"], course_id)
            conn.execute("UPDATE learning_records SET status = '已完成', last_accessed_at = ? WHERE id = ? AND user_id = ?",
                         (utc_now(), record["id"], user["id"]))

    def own_learning(self):
        with self.db.transaction() as conn:
            user = self.require_permission(conn, Permission.OWN_HISTORY)
            ids = conn.execute("SELECT id FROM learning_records WHERE user_id = ? ORDER BY last_accessed_at DESC",
                               (user["id"],)).fetchall()
            return [self._learning_row(conn, user["id"], row["id"]) for row in ids]

    def get_learning_record(self, record_id):
        with self.db.transaction() as conn:
            user = self.require_permission(conn, Permission.OWN_HISTORY)
            return self._learning_row(conn, user["id"], record_id)

    def _interview_row(self, conn, user_id, record_id):
        row = conn.execute("SELECT i.*, j.title AS job FROM interviews i JOIN jobs j ON i.job_id = j.id "
                           "WHERE i.id = ? AND i.user_id = ?", (record_id, user_id)).fetchone()
        if row is None:
            raise ValueError("记录不存在或无权访问。")
        return {"id": row["id"], "user_id": row["user_id"], "job_id": row["job_id"], "job": row["job"],
                "difficulty": row["difficulty"], "time": row["created_at"], "questions": json.loads(row["questions_json"]),
                "answers": json.loads(row["answers_json"]), "report": row["report"], "status": row["status"]}

    def start_interview(self, difficulty, count):
        if difficulty != "基础" or not isinstance(count, int) or not 1 <= count <= len(QUESTIONS):
            raise ValueError("请选择支持的难度与题量。")
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.INTERVIEW)
            job = self._job(conn, user["id"])
            if not job:
                raise ValueError("请先在岗位分析中设置目标岗位。")
            record_id = uuid4().hex
            conn.execute("INSERT INTO interviews(id, user_id, job_id, difficulty, questions_json, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (record_id, user["id"], job["id"], difficulty, encode(QUESTIONS[:count]), utc_now()))
            return self._interview_row(conn, user["id"], record_id)

    def finish_interview(self, session):
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.INTERVIEW)
            record = self._interview_row(conn, user["id"], session["id"])
            if record["status"] != "进行中":
                return record
            answers = session.get("answers")
            if not isinstance(answers, list) or len(answers) > len(record["questions"]) or any(
                not isinstance(a, str) or not a.strip() or len(a) > 20_000 for a in answers
            ):
                raise ValueError("回答格式不正确，或单题超过 20000 字。")
            status = "已完成" if len(answers) == len(record["questions"]) else "提前结束"
            report = (f"# 面试评价（模拟）\n\n岗位：{record['job']}\n\n已提交 {len(answers)} / {len(record['questions'])} 题。\n\n"
                      "**此处为固定模板反馈，未评估回答正确性，也不提供真实评分。**\n\n"
                      "## 参考建议\n- 结合具体项目情境。\n- 说明异常和权限边界。\n- 补充验证方法。\n\n## 问答回顾\n")
            conn.execute("UPDATE interviews SET answers_json = ?, report = ?, status = ? WHERE id = ? AND user_id = ?",
                         (encode(answers), report, status, record["id"], user["id"]))
            return self._interview_row(conn, user["id"], record["id"])

    def own_interviews(self):
        with self.db.transaction() as conn:
            user = self.require_permission(conn, Permission.OWN_HISTORY)
            rows = conn.execute("SELECT id FROM interviews WHERE user_id = ? ORDER BY created_at DESC", (user["id"],)).fetchall()
            return [self._interview_row(conn, user["id"], row["id"]) for row in rows]

    def get_interview_record(self, record_id):
        with self.db.transaction() as conn:
            user = self.require_permission(conn, Permission.OWN_HISTORY)
            return self._interview_row(conn, user["id"], record_id)
