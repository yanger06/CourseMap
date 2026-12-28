"""统一课程目录与知识点。持久化标识只追加，不随展示文案更改。"""
COURSES = {
    'python': 'Python 程序设计', 'sql': '关系数据库与 SQL', 'http': 'Web 与网络应用',
    'ml': '机器学习基础', 'data': '数据分析与可视化',
}
# ID 前缀即课程 ID。展示标题和检索别名可独立于面试量表迭代。
TOPICS = {
    'python.collections': ('Python 数据结构', ['Python', '列表', '字典', 'dict', 'list', '集合', '元组', '数据结构']),
    'python.exceptions': ('Python 异常处理', ['异常处理', '错误处理', 'try', 'except', 'exception handling', 'ValueError']),
    'python.functions': ('函数与迭代器', ['迭代器', '生成器', '函数', 'iterator', 'generator', 'yield']),
    'sql.ownership': ('SQL 查询与记录归属', ['SQL', '数据库', 'MySQL', 'SQLite', 'PostgreSQL', 'database', '参数化查询', 'select']),
    'sql.join': ('多表关联与聚合', ['关联查询', '多表', '聚合', 'join', 'group by', '分组统计']),
    'sql.index': ('数据库索引与查询优化', ['索引', '慢查询', '查询优化', 'indexing', 'query optimization', 'B+树']),
    'sql.transaction': ('数据库事务与隔离', ['事务', '隔离级别', 'transaction', 'ACID', '并发控制']),
    'sql.normalization': ('数据库规范化与范式', ['数据库规范化', '数据库设计', 'database normalization', '范式', 'BCNF', '3NF']),
    'http.rest': ('HTTP 与 REST API', ['HTTP', 'HTTPS', 'REST', 'RESTful', 'API', 'Web 开发', '接口设计', '接口开发', 'FastAPI', 'Flask', 'Django']),
    'http.async': ('异步请求与超时重试', ['异步', '并发请求', '超时', '重试', 'asyncio', 'asynchronous', 'timeout', 'QThread']),
    'ml.svm': ('支持向量机 SVM', ['支持向量机', 'SVM', 'SVC', 'support vector machine', '核函数', '最大间隔']),
    'ml.evaluation': ('分类模型评估', ['机器学习', 'machine learning', '模型评估', '分类模型', '分类器', 'classification', 'F1', '精确率', '召回率', '混淆矩阵', 'scikit-learn', 'sklearn']),
    'ml.overfit': ('过拟合与交叉验证', ['过拟合', '交叉验证', '数据泄漏', '正则化', 'cross-validation', 'cross validation', 'overfitting', 'regularization']),
    'ml.regression': ('线性回归与梯度下降', ['线性回归', '梯度下降', 'linear regression', 'gradient descent', '均方误差']),
    'data.cleaning': ('Pandas 数据清洗', ['Pandas', '数据清洗', '数据分析', '缺失值', '去重', 'data cleaning', 'data analysis', 'data preprocessing', 'dataframe']),
    'data.visualization': ('数据可视化与图表选择', ['可视化', '图表', '仪表板', '仪表盘', 'Matplotlib', 'Tableau', 'Power BI', 'dashboard', 'visualization']),
}
