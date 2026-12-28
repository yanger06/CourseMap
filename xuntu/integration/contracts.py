"""组员接口契约：同步函数 + JSON 可序列化字典；调用方负责线程调度。"""
from typing import Protocol


class JobAnalyzer(Protocol):
    def analyze_jd(self, *, title: str, description: str, timeout: float) -> dict: ...


class RAGRetriever(Protocol):
    def search(self, *, query: str, knowledge_point_ids: list[str], top_k: int,
               catalog: list[dict], timeout: float) -> dict: ...


class LearningGenerator(Protocol):
    def generate(self, *, job: dict, knowledge_point: dict, materials: list[dict], timeout: float) -> dict: ...


    def answer(self, *, job: dict, knowledge_point: dict, materials: list[dict], question: str,
               history: list[dict], timeout: float) -> dict: ...


class MockInterview(Protocol):
    def next_turn(self, *, job: dict, knowledge_points: list[dict], history: list[dict],
                  turn_index: int, max_turns: int, difficulty: str, timeout: float) -> dict: ...


class AnswerEvaluator(Protocol):
    def evaluate(self, *, job: dict, knowledge_points: list[dict], turns: list[dict], timeout: float) -> dict: ...
