"""导航用的轻量 SVG 图标；不依赖外部图片或系统图标主题。"""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtGui import QPainter

PATHS = {
    "back": '<path d="M20 12H4m7-7-7 7 7 7"/>',
    "home": '<path d="M3 10 12 3l9 7v10H3zM9 20v-7h6v7"/>',
    "map": '<path d="M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16m6-14v16"/>',
    "coach": '<circle cx="12" cy="12" r="9"/><path d="M16.5 7.5l-2.7 6.3-6.3 2.7 2.7-6.3z"/>',
    "dashboard": '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    "job": '<rect x="3" y="7" width="18" height="14" rx="3"/><path d="M8 7V4h8v3M3 12h18M10 12v3h4v-3"/>',
    "learning": '<path d="M12 5C8 2 4 3 2 4v15c4-2 7-1 10 1 3-2 6-3 10-1V4c-4-2-7-1-10 1zM12 5v15"/>',
    "interview": '<path d="M5 3h14a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3H9l-6 4v-5a3 3 0 0 1-1-2V6a3 3 0 0 1 3-3zM7 9h10M7 13h6"/>',
    "history": '<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7M12 7v6l4 2"/>',
    "admin": '<path d="M12 2l9 4v6c0 6-9 10-9 10S3 18 3 12V6zM8 12l3 3 5-6"/>',
}


PATHS.update({
    'settings': '<circle cx="12" cy="12" r="3"/><path d="M10 2h4l1 3 2 .9 3-.4 2 3.6-2.4 2v2l2.4 2-2 3.5-3-.5-2 1-1 3h-4l-1-3-2-1-3 .5-2-3.5 2.4-2v-2L2 9l2-3.5 3 .4L9 5z"/>',
    'calendar': '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4m8-4v4M8 14h1m3 0h1m3 0h.3M8 17h1m3 0h1"/>',
    'time': '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    'play': '<path d="M6 4v16l14-8z"/>',
    'check': '<path d="M4 12l5 5L20 6"/>',
    'arrow': '<path d="M4 12h16m-7-7 7 7-7 7"/>',
    'chevron': '<path d="M9 6l6 6-6 6"/>',
    'edit': '<path d="M4 16 16 4c2-2 6 2 4 4L8 20l-5 1zM14 6l4 4M13 20h8"/>',
    'search': '<circle cx="10.5" cy="10.5" r="7.5"/><path d="M16 16l5 5"/>',
    'switch': '<path d="M4 8h16l-4-4M20 16H4l4 4"/>',
    'more': '<path d="M5 12h.1M12 12h.1M19 12h.1" stroke-width="3"/>',
    'trash': '<path d="M3 6h18M9 6V3h6v3m4 0-1 15H6L5 6m5 4v7m4-7v7"/>',
    'spark': '<path d="M10 3c1 7 2 8 8 9-6 1-7 2-8 9-1-7-2-8-8-9 6-1 7-2 8-9zM19 2v6m-3-3h6"/>',
    'logout': '<path d="M10 4H4v16h6M9 12h12l-5-5m5 5-5 5"/>',
    'flag': '<path d="M5 21V4m0 0c6-4 8 4 15 0v10c-6 4-9-4-15 0"/>',
    'user': '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2c0-6 16-6 16 0v2"/>',
    'lock': '<rect x="4" y="10" width="16" height="11" rx="3"/><path d="M7 10V7a5 5 0 0 1 10 0v3M12 14v3"/>',
})
PATHS.update(compass=PATHS['coach'], book=PATHS['learning'])
PATHS['progress'] = '<path d="M4 20V4M4 20h17M7 15l4-5 4 2 5-7"/><circle cx="11" cy="10" r="1"/><circle cx="15" cy="12" r="1"/>'


def _pixmap(name, color):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(QByteArray(svg.encode())).render(painter)
    pixmap.setDevicePixelRatio(2)
    return pixmap


def glyph(name, color='#087963'):
    return QIcon(_pixmap(name, color))


def navigation_icon(name):
    icon = QIcon()
    for state, color in ((QIcon.State.Off, '#607670'), (QIcon.State.On, '#087963')):
        pixmap = _pixmap(name, color)
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active):
            icon.addPixmap(pixmap, mode, state)
    return icon
