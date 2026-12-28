"""演示素材；所有分析和面试反馈均为模拟结果。"""

from .example_jds import EXAMPLE_JOBS

SAMPLE_JD = EXAMPLE_JOBS[1]['description']

COURSES = [
    {
        "id": "python", "title": "Python 基础与异常处理", "tag": "Python",
        "summary": "理解函数、数据结构与异常边界。", "published": True,
        "content": """# Python 基础与异常处理

## 学习目标
- 选择合适的数据结构组织数据。
- 用函数拆分业务步骤。
- 在输入、文件和网络边界处理异常。

## 示例
```python
def parse_count(text):
    try:
        count = int(text)
    except ValueError:
        return None
    return count if count >= 0 else None
```

## 练习
为岗位描述输入设计一个校验函数，拒绝空输入并返回明确提示。
""",
    },
    {
        "id": "sql", "title": "SQL 与数据查询", "tag": "SQL",
        "summary": "理解查询、关联与参数化输入。", "published": True,
        "content": """# SQL 与数据查询

## 核心概念
- WHERE 筛选记录，ORDER BY 控制顺序。
- JOIN 通过关联条件组合多张表。
- 用户输入应通过数据库驱动的参数机制传入。

## 示例
```sql
SELECT course_id, completed_at
FROM learning_records
WHERE user_id = ?
ORDER BY completed_at DESC;
```

## 练习
说明为什么学习历史查询需要校验当前用户的数据归属。
""",
    },
    {
        "id": "http", "title": "HTTP 接口与模块协作", "tag": "HTTP",
        "summary": "约定输入、输出与错误处理。", "published": True,
        "content": """# HTTP 接口与模块协作

## 接口设计
一次请求应具有明确的输入、输出和失败含义。

## 本项目示例
岗位分析模块接收岗位描述，返回技能列表与推荐课程标识。
界面层负责收集输入和显示结果；业务模块负责处理数据。

## 交互要求
- 长任务显示处理中状态。
- 失败后允许重试并保留输入。
- GUI 控件在主线程更新。

## 练习
为讲义生成接口列出必填输入和可能的错误类型。
""",
    },
]

QUESTIONS = [
    "如果用户输入了无效数据，你会如何用 Python 校验并处理异常？请给出思路。",
    "如何查询当前用户最近的学习记录？请说明筛选、排序与权限校验。",
    "AI 接口响应较慢时，你会如何避免桌面应用卡顿，并向用户展示状态？",
]
