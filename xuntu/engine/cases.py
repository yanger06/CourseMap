"""离线场景题包。量表只判有原句支持的断言；实验不接收作答或题库中的代码。"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from statistics import mean
import unicodedata
from urllib.parse import urlsplit

from .topics import TOPICS


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _strings(values, count=None):
    return (isinstance(values, list) and bool(values) and all(map(_text, values))
            and (count is None or len(values) == count) and len(values) == len(set(values)))


def _rules(case, transfer):
    # 变式只覆盖变化的判据，如“同商品取最大修订号”改为“同报名号取最大批次号”。
    if not transfer or 'transfer_rubric' not in case:
        return case['rubric']
    patches = case['transfer_rubric']
    if not isinstance(patches, list) or len(patches) != 3 or not all(isinstance(p, dict) for p in patches):
        raise ValueError('复测量表应逐项对应三个评分点')
    return [rule | patch for rule, patch in zip(case['rubric'], patches)]


def _validate(case):
    if not all(_text(case[k]) for k in ('id', 'title', 'point', 'transfer', 'lesson', 'reference',
                                       'version', 'quote', 'origin')):
        raise ValueError('题卡缺少正文或依据')
    if case['role'] not in ('data', 'backend', 'ml') or case['point'] not in TOPICS:
        raise ValueError('未知方向或课程考点')
    if not _strings(case['tags']) or not _strings(case['questions'], 3) or not _strings(case['followups'], 6):
        raise ValueError('需要标签、三个主问和六个条件追问')
    if type(case['page']) is not int or case['page'] < 1:
        raise ValueError('课件页码无效')
    if 'references' in case and not _strings(case['references']):
        raise ValueError('补充依据应为链接列表')
    for url in [case['reference'], *case.get('references', [])]:
        parts = urlsplit(url)
        if parts.scheme != 'https' or not parts.hostname or ' ' in url:
            raise ValueError('无效的答案依据链接')
    if ('transfer_rubric' in case or 'transfer_followups' in case) and not _strings(case['transfer_followups'], 3):
        raise ValueError('独立复测量表缺少对应追问')
    rubrics = [case['rubric']]
    if 'transfer_rubric' in case:
        rubrics.append(_rules(case, True))
    for rules in rubrics:
        if not isinstance(rules, list) or len(rules) != 3:
            raise ValueError('每个量表应有三个评分点')
        for rule in rules:
            if not all(_text(rule[k]) for k in ('name', 'kind', 'reason', 'good', 'bad')):
                raise ValueError('评分点缺少要点或反例')
            for key in ('good', 'bad'):
                if re.compile(rule[key]).search(''):
                    raise ValueError('评分匹配式不能命中空回答')


def load_cases(base: Path) -> list[dict]:
    """每次读取指定目录的独立版本，不共享可变的题卡或学员状态。"""
    path = base / 'resources' / 'cases.json'
    cards = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(cards, list) or not cards:
        raise ValueError(f'{path}：题包应为非空列表')
    seen_ids, prompts = set(), set()
    for index, case in enumerate(cards, 1):
        try:
            _validate(case)
            if case['id'] in seen_ids:
                raise ValueError('重复的场景 ID')
            seen_ids.add(case['id'])
            for text in (*case['questions'], *case['followups'], case['transfer'], *case.get('transfer_followups', [])):
                normalized = _norm(text)
                if normalized in prompts:
                    raise ValueError(f'重复题目：{text}')
                prompts.add(normalized)
        except (KeyError, TypeError, ValueError, re.error) as exc:
            raise ValueError(f'{path} 第 {index} 项：{exc}') from exc
    return cards


def _norm(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text).lower())


# 否定只作用在紧邻的主张上，不跨标点；否认一个反例不等于给出了做法。
_NEGATION = re.compile(r'(?:并不|不能|不要|不可|不该|不应|不是|并非|而非|不|无需|无须|别|避免|拒绝|禁止|没必要|不用|不必)'
                       r'(?:再|能|是|应该|应当|需要|可以|直接|将|把|去|做|用|使用|采用|进行|选择|按|建议|要|在|外层|把条件放在){0,4}$')
_RETRACTION = re.compile(r'^(?:是|就是|的做法|这样)?(?:错[的误了]|不对|不行|不合适|不正确|不可取|不能用|会出错)')
_RESET = re.compile(r'(?:我说错了|刚才说反了|不对[，,：:]|说反了|更正(?:为|一下)?|改口|纠正一下|改为|改成|应该改用)')
_HEDGE = re.compile(r'^(?:我也?不(?:知道|确定|清楚)|不会[。！]?$|我不会[。！]?$|不太确定|猜测|也许|可能是|大概是|假如|难道|是不是|请问|据说|题目说)')
# 区间、函数实参以及“WHERE 筛已支付，会丢用户”中的因果说明不在逗号处拆开。
_CLAUSE = re.compile(r'[，,](?![^,，()（）\[\]]{0,30}[)）\]])'
                     r'(?!\s*(?:这样|这|就)?(?:会丢|会漏|会少|会删|会把|会过滤|会导致|导致|是错误))'
                     r'|(?=但是|而是|更正|改口|改为|改成)')


def _claims(case, answer, transfer):
    # 先去掉逐字复述；普通练习不访问留出的复测内容。
    prompts = [case['transfer']] if transfer else case['questions']
    for prompt in prompts:
        answer = answer.replace(prompt, '')
    whole = _norm(answer).strip('。?')
    # 复述整题或大段题干没有独立证据；不能仅因短答与题干共享术语就删掉它。
    for prompt in prompts:
        body = _norm(prompt).strip('。?')
        if whole == body or (len(whole) >= 24 and whole in body):
            return
    revision = 0
    for sentence in re.split(r'(?<=[。！？!；;\n])|(?<=[^=\s]\?)', answer):
        sentence = sentence.strip()
        if (not sentence or sentence.rstrip('。!！').endswith(('？', '吗', '么'))
                or re.search(r'(?<![=])\?$', _norm(sentence)) or _HEDGE.match(sentence)):
            continue
        for chunk in _CLAUSE.split(sentence):
            chunk = chunk.strip(' 。；;！!')
            if chunk in ('不对', '错了') or _RESET.match(chunk):
                revision += 1
            if chunk and not _HEDGE.match(chunk):
                yield revision, chunk, _norm(chunk)


def _assess(rule, claims):
    hits = {'good': [], 'bad': []}
    revision = 0
    for current, quote, text in claims:
        for kind in ('good', 'bad'):
            for match in re.finditer(rule[kind], text):
                before, after = text[:match.start()], text[match.end():]
                negated = _NEGATION.search(before) or _RETRACTION.match(after)
                if negated and kind == 'bad':
                    continue
                if current != revision:
                    hits = {'good': [], 'bad': []}
                    revision = current
                hits['bad' if negated else kind].append(quote)
                break
    state = 'incorrect' if hits['bad'] else 'pass' if hits['good'] else 'missing'
    return {'name': rule['name'], 'status': state, 'kind': rule['kind'], 'reason': rule['reason'],
            'evidence': list(dict.fromkeys(hits['bad'] + hits['good'])),
            'conflict': bool(hits['good'] and hits['bad'])}


def diagnose(case: dict, answer: str, *, transfer: bool = False) -> dict:
    """同一题卡三档练习共享原理。缺证不算错；矛盾优先追问，其次补缺。"""
    rules = _rules(case, transfer)
    probes = case.get('transfer_followups', case['followups']) if transfer else case['followups']
    claims = list(_claims(case, answer.strip(), transfer)) if answer.strip() else []
    details = [_assess(rule, claims) for rule in rules]
    wrong = [i for i, d in enumerate(details) if d['status'] == 'incorrect']
    missing = [i for i, d in enumerate(details) if d['status'] == 'missing']
    correct = [i for i, d in enumerate(details) if d['status'] == 'pass']
    if wrong:
        status = 'incorrect'
    elif not correct:
        status = 'uncertain'
    else:
        status = 'partial' if missing else 'pass'
    lines = []
    for i in wrong + missing + correct:
        d = details[i]
        if i in missing:
            lines.append(f'【{d["name"]}】未找到明确判断，请补充。')
        else:
            verdict = '错句·矛盾' if d['conflict'] else '错句' if i in wrong else '正确'
            quotes = '、'.join(f'“{q}”' for q in d['evidence'][:2])
            lines.append(f'【{d["name"]}·{verdict}】{quotes}。依据：{d["reason"]}')
    if status == 'uncertain':
        lines.insert(0, '待确认：没有足够的作答证据，不能据此判错。')
    else:
        course = case['point'].split('.')[0]
        lines.append(f'配套课件：{course} 第 {case["page"]} 页「{case["quote"]}」\n核对：{case["reference"]}')
    followups = [probes[i] for i in wrong + missing] if wrong or missing else probes[3:]
    mistakes = [f'{details[i]["kind"]}：{details[i]["name"]}' for i in wrong]
    return dict(status=status, feedback='\n'.join(lines), followups=followups, mistakes=mistakes, details=details)


def _conversion():
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('''
            CREATE TABLE users(id TEXT PRIMARY KEY, channel TEXT, registered TEXT);
            INSERT INTO users VALUES ('甲','A','2026-01-01'), ('乙','A','2026-01-02'),
                                     ('丙','A','2026-01-03'), ('丁','B','2026-01-04');
            CREATE TABLE orders(id INTEGER PRIMARY KEY, user_id TEXT, status TEXT, paid_at TEXT);
            INSERT INTO orders VALUES (1,'甲','paid','2026-01-01'), (2,'甲','paid','2026-01-06'),
                                      (3,'丙','paid','2026-01-10'), (4,'丁','open',NULL);
            CREATE VIEW raw AS SELECT u.*, o.status, o.paid_at FROM users u
                               LEFT JOIN orders o ON o.user_id=u.id;
            CREATE VIEW paid AS SELECT * FROM raw WHERE status='paid';
            CREATE VIEW in_window AS SELECT * FROM paid WHERE paid_at>=registered
                                        AND paid_at<date(registered,'+7 days');
        ''')
        raw, paid, valid, people = db.execute('''
            SELECT (SELECT COUNT(*) FROM raw), (SELECT COUNT(*) FROM paid),
                   COUNT(*), COUNT(DISTINCT id) FROM in_window
        ''').fetchone()
        rows = db.execute('''
            SELECT u.channel, COUNT(o.id), COUNT(DISTINCT o.user_id), COUNT(DISTINCT u.id)
            FROM users u LEFT JOIN orders o ON o.user_id=u.id AND o.status='paid'
                AND o.paid_at>=u.registered AND o.paid_at<date(u.registered,'+7 days')
            GROUP BY u.channel ORDER BY u.channel
        ''').fetchall()
    lines = ['SQLite 实算｜日期均取零点。A：甲在注册时和 5 天后各付一次，乙无单，丙恰满 7 天支付；B：丁只有未付单。',
             f'① 明细 LEFT JOIN 后 {raw} 行 → WHERE 已支付剩 {paid} 行（乙、丁消失）→ 限窗口剩 {valid} 行，去重仅 {people} 人。',
             '② 支付与时间条件移到 ON：paid_at >= registered AND paid_at < date(registered, \'+7 days\')。',
             '③ 按渠道算 1.0 * COUNT(DISTINCT o.user_id) / COUNT(DISTINCT u.id)，与按订单笔数算的结果对照。']
    for channel, orders, buyers, users in rows:
        contrast = f'，不是 {orders}/{users}' if orders != buyers else '，保留零支付渠道'
        lines.append(f'渠道 {channel}：{buyers}/{users} = {buyers/users:.2%}{contrast}。')
    return '\n'.join(lines)


def _fanout():
    with closing(sqlite3.connect(':memory:')) as db:
        count, wrong, distinct, actual = db.execute('''
            WITH goods(k,price) AS (VALUES(1,20),(1,20)),
                 refunds(k,refund) AS (VALUES(1,1),(1,2),(1,3))
            SELECT COUNT(*), SUM(price)-SUM(refund), SUM(DISTINCT price),
                   (SELECT SUM(price) FROM goods)-(SELECT SUM(refund) FROM refunds)
            FROM goods JOIN refunds USING(k)
        ''').fetchone()
        # 第一名也并列，才能区分 RANK 和 DENSE_RANK 的两种业务定义。
        rank, strict, dense = db.execute('''
            WITH users(uid, region) AS (VALUES(1,'东'),(2,'东'),(3,'东'),(4,'东'),
                                               (5,'东'),(6,'东'),(7,'东')),
                 orders(uid, amount) AS (VALUES(1,70),(1,30),(2,100),(3,90),(4,80),
                                               (5,70),(6,70),(7,60)),
                 total AS (SELECT region, uid, SUM(amount) AS value
                           FROM users JOIN orders USING(uid) GROUP BY region, uid),
                 ranks AS (SELECT RANK() OVER w AS r, DENSE_RANK() OVER w AS d,
                                  ROW_NUMBER() OVER (PARTITION BY region ORDER BY value DESC, uid) AS n
                           FROM total WINDOW w AS (PARTITION BY region ORDER BY value DESC))
            SELECT SUM(r<=5), SUM(n<=5), SUM(d<=5) FROM ranks
        ''').fetchone()
    return (f'SQLite｜同单两件各 20，退款 1、2、3。直接连接 {count} 行，实收误算 {wrong}；'
            f'SUM(DISTINCT price) 只剩 {distinct}；分别汇总实收 {actual}。\n'
            f'东区按用户汇总交易额 100、100、90、80、70、70、60。并列第五全留 RANK：{rank} 人；'
            f'加用户号打破平局 ROW_NUMBER：{strict} 人；前五档 DENSE_RANK：{dense} 人。')


def _missing():
    raw = ['0', '8', '', 'ERR', '4']
    valid = []
    for value in raw:
        try:
            valid.append(float(value))
        except ValueError:
            continue
    return (f'时长 {raw}，合法零保留。有效 {len(valid)}/{len(raw)}，缺失率 {1-len(valid)/len(raw):.0%}。'
            f'有效均值 {mean(valid):g}；缺失填零后 {sum(valid)/len(raw):g}。')


def _weighted():
    before, after = ((72, 90), (2, 10)), ((9, 10), (27, 90))

    def show(groups):
        (a, x), (b, y) = groups
        return f'甲 {a}/{x}={a/x:.0%}，乙 {b}/{y}={b/y:.0%}，合计 {(a+b)/(x+y):.0%}'

    fixed = sum(n / d * weight for (n, d), (_, weight) in zip(after, before)) / sum(d for _, d in before)
    return (f'上期：{show(before)}。\n本期：{show(after)}。\n'
            f'固定上期分母权重，本期为 {fixed:.0%}。组内都上升，总体却因乙的权重上升而下降。')


def _idempotency():
    state = {}
    codes, toggles = [], []
    switch = False
    for _ in range(2):
        codes.append(204 if 'enabled' in state else 201)
        state['enabled'] = True
        switch = not switch
        toggles.append(switch)
    return (f'本地状态模拟｜重复设置 enabled=true：响应 {codes}，最终 {state["enabled"]}。'
            f'从关闭开始重复翻转：{toggles}。比较的是重复操作对资源的影响。')


def _retry():
    budget, first, required = 1000, 600, 200
    lines = [f'预算模拟｜总时限 {budget} ms，首次耗时 {first} ms，假设已确认可重试。']
    for delay in (150, 300, 450):
        left = max(0, budget - first - delay)
        result = '可完成' if required <= left else '来不及' if left else '应停止'
        lines.append(f'拟退避 {delay} ms → 剩 {left} ms，重试需 {required} ms：{result}。')
    return '\n'.join(lines)


def _stock():
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('''
            CREATE TABLE stock(qty INTEGER);
            INSERT INTO stock VALUES (1);
            CREATE TABLE tickets(name TEXT NOT NULL);
        ''')
        lines = ['SQLite 顺序重放（不模拟锁等待）｜初始余量 1，先让一次写票失败，再来两次预订。']
        for name in (None, '甲', '乙'):
            try:
                with db:
                    changed = db.execute('UPDATE stock SET qty=qty-1 WHERE qty>0').rowcount
                    if changed:
                        db.execute('INSERT INTO tickets VALUES (?)', (name,))
                    action = '提交' if changed else '不出票'
            except sqlite3.IntegrityError:
                action = '写票失败，回滚'
            qty, tickets = db.execute('SELECT qty, (SELECT COUNT(*) FROM tickets) FROM stock').fetchone()
            lines.append(f'{name or "空姓名"}：更新 {changed} 行，{action}。余量 {qty}，票数 {tickets}。')
    return '\n'.join(lines)


def _index():
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE log(owner INTEGER, ts INTEGER)')
        db.executemany('INSERT INTO log VALUES (?,?)', ((i % 10, i) for i in range(1000)))
        query = 'SELECT COUNT(*) FROM log WHERE owner=2 AND ts>=100 AND ts<200'
        lines = ['SQLite｜1000 行，查 owner=2、时间 [100,200)。']
        for phase in ('建索引前', '建索引后'):
            if phase == '建索引后':
                db.execute('CREATE INDEX ix_owner_ts ON log(owner,ts)')
            plan = db.execute('EXPLAIN QUERY PLAN ' + query).fetchone()[3]
            lines.append(f'{phase}：{plan}，命中 {db.execute(query).fetchone()[0]} 行。')
    return '\n'.join(lines)


def _threshold():
    scored = [(0.9, True), (0.8, True), (0.65, False), (0.55, True), (0.5, False), (0.1, False)]
    lines = ['自编二分类分数（非循图实测）｜正例 0.9、0.8、0.55；负例 0.65、0.5、0.1，分数 ≥ 阈值则接收。']
    for cutoff in (0.7, 0.5):
        fp = sum(score >= cutoff and not positive for score, positive in scored)
        fn = sum(score < cutoff and positive for score, positive in scored)
        lines.append(f'阈值 {cutoff}：漏报 {fn}，误报 {fp}。')
    return '\n'.join(lines)


def _metrics():
    labels = [1, 1, 1, 0, 0, 0, 0, 0, 0, 0]
    predictions = [1, 1, 0, 1, 1, 0, 0, 0, 0, 0]
    tp = sum(x and y for x, y in zip(labels, predictions))
    fp, fn = sum(predictions) - tp, sum(labels) - tp
    return (f'真实 {labels}\n预测 {predictions}\nTP={tp}，FP={fp}，FN={fn}。'
            f'精确率 {tp}/{tp+fp}={tp/(tp+fp):.1%}，召回率 {tp}/{tp+fn}={tp/(tp+fn):.1%}，'
            f'F1={2*tp/(2*tp+fp+fn):.1%}。全判负的准确率仍为 {labels.count(0)/len(labels):.0%}，召回率为 0。')


def _leakage():
    train = [2, 4, None]
    observed = [x for x in train if x is not None]
    lines = [f'训练数据 {train}，训练均值 {mean(observed):g}。仅改动验证数据：']
    for value in (6, 60):
        lines.append(f'验证值 {value} → 全量填补值 {mean([*observed, value]):g}，仅用训练折仍是 {mean(observed):g}。')
    return '\n'.join(lines)


def _gradient():
    x, y, w = 2, 6, 1
    grad = 2 * x * (w * x - y)
    lines = [f'单样本 x={x}、y={y}，预测 wx。初始 w={w}，平方损失 {(w*x-y)**2}，梯度 {grad}。']
    for rate in (0.1, 0.25, 0.5):
        new = w - rate * grad
        lines.append(f'学习率 {rate} → w={new:g}，损失 {(new*x-y)**2:g}。')
    return '\n'.join(lines)


_EXPERIMENTS = {
    'conversion': _conversion, 'fanout': _fanout, 'missing': _missing, 'weighted': _weighted,
    'idempotency': _idempotency, 'retry': _retry, 'stock': _stock, 'index': _index,
    'threshold': _threshold, 'metrics': _metrics, 'leakage': _leakage, 'gradient': _gradient,
}


def experiment(case: dict) -> str:
    """仅白名单中的无参固定计算可执行；未知题卡不运行任何实验。"""
    run = _EXPERIMENTS.get(case.get('id'))
    return run() if run else ''
