"""在 Apple Silicon 主机上生成本机桌面包，依赖 pyinstaller==6.22.3。"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def icon():
    from PIL import Image, ImageDraw
    image = Image.new('RGBA', (1024, 1024))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((40, 40, 984, 984), radius=228, fill='#087963')
    draw.ellipse((577, 176, 787, 386), fill='#ffab60')
    draw.polygon([(114, 691), (363, 294), (554, 558), (689, 418), (913, 691)], fill='#a1e6c5')
    draw.polygon([(114, 691), (363, 294), (318, 487), (366, 459), (452, 558),
                  (691, 417), (584, 544), (543, 585), (694, 603), (913, 691)], fill='#ffffff')
    # 中间的小径与应用中的山脊使用相同的逆向折线。
    draw.polygon([(553, 615), (397, 678), (636, 742), (405, 864), (266, 864),
                  (518, 751), (334, 685)], fill='#ffffff')
    image.resize((256,256), Image.Resampling.LANCZOS).save(ROOT / 'resources/icon.png')
    folder = ROOT / 'build'
    folder.mkdir(exist_ok=True)
    image.save(folder / 'icon.icns')


def build():
    icon()
    data = ['resources/up.svg', 'resources/down.svg', 'resources/cases.json', 'resources/jobs.json', 'resources/interviews.json', 'resources/coach_learning.json', 'resources/course_topics.json', 'resources/train.json', 'resources/icon.png', 'xuntu/styles.qss', 'xuntu/wide.qss', 'xuntu/schema.sql', 'resources/course_graph.json', 'resources/exam']
    # 不捆绑管理员临时增加的课件或本机资料。
    for cid in ('python', 'sql', 'ml', 'http', 'data'):
        extension = 'pptx' if cid == 'http' else 'pdf'
        data.append(f'resources/courses/{cid}/{cid}.{extension}')
    args = ['--noconfirm', '--windowed', '--name', 'CourseMap', '--specpath', 'build',
            '--icon', str(ROOT / 'build/icon.icns'), '--osx-bundle-identifier', 'edu.coursemap.xuntu',
            '--exclude-module', 'pytest', '--exclude-module', 'tkinter']
    for path in data:
        args += ['--add-data', f'{ROOT/path}:{Path(path).parent}']
    subprocess.run([sys.executable, '-m', 'PyInstaller', *args, str(ROOT / 'main.py')], cwd=ROOT, check=True)


if __name__ == '__main__':
    build()
