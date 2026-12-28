"""本机资料所有者显式授权的离线资料维护工具，不使用账号密码或 API。

读取事先核对的选课清单，将 PDF/PPTX 的正文和原件追加进 SQLite。
用户表、岗位、问答及面试记录不改写；写入前在线备份；不上传或公开课件。
这不是 GUI 登录接口，应用内管理员权限规则不变。
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from xuntu.auth_service import utc_now
from xuntu.engine.retrieval import _read_pages, clean_page_text, _PAGE


def import_library(plan_path, conversions_path, database, output, *, apply=False, owner_id=None, refresh_from=None):
    plan = json.loads(plan_path.read_text(encoding='utf-8-sig'))
    conversions = {r['source']: r for r in json.loads(conversions_path.read_text(encoding='utf-8-sig'))}
    previous = json.loads(refresh_from.read_text(encoding='utf-8-sig')) if refresh_from else {}
    expected = {(d['course_id'], d['file_name']): d['sha256'] for d in previous.get('documents', [])}
    report = {'started_utc': utc_now(), 'mode': 'local-owner-maintenance', 'database': str(database),
              'authorization': plan.get('authorization', '用户明确要求导入其本地课程资料，仅在本机学习使用；未授权公开发布或默认云端外发。'),
              'source_root': plan['root'], 'exclusion': plan['exclusion'], 'documents': [], 'skipped': plan['skipped'],
              'errors': [], 'applied': False}
    documents, courses = [], {}
    seen = set()
    for entry in plan['selected']:
        source = Path(entry['path'])
        parsed = source
        if entry['format'] == '.ppt':
            converted = conversions.get(str(source), {})
            if converted.get('status') != 'converted':
                report['errors'].append({'path': str(source), 'reason': '旧版 PPT 未成功转换'})
                continue
            parsed = Path(converted['pdf'])
        data = parsed.read_bytes()
        digest = sha256(data).hexdigest()
        if (entry['course_id'], digest) in seen:
            report['skipped'].append({**entry, 'reason': '同一课程内原件摘要重复'})
            continue
        seen.add((entry['course_id'], digest))
        sections, blank = [], []
        # 转换后的 PDF 使用原 PPT 的名称及物理幻灯片号，保留清楚的溯源。
        filename = source.with_suffix('.pdf').name if entry['format'] == '.ppt' else source.name
        if re.search(r'[/\\:\x00-\x1f]', filename):
            raise ValueError('不支持的来源文件名。')
        try:
            total = 0
            for number, raw in enumerate(_read_pages(parsed), 1):
                total = number
                text = clean_page_text(raw)
                if not text:
                    blank.append(number)
                    continue
                text = _PAGE.sub(r'> \g<0>', text)
                sections.append(f'## 来源：{filename} · 第 {number} 页\n\n{text}')
        except ValueError as exc:
            report['errors'].append({'path': str(source), 'reason': str(exc)})
            continue
        if not sections:
            report['errors'].append({'path': str(source), 'reason': '没有可提取文字，未运行 OCR'})
            continue
        item = {**entry, 'file_name': filename, 'sha256': digest, 'original_sha256': sha256(source.read_bytes()).hexdigest(),
                'physical_pages': total, 'indexed_pages': len(sections), 'empty_pages': blank,
                'converted_from_ppt': entry['format'] == '.ppt', 'stored_bytes': len(data)}
        if entry['format'] == '.ppt':
            item['hidden_slides_included'] = conversions[str(source)].get('hidden_slides_included', [])
            if total != conversions[str(source)]['slides']:
                raise ValueError('转换 PDF 页数与原始幻灯片数不符：' + str(source))
        report['documents'].append(item)
        documents.append((item, data))
        courses.setdefault(entry['course_id'], {'title': entry['course_title'], 'sections': []})['sections'].extend(sections)
        print(entry['course_title'], filename, f'{len(sections)}/{total} pages', flush=True)
    if report['errors']:
        raise ValueError('有资料无法解析，未写数据库：' + json.dumps(report['errors'], ensure_ascii=False))
    report['course_counts'] = dict(Counter(d['course_title'] for d in report['documents']))
    report['indexed_pages'] = sum(d['indexed_pages'] for d in report['documents'])
    report['physical_pages'] = sum(d['physical_pages'] for d in report['documents'])
    if apply:
        if not database.is_file():
            raise ValueError('目标数据库不存在，不自动创建账号或个人数据库。')
        backup_dir = database.parent / 'backups'
        backup_dir.mkdir(exist_ok=True)
        backup = backup_dir / ('before-course-library-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.sqlite3')
        if backup.exists():
            raise ValueError('备份文件名已存在，请稍后重试。')
        with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as original:
            with sqlite3.connect(backup) as copy:
                original.backup(copy)
        with sqlite3.connect(database, timeout=15) as conn:
            conn.execute('PRAGMA foreign_keys=ON')
            owners = [r[0] for r in conn.execute('SELECT id FROM users ORDER BY id')]
            if owner_id is None:
                if len(owners) != 1:
                    raise ValueError('数据库有多个账号，请显式提供资料归属 owner-id。')
                owner_id = owners[0]
            if owner_id not in owners:
                raise ValueError('资料归属账号不存在。')
            tables = ('users', 'jobs', 'learning_records', 'qa_messages', 'interviews', 'review_records')
            before = {t: conn.execute('SELECT count(*) FROM ' + t).fetchone()[0] for t in tables}
            conn.execute('BEGIN IMMEDIATE')
            refresh_names = {}
            for item, data in documents:
                key = item['course_id'], item['file_name']
                if key in expected and expected[key] != item['sha256']:
                    old = conn.execute('SELECT digest FROM document_sources WHERE course_id=? AND file_name=?', key).fetchone()
                    if not old or old[0] != expected[key]:
                        raise ValueError('来源已被其他操作修改，拒绝刷新。')
                    refresh_names.setdefault(item['course_id'], set()).add(item['file_name'])
            for cid, course in courses.items():
                row = conn.execute('SELECT content FROM courses WHERE id=?', (cid,)).fetchone()
                if row is None:
                    conn.execute('INSERT INTO courses VALUES (?,?,?,?,?,1)',
                        (cid, course['title'], course['title'], '用户授权导入的真实课堂资料', '\n\n'.join(course['sections'])))
                else:
                    existing = row[0]
                    if cid in refresh_names:
                        parts = _PAGE.split(existing)
                        kept = [parts[0]] if parts[0].strip() else []
                        for i in range(1, len(parts), 3):
                            if parts[i] not in refresh_names[cid]:
                                kept.append(f'## 来源：{parts[i]} · 第 {parts[i+1]} 页\n\n{parts[i+2].strip()}')
                        existing = '\n\n'.join(kept)
                    additions = []
                    for section in course['sections']:
                        marker = section.split('\n\n', 1)[0]
                        if marker not in existing:
                            additions.append(section)
                        elif section not in existing:
                            raise ValueError('已有同名同页的不同版本，停止覆盖：' + marker)
                    if additions:
                        conn.execute('UPDATE courses SET content=?,summary=? WHERE id=?',
                            ('\n\n'.join([existing, *additions]).strip(), '含用户授权导入的真实课堂资料，保留历史版本', cid))
            for item, data in documents:
                old = conn.execute('SELECT digest FROM document_sources WHERE course_id=? AND file_name=?',
                                   (item['course_id'], item['file_name'])).fetchone()
                refresh = old and old[0] != item['sha256']
                if refresh and expected.get((item['course_id'], item['file_name'])) != old[0]:
                    raise ValueError('已有同名原件摘要不同，拒绝覆盖。')
                note = report['authorization'] + ' 本次为本机所有者授权维护操作，不代表 GUI 管理员登录；来源：' + item['relative']
                if item['converted_from_ppt']:
                    note += '；原 PPT 由本机现有 PowerPoint 转为 PDF，包含隐藏页，物理页逐一对应原幻灯片。'
                if refresh:
                    conn.execute('UPDATE document_sources SET digest=?,original=?,authorization=? WHERE course_id=? AND file_name=?',
                                 (item['sha256'], data, note, item['course_id'], item['file_name']))
                    continue
                conn.execute('INSERT OR IGNORE INTO document_sources VALUES (?,?,?,?,?,?,?,?)',
                    (item['course_id'] + ':' + item['sha256'], item['course_id'], item['file_name'], item['sha256'],
                     data, note, owner_id, utc_now()))
            after = {t: conn.execute('SELECT count(*) FROM ' + t).fetchone()[0] for t in tables}
            if before != after:
                raise ValueError('用户业务记录数量发生意外变化，回滚。')
            report.update(applied=True, backup=str(backup), owner_id=owner_id,
                          user_record_counts_before=before, user_record_counts_after=after)
    report['finished_utc'] = utc_now()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'applied': report['applied'], 'documents': len(documents), 'courses': report['course_counts'],
                      'indexed_pages': report['indexed_pages'], 'report': str(output)}, ensure_ascii=False), flush=True)
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan', type=Path, required=True)
    p.add_argument('--conversions', type=Path, required=True)
    p.add_argument('--db', type=Path, default=ROOT / 'data/xuntu.sqlite3')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--apply', action='store_true', help='明确授权写入本机资料库；否则仅解析')
    p.add_argument('--owner-id', type=int)
    p.add_argument('--refresh-from', type=Path, help='仅允许刷新该次导入清单中摘要仍匹配的来源')
    args = p.parse_args()
    import_library(args.plan, args.conversions, args.db, args.output, apply=args.apply, owner_id=args.owner_id, refresh_from=args.refresh_from)
