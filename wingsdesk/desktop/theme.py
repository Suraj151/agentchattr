"""Match Qt menus and the Linux window frame to the room's computed CSS colors."""
import re

from qtpy import QtCore, QtGui, QtWidgets

Qt = QtCore.Qt
READ_COLORS = """(() => {
    if (!document.body) return '';
    const css = getComputedStyle(document.body);
    return ['bg-header','bg','bg-input','text','border','accent'].map(key =>
        css.getPropertyValue('--' + key).trim()).join('|');
})()"""


def colors(value):
    if not isinstance(value, str) or len(value) > 160:
        return None
    result = value.split('|')
    if len(result) != 6:
        return None
    for i, color in enumerate(result):
        if re.fullmatch('#[a-fA-F0-9]{6}', color):
            continue
        rgb = re.fullmatch(r'rgb\((\d{1,3}),\s*(\d{1,3}),\s*(\d{1,3})\)', color)
        if not rgb or max(map(int, rgb.groups())) > 255:
            return None
        result[i] = '#' + bytes(map(int, rgb.groups())).hex()
    return result


class Theme(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, window, dialog):
        super().__init__(window)
        self.window, self.dialog = window, dialog
        self.bar = window.menuBar()
        self.current = None
        window.installEventFilter(self)
        self.page = window.webview.page()
        self.changed.connect(self.read)
        self.page.loadFinished.connect(self.read)
        if window.windowFlags() & Qt.WindowType.FramelessWindowHint:
            self.install_frame()
        self.apply('#14141f|#0f0f17|#1a1a2e|#b8b8c8|#2a2a3e|#7c3aed')
        self.read()

    @QtCore.Slot()
    def read(self):
        self.page.runJavaScript(READ_COLORS, 0, self.apply)

    def apply(self, value):
        c = colors(value)
        if not c or c == self.current:
            return
        self.current = c
        header, bg, field, text, border, accent = c
        hover = 'rgba(' + ','.join(str(v) for v in bytes.fromhex(accent[1:])) + ',50)'
        self.bar.setStyleSheet(f"""
            QMenuBar, QMenuBar QLabel, QMenuBar QToolButton {{ background:{header}; color:{text}; border:0; }}
            QMenuBar::item {{ padding:7px 10px; background:transparent; }}
            QMenuBar::item:selected, QMenu::item:selected, QMenuBar QToolButton:hover,
            QMenuBar QToolButton:focus {{ background:{hover}; color:{text}; }}
            QMenuBar QToolButton#closeWindow:hover {{ background:#bc3246; color:white; }}
            QMenu {{ background:{header}; color:{text}; border:1px solid {border}; padding:5px; }}
            QMenu::item {{ padding:7px 26px; }}
            QMenu::item:disabled {{ color:palette(mid); }}
            QMenu::separator {{ background:{border}; height:1px; margin:4px; }}
        """)
        self.dialog.setStyleSheet(f"""
            QDialog, QListWidget {{ background:{bg}; color:{text}; border:0; }}
            QLabel {{ color:{text}; }}
            QLineEdit {{ color:{text}; background:{field}; padding:9px; border:1px solid {accent}; border-radius:6px; }}
            QListWidget::item {{ padding:8px; border-radius:4px; }}
            QListWidget::item:selected {{ background:{hover}; color:{text}; }}
        """)
        # Apply to this window's child dialogs without changing the system
        # palette that drives the web view's Follow system preference.
        palette = self.window.palette()
        role = QtGui.QPalette.ColorRole
        for key, color in ((role.Window, header), (role.WindowText, text), (role.Text, text),
                           (role.Base, bg), (role.AlternateBase, header), (role.Button, field),
                           (role.ButtonText, text), (role.Highlight, accent), (role.ToolTipBase, field),
                           (role.ToolTipText, text), (role.PlaceholderText, text)):
            palette.setColor(key, QtGui.QColor(color))
        palette.setColor(role.HighlightedText, QtGui.QColor(
            '#101018' if QtGui.QColor(accent).lightness() > 155 else '#ffffff'))
        for key in (role.ButtonText, role.Text, role.WindowText):
            faded = QtGui.QColor(text)
            faded.setAlpha(130)
            palette.setColor(QtGui.QPalette.ColorGroup.Disabled, key, faded)
        self.window.setPalette(palette)
        for popup in self.window.findChildren(QtWidgets.QDialog):
            popup.setAttribute(Qt.WidgetAttribute.WA_WindowPropagation)

    def install_frame(self):
        self.caption = QtWidgets.QLabel(self.window.windowTitle(), self.bar)
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.window.windowTitleChanged.connect(self.caption.setText)
        controls = QtWidgets.QWidget(self.bar)
        layout = QtWidgets.QHBoxLayout(controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for title, symbol, action in [('Minimize', '−', self.window.showMinimized),
                                      ('Maximize', '□', self.toggle), ('Close', '×', self.window.close)]:
            button = QtWidgets.QToolButton(controls)
            button.setFixedSize(40, 32)
            button.setText(symbol)
            button.setAccessibleName(title)
            button.setToolTip(title)
            button.clicked.connect(action)
            layout.addWidget(button)
            if title == 'Maximize':
                self.max_button = button
            if title == 'Close':
                button.setObjectName('closeWindow')
        self.bar.setMinimumHeight(34)
        self.bar.setCornerWidget(controls)
        controls.show()
        self.caption.show()
        self.grips = {}
        edge, cursor = Qt.Edge, Qt.CursorShape
        for side, shape in (
            (edge.TopEdge, cursor.SizeVerCursor), (edge.BottomEdge, cursor.SizeVerCursor),
            (edge.LeftEdge, cursor.SizeHorCursor), (edge.RightEdge, cursor.SizeHorCursor),
            (edge.TopEdge | edge.LeftEdge, cursor.SizeFDiagCursor),
            (edge.BottomEdge | edge.RightEdge, cursor.SizeFDiagCursor),
            (edge.TopEdge | edge.RightEdge, cursor.SizeBDiagCursor),
            (edge.BottomEdge | edge.LeftEdge, cursor.SizeBDiagCursor),
        ):
            grip = QtWidgets.QWidget(self.window)
            grip.setCursor(shape)
            self.grips[grip] = side
            grip.installEventFilter(self)
        self.bar.installEventFilter(self)
        self.state()
        self.layout_frame()

    def toggle(self):
        if self.window.isMaximized():
            self.window.showNormal()
        else:
            self.window.showMaximized()

    def state(self):
        full = self.window.isMaximized() or self.window.isFullScreen()
        self.margin = 0 if full else 5
        self.window.setContentsMargins(*([self.margin] * 4))
        name = 'Restore' if full else 'Maximize'
        self.max_button.setToolTip(name)
        self.max_button.setAccessibleName(name)
        self.max_button.setText('❐' if full else '□')

        self.layout_frame()

    def layout_frame(self):
        space = max(self.bar.sizeHint().width() - 120, 125)
        self.caption.setGeometry(self.bar.rect().adjusted(space, 0, -space, 0))
        w, h = self.window.width(), self.window.height()
        e = Qt.Edge
        for grip, side in self.grips.items():
            vertical = side & (e.LeftEdge | e.RightEdge)
            horizontal = side & (e.TopEdge | e.BottomEdge)
            size = 9 if vertical and horizontal else self.margin
            grip.setGeometry(w - size if side & e.RightEdge else 0,
                             h - size if side & e.BottomEdge else 0,
                             size if vertical else w, size if horizontal else h)
            grip.setVisible(bool(self.margin))
            grip.raise_()

    def eventFilter(self, obj, event):
        kind = event.type()
        E = QtCore.QEvent.Type
        if kind == E.ChildPolished and isinstance(event.child(), QtWidgets.QDialog):
            event.child().setAttribute(Qt.WidgetAttribute.WA_WindowPropagation)
        if not hasattr(self, "grips"):
            return False
        if kind == E.Resize and obj in (self.window, self.bar):
            self.layout_frame()
        elif obj is self.window and kind == E.WindowStateChange:
            self.state()
        elif kind in (E.MouseButtonPress, E.MouseButtonDblClick) and event.button() == Qt.MouseButton.LeftButton:
            if obj in self.grips:
                return self.window.windowHandle().startSystemResize(self.grips[obj])
            if obj is self.bar and not self.bar.actionAt(event.position().toPoint()):
                if kind == E.MouseButtonDblClick:
                    self.toggle()
                    return True
                return self.window.windowHandle().startSystemMove()
        return False
