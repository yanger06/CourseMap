"""本地配置。相对资源路径以配置文件目录为准，默认配置不依赖启动目录。"""
from dataclasses import asdict, dataclass
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
APP_DATA = ((Path(os.getenv('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'CourseMap')
            if sys.platform == 'win32' else Path.home() / 'Library/Application Support/CourseMap')
DEFAULT_CONFIG = APP_DATA / 'config.json' if getattr(sys, 'frozen', False) else ROOT / 'config.json'


@dataclass(frozen=True)
class Settings:
    provider: str = 'offline'
    model: str = 'qwen2.5:1.5b'
    timeout: int = 30
    temperature: float = 0.2
    top_k: int = 3
    course_root: str = 'resources/courses'
    training_file: str = 'resources/train.json'
    window_width: int = 1260
    window_height: int = 820
    cloud_base: str = 'https://api.deepseek.com'
    cloud_model: str = 'deepseek-flash'

    def __post_init__(self):
        if self.provider not in ('offline', 'ollama', 'local-api'):
            raise ValueError('provider 只能是 offline、ollama 或 local-api。')
        if not isinstance(self.model, str) or not re.fullmatch(r'[a-zA-Z0-9_./:-]{1,120}', self.model):
            raise ValueError('模型名格式不正确。')
        for attr, lower, upper in [('timeout', 1, 120), ('top_k', 1, 5),
                                   ('window_width', 960, 3000), ('window_height', 680, 2000)]:
            n = getattr(self, attr)
            if type(n) is not int or not lower <= n <= upper:
                raise ValueError(f'{attr} 必须是 {lower}～{upper} 的整数。')
        if type(self.temperature) not in (int, float) or not 0 <= self.temperature <= 1:
            raise ValueError('temperature 必须在 0 到 1 之间。')
        if not all(isinstance(x, str) and x.strip() for x in (self.course_root, self.training_file)):
            raise ValueError('课件目录与训练语料路径必须是非空字符串。')
        if not isinstance(self.cloud_base, str) or not isinstance(self.cloud_model, str):
            raise ValueError('云端接口地址和模型名必须是字符串。')


def load_config(path=DEFAULT_CONFIG):
    path = Path(path)
    if not path.exists() and path == DEFAULT_CONFIG:
        return Settings()
    try:
        return Settings(**json.loads(path.read_text(encoding='utf-8')))
    except (OSError, TypeError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else '文件不可读、格式或字段不正确'
        raise ValueError(f'配置 {path.name} 读取失败：{detail}。请检查 JSON 或使用 --reset-config。') from exc


def save_config(settings, path=DEFAULT_CONFIG):
    """写入临时文件后原子替换，避免中断留下半截 JSON。"""
    path = Path(path)
    temp = None
    try:
        path.parent.mkdir(exist_ok=True, parents=True)
        with NamedTemporaryFile(dir=path.parent, encoding='utf-8', mode='w', newline='\n', delete=False) as f:
            temp = Path(f.name)
            json.dump(asdict(settings), f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(temp, path)
    except OSError as exc:
        raise ValueError('配置无法保存，请检查目录权限和磁盘空间。') from exc
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def enable_logging(folder):
    """仅记录模块、操作、固定错误码及用时，不记录输入、回答、账号和原始异常。"""
    folder.mkdir(exist_ok=True, parents=True)
    log = logging.getLogger('xuntu')
    log.setLevel(logging.INFO)
    for old in list(log.handlers):
        old.close()
        log.removeHandler(old)
    handler = RotatingFileHandler(folder / 'coursemap.log', maxBytes=512_000, backupCount=2, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
    log.addHandler(handler)
    return handler
