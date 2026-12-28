"""将课件按原页存入可编辑的 Markdown；从当前已发布正文离线检索，不另存索引。"""
from collections import Counter
from functools import lru_cache
from math import log, sqrt
import logging
import os
from pathlib import Path
import re
from time import monotonic
from unicodedata import normalize
from urllib.parse import quote

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from .topics import COURSES, TOPICS
from .course_lexicon import canonical_terms, expand_query
from .topic_registry import REGISTRY, normalize_term
from .teaching import matcher, phrase_hits


def page_chunks(material, limit=900):
    """按自然段/行切块并保留原始字符偏移，永不改写引用文本。"""
    from hashlib import sha256
    text = material['content']
    spans, start = [], 0
    while start < len(text):
        end = min(len(text), start + limit)
        if end < len(text):
            cut = text.rfind('\n', start + limit // 2, end)
            if cut > start:
                end = cut + 1
        value = text[start:end]
        if value.strip():
            spans.append({'id': material['id'] + f':chunk:{start}', 'start': start, 'end': end,
                          'content': value, 'source': material['source'],
                          'sha256': sha256(value.encode()).hexdigest()})
        start = end
    return spans


def select_chunks(material, query, top_k=3, *, expansion=None):
    """页级召回后在页内按查询词和改写词进行块级筛选。"""
    plan = expansion or expand_query(query, material.get('course_id'))
    terms = set(_terms(_normalize(query + ' ' + ' '.join(rewrite(query, expansion=plan)))))
    chunks = page_chunks(material)
    for chunk in chunks:
        tokens = set(_terms(_normalize(chunk['content'])))
        phrases = [w for w in plan['terms'] if matcher(w).search(normalize_term(chunk['content']))]
        chunk['matched_terms'] = phrases or sorted(terms & tokens)
        chunk['score'] = bool(phrases) + len(terms & tokens) / max(1, len(terms))
    return sorted(chunks, key=lambda c: (-c['score'], c['start']))[:top_k]


_TAGS = {'python': 'Python', 'sql': 'SQL', 'http': 'HTTP', 'ml': '机器学习', 'data': '数据分析'}
# 只有此格式的独立二级标题是页边界。来源和课程元数据均不进入检索向量。
_PAGE = re.compile(r'^## 来源：([^/\r\n]+\.(?:pdf|pptx)) · 第 ([1-9][0-9]*) 页[ \t]*$', re.M | re.I)


def _slide_lines(shapes):
    # 保持文档顺序；按 y 坐标重排会把双栏课件的正文与示例交织在一起。
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _slide_lines(shape.shapes)
        elif shape.has_table:
            for row in shape.table.rows:
                cells = [cell.text for cell in row.cells if not cell.is_spanned]
                if any(s.strip() for s in cells):
                    yield ' | '.join(cells)
        elif shape.has_text_frame and shape.text_frame.text.strip():
            yield shape.text_frame.text


def _read_pages(path):
    try:
        if path.suffix.lower() == '.pdf':
            with pymupdf.open(path) as doc:
                if not doc.is_pdf or doc.needs_pass:
                    raise ValueError('不是可直接读取的 PDF')
                for page in doc:
                    yield page.get_text('text')
        else:
            with path.open('rb') as stream:
                for slide in Presentation(stream).slides:
                    yield '\n'.join(_slide_lines(slide.shapes))
    except Exception as exc:
        # 不用损坏文件的部分结果替换原课程。
        raise ValueError(f'无法读取课件：{path.name}') from exc


def load_courses(root: Path, *, keep_images=False) -> list[dict]:
    """按目录表顺序合并每门课。跳过无文本页，但不重排后续物理页码。"""
    courses = []
    for course_id, title in COURSES.items():
        directory = root / course_id
        if directory.is_symlink() or not directory.is_dir():
            continue
        sections = []
        for path in sorted(directory.iterdir()):
            if (path.name.startswith(('.', '~$')) or path.suffix.lower() not in {'.pdf', '.pptx'}
                    or path.is_symlink() or not path.is_file()):
                continue
            first = len(sections)
            number = 0
            for number, text in enumerate(_read_pages(path), 1):
                text = clean_page_text(text)
                if text:
                    text = _PAGE.sub(r'> \g<0>', text)  # 课件里的同形标题只是引文
                    sections.append(f'## 来源：{path.name} · 第 {number} 页\n\n{text}')
            if keep_images and number and len(sections) == first:
                # 纯图原件只留目录标记，不向检索正文添加占位词。
                sections.append(f'## 来源：{path.name} · 第 1 页')
        if sections:
            courses.append({'id': course_id, 'title': title, 'tag': _TAGS[course_id],
                            'summary': f'{title} · {len(sections)} 页可检索课件',
                            'content': '\n\n'.join(sections), 'published': True})
    return courses


def clean_page_text(text):
    """解析与原件核验共用排版规范；Markdown 双空格换行不算正文差异。"""
    return '  \n'.join(line.rstrip() for line in text.splitlines()).strip()


def _materials(course, *, include_empty=False):
    """普通编辑文本没有原文件和物理页码。保留首个来源标题之前的手写内容。"""
    course_id, title = course['id'], course['title']
    imported_names = course['imported_names'] if 'imported_names' in course.keys() else ()
    content = course['content'].replace('\r\n', '\n').replace('\r', '\n')
    parts = _PAGE.split(content)
    if parts[0].strip():
        yield {'id': f'{course_id}:text', 'title': title, 'course_id': course_id,
               'source': f'{title} · 课程正文', 'file_name': '', 'page_number': None,
               'content': parts[0].strip()}
    for i in range(1, len(parts), 3):
        name, number, body = parts[i:i + 3]
        if body.strip() or include_empty:
            yield {'id': f'{course_id}:{quote(name, safe="")}:{number}', 'title': title,
                   'source': f'{title} · {name} · 第 {number} 页', 'course_id': course_id,
                   'file_name': name, 'page_number': int(number), 'content': body.strip(),
                   **({'imported': True} if name in imported_names else {})}


_HAN = r'[\u3400-\u9fff]'
_WORDS = re.compile(rf'{_HAN}+|[a-z0-9]+(?:\+\+?|#)?')
_FILLERS = re.compile('请问|如何|怎么|怎样|为什么|什么是|什么|为何|是否|可以|进行|一个|使用|通过|问题|'
                      '介绍|解释|举例|说明|常见|方法|需要|应该|哪些|区别|讲解|示例')
_STOP = frozenset('''处理 设计 the is are to do does how what why when
    of on in for and or with can you explain please use using an this that'''.split())


@lru_cache(maxsize=12000)
def _normalize(text):
    text = normalize('NFKC', text).casefold()
    # PDF 中排版空白会拆开中文词，连字符、下划线则常用于连接英文单词。
    text = re.sub(rf'(?<={_HAN})\s+(?={_HAN})', '', text)
    return re.sub(r'[\s_‐‑–-]+', ' ', text).strip()


@lru_cache(maxsize=12000)
def _terms(text):
    """汉字二元组 + 英文整词，过滤纯数字、单字及提问套话。"""
    counts = Counter()
    for word in _WORDS.findall(_FILLERS.sub(' ', text)):
        if word.isascii():
            if len(word) > 1 and not word.isdigit():
                counts[word] += 1
        else:
            counts.update(word[i:i + 2] for i in range(len(word) - 1))
    for term in _STOP:
        counts.pop(term, None)
    return counts


# 课程级泛称不能独自证明某一页讲授了具体知识点，如 Python 并不等于数据结构。
_GENERAL = {'python', 'sql', '数据库', 'database', '机器学习', 'machine learning', '数据分析', 'data analysis'}
_EXAMPLES = {key: tuple(dict.fromkeys(map(_normalize, (title, *aliases))))
             for key, (title, aliases) in TOPICS.items()}
_LABELS = {s: key for key, labels in _EXAMPLES.items() for s in labels}


def _phrase(s):
    # 允许「使用SVM分类」，但不能将 retry 或 dictionary 中的子串当成 try 或 dict。
    left = r'(?<![a-z0-9])' if s[0].isascii() else ''
    right = r'(?![a-z0-9])' if s[-1].isascii() else ''
    return left + re.escape(s) + right


# 最长短语先匹配，避免把「核函数」同时判为 Python 的「函数」。
_ALIASES = re.compile('|'.join(map(_phrase, sorted(_LABELS, key=len, reverse=True))))


def _mentions(text, *, allow_general=None):
    return {_LABELS[s] for s in _ALIASES.findall(text) if s not in _GENERAL or s == allow_general}


def _unit(weights):
    norm = sqrt(sum(v * v for v in weights.values()))
    return {term: v / norm for term, v in weights.items()} if norm else {}


def _tfidf(counts, idf):
    return _unit({term: (1 + log(freq)) * idf[term] for term, freq in counts.items() if term in idf})


def _cosine(a, b):
    return sum(weight * b.get(term, 0.0) for term, weight in a.items())


def _centroid(key, idf):
    """每条标题/别名是一个有标签的短样本，单位向量等权求和后归一化。"""
    center = Counter()
    for label in _EXAMPLES[key]:
        center.update(_tfidf(_terms(label), idf))
    return _unit(center)


def _relevance(text, vector, targets, centers, general):
    """只在正文提供了完整别名的类之间比较；不能拿课程 ID 当作相关性证据。"""
    labels = _mentions(text, allow_general=general)
    hits = targets & labels
    if not hits:
        return 0.0
    scores = {k: 0.50 * _cosine(centers[k], vector) + 0.15 * (_EXAMPLES[k][0] in text)
              for k in labels}
    best = max(scores[k] for k in hits)
    # 允许一页讲多个主题，但拒绝明显由另一类主导的旁及词，如范式页里的「函数依赖」。
    return best if 3 * best >= max(scores.values()) else 0.0


# 领域词表按“课文里的概念 → 近义词、不同语义侧面”组织，与课程 ID 和页序无关。
# 第一个词组可独立触发；其余词组是弱信号，至少两个不同侧面共现才改写。
# 用空格分隔同义词，英文词组以 _ 表示空格。只扩展问题，不给正文补词。
_CONCEPTS = {
    '字典': ('哈希表 键值 键名 映射表 hashmap', '统计 计数 频次 次数 多少次', '按键 名字 单词 元素 映射'),
    '集合': ('set 唯一元素', '不重复 不同 唯一 去重', '容器 成员 元素 顺序 python'),
    '元组': ('tuple 不可变序列', '固定 只读 不可变 不能改 不让改', '序列 位置 容器 python'),
    '异常': ('异常捕获 抛出 捕获 报错 raise finally traceback', '失败 出错 错误 崩', '程序 输入 转换 int 执行 调用 文件'),
    'finally': ('释放资源 关闭文件', '清理 释放 关闭', '异常 错误 资源 文件'),
    '迭代器': ('next stopiteration 惰性 懒加载 按需', '逐个 逐条 逐行 边读 一条条 一行行 每次', '内存 文件 数据 读取 返回 产出 遍历'),
    '归属': ('越权 本人记录 owner_id 归属 权限校验', '自己 本人 他人 别人 其他用户 账号 账户 当前用户 登录', '查询 查看 读取 删除 更新 单号 编号 记录 数据库 查库 订单 身份'),
    '参数绑定': ('占位符 参数绑定 拼接sql 绑定参数', '参数 问号 输入值', 'sql 查询 语句'),
    'left_join': ('左联 左连 外连接 左表 右表 联表 跨表 两张表 两个表', '表 关联 匹配 配对 连接', '保留 为空 没有 零 null where 汇总'),
    'group_by': ('分组 汇总 聚合函数', '按 每个 各个 每组 每人', '总数 合计 总额 次数 统计 总计'),
    '索引': ('全表扫描 执行计划 b加树 index 最左前缀 联合索引', '扫表 扫描 优化 加速 提速 性能 太慢 叶子 查找', '查询 数据库 大表 sql 根节点 排序 范围'),
    '事务': ('原子性 回滚 死锁 持久性 并发写 转账 rollback commit', '扣 库存 写入 修改 更新 提交 转出 失败', '同时 一起 并发 撤销 撤回 回退 超卖 同一行 两步 一件事'),
    '函数依赖': ('函数依赖 传递依赖 部分依赖 拆表 超键 候选键 冗余', '字段 表 每行 多行 重复 列 唯一', '拆 分解 依赖 重复存 唯一标识 决定 到处改'),
    '幂等': ('幂等 put restful', '重复 多次 两次 两遍 重发', '请求 接口 开关 状态 服务端 post'),
    '请求方法': ('请求方法 状态码 资源路径 路由', '请求 接口 资源 客户端', '获取 读取 修改 删除 地址 响应 方法 get post'),
    '重试': ('退避 重发 retry 重连', '再试 重新 重复 尝试 失败', '请求 等待 时间 间隔 网络 服务端 限制'),
    '异步': ('协程 事件循环 await 非阻塞 主线程', '阻塞 卡住 卡死 等待 并行 并发 同时', '界面 窗口 任务 网络 请求 下载'),
    '支持向量': ('超平面 支持向量 软间隔 硬间隔 惩罚系数 分界面', '边界 间隔 分开 直线 分界线 距离', '两类 分类 特征 样本 分隔 最近'),
    '精确率': ('查准 precision 误报 错报 误判 假阳性', '报出 预警 报警 预测 提醒', '命中 多少是真的 几成 准不准'),
    '召回率': ('查全 recall 漏报 漏检 漏判 假阴性', '正类 实际 漏掉 漏了', '阈值 报警 识别 预测 错判'),
    '分类模型': ('准确率 正类 负类 类别不平衡 真阳性 真阴性', '预测 分类 判断 检测', '实际 比例 阈值 指标 命中'),
    '过拟合': ('泛化 过度拟合 模型复杂度', '训练 练习 拟合 背 答案', '验证 新样本 新题 新数据 测试 上线 没见过 不准 变差'),
    '交叉验证': ('k折 多折 k_fold 验证集 训练集 测试集', '样本 数据 模型', '轮流 每轮 划分 留出 复杂度 调参'),
    '线性回归': ('斜率 截距 拟合直线 mse 预测误差', '直线 连续数值 数值 平方', '预测 估计 误差 拟合'),
    '梯度下降': ('梯度 学习率 损失函数 步长', '损失 误差 权重 参数', '更新 下降 收敛 迭代 震荡 发散 方向'),
    '去重': ('重复行 去重 重复记录 drop_duplicates', '重复 相同 同一 多次 版本', '保留 只留 最新 上报 排序 最后 记录 编号'),
    '缺失值': ('缺失 空值 缺测 脏数据 空白值 to_numeric nan', '空 没填 未知 为空 无效 转换', '填补 补零 缺少 数值 数字 平均 列 表格'),
    '折线图': ('折线 趋势图 走势图', '时间 每月 月份 月度 每周 季度 每天 年度', '波动 涨跌 趋势 走势 变化 起伏'),
    '条形图': ('柱状 条形 零基线', '类别 分类 分组 类目', '对比 比较 差异 排名'),
    '散点图': ('散点 相关性', '变量 两个数 数值 两项', '关系 相关 关联'),
    '图表': ('选图 报表 画图 绘图', '呈现 展示 对比 比较 图形 怎么画', '比率 指标 比例 占比 多少 趋势'),
}


def _alternatives(group):
    return re.compile('|'.join(_phrase(word.replace('_', ' ')) for word in group.split()))


_RULES = {anchor.replace('_', ' '): tuple(map(_alternatives, groups))
          for anchor, groups in _CONCEPTS.items()}
_DOMAIN_WORDS = set(re.findall(r'[a-z0-9]+', ' '.join(' '.join(r) for r in _CONCEPTS.values())))
_CHAT = re.compile('请教|请帮忙|麻烦|为啥|咋办|咋样|咋|我想|一下|到底|有没有|能不能|能否|行不行|'
                   '是不是|怎么回事|什么情况|合适吗|什么意思|的话|[呀啊呢吗吧嘛啦]')
_AMBIGUOUS = {'字典', '集合', '列表', '函数', '接口设计', '索引', '事务', '异步', '超时', '重试', '去重', '分类器'}
# 扩展不能凭空提供出处或专名。只在当前正文确实包含对应信息时放行。
_DETAILS = (
    (re.compile(r'发明|创始|谁.{0,8}提出|作者|invented|founder'),
     re.compile(r'发明|创始|作者|提出者|由.{1,25}提出|invented|founder')),
    (re.compile(r'哪年|哪一年|年份|what year'), re.compile(r'(?:19|20)\d{2}年')),
    (re.compile(r'价格是|售价|多少钱|薪资|年薪|月薪|起薪|学费'), re.compile(r'价格|售价|收费|薪|费用|学费')),
)


def rewrite(query, *, contextual=False, course_id=None, expansion=None):
    """以可在原文中定位的术语表示口语意图，不返回预设页面或答案。"""
    text = _normalize(query)
    plan = expansion or expand_query(query, course_id)
    return tuple(plan['terms']) + tuple(anchor for anchor, (strong, *weak) in _RULES.items()
                 if (not contextual and strong.search(text)) or all(p.search(text) for p in weak))


def details_supported(query, text):
    return all(not intent.search(query) or pattern.search(text) for intent, pattern in _DETAILS)


_AUTO = object()


class Retriever:
    def __init__(self, *, encoder=_AUTO):
        self.encoder = None if encoder is _AUTO else encoder
        # 不扫用户模型目录；没配置就只用可移植的离线改写和词法检索。
        folder = os.environ.get('XUNTU_GTE_DIR')
        if folder and encoder is _AUTO:
            try:
                from .semantic import LocalGTE
                self.encoder = LocalGTE(folder)
            except (OSError, ValueError, ImportError) as exc:
                logging.getLogger(__name__).warning('本地句向量不可用，改用离线词法检索：%s', type(exc).__name__)

    def search(self, *, query: str, knowledge_point_ids: list[str], top_k: int,
               catalog: list[dict], timeout: float, expansion=None, course_id=None) -> dict:
        deadline = monotonic() + timeout

        def check_time():
            if monotonic() >= deadline:
                raise TimeoutError('课程检索超时')

        check_time()
        extensions = [REGISTRY[key] for key in knowledge_point_ids if key in REGISTRY and key not in TOPICS]
        if course_id is not None:
            catalog = [c for c in catalog if c['id'] == course_id]
        if extensions:
            allowed = {cid for t in extensions for cid in t.course_ids}
            catalog = [c for c in catalog if c['id'] in allowed]
            if not query:
                query = ' '.join(t.title for t in extensions)
        plan = expansion or expand_query(query, course_id)
        if extensions:
            # 已选知识点的问答只在其术语实际出现的页面内再检索。
            anchors = [matcher(word) for topic in extensions for word in topic.aliases]
            if not plan['terms']:
                plan = expand_query(' '.join(t.title for t in extensions), course_id)
        if top_k <= 0 or (plan['hints'] and not plan['terms']):
            return {'materials': []}
        if plan['terms'] and not (TOPICS.keys() & set(knowledge_point_ids)):
            unique = {}
            for course in catalog:
                if course.get('published', True):
                    for item in _materials(course):
                        check_time()
                        if extensions:
                            normalized = normalize_term(item['content'])
                            if not any(regex.search(normalized) for regex in anchors):
                                continue
                        if details_supported(query, item['content']):
                            unique.setdefault(item['id'], item)
            return {'materials': phrase_hits(unique.values(), plan, check_time)[:top_k]}
        raw = query
        query = _normalize(canonical_terms(query))
        terms = _terms(query)
        targets = TOPICS.keys() & set(knowledge_point_ids)
        general = query if not targets and query in _GENERAL else None
        # 选定知识点及独立别名保留原来的正文硬过滤与排序；不让向量绕开范围。
        pinned = bool(targets or query in _LABELS)
        if not targets:
            # 单独查询泛称时遵循词表映射；它出现在长问题里则优先取具体短语。
            targets = {_LABELS[query]} if query in _LABELS else _mentions(query)
        if top_k <= 0 or not (terms or targets):
            return {'materials': []}

        # 按本次 catalog 的页频计算平滑 IDF，编辑、下架后无需刷新外部缓存。
        pages = {}
        df = Counter()
        for course in catalog:
            check_time()
            if not course.get('published', True):
                continue
            for item in _materials(course):
                check_time()
                if item['id'] in pages:
                    continue
                text = _normalize(item['content'])
                counts = _terms(text)
                df.update(counts.keys())
                pages[item['id']] = (item, text, counts)
        idf = {term: 1 + log((1 + len(pages)) / (1 + n)) for term, n in df.items()}
        centers = {key: _centroid(key, idf) for key in TOPICS} if targets else {}
        if not pinned and pages:
            results = self._free(raw, query, terms, targets, centers, idf, pages, check_time)
            check_time()
            return {'materials': results[:top_k]}

        question = _tfidf(terms, idf)
        results = []
        for item, text, counts in pages.values():
            check_time()
            vector = _tfidf(counts, idf)
            similarity = _cosine(question, vector)
            relevance = _relevance(text, vector, targets, centers, general)
            if relevance:
                results.append({**item, 'similarity': min(1.0, relevance + 0.35 * similarity)})
        results.sort(key=lambda m: -m['similarity'])
        check_time()
        return {'materials': results[:top_k]}

    def _free(self, raw, query, terms, targets, centers, idf, pages, check_time):
        anchors = rewrite(query)
        cleaned = _terms(_CHAT.sub(' ', query)) or terms
        expanded = cleaned.copy()
        for anchor in anchors:
            expanded.update(_terms(anchor))
        question = _tfidf(expanded, idf)
        labels = set(_ALIASES.findall(query)) - _GENERAL
        specific = bool(labels - _AMBIGUOUS)
        # 问到课件没有的英文专名时，不能仅因附近还有一个熟悉的主题就推荐。
        rest = _ALIASES.sub(' ', query)
        remainder = _terms(rest)
        unknown = {t for t in remainder if t.isascii() and len(t) >= 3 and t not in idf} - _DOMAIN_WORDS
        if unknown and (re.search(_HAN, query) or not (specific or anchors)):
            return []

        # 中文没有天然分词边界。只在已有词法证据上，用其余稀有字辅助消歧；
        # 不能用单字独自召回。字频同样从当前发布内容计算。
        chars = set(re.findall(_HAN, _CHAT.sub(' ', rest)))
        char_df = Counter()
        for _, text, _ in pages.values():
            check_time()
            char_df.update(chars.intersection(text))
        rare = {ch for ch, freq in char_df.items() if freq <= len(pages) * .4}
        dense = [0.] * len(pages)
        if self.encoder is not None:
            docs = [' '.join(item['content'].split()) for item, _, _ in pages.values()]
            dense = self.encoder.similarities(raw, docs, check_time)
        peak, mean = max(dense), sum(dense) / len(dense)
        results = []
        for (item, text, counts), semantic in zip(pages.values(), dense, strict=True):
            check_time()
            if not details_supported(query, text):
                continue
            vector = _tfidf(counts, idf)
            tfidf = _cosine(question, vector)
            relevance = _relevance(text, vector, targets, centers, None) if targets else 0.
            shared = len(cleaned.keys() & counts.keys())
            direct = shared >= min(2, len(cleaned)) and shared * 3 >= len(cleaned)
            votes = sum(bool(re.search(_phrase(a), text)) for a in anchors)
            # 泛义别名必须有上下文，偶然命中单个二元组不构成证据。
            context = len(rare.intersection(text))
            alias = relevance and (specific or direct or shared >= 3 or context >= 3)
            literal = (not targets and bool(remainder.keys() & counts.keys()) and
                       (direct or (shared >= 2 and context >= 4)))
            lexical = votes or alias or literal
            # GTE 余弦不是概率。独自召回需同时高于绝对门槛和当前库背景，
            # 并且接近本次最高分；无模型时不改变词法门槛。
            confident = (semantic >= .62 and semantic >= peak - .05 and
                         (semantic >= .69 or semantic - mean >= .08))
            if not (lexical or confident):
                continue
            score = .55 * tfidf + (relevance if alias else 0.) + .19 * min(votes, 2)
            if self.encoder is not None:
                score += 1.6 * max(0., semantic - .5)
            if score > 0:
                results.append({**item, 'similarity': min(1., score)})
        results.sort(key=lambda m: -m['similarity'])
        return results
