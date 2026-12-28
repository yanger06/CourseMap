"""课程先修路线。图形和键盘列表共用同一选中节点。"""
from PySide6.QtCore import Qt, QSignalBlocker, QPointF
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QComboBox, QGraphicsScene, QGraphicsView,
                               QCheckBox, QListWidget, QStackedWidget, QSizePolicy)
from ..engine.knowledge_graph import course_map
from ..widgets import button, label


class CourseMap(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.selection = {}
        self.nodes = {}
        self.scale = .94
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.course = QComboBox()
        self.course.currentIndexChanged.connect(self.reload)
        self.weak = QCheckBox('仅薄弱')
        self.weak.toggled.connect(self.draw)
        self.list_mode = QCheckBox('列表')
        self.list_mode.toggled.connect(self.draw)
        bar.addWidget(self.course, 1)
        for w in (self.weak, self.list_mode, button('缩小', lambda: self.zoom(.85)), button('放大', lambda: self.zoom(1.18))):
            bar.addWidget(w)
        layout.addLayout(bar)
        self.warning = label('', 'feedback')
        layout.addWidget(self.warning)
        self.scene = QGraphicsScene(self)
        self.graph = QGraphicsView(self.scene)
        self.graph.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.graph.setMinimumHeight(260)
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.stack.setMinimumHeight(240)
        self.stack.addWidget(self.graph)
        self.listing = QListWidget()
        self.listing.currentRowChanged.connect(self.pick)
        self.stack.addWidget(self.listing)
        layout.addWidget(self.stack, 1)
        self.selector = QComboBox()
        self.selector.setAccessibleName('选择知识点')
        self.selector.currentIndexChanged.connect(self.pick)
        layout.addWidget(self.selector)
        self.info = label('')
        layout.addWidget(self.info)
        actions = QHBoxLayout()
        self.before = button('', self.follow)
        self.read = button('查看课件', self.open, True)
        self.practice = button('章节练习', self.exam)
        self.report = button('最近答卷', self.attempt)
        for w in (self.before, self.read, self.practice, self.report):
            actions.addWidget(w)
        layout.addLayout(actions)

    def reset(self):
        self.selection.clear()
        self.nodes.clear()
        self.current = None
        self.data = {}
        self.buttons = {}
        self.scale = .94
        self.scene.clear()
        self.course.clear()
        self.info.clear()
        self.listing.clear()
        self.selector.clear()
        self.weak.setChecked(False)
        self.list_mode.setChecked(False)

    def refresh(self, target):
        cid = target.get('course_id', self.course.currentData() or 'database')
        if target.get('node'):
            self.selection[cid] = target['node']
        with QSignalBlocker(self.course):
            self.course.clear()
            for c in self.page.service.list_study_courses():
                if self.course.findData(c['id']) < 0:
                    self.course.addItem(c['title'], c['id'])
            self.course.setCurrentIndex(max(0, self.course.findData(cid)))
        self.reload()

    def reload(self):
        if not self.course.currentData():
            return
        cid = self.course.currentData()
        self.data = course_map(self.page.service, cid)
        if cid != getattr(self, 'drawn_course', None):
            self.scale = .72 if len(self.data['nodes']) > 12 else .94
            self.drawn_course = cid
        self.nodes = {n['id']: n for n in self.data['nodes']}
        self.draw()

    def zoom(self, amount):
        self.scale = min(1.8, max(.45, self.scale * amount))
        self.graph.resetTransform()
        self.graph.scale(self.scale, self.scale)

    def draw(self):
        if not self.nodes:
            return
        self.scene.clear()
        self.buttons = {}
        visible = [n for n in self.nodes.values() if not self.weak.isChecked() or n['state'] == '薄弱']
        self.stack.setCurrentIndex(int(self.data['directory'] or self.list_mode.isChecked()))
        self.warning.setText(self.data['warning'] or ('暂无薄弱项。' if not visible else ''))
        self.positions = {}
        with QSignalBlocker(self.selector), QSignalBlocker(self.listing):
            self.selector.clear()
            self.listing.clear()
            for i, node in enumerate(visible):
                key = node['id']
                text = f"{node['title']} · {node['state']}"
                self.selector.addItem(text, key)
                self.listing.addItem(text)
                if self.stack.currentIndex():
                    continue
                depth = node['depth']
                siblings = [v for v in visible if v['depth'] == depth]
                x = depth * 188
                step = 74 if len(visible) > 12 else 90
                y = (siblings.index(node) - (len(siblings)-1)/2) * step
                self.positions[key] = (x, y)
                btn = button(node['title'] + '\n' + node['state'], lambda checked=False, j=i: self.pick(j))
                btn.setFixedSize(158, 62)
                proxy = self.scene.addWidget(btn)
                proxy.setPos(x, y)
                self.buttons[key] = btn
            for e in self.data['edges']:
                if e['from'] not in self.positions or e['to'] not in self.positions:
                    continue
                x, y = self.positions[e['from']]
                a, b = self.positions[e['to']]
                pen = QPen(QColor('#69988f'), 1.7)
                if e['type'] == 'related':
                    pen.setStyle(Qt.PenStyle.DashLine)
                    self.scene.addLine(x+79, y+31, a+79, b+31, pen).setZValue(-1)
                else:
                    if a - x > 188:
                        # 跨层边从最下方绕过中间节点，避免误读为中间节点的先修边。
                        below = max(v[1] for v in self.positions.values()) + 80
                        path = [(x+158, y+31), (x+171, below), (a-17, below), (a-10, b+31), (a-8, b+31)]
                        for start, stop in zip(path, path[1:]):
                            self.scene.addLine(*start, *stop, pen).setZValue(-1)
                    else:
                        self.scene.addLine(x+158, y+31, a-8, b+31, pen).setZValue(-1)
                    self.scene.addPolygon(QPolygonF([QPointF(a-9, b+27), QPointF(a, b+31), QPointF(a-9, b+35)]),
                                          pen, pen.brush())
            self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-8, -8, 8, 8))
            self.zoom(1)
        key = self.selection.get(self.course.currentData())
        self.pick(max(0, self.selector.findData(key)))

    def pick(self, index):
        if not self.nodes or index < 0:
            return
        with QSignalBlocker(self.selector), QSignalBlocker(self.listing):
            self.selector.setCurrentIndex(index)
            self.listing.setCurrentRow(index)
        key = self.selector.currentData()
        for w in (self.read, self.practice, self.before, self.report):
            w.hide()
        self.info.clear()
        if not key:
            return
        self.selection[self.course.currentData()] = key
        node = self.current = self.nodes[key]
        for k, btn in self.buttons.items():
            color = '#fff1db' if self.nodes[k]['state'] == '薄弱' else '#eef7f4'
            btn.setStyleSheet('background:' + color + ';color:#153e37;border-radius:10px;border:' +
                              ('2px solid #087963' if k == key else '1px solid #bfdad2'))
        if key in self.buttons:
            self.graph.ensureVisible(self.buttons[key].graphicsProxyWidget())
        parents = '、'.join(self.nodes[k]['title'] for k in node['parents']) or '无'
        ref = node['refs'][0] if node['refs'] else None
        detail = '暂无资料' if not ref else ref['grade'] + ' · ' + ref['title'] + (f" 第 {ref['page_number']} 页" if ref['page_number'] else '')
        action = ('先补 ' + self.nodes[node['next']]['title'] if node['next'] else '待补充资料' if not ref
                  else '查看课件' if not node['practice'] or node['state'] in ('未诊断', '薄弱')
                  else '换题复测' if node['state'] == '待复测' else '章节练习')
        self.info.setText(f"{node['title']}  /  {node['en']}   ·   先修：{parents}\n{detail}   ·   {node['evidence']}\n建议：{action}")
        self.read.setVisible(bool(ref))
        self.practice.setVisible(node['practice'])
        self.report.setVisible('attempt_id' in node)
        if node['next']:
            self.before.setText('先补前置')
            self.before.show()

    def follow(self):
        key = self.current['next']
        self.weak.setChecked(False)
        self.pick(self.selector.findData(key))

    def open(self):
        self.page.go('learning', {**self.current['refs'][0], 'mode': 'course', 'return_to': 'progress',
                                  'return_payload': {'course_id': self.course.currentData(), 'node': self.current['id']}})

    def exam(self):
        ref = self.current['refs'][0]
        target = dict(course_id=ref['course_id'], source_key=ref['source_key'])
        if self.current['id'] in ('db.functional_dependency', 'db.normalization'):
            target.update(single=True, page_number=ref['page_number'])
        self.page.go('exam', target)

    def attempt(self):
        self.page.go('exam', {'attempt_id': self.current['attempt_id']})
