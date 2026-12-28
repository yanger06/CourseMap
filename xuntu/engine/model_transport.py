"""本地传输适配器；复用同一教学任务、结构校验和引用核验，不下载模型。"""
from .provider import LocalModel


class LocalTransport:
    is_cloud = False

    def __init__(self, settings):
        self.client = LocalModel(settings)
        self.model = settings.model

    def send(self, body, timeout):
        if not self.client.ollama:
            return self.client._request('/v1/chat/completions', timeout, body)
        payload = {'model': self.model, 'messages': body['messages'], 'stream': False, 'format': 'json',
                   'options': {'temperature': body.get('temperature', 0.2), 'num_predict': body.get('max_tokens', 2400)}}
        response = self.client._request('/api/chat', timeout, payload)
        return {'choices': [{'message': response['message']}],
                'usage': {'prompt_tokens': response.get('prompt_eval_count', 0),
                          'completion_tokens': response.get('eval_count', 0)}}
