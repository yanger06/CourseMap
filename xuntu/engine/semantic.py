"""可选的本地 Alibaba-NLP/gte-multilingual-base 中文/多语句向量。

只支持下列权重和 tokenizer.json。按该模型的 NewModel 结构用 NumPy 做
单条无 padding 的前向计算，不导入模型仓库的 Python、不联网、不训练。
只在显式启用时需要 tokenizers、safetensors；模型文件不随应用分发。
"""
from functools import lru_cache
from hashlib import file_digest
from pathlib import Path

import numpy as np
from scipy.special import ndtr, softmax


FILES = {
    'model.safetensors': 'f5a35a10faa54da7717870af1517c9b41e9bd8e3880bc5a8e9363d4c3c63e9b0',
    'tokenizer.json': 'f59925fcb90c92b894cb93e51bb9b4a6105c5c249fe54ce1c704420ac39b81af',
}


class LocalGTE:
    def __init__(self, folder):
        from safetensors import safe_open
        from tokenizers import Tokenizer

        root = Path(folder)
        for name, expected in FILES.items():
            with (root / name).open('rb') as stream:
                if file_digest(stream, 'sha256').hexdigest() != expected:
                    raise ValueError(f'不支持该版本的 GTE 文件：{name}')
        self.tokenizer = Tokenizer.from_file(str(root / 'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=512)
        with safe_open(root / 'model.safetensors', framework='np') as f:
            # 大词表保持半精度，查到的行才提升到 float32。
            self.words = f.get_tensor('new.embeddings.word_embeddings.weight')
            self.params = {k[4:]: f.get_tensor(k).astype(np.float32) for k in f.keys()
                           if k.startswith('new.') and 'word_embeddings' not in k}
        # 12 个 64 维注意力头，NTK 缩放因子 8，RoPE 基数 20000。
        inv = (20000 * 8) ** (-np.arange(32, dtype=np.float32) / 32) / (8 ** (1 / 32))
        angles = np.outer(np.arange(512, dtype=np.float32), inv)
        self.cos, self.sin = np.cos(angles), np.sin(angles)
        # 缓存按实际页文本而非文件、页号或 ID；不留存用户问题。
        self.document = lru_cache(maxsize=128)(self.encode)

    def encode(self, text):
        params = self.params
        ids = self.tokenizer.encode(text).ids
        n = len(ids)
        cos, sin = self.cos[:n], self.sin[:n]

        def rotate(x):
            a, b = np.split(x, 2, axis=-1)
            return np.concatenate((a * cos - b * sin, b * cos + a * sin), axis=-1)

        def norm(x, key):
            centered = x - x.mean(axis=-1, keepdims=True)
            rms = np.sqrt((centered ** 2).mean(axis=-1, keepdims=True) + 1e-12)
            return centered / rms * params[key + '.weight'] + params[key + '.bias']

        def linear(x, key):
            return x @ params[key + '.weight'].T + params.get(key + '.bias', 0)

        x = self.words[ids].astype(np.float32) + params['embeddings.token_type_embeddings.weight']
        x = norm(x, 'embeddings.LayerNorm')
        for i in range(12):
            layer = f'encoder.layer.{i}.'
            qkv = linear(x, layer + 'attention.qkv_proj')
            q, k, v = qkv.reshape(n, 3, 12, 64).transpose(1, 2, 0, 3)
            weights = softmax((rotate(q) @ rotate(k).transpose(0, 2, 1)) / 8, axis=-1)
            hidden = (weights @ v).transpose(1, 0, 2).reshape(n, 768)
            x = norm(x + linear(hidden, layer + 'attention.o_proj'), layer + 'attn_ln')
            up, gate = np.split(linear(x, layer + 'mlp.up_gate_proj'), 2, axis=-1)
            x = norm(x + linear(up * gate * ndtr(gate), layer + 'mlp.down_proj'), layer + 'mlp_ln')
        return x[0] / np.linalg.norm(x[0])  # CLS，768 维单位向量

    def similarities(self, query, documents, check_time):
        question = self.encode(query)
        scores = []
        for text in documents:
            check_time()
            scores.append(float(question @ self.document(text)))
        return scores
