"""窗口共用的矢量山景。横幅留出左侧操作区，竖版取山脊中心，保留上方天空。"""
from functools import lru_cache
from random import Random

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath
from PySide6.QtSvg import QSvgRenderer


def _forest(seed, ground, height, color):
    # 对每一段坡面插值，使不同窗口尺寸下树根仍贴合坡面。
    trees = []
    rng = Random(seed)
    for (left, top), (right, bottom) in zip(ground, ground[1:]):
        x = left
        while x < right:
            y = top + (bottom - top) * (x - left) / (right - left)
            h = height * rng.uniform(.32, 1.14)
            trees.append(f'<path transform="translate({x:.1f} {y:.1f}) scale({h / 100:.2f})" '
                         'd="M0 -100L-13 -62 -8 -65 -18 -42 -10 -46 -23 -20 -14 -23 -28 -1 28 -1 14 -23 23 -20 10 -46 18 -42 8 -65 13 -62Z"/>')
            x += rng.uniform(.09, .38) * height
    return f'<g fill="{color}">' + ''.join(trees) + '</g>'


@lru_cache(maxsize=1)
def _ridge():
    sky = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 410" preserveAspectRatio="none">
    <defs>
     <linearGradient id="far" x2="0" y2="1"><stop stop-color="#87c6bc"/><stop offset="1" stop-color="#d5ecda"/></linearGradient>
     <linearGradient id="near" x2="0.15" y2="1"><stop stop-color="#8cd4a2"/><stop offset="1" stop-color="#379d80"/></linearGradient>
    </defs>
    <g fill="#fff" opacity=".87">
     <path d="M200 109q8-8 45-9c12-17 34-13 41-10 12-24 69-32 86 5q41 1 57 14z"/>
     <path d="M338 127q9-4 37-6l113 6zM677 71q15-9 52-11c19-25 44-17 51-10 24-29 64-29 82 21z"/>
     <path d="M130 159q29-2 45-8 32-13 56 2l67 6zM515 93q13-6 46-7l72 7z"/>
    </g>
    <path d="M404 52q9 0 14 7 2-9 14-12M442 35q6 0 10 5 1-6 10-8M454 68q6-1 10 4 3-6 10-7" fill="none" stroke="#428880" stroke-width="2.8" stroke-linecap="round"/>
    <path fill="#c2e3d7" d="M0 291L120 225 140 225 243 161 285 185 322 154 414 203 453 185 555 135 619 170 703 102 763 151 840 113V410H0Z"/>
    <path fill="url(#far)" d="M0 315L199 249 265 210 319 225 396 166 432 173 483 132 516 149 590 89 641 139 658 135 719 189 805 131 840 138V410H0Z"/>
    <path fill="#73b8b1" d="M590 89l49 48 19-2 66 56 46 67-99-24-85-81-46 32zM483 132l-8 30-59 44 81-24 19-33z"/>
    <path fill="#f6fbef" d="M440 167l43-35 33 17 74-60 51 50 17-4 37 33-47-18-11 8-34-26 3 15-21-21-17 22-17-2-33 22-20-12-10 3-8-11z"/>
    <path fill="#c4e5da" d="M590 89l51 50 17-4 37 33-47-18-11 8-34-26 3 15-21-21z"/>
    <path fill="#64b2a0" d="M60 346L194 281 242 276 372 212 395 211 453 176 486 199 519 195 650 253 755 180 840 156V410H60Z"/>
    <path fill="#4b9e94" d="M303 267l92-56 58-35-37 46 96-17 118 51-50 22zM533 260l162-73 61 15 84-73v154z"/>
    <path fill="#338b7f" d="M0 396Q180 330 285 279T500 264Q600 285 689 237T840 187V410H0Z"/>'''
    middle = _forest(1, [(310, 282), (394, 255), (467, 268)], 21, '#338b7f')
    middle += _forest(2, [(655, 267), (762, 219), (840, 196)], 32, '#338b7f')
    meadow = '''<path fill="#20776a" d="M452 351Q529 300 654 274T840 217V410H452Z"/>
    <path fill="#b9df9c" d="M0 401Q286 329 432 244C479 214 522 200 573 219Q640 246 796 268L840 410H0Z"/>
    <path fill="url(#near)" d="M0 412Q215 341 389 295T616 234L840 329V410Z"/>
    <path fill="#fff3cd" d="M520 212C661 240 400 253 558 271S765 310 614 344C555 357 507 372 485 410H353C372 366 432 346 578 321S660 301 542 282C396 255 638 240 520 212Z"/>
    <path fill="#115e58" d="M520 214h-4v-72h4z"/>
    <path fill="#f16a34" d="M520 141q13-7 31 1t31-1l-9 15 5 12q-12 6-32-1t-26 0z"/>
    <path fill="#ffb070" d="M520 141q12-6 25-1l-4 26q-12-4-21 1z"/>
    <g fill="#165e51"><path d="M301 299l-12 2 7-5 6 1zM408 285l-9 2-5-2 6-4 6 1zM695 335l26-2-10-7-9 1ZM631 258l16 2-5-5-8-1z"/></g>'''
    front = _forest(3, [(170, 366), (226, 337), (279, 337), (318, 351)], 65, '#227d69')
    front += _forest(4, [(715, 317), (789, 264), (840, 247)], 90, '#146859')
    front += '''<path fill="#146859" d="M514 410Q642 365 717 301T840 226V410Z"/>
    <path fill="#227d69" d="M0 404Q202 295 322 341L383 351Q326 371 300 410H0Z"/>'''
    front += _forest(5, [(240, 380), (298, 387)], 120, '#115a50')
    front += _forest(6, [(762, 367), (824, 318), (840, 303)], 137, '#0c514b')
    front += '''<path fill="#10594e" d="M0 395L64 370Q228 339 342 410H0Z"/>
    <path fill="#0c514b" d="M608 410Q667 389 728 372T840 289V410Z"/>
    <g fill="#f7d07d"><circle cx="340" cy="365" r="3"/><circle cx="314" cy="358" r="2"/><circle cx="335" cy="372" r="2"/><circle cx="695" cy="371" r="3"/><circle cx="714" cy="361" r="2"/><circle cx="720" cy="353" r="2"/><circle cx="670" cy="380" r="2"/></g></svg>'''
    return QSvgRenderer(QByteArray((sky + middle + meadow + front).encode()))


def paint_trail(widget, portrait):
    w, h = widget.width(), widget.height()
    with QPainter(widget) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        r = 0 if portrait else 16
        clip.addRoundedRect(QRectF(widget.rect()), r, r)
        p.setClipPath(clip)
        sky = QLinearGradient(0, 0, 0, h * .85)
        sky.setColorAt(0, QColor('#dcf3e9'))
        sky.setColorAt(1, QColor('#fff6d9'))
        p.fillRect(widget.rect(), sky)
        if portrait:
            width, height = w * 1.43, min(h * .65, max(0, h - 285), w * .84)
        else:
            width, height = min(w * .69, h * 3.2), h
        x, y = w - width, h - height
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#ff995a'))
        radius = min(width * .055, height * .119)
        p.drawEllipse(QPointF(x + width * .783, y + height * .225), radius, radius)
        _ridge().render(p, QRectF(x, y, width, height))
        if not portrait:
            fade = QLinearGradient(x, 0, x + width * .43, 0)
            fade.setColorAt(0, QColor('#e3f3ee'))
            fade.setColorAt(.27, QColor('#f0e3f3ee'))
            fade.setColorAt(1, QColor('#00e3f3ee'))
            p.fillRect(widget.rect(), fade)
