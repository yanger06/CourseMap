"""用已经下载的 llama.cpp 和指定 GGUF 启动一次临时演示。退出时只停止自己创建的服务。"""
import argparse
from hashlib import file_digest
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from xuntu.config import Settings
from xuntu.engine.provider import LocalModel

MODEL = 'qwen2.5:0.5b'
DIGEST = 'c5396e06af294bd101b30dce59131a76d2b773e76950acc870eda801d3ab0515'


def demo(folder, app=None, check_gui=False):
    """校验权重、端口和模型清单，然后用同一个本机服务运行源码或 Mac App。"""
    folder = folder.resolve()
    binary, weights = folder / 'llama-b13642/llama-server', folder / 'q05.gguf'
    if not binary.is_file() or not weights.is_file():
        raise ValueError('缺少 llama-b13642/llama-server 或 q05.gguf，参见使用手册第 4 节。')
    with weights.open('rb') as f:
        if file_digest(f, 'sha256').hexdigest() != DIGEST:
            raise ValueError('权重摘要不符，请重新核对来源。')
    model = LocalModel(Settings(provider='local-api', model=MODEL))
    with socket.socket() as probe:
        try:
            probe.bind(('127.0.0.1', model.port))
        except OSError as exc:
            raise ValueError('本机 8080 端口不可用。请关闭占用它的服务，或改用离线演示。') from exc
    cmd = [binary, '-m', weights, '--host', '127.0.0.1', '--port', str(model.port), '-a', MODEL,
           '-c', '4096', '-np', '1', '--no-webui', '--offline', '--seed', '7']
    print('正在加载本机模型。请在演示结束后关闭应用窗口，服务会随之停止。', flush=True)
    server = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = monotonic() + 45
        while monotonic() < deadline:
            if server.poll() is not None:
                raise ValueError('llama-server 启动失败，请检查可执行文件、架构和可用内存。')
            try:
                model.check()
                break
            except ValueError:
                sleep(0.25)
        else:
            raise ValueError('模型加载超时，可改用离线演示。')
        program = [app.resolve() / 'Contents/MacOS/CourseMap'] if app else [sys.executable, ROOT / 'main.py']
        action = '--check-gui' if check_gui else '--demo'
        return subprocess.call([*program, '--provider', 'local-api', '--model', MODEL, action])
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='包含权重和 llama-b13642/ 的可信目录')
    parser.add_argument('--app', type=Path, help='改用本机 CourseMap.app 启动')
    parser.add_argument('--check-gui', action='store_true', help='验证窗口后自动退出')
    args = parser.parse_args()
    try:
        sys.exit(demo(args.folder, args.app, args.check_gui))
    except (ValueError, OSError) as exc:
        parser.exit(1, f'演示未启动：{exc}\n')
