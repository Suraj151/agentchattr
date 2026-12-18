"""Run with desktop Python and QT_QPA_PLATFORM=offscreen. Uses no live room."""
from pathlib import Path
import sys
import time

from qtpy import QtCore, QtWidgets
from PySide6.QtWebEngineWidgets import QWebEngineView

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wingsdesk.desktop.theme import Theme, colors


def main():
    app = QtWidgets.QApplication([])
    window = QtWidgets.QMainWindow()
    window.setWindowFlag(QtCore.Qt.WindowType.FramelessWindowHint)
    window.setWindowTitle('WingsDesk')
    window.webview = QWebEngineView(window)
    window.setCentralWidget(window.webview)
    window.resize(850, 420)
    for name in ['Workspace', 'View', 'Help']:
        window.menuBar().addMenu(name).addAction('Test')
    window.show()
    theme = Theme(window, QtWidgets.QDialog(window))
    css = ''.join((ROOT / 'static' / f'{name}.css').read_text() for name in ['style', 'desktop'])
    window.webview.setHtml(f'<html data-theme="solarized"><style>{css}</style><body>test</body></html>')

    def wait(check):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            app.processEvents()
            if check():
                return
            time.sleep(.01)
        raise AssertionError(theme.current)

    wait(lambda: theme.current[0] == '#00232c')
    assert not colors('red; border:0|a|b|c|d|e')
    assert theme.caption.isVisible() and theme.max_button.isVisible()
    assert all(grip.isVisible() for grip in theme.grips)
    for name, color in [('solarized', '#00232c'), ('light', '#ffffff'), ('midnight', '#0a0b12'),
                        ('dimmed', '#1c2128'), ('nord', '#292e39'), ('default', '#14141f')]:
        window.webview.page().runJavaScript(
            f"document.documentElement.dataset.theme='{name}';document.documentElement.dataset.accent='teal'")
        theme.changed.emit()
        wait(lambda: theme.current[0] == color and theme.current[-1] == '#0f766e')
        assert theme.bar.grab().toImage().pixelColor(300, 12).name() == color
    theme.max_button.click()
    wait(window.isMaximized)
    assert not any(grip.isVisible() for grip in theme.grips)
    theme.max_button.click()
    wait(lambda: not window.isMaximized())
    window.close()
    print('Six themes, accent, frame visibility and maximize/restore passed')


if __name__ == '__main__':
    main()
