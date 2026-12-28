"""适合用最小程序验证的本地示例，运行时只展示文本。"""

EXAMPLES = {
    'http.async': {
        'title': '预算还有多少？重试会重复创建吗？',
        'language': 'python',
        'setup': '用内存模拟订单服务。总预算 800 ms，首次调用耗时 300 ms 后丢失响应，再等 100 ms 后考虑重试。',
        'code': '''orders = {}

def submit_order(request_id):
    if request_id not in orders:
        orders[request_id] = f"order-{len(orders) + 1}"
    return orders[request_id]

request_id = "checkout-42"
submit_order(request_id)  # 第一次已写入；模拟客户端没收到响应
remaining_ms = max(0, 800 - 300 - 100)
print(f"remaining_ms={remaining_ms}")
if remaining_ms > 0:
    print(submit_order(request_id))  # 用原请求键重试
print(f"orders={len(orders)}")''',
        'output': 'remaining_ms=400\norder-1\norders=1',
        'explanation': '扣掉已耗时间和退避等待后，第二次最多等 400 ms。同一个请求键返回同一张订单。'
                       '试试把重试请求键改掉，会看到订单数变成 2。内存字典只用于演示，生产环境还要处理并发和原子写入。',
    },
    'sql.join': {
        'title': '用 LEFT JOIN 统计已付款订单并保留零订单用户',
        'language': 'sql',
        'setup': '在 SQLite 中直接运行。用户 1 有一笔已付款和一笔待付款订单，用户 2 没有订单。目标是得到每位用户的已付款订单数。',
        'code': '''WITH users(id) AS (VALUES (1), (2)),
     orders(user_id, status) AS (VALUES (1, 'paid'), (1, 'pending'))
SELECT u.id, COUNT(o.user_id) AS paid_orders
FROM users AS u
LEFT JOIN orders AS o
  ON o.user_id = u.id AND o.status = 'paid'
GROUP BY u.id
ORDER BY u.id;''',
        'output': 'id | paid_orders\n1  | 1\n2  | 0',
        'explanation': '在 ON 里过滤状态，仍保留用户 2；COUNT(o.user_id) 不计空值。'
                       '把状态条件移到 WHERE，观察用户 2 为什么消失。',
    },
    'ml.evaluation': {
        'title': '改动阈值，比较精确率和召回率',
        'language': 'python',
        'setup': '四个样本分别记录预测分数与真实标签（1 为正例）。用两个阈值比较多报和漏报。',
        'code': '''samples = [(0.91, 1), (0.72, 0), (0.54, 1), (0.24, 0)]

for threshold in (0.8, 0.5):
    predicted = [label for score, label in samples if score >= threshold]
    tp = sum(predicted)
    precision = tp / len(predicted) if predicted else 0
    recall = tp / sum(label for _, label in samples)
    print(f"{threshold:.1f}: precision={precision:.2f}, recall={recall:.2f}")''',
        'output': '0.8: precision=1.00, recall=0.50\n0.5: precision=0.67, recall=1.00',
        'explanation': '阈值从 0.8 调到 0.5，多找回一个正例，也多报一个负例。示例中真实正例数为 2；'
                       '换成没有正例的测评集时，应把召回率标记为未定义并说明口径。',
    },
}
