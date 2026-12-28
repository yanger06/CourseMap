"""由随包标注语料训练的 16 类线性 SVM，不下载模型或加载外部 pickle。"""
from functools import lru_cache
import json
from pathlib import Path

from .topics import TOPICS


class TopicClassifier:
    """仅处理显式词典未覆盖的岗位表述；相似度与决策间隔共同控制拒识。"""
    def __init__(self, path: Path):
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.svm import LinearSVC
        examples = json.loads(path.read_text(encoding='utf-8'))
        if (not isinstance(examples, dict) or set(examples) != set(TOPICS) or
                not all(isinstance(v, list) and len(v) >= 2 and all(
                    isinstance(t, str) and t.strip() for t in v) for v in examples.values())):
            raise ValueError('岗位分类语料缺少知识点或示例格式不正确。')
        self.labels = [key for key, group in examples.items() for _ in group]
        self.vectorizer = TfidfVectorizer(analyzer='char', ngram_range=(2, 4), sublinear_tf=True)
        self.x = self.vectorizer.fit_transform([text for group in examples.values() for text in group])
        self.model = LinearSVC(C=2, random_state=7).fit(self.x, self.labels)

    def infer(self, text):
        """返回未经拒识的最高类、与该类训练语句的最大余弦相似度及头两类间隔。"""
        vector = self.vectorizer.transform([text])
        scores = self.model.decision_function(vector)[0]
        second, first = scores.argsort()[-2:]
        topic = str(self.model.classes_[first])
        sims = (self.x @ vector.T).toarray().ravel()
        support = max(float(s) for label, s in zip(self.labels, sims) if label == topic)
        return topic, support, float(scores[first] - scores[second])

    def predict(self, text):
        topic, support, margin = self.infer(text)
        return topic if support >= .31 and margin >= .32 else None


@lru_cache(maxsize=4)
def trained(path, modified_ns):
    """相同进程内按语料修改时间复用；启动校验仍先检查文件存在。"""
    return TopicClassifier(path)
