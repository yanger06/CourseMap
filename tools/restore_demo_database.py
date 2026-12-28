"""校验并还原仓库内的完整演示数据库；已有数据库绝不覆盖。"""
import argparse
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def restore(output):
    """验证分卷和解压摘要、SQLite完整性后发布新文件，返回目标路径。"""
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('目标数据库已存在，未作任何修改。请用 --output 指定新的文件路径。')
    folder = ROOT / 'resources/demo_database'
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['format'] != 'coursemap-sqlite-gzip-parts-v1':
        raise ValueError('不支持的演示库格式。')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='coursemap_restore_', dir=output.parent) as temporary:
        archive = Path(temporary) / 'snapshot.gz'
        with archive.open('wb') as combined:
            for part in manifest['parts']:
                name = part['file']
                if Path(name).name != name or '/' in name or '\\' in name:
                    raise ValueError('分卷文件名无效。')
                source = folder / name
                with source.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                if source.stat().st_size != part['bytes'] or digest != part['sha256']:
                    raise ValueError('分卷缺失或校验失败：' + name)
                with source.open('rb') as stream:
                    shutil.copyfileobj(stream, combined)
        if archive.stat().st_size != manifest['compressed_bytes']:
            raise ValueError('压缩包长度不匹配。')
        database = Path(temporary) / 'snapshot.sqlite3'
        with gzip.open(archive, 'rb') as source, database.open('wb') as target:
            shutil.copyfileobj(source, target)
        with database.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if database.stat().st_size != manifest['database_bytes'] or digest != manifest['database_sha256']:
            raise ValueError('还原数据库摘要不匹配。')
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as conn:
            if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('数据库完整性检查未通过。')
        # 临时文件与目标在同一磁盘。创建链接具有排他性，防止覆盖现有数据库。
        os.link(database, output)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'data/xuntu.sqlite3')
    args = parser.parse_args()
    try:
        result = restore(args.output)
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        parser.exit(1, f'还原未完成：{exc}\n')
    print(f'演示数据库已还原：{result}')
    print('账号 test，密码 12345678。运行 python main.py 启动正式资料库。')
