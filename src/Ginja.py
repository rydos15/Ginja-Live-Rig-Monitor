# Dashboard upgrade based on the uploaded, confirmed-working Ginja baseline.
import sys
import time
import os
import shutil
import math
import json
import logging
import re
import uuid
import queue
import threading
import tempfile
from concurrent.futures import ThreadPoolExecutor
import mido
import sounddevice as sd
import psutil

# Frozen GUI builds have no guaranteed stdout. Use a private, per-probe
# result file for the isolated helper; retain the source diagnostic switch.
if "--audio-discovery-file" in sys.argv or "--audio-discovery" in sys.argv:
    payload = json.dumps({
        "devices": list(sd.query_devices()),
        "hosts": list(sd.query_hostapis())
    })
    if "--audio-discovery-file" in sys.argv:
        index = sys.argv.index("--audio-discovery-file")
        if index + 1 >= len(sys.argv):
            sys.exit(2)
        with open(sys.argv[index + 1], "w", encoding="utf-8") as result:
            result.write(payload)
    else:
        print(payload, flush=True)
    sys.exit(0)


try:
    import obsws_python as obs
    OBSWS_AVAILABLE = True
except ImportError:
    OBSWS_AVAILABLE = False
# Expected OBS reconnect errors are surfaced in the dashboard tooltip.
obs_logger = logging.getLogger("obsws_python")
obs_logger.addHandler(logging.NullHandler())
obs_logger.propagate = False
from collections import deque
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QScrollArea, QGraphicsView, QGraphicsScene, QDial, QSlider, QGridLayout, QSizePolicy, QSizeGrip, QDialog, QTabWidget, QFormLayout, QLineEdit, QSpinBox, QCheckBox, QComboBox, QSplitter, QListWidget, QTableWidget, QHeaderView, QPlainTextEdit, QSystemTrayIcon, QMenu, QFileDialog, QTableWidgetItem, QMessageBox, QToolTip
)
from PyQt6.QtCore import QTimer, Qt, QRectF, QDateTime, QMimeData, QSize, QSettings, QProcess, QPointF, QByteArray, QEvent, QStandardPaths, QUrl
from ginja_gamepad import XboxMonitor, XboxDiagnostics, BluetoothGlyph, LivePadPanel, blended_controller_pixmap, SOURCE_NAMES, BUTTONS
from ginja_peripherals import PeripheralMonitor, PeripheralDiagnostics, InputLivePanel, DeviceListPanel, Snapshot, device_battery
from ginja_windows_controls import NativeMonitor, WifiPanel, MixerDrawer, WifiStatusChip
from ginja_weather import WeatherMonitor, WeatherPage, WeatherStatusChip, paint_forecast
from PyQt6.QtGui import QFontMetrics, QPixmap, QPainter, QPen, QColor, QFont, QDrag, QPolygonF, QTransform, QRegion, QPainterPath, QIcon, QAction, QDesktopServices, QLinearGradient, QCursor
# ============================================================
# GINJA CONFIGURATION
# ============================================================
# OBS 28+ has OBS WebSocket built in.
# These values can later move into Ginja Settings.
OBS_HOST = "localhost"
OBS_PORT = 4455
OBS_PASSWORD = ""
settings = QSettings("Ginja", "LiveRigMonitor")
preferences = {'dial_size': 22, 'fixed_scheme_version': 1, 'overlay_size': 69, 'tray_enabled': False, 'startup_enabled': False, 'performance_alerts': False, 'alert_threshold': 95, 'system_metrics': ['CPU','RAM','GPU','VRAM','FPS'], 'system_dials': True, 'system_in_mode': True, 'individual_system_metrics': [], 'popouts_on_top': True, 'dashboard_opacity': 100, 'opacity': 100, 'background': 92, 'text_scale': 100, 'overlay_text_scale': 100, 'dashboard_selected': ['audio','controller','ableton','obs','gaming','events','discord'], 'locked': False, 'selected': ['audio', 'controller', 'ableton', 'obs', 'gaming', 'events', 'discord']}
try:
    preferences.update(json.loads(settings.value('appearance', '{}')))
except (ValueError, TypeError):
    pass
try:
    saved_appearance = json.loads(settings.value('appearance', '{}') or '{}')
    if not isinstance(saved_appearance, dict):
        saved_appearance = {}
except (ValueError, TypeError):
    saved_appearance = {}
if not saved_appearance.get('fixed_scheme_version'):
    preferences['dial_size'] = min(34, round(preferences['dial_size'] * 1.2)) if 'dial_size' in saved_appearance else 22
    preferences['fixed_scheme_version'] = 1
    settings.setValue('appearance', json.dumps(preferences))
if not preferences.get('events_monitor_version'):
    if 'events' not in preferences['selected']:
        preferences['selected'].append('events')
    preferences['events_monitor_version']=1
    settings.setValue('appearance',json.dumps(preferences))
if not preferences.get('technology_suite_version'):
    if 'gaming' not in preferences['selected']:
        preferences['selected'].append('gaming')
    preferences['technology_suite_version']=1
    settings.setValue('appearance',json.dumps(preferences))
# Add the new module without changing the user's saved layout order.
if not preferences.get('xbox_support_version'):
    for key in ('dashboard_selected','selected'):
        if isinstance(preferences.get(key),list) and 'xbox' not in preferences[key]:
            preferences[key].append('xbox')
    preferences['xbox_support_version']=1
if not preferences.get('peripherals_support_version'):
    for key in ('dashboard_selected','selected'):
        if isinstance(preferences.get(key),list):
            for new_key in ('input_devices','bluetooth'):
                if new_key not in preferences[key]:preferences[key].append(new_key)
    preferences['peripherals_support_version']=1
OBS_HOST = settings.value('obs/host', OBS_HOST)
OBS_PORT = int(settings.value('obs/port', OBS_PORT))
def is_morningstar_port(name):
    # Windows drivers may expose "MC6 Pro" without the manufacturer prefix.
    return bool(re.search(r'\bmc6(?:\b|pro)', name, re.IGNORECASE))


def asset_path(name):
    if not name:
        return ''
    root = os.path.dirname(os.path.abspath(__file__))
    packaged = os.path.join(root, 'assets', name)
    # PyInstaller puts data inside _internal/assets; source uses src/assets.
    return packaged if os.path.isfile(packaged) else os.path.join(root, name)

# ============================================================
# COLORS
# ============================================================
BG = "#000000"
CARD = "#000000"
CARD_DARK = "#000000"
BLUE = "#00A8FF"
ORANGE = "#FF6500"
RED = "#E84A4A"
PURPLE = "#B47CFF"
GREEN = "#00E676"
YELLOW = "#FFD166"
WHITE = "#F4F7FA"
MUTED = "#8295A3"
DIM = "#526572"
BORDER = "#303438"
# ============================================================
# APP
# ============================================================
app = QApplication(sys.argv)
app.setApplicationVersion("2.0.0")
app.setStyleSheet(f"""
    QWidget {{
        background-color: {BG};
        color: {WHITE};
        font-family: "Segoe UI";
    }}
""")
# ============================================================
# BASIC HELPERS
# ============================================================
def make_label(text="", size=11, color=WHITE, bold=False):
    size += 1
    size = max(8, size)
    label = QLabel(text)
    label.setMinimumWidth(0)
    label.setWordWrap(True)
    weight = "700" if bold else "400"
    label.setStyleSheet(f"""
        QLabel {{
            color: {color};
            font-size: {size}px;
            font-weight: {weight};
            background: transparent;
            border: none;
        }}
    """)
    return label
def set_label_style(label, color, size=9):
    size = max(9, size + 1)
    style = f"""
        QLabel {{
            color: {color};
            font-size: {size}px;
            font-weight: 700;
            background: transparent;
            border: none;
        }}
    """
    # Avoid repolishing unchanged status/readout styles on each poll.
    if label.styleSheet() != style:
        label.setStyleSheet(style)
    if label.property('baseStyle') != style:
        label.setProperty('baseStyle', style)
def format_rate(rate):
    if not rate:
        return "--"
    return f"{rate / 1000:.1f} kHz"
def milliseconds(seconds):
    if not seconds:
        return "--"
    return f"{seconds * 1000:.1f} ms"
def format_memory(bytes_used):
    if not bytes_used:
        return "--"
    gb = bytes_used / (1024 ** 3)
    if gb >= 1:
        return f"{gb:.2f} GB"
    mb = bytes_used / (1024 ** 2)
    return f"{mb:.0f} MB"
def format_uptime(start_time):
    if not start_time:
        return "--"
    seconds = max(
        0,
        int(time.time() - start_time)
    )
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    return f"{hours:02}:{minutes:02}:{secs:02}"
def clean_host_name(name):
    if not name:
        return "--"
    return name.replace("Windows ", "")
class ReadoutLabel(QLabel):
    """Keep a single-line value readable at small widths; tooltip retains full text."""
    def __init__(self, text=""):
        super().__init__(text)
        self.setMinimumWidth(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(text)

    def setText(self, text):
        super().setText(str(text))
        self.setToolTip(self.property("connectionError") or str(text))
        if hasattr(self, 'dial'):
            self.dial.update()

    def minimumSizeHint(self):
        return QSize(22, 16)

    def sizeHint(self):
        return QSize(41, 16)

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.text() in ('✓', '✕', '●', '○'):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            cx, cy = self.width() - 10, self.height() / 2
            painter.setPen(QPen(QColor(GREEN if self.text() == '✓' else RED if self.text() in ('✕', '●') else MUTED), 2))
            if self.text() == '✓':
                painter.drawLine(QPointF(cx - 5, cy), QPointF(cx - 1, cy + 4))
                painter.drawLine(QPointF(cx - 1, cy + 4), QPointF(cx + 6, cy - 5))
            elif self.text() == '✕':
                painter.drawLine(QPointF(cx - 4, cy - 4), QPointF(cx + 4, cy + 4))
                painter.drawLine(QPointF(cx + 4, cy - 4), QPointF(cx - 4, cy + 4))
            else:
                painter.setBrush(QColor(RED) if self.text() == '●' else Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(cx, cy), 4, 4)
            return
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        text = QFontMetrics(self.font()).elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, text)


load_states = {}
RAM_CAPACITY_MB = psutil.virtual_memory().total / 1024**2


def utilization_color(value, key):
    metric = key.lower().split('/')[-1]
    return PURPLE if metric in ('vram','gpu_vram') else ORANGE if metric in ('ram', 'memory') else GREEN if metric in ('gpu', 'gpu_usage') else BLUE


def metric_color(title):
    title = title.upper()
    return PURPLE if title == 'VRAM' else ORANGE if title in ('RAM', 'MEMORY') else GREEN if title == 'GPU' else BLUE


SYSTEM_METRIC_NAMES = ('CPU', 'RAM', 'GPU', 'VRAM', 'FPS')
POPOUT_SCALE_MIN, POPOUT_SCALE_MAX = 45, 225
POPOUT_SCALE_PRESETS = (50, 75, 100, 125, 150, 175, 200, 225)
# Logical content widths are independent of the shared percentage, so
# multi-value fields and longer application telemetry are not squeezed.
POPOUT_CARD_WIDTHS = {'audio': 380, 'controller': 420, 'ableton': 470,
                      'obs': 430, 'gaming': 430, 'xbox': 470, 'input_devices':470, 'bluetooth':470, 'events': 430, 'discord': 470}
POPOUT_GROUPS = {
    'studio': ('audio', 'controller', 'ableton', 'obs'),
    'activity': ('gaming', 'xbox', 'input_devices', 'bluetooth', 'events', 'discord'),
}
# Basic is a system-only dashboard. Visibility never stops background monitoring.
BASIC_DASHBOARD_IDS = frozenset()
# Start every session in the smaller monitoring view. The advanced
# selection remains saved, and no listeners or integrations are stopped.
dashboard_advanced = False


def style_popout_slider(slider):
    slider.setStyleSheet('QSlider::groove:horizontal { height: 6px; background: #283845; border-radius: 3px; } QSlider::sub-page:horizontal { background: #00A8FF; border-radius: 3px; } QSlider::handle:horizontal { background: #DCE8F0; border: 1px solid #00A8FF; width: 14px; margin: -5px 0; border-radius: 7px; }')


def popout_control_metrics(scale, split=False):
    """Return margin, close hit width, split hit width, and action rail width."""
    scale = max(.01, float(scale))
    margin = max(2, min(4, round(2.5 * scale)))
    close_hit = max(12, min(19, round(17 * scale)))
    split_hit = 0  # Split now lives in the dashboard command console.
    rail = close_hit + margin * 2 + (split_hit + margin if split else 0)
    return margin, close_hit, split_hit, rail


def fitted_popout_geometry(width, height, body_width, body_height, split=False,
                           padding_x=0, padding_y=0):
    """Use one scale for all visible content while reserving accessible hit targets."""
    body_width, body_height = max(1, body_width), max(1, body_height)
    available_width = max(1, width - padding_x)
    available_height = max(1, height - padding_y)
    low, high = 0., min(available_width / body_width, available_height / body_height)
    # The rail width is monotonic but has integer rounding and a minimum hit
    # area. Solve for the largest scale that can fit the whole reading and rail.
    for _ in range(15):
        middle = (low + high) / 2
        rail = popout_control_metrics(middle, split)[3]
        if body_width * middle + rail <= available_width + .001:
            low = middle
        else:
            high = middle
    scale = max(.01, low)
    return scale, popout_control_metrics(scale, split)


class PopoutActionButton(QPushButton):
    """Native, reliable button input; light proportional glyphs without oversized boxes."""
    def __init__(self, text, parent, close=False):
        super().__init__(text, parent)
        self.is_close_action = close
        self.visual_scale = 1.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.set_visual_scale(1.0)

    def set_visual_scale(self, scale):
        scale = max(.01, float(scale))
        previous = self.visual_scale
        self.visual_scale = scale
        _, close_hit, split_hit, _ = popout_control_metrics(scale, not self.is_close_action)
        target_width = close_hit if self.is_close_action else split_hit
        target_height = close_hit
        if self.width() != target_width or self.height() != target_height:
            self.setFixedSize(target_width, target_height)
        if abs(previous - scale) > .0001:
            self.update()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = self.visual_scale
        hot = self.underMouse() or self.isDown()
        focused = self.hasFocus()
        cx, cy = self.width() / 2, self.height() / 2
        radius = max(2., 3.5 * scale)
        if hot or focused or not self.is_close_action:
            fill = '#44202A' if self.is_close_action and hot else '#172734' if hot else '#101A22'
            edge = '#FF8591' if self.is_close_action and hot else BLUE if hot or focused else '#405665'
            painter.setBrush(QColor(fill))
            painter.setPen(QPen(QColor(edge), max(.75, scale)))
            painter.drawRoundedRect(QRectF(.75, .75, self.width()-1.5, self.height()-1.5), radius, radius)
        if self.is_close_action:
            # Scale the visible X itself, not just its enclosing control.
            half = min((self.width()-4)/2, (self.height()-4)/2, max(2.4, min(4.7, 4.2 * scale)))
            pen = QPen(QColor('#FF9AA4' if hot else '#D1DEE9'), max(.8, min(1.5, 1.25 * scale)))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(cx-half, cy-half), QPointF(cx+half, cy+half))
            painter.drawLine(QPointF(cx-half, cy+half), QPointF(cx+half, cy-half))
        else:
            font = QFont('Segoe UI')
            font.setPixelSize(max(7, round(11 * scale)))
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(QColor(BLUE if hot else WHITE))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


def make_popout_close(parent, callback, label):
    button = PopoutActionButton('×', parent, close=True)
    button.setAccessibleName('Close ' + label)
    button.setToolTip('Close ' + label + ' (remove from selected popouts)')
    button.clicked.connect(callback)
    return button


def position_popout_actions(panel, scale, split_button=None):
    """Place native controls and the resize grip; keep the visual scale consistent."""
    margin, close_hit, split_hit, rail = popout_control_metrics(scale, split_button is not None)
    panel.close_button.set_visual_scale(scale)
    x = panel.width() - margin - close_hit
    panel.close_button.move(x, margin)
    if split_button is not None:
        split_button.set_visual_scale(scale)
        split_button.move(x - margin - split_hit, margin)
        split_button.raise_()
    grip_size = max(9, min(15, round(11 * scale)))
    if panel.grip.width() != grip_size or panel.grip.height() != grip_size:
        panel.grip.setFixedSize(grip_size, grip_size)
    panel.grip.move(panel.width() - grip_size - margin, panel.height() - grip_size - margin)
    panel.close_button.raise_()
    panel.grip.raise_()
    return rail


def system_popout_items():
    items = []
    if 'system_overlay' in globals():
        items.append(('system', system_overlay))
    items.extend(globals().get('system_metric_popouts', {}).items())
    return items


def visible_system_popouts_update():
    for _, panel in system_popout_items():
        if panel.isVisible():
            panel.update()


def all_popout_items():
    items = system_popout_items()
    if 'dashboard_grid' in globals():
        items += [(section.section_id, section.popout) for section in dashboard_grid.sections]
    if 'popup' in globals():
        items.append(('midi-fallback', popup))
    if 'clock_overlay' in globals():
        items.append(('clock',clock_overlay))
    if 'weather_overlay' in globals():
        items.append(('weather',weather_overlay))
    return items


def floating_dashboard_items():
    return [('panel/' + section.key, section.floating) for section in globals().get('main_dashboard_sections',{}).values()
            if section.detached and section.floating is not None and section.floating.isVisible()]


def set_popouts_on_top(enabled):
    enabled = bool(enabled)
    preferences['popouts_on_top'] = enabled
    settings.setValue('appearance', json.dumps(preferences))
    for _, panel in all_popout_items() + floating_dashboard_items():
        flag = Qt.WindowType.WindowStaysOnTopHint
        if bool(panel.windowFlags() & flag) == enabled:
            continue
        geometry, visible = panel.geometry(), panel.isVisible()
        panel.setWindowFlag(flag, enabled)
        panel.setGeometry(geometry)
        if visible:
            panel.show()


def set_popout_lock(enabled):
    preferences['locked'] = bool(enabled)
    settings.setValue('appearance', json.dumps(preferences))
    if 'settings_window' in globals():
        check = settings_window.locked
        previous = check.blockSignals(True)
        check.setChecked(bool(enabled))
        check.blockSignals(previous)
    if 'workspace_window' in globals():
        check = workspace_window.lock_check
        previous = check.blockSignals(True)
        check.setChecked(bool(enabled))
        check.blockSignals(previous)
    for _, panel in all_popout_items():
        if panel.isVisible():
            panel.apply_options()
    if 'refresh_popout_dock_state' in globals():
        refresh_popout_dock_state()


def set_values_only(enabled):
    enabled = bool(enabled)
    if preferences['system_dials'] == (not enabled):
        return
    # Preserve independently resized windows rather than resetting their size.
    visible = [(key, panel, panel.current_scale()) for key, panel in system_popout_items()
               if panel.isVisible()]
    if 'settings_window' in globals():
        settings_window.scale_animator.cancel(persist=False)
    preferences['system_dials'] = not enabled
    settings.setValue('appearance', json.dumps(preferences))
    for check, checked in ((getattr(globals().get('settings_window'), 'system_dials', None), not enabled),
                           (getattr(globals().get('workspace_window'), 'values_only_check', None), enabled),
                           (globals().get('values_only_button'), enabled)):
        if check is not None:
            previous = check.blockSignals(True)
            check.setChecked(checked)
            check.blockSignals(previous)
    for key, panel, scale in visible:
        panel.apply_options(False)
        panel.resize(panel.size_for_scale(scale))
        clamp_overlay_to_screen(panel)
        remember_overlay_geometry(panel, key)
    if 'refresh_popout_dock_state' in globals():
        refresh_popout_dock_state()


def remember_overlay_geometry(panel, key):
    settings.setValue('overlay/' + key, panel.saveGeometry().toHex().data().decode())
    settings.setValue('overlay-layout-version/' + key, 3 if key == 'midi-fallback' else 5)
    settings.setValue('overlay-scale/' + key, int(getattr(panel, 'applied_overlay_scale', preferences['overlay_size'])))
    if key == 'system' or key.startswith('metric/'):
        settings.setValue('overlay-system-dials/' + key, int(preferences['system_dials']))


def saved_overlay_matches_scale(key):
    return (str(settings.value('overlay-scale/' + key, '')) == str(preferences['overlay_size'])
            and str(settings.value('overlay-layout-version/' + key, '')) == ('3' if key == 'midi-fallback' else '5')
            and (not (key == 'system' or key.startswith('metric/'))
                 or str(settings.value('overlay-system-dials/' + key, '')) == str(int(preferences['system_dials']))))


def clamp_overlay_to_screen(panel):
    screen = QApplication.screenAt(panel.frameGeometry().center()) or window.screen() or app.primaryScreen()
    if screen is None:
        return
    bounds = screen.availableGeometry()
    width, height = min(panel.width(), bounds.width()), min(panel.height(), bounds.height())
    if (panel.width(), panel.height()) != (width, height):
        if hasattr(panel, 'size_for_scale'):
            # Respect content proportions when fitting an oversized window to a screen.
            low, high = .01, panel.current_scale()
            for _ in range(16):
                middle = (low + high) / 2
                size = panel.size_for_scale(middle)
                if size.width() <= bounds.width() and size.height() <= bounds.height():
                    low = middle
                else:
                    high = middle
            panel.resize(panel.size_for_scale(low))
        else:
            panel.resize(width, height)
    x = max(bounds.left(), min(panel.x(), bounds.right() - panel.width() + 1))
    y = max(bounds.top(), min(panel.y(), bounds.bottom() - panel.height() + 1))
    if (panel.x(), panel.y()) != (x, y):
        panel.move(x, y)


def requested_popout_size(panel, factor):
    size = panel.size_for_scale(factor) if hasattr(panel, 'size_for_scale') else QSize(round(300*factor), round(135*factor))
    return QSize(max(panel.minimumWidth(), size.width()), max(panel.minimumHeight(), size.height()))


def fitting_popout_scale(panel, factor, bounds):
    size = requested_popout_size(panel, factor)
    if size.width() <= bounds.width() and size.height() <= bounds.height():
        return factor
    low, high = .01, factor
    for _ in range(12):
        mid = (low + high) / 2
        size = requested_popout_size(panel, mid)
        if size.width() <= bounds.width() and size.height() <= bounds.height():
            low = mid
        else:
            high = mid
    return low


def popout_screen_plan(panels, bounds, percent, avoid_dashboard=False):
    gap = 6
    left, top = bounds.left()+gap, bounds.top()+gap
    right, bottom = bounds.right()-gap, bounds.bottom()-gap
    occupied = []
    if avoid_dashboard and window.isVisible() and bounds.intersects(window.frameGeometry()):
        occupied.append(window.frameGeometry())
    if avoid_dashboard:
        occupied.extend(panel.frameGeometry() for _,panel in floating_dashboard_items() if bounds.intersects(panel.frameGeometry()))
    plan = []
    # Greedy upper-left packing, with the dashboard treated as an obstacle.
    # This can use the strip above it and the open desktop to its right.
    for key, panel in panels:
        size = requested_popout_size(panel, percent/100)
        w,h = size.width(),size.height()
        if w>right-left+1 or h>bottom-top+1:
            return None
        xs={left,right-w+1}
        ys={top,bottom-h+1}
        for rect in occupied:
            xs.update((rect.right()+gap+1,rect.left()-gap-w))
            ys.update((rect.bottom()+gap+1,rect.top()-gap-h))
        target=None
        for y in sorted(ys):
            for x in sorted(xs):
                if x<left or y<top or x+w-1>right or y+h-1>bottom:
                    continue
                rect=QRectF(x,y,w,h)
                padded=rect.adjusted(-gap+1,-gap+1,gap-1,gap-1)
                if not any(padded.intersects(QRectF(other)) for other in occupied):
                    target=(x,y)
                    break
            if target is not None:
                break
        if target is None:
            return None
        x,y=target
        occupied.append(QRectF(x,y,w,h).toRect())
        plan.append((key,panel,x,y,w,h))
    return plan



def directional_popout_plan(panels,bounds,direction='top',sizes=None,avoid_dashboard=True):
    gap=6
    left,top=bounds.left()+gap,bounds.top()+gap
    right,bottom=bounds.right()-gap,bounds.bottom()-gap
    occupied=[]
    if avoid_dashboard and window.isVisible() and bounds.intersects(window.frameGeometry()):
        occupied.append(window.frameGeometry())
    if avoid_dashboard:
        occupied.extend(panel.frameGeometry() for _,panel in floating_dashboard_items() if bounds.intersects(panel.frameGeometry()))
    plan=[]
    for key,panel in panels:
        size=sizes[key] if sizes is not None else panel.size()
        w,h=size.width(),size.height()
        if w>right-left+1 or h>bottom-top+1:return None
        xs={left,right-w+1};ys={top,bottom-h+1}
        for rect in occupied:
            xs.update((rect.right()+gap+1,rect.left()-gap-w))
            ys.update((rect.bottom()+gap+1,rect.top()-gap-h))
        # Prioritize the requested edge first, then wrap into rows or columns.
        candidates=[(x,y) for x in xs for y in ys if left<=x<=right-w+1 and top<=y<=bottom-h+1]
        order={'top':lambda xy:(xy[1],xy[0]),'bottom':lambda xy:(-xy[1],xy[0]),
               'left':lambda xy:(xy[0],xy[1]),'right':lambda xy:(-xy[0],xy[1])}
        target=None
        for x,y in sorted(candidates,key=order.get(direction,order['top'])):
            rect=QRectF(x,y,w,h)
            padded=rect.adjusted(-gap+1,-gap+1,gap-1,gap-1)
            if not any(padded.intersects(QRectF(other)) for other in occupied):
                target=(x,y);break
        if target is None:return None
        x,y=target;occupied.append(QRectF(x,y,w,h).toRect());plan.append((key,panel,x,y,w,h))
    return plan

def align_popouts_edge(direction):
    panels=[(key,panel) for key,panel in all_popout_items() if panel.isVisible()]
    if not panels:
        QToolTip.showText(QCursor.pos(),'Open popouts first, then choose an edge.');return
    screen=window.screen() or app.primaryScreen()
    if screen is None:return
    bounds=screen.availableGeometry()
    settings_window.scale_animator.cancel()
    original={key:panel.size() for key,panel in panels}
    scales={key:panel.current_scale() if hasattr(panel,'current_scale') else min(panel.width()/300,panel.height()/135) for key,panel in panels}
    plan=directional_popout_plan(panels,bounds,direction,original,True)
    if plan is None:plan=directional_popout_plan(panels,bounds,direction,original,False)
    shrunk=False
    if plan is None:
        # Reduce the individual scales together only if full-size packing fails.
        def sizes_for(ratio):
            return {key:requested_popout_size(panel,max(min(.45,scales[key]),scales[key]*ratio)) for key,panel in panels}
        for avoid in (True,False):
            trial=directional_popout_plan(panels,bounds,direction,sizes_for(.01),avoid)
            if trial is None:continue
            lo,hi=.01,1.
            for _ in range(12):
                mid=(lo+hi)/2
                candidate=directional_popout_plan(panels,bounds,direction,sizes_for(mid),avoid)
                if candidate is None:hi=mid
                else:lo=mid;trial=candidate
            plan=trial;shrunk=True;break
    if plan is None:
        QToolTip.showText(QCursor.pos(),'Not enough space; close some monitors or reduce their size.');return
    for key,panel,x,y,w,h in plan:
        panel.setGeometry(x,y,w,h)
        remember_overlay_geometry(panel,key);panel.raise_()
    message=f'Aligned {len(plan)} popouts to {direction.title()}'+(' · reduced sizes to fit' if shrunk else ' · sizes preserved')
    QToolTip.showText(QCursor.pos(),message)
    if 'journal' in globals():journal.record('Info','Overlays',message)

def fit_popouts_to_screen():
    panels = [(key,panel) for key,panel in all_popout_items() if panel.isVisible()]
    if not panels:
        QToolTip.showText(QCursor.pos(), 'Open a popout first, then use Align.')
        return
    screen = window.screen() or app.primaryScreen()
    if screen is None:
        return
    bounds = screen.availableGeometry()
    maximum = max(POPOUT_SCALE_MIN, min(POPOUT_SCALE_MAX, int(preferences['overlay_size'])))
    for avoid in (True,False):
        # Test the requested size first, then find a fitting size with a
        # bounded search rather than repacking every percent on the GUI thread.
        if popout_screen_plan(panels,bounds,maximum,avoid_dashboard=avoid) is not None:
            best=maximum
        elif popout_screen_plan(panels,bounds,POPOUT_SCALE_MIN,avoid_dashboard=avoid) is not None:
            low,high=POPOUT_SCALE_MIN,maximum
            while low+1<high:
                mid=(low+high)//2
                if popout_screen_plan(panels,bounds,mid,avoid_dashboard=avoid) is not None:
                    low=mid
                else:
                    high=mid
            best=low
        else:
            continue
        settings_window.preview_overlay_size(best,force_resize=True,fit_screen='reserved' if avoid else 'whole')
        if not avoid:
            QToolTip.showText(QCursor.pos(), 'Limited room: aligning across the entire display.')
        return
    QToolTip.showText(QCursor.pos(), 'These popouts cannot all fit at 45%. Close a few monitors and try again.')


class PopoutScaleAnimator:
    # One frame clock for all visible popouts, with smooth retargeting and
    # a single settings write at rest instead of one per mouse movement.
    def __init__(self, parent):
        self.timer = QTimer(parent)
        self.timer.setInterval(20)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.states = {}
        self.target = int(preferences['overlay_size'])
        self.fit_screen = False
        self.last_tick = self.last_request = time.monotonic()

    def request(self, percent, fit_screen=False):
        self.target = int(percent)
        self.fit_screen = fit_screen
        self.last_request = time.monotonic()
        if not self.timer.isActive():
            self.last_tick = self.last_request
            self.states.clear()
            self.timer.start()

    def cancel(self, persist=True):
        self.timer.stop()
        self.states.clear()
        self.fit_screen = False
        if persist:
            settings.setValue('appearance', json.dumps(preferences))

    def tick(self):
        now = time.monotonic()
        dt = max(.008, min(.08, now-self.last_tick))
        self.last_tick = now
        # Exponential easing follows a moving dial target without restarting
        # a separate animation on each slider event.
        blend = 1 - math.exp(-dt/.052)
        panels = [(key,panel) for key,panel in all_popout_items() if panel.isVisible()]
        live = {key for key,_ in panels}
        self.states = {key:state for key,state in self.states.items() if key in live}
        settled = True
        for key,panel in panels:
            grip = getattr(panel,'grip',None)
            if getattr(grip,'_resize_origin',None) is not None:
                # Never compete with that window's own corner grip.
                self.states.pop(key,None)
                self.fit_screen = False
                continue
            geometry = panel.geometry()
            screen = panel.screen() or window.screen() or app.primaryScreen()
            if screen is None:
                continue
            bounds = screen.availableGeometry()
            state = self.states.get(key)
            if state is None or state['panel'] is not panel or state['last'] != geometry:
                scale = panel.current_scale() if hasattr(panel,'current_scale') else min(panel.width()/300,panel.height()/135)
                state = {'panel':panel,'scale':scale,'anchor':geometry.topLeft(),'last':geometry,
                         'target_key':None,'target_scale':None}
                self.states[key] = state
            # Cache the screen-constrained target; avoid binary search on frames.
            target_key = (self.target,bounds.width(),bounds.height(),
                          getattr(panel,'_content_size',None),panel.minimumWidth(),panel.minimumHeight())
            if state['target_key'] != target_key:
                state['target_key'] = target_key
                state['target_scale'] = fitting_popout_scale(panel,self.target/100,bounds)
            target = state['target_scale']
            current = state['scale']
            done = abs(target-current) < .004
            factor = target if done else current+(target-current)*blend
            state['scale'] = factor
            size = requested_popout_size(panel,factor)
            w,h = min(size.width(),bounds.width()),min(size.height(),bounds.height())
            anchor = state['anchor']
            x = max(bounds.left(), min(anchor.x(),bounds.right()-w+1))
            y = max(bounds.top(), min(anchor.y(),bounds.bottom()-h+1))
            if (geometry.x(),geometry.y(),geometry.width(),geometry.height()) != (x,y,w,h):
                panel.setGeometry(x,y,w,h)
            state['last'] = panel.geometry()
            if done:
                panel.applied_overlay_scale = self.target
            else:
                settled = False
        if settled and now-self.last_request >= .12:
            if self.fit_screen and panels:
                screen = window.screen() or app.primaryScreen()
                plan = popout_screen_plan(panels,screen.availableGeometry(),self.target,avoid_dashboard=self.fit_screen != 'whole') if screen else None
                if plan is not None:
                    for key,panel,x,y,w,h in plan:
                        panel.setGeometry(x,y,w,h)
                        panel.applied_overlay_scale = self.target
                        panel.raise_()
                    if 'journal' in globals():
                        journal.record('Info','Overlays',f'Aligned {len(plan)} popouts at {self.target}%')
                else:
                    QToolTip.showText(QCursor.pos(),'Layout changed; use Align again.')
            for key,panel in panels:
                remember_overlay_geometry(panel,key)
            self.cancel()


def begin_overlay_move(panel):
    # Use the real top-level window, not the scaled proxy widget.
    handle = panel.windowHandle()
    if handle is not None and handle.startSystemMove():
        return None
    return QCursor.pos() - panel.frameGeometry().topLeft()


class CornerGrip(QSizeGrip):
    """A visible resize target on black/translucent monitor windows."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(14, 14)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.setToolTip('Drag this corner to resize')

    def mousePressEvent(self, event):
        self._native_resize = False
        panel = self.window()
        if (event.button() == Qt.MouseButton.LeftButton
                and panel.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)):
            handle = panel.windowHandle()
            if handle is not None and handle.startSystemResize(Qt.Edge.RightEdge | Qt.Edge.BottomEdge):
                self._native_resize = True
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if getattr(self, '_native_resize', False):
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, '_native_resize', False):
            self._native_resize = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QPen(QColor(BLUE), 1.3))
        for offset in (3, 7, 11):
            painter.drawLine(QPointF(13 - offset, 13), QPointF(13, 13 - offset))


def natural_popout_size(scale, body_width, body_height, split=False, padding_x=0, padding_y=0):
    margin, close_hit, _, rail = popout_control_metrics(scale, split)
    grip = max(9, min(15, round(11 * scale)))
    # Reserve the top close button and corner grip even at the smallest scale.
    height = max(math.ceil(body_height * scale) + padding_y,
                 margin * 2 + close_hit + grip + 2)
    return QSize(math.ceil(body_width * scale) + padding_x + rail, height)


class ProportionalGrip(CornerGrip):
    # Resize the actual window and its readings together, not a freeform frame.
    def __init__(self, parent):
        super().__init__(parent)
        self.setToolTip('Drag to scale this popout independently')
        self._resize_origin = None

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or preferences['locked']:
            return
        panel = self.window()
        self._resize_origin = event.globalPosition().toPoint()
        self._resize_axis = None
        self._start_scale = panel.current_scale()
        self._start_size = panel.size_for_scale(self._start_scale)
        self.grabMouse()
        event.accept()

    def mouseMoveEvent(self, event):
        if self._resize_origin is None:
            return
        delta = event.globalPosition().toPoint() - self._resize_origin
        dx = delta.x() / max(1, self._start_size.width())
        dy = delta.y() / max(1, self._start_size.height())
        # Lock the intended drag axis after the first few pixels. Switching
        # axes in the middle of a drag makes wide, shallow bars jump in size.
        if self._resize_axis is None:
            if abs(delta.x()) + abs(delta.y()) < 4:
                return
            self._resize_axis = 'x' if abs(delta.x()) >= abs(delta.y()) else 'y'
        change = dx if self._resize_axis == 'x' else dy
        scale = max(POPOUT_SCALE_MIN / 100, min(POPOUT_SCALE_MAX / 100, self._start_scale * (1 + change)))
        panel = self.window()
        screen = panel.screen()
        if screen is not None:
            bounds = screen.availableGeometry()
            # Keep the right/bottom edge on-screen during the drag.
            room_w = max(panel.minimumWidth(), bounds.right() - panel.x() + 1)
            room_h = max(panel.minimumHeight(), bounds.bottom() - panel.y() + 1)
            target = panel.size_for_scale(scale)
            if target.width() > room_w or target.height() > room_h:
                low, high = .01, scale
                for _ in range(12):
                    mid = (low + high) / 2
                    size = panel.size_for_scale(mid)
                    if size.width() <= room_w and size.height() <= room_h:
                        low = mid
                    else:
                        high = mid
                scale = low
        panel.resize(panel.size_for_scale(scale))
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._resize_origin is not None:
            self._resize_origin = None
            self.releaseMouse()
            panel = self.window()
            key = panel.window_key if hasattr(panel, 'window_key') else panel.section.section_id
            remember_overlay_geometry(panel, key)
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(BLUE), max(1., self.width() / 11)))
        end = self.width() - 2
        for ratio in (.25, .5, .75):
            offset = end * ratio
            painter.drawLine(QPointF(end-offset,end), QPointF(end,end-offset))


class ReadoutDial(QWidget):
    """Tiny gauge tied to the displayed number; text/status values have an empty ring."""
    def __init__(self, label, title, accent):
        super().__init__()
        self.label, self.title, self.accent = label, title, accent
        self.apply_size()
        if title.upper() not in ('CPU', 'RAM', 'MEMORY', 'GPU', 'VRAM'):
            self.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def apply_size(self):
        size = round((preferences['dial_size'] + (8 if getattr(self, 'system_spec', False) else 0)) * getattr(self,'size_factor',1))
        self.setFixedSize(size, size)
        self.update()

    def reading(self):
        text = self.label.text().strip()
        if self.label.property('dial_percent') is not None:
            return float(self.label.property('dial_percent')), True
        numbers = re.findall(r'[-+]?\d+(?:\.\d+)?', text)
        if not numbers:
            return None, False
        value = float(numbers[0])
        title = self.label.property('dial_title') or self.title
        if '%' in text:
            return value, True
        if '/' in text and len(numbers) >= 2 and float(numbers[1]) > 0:
            return value / float(numbers[1]) * 100, True
        if title in ('CC', 'VALUE'):
            return value / 127 * 100, False
        if title in ('CHANNEL', 'CH'):
            return value / 16 * 100, False
        if title in ('RAM', 'MEMORY') and ('MB' in text or 'GB' in text):
            return value * (1024 if 'GB' in text else 1) / RAM_CAPACITY_MB * 100, True
        if title in ('RATE', 'DEFAULT RATE'):
            return value * (1000 if 'kHz' in text else 1) / 192000 * 100, False
        if title in ('LATENCY', 'LOW LATENCY', 'LAT'):
            return value / 50 * 100, False
        if title in ('OUTPUTS', 'OUT'):
            return value / 32 * 100, False
        if 'TEMP' in title:
            return value, False
        return None, False

    def paintEvent(self, event):
        value, load = self.reading()
        key = self.label.property('dial_key') or f'readout/{id(self.label)}'
        color = metric_color(self.title) if load else self.accent
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        pen = QPen(QColor('#303438'), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, 225 * 16, -270 * 16)
        if value is not None:
            pen.setColor(QColor(color))
            painter.setPen(pen)
            painter.drawArc(rect, 225 * 16, -round(270 * 16 * max(0, min(100, value)) / 100))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color if value is not None else MUTED))
        painter.drawEllipse(QPointF(self.width()/2, self.height()/2), 1.2, 1.2)


class SoftwareBadge(QWidget):
    """Render supplied app artwork as a compact dashboard-only badge."""
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.pixmap = QPixmap(asset_path(name + '.png'))
        self.setFixedSize(32, 32)
        self.setToolTip(name)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        if name == 'Ableton' and not self.pixmap.isNull():
            bounds = QRegion(self.pixmap.mask()).boundingRect()
            # Use the recognizable bar symbol from the supplied full wordmark.
            bounds.setWidth(round(bounds.width() * .32))
            self.pixmap = self.pixmap.copy(bounds)
            tinted = QPixmap(self.pixmap.size())
            tinted.fill(Qt.GlobalColor.transparent)
            painter = QPainter(tinted)
            painter.drawPixmap(0, 0, self.pixmap)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(tinted.rect(), QColor(WHITE))
            painter.end()
            self.pixmap = tinted

    def paintEvent(self, event):
        if self.pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.name == 'OBS':
            # Use the monochrome mark from the new navy OBS reference.
            painter.setClipRegion(QRegion(4, 4, 24, 24, QRegion.RegionType.Ellipse))
            painter.drawPixmap(QRectF(4, 4, 24, 24), self.pixmap, QRectF(398, 76, 284, 284))
        else:
            image = self.pixmap.scaled(QSize(28, 20), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap((self.width()-image.width())//2, (self.height()-image.height())//2, image)


def apply_dial_sizes():
    main_roots=[content]+[section.body for section in globals().get('main_dashboard_sections',{}).values() if section.detached]
    for root in main_roots + [section.popout.compact_card for section in dashboard_sections if hasattr(section.popout, 'compact_card')]:
        for dial in root.findChildren(ReadoutDial):
            dial.apply_size()
            readout_box = dial.parentWidget()
            if readout_box.property('gpuHeroReadout'):
                readout_box.setFixedHeight(max(44, dial.height() + 6, readout_box.minimumSizeHint().height()))
            else:
                readout_box.setFixedHeight(max(24, dial.height() + 4) if not dial.isHidden() else 24)
    for _, panel in system_popout_items():
        if panel.isVisible():
            panel.apply_options(True)
    dashboard_surface.refresh()


def telemetry_box(title, value="--", accent=BLUE):
    frame = QFrame()
    frame.setObjectName("readoutCell")
    frame.setStyleSheet(f"QFrame#readoutCell {{ background: rgba(0, 0, 0, 180); border: none; border-bottom: 1px solid {BORDER}; border-radius: 0; }}")
    frame.setFixedHeight(max(24, preferences['dial_size'] + 4))
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(4, 1, 4, 1)
    layout.setSpacing(3)
    short_title = {"DEFAULT RATE": "RATE", "LOW LATENCY": "LAT", "LATENCY": "LAT", "OUTPUTS": "OUT", "CHANNEL": "CH", "CURRENT SCENE": "SCENE",
                   "OBS LINK": "LINK", "LIVE BRIDGE": "BRIDGE", "MEMORY": "RAM"}.get(title, title)
    title_label = make_label(short_title, 8, MUTED, True)
    title_label.setWordWrap(False)
    value_label = ReadoutLabel(value)
    set_label_style(value_label, metric_color(title) if title.upper() in ('CPU', 'RAM', 'MEMORY', 'GPU', 'VRAM') else accent, 11)
    layout.addWidget(title_label)
    value_label.setProperty('dial_title', title)
    value_label.setProperty('dial_key', f'readout/{id(value_label)}')
    value_label.dial = ReadoutDial(value_label, title, accent)
    layout.addWidget(value_label.dial)
    layout.addWidget(value_label, 1)
    value_label.setToolTip('Numeric dial: MIDI CC/value 0–127, channel 1–16, rate reference 192 kHz, latency reference 50 ms, outputs reference 32. Load percentages use actual readings; text-only fields have no filled arc.')
    return frame, value_label

# ============================================================
# AUDIO INTERFACE DISCOVERY
# ============================================================

class ArcGauge(QWidget):
    """Reusable, antialiased 270-degree load gauge; thresholds are percentages."""
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.title = title
        self.value = None
        self.detail = "Sampling…"
        self.setMinimumSize(71, 112)
        self.setMaximumWidth(153)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title + " usage")

    def set_value(self, value, detail=""):
        self.value = None if value is None else max(0.0, min(100.0, float(value)))
        self.detail = detail
        self.setAccessibleDescription(
            "Unavailable" if self.value is None else f"{self.value:.1f} percent {detail}")
        self.update()

    def sizeHint(self):
        return QSize(95, 112)

    def paintEvent(self, event):
        painter = QPainter(self)
        gauge_scale = min(self.width() / 112, 0.85)
        painter.translate((self.width() - 112 * gauge_scale) / 2, 0)
        painter.scale(gauge_scale, gauge_scale)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(10, 10, 92, 92)
        pen = QPen(QColor(BORDER), 8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, 225 * 16, -270 * 16)
        color = utilization_color(self.value, 'system/' + self.title.lower())
        if self.value is not None and self.value > 0:
            pen.setColor(QColor(color))
            painter.setPen(pen)
            painter.drawArc(rect, 225 * 16, -round(270 * 16 * self.value / 100))
        painter.setPen(QColor(WHITE))
        painter.setFont(QFont("Segoe UI", 21, QFont.Weight.Bold))
        painter.drawText(QRectF(0, 35, 112, 32), Qt.AlignmentFlag.AlignCenter,
                         "—" if self.value is None else f"{self.value:.0f}%")
        painter.setPen(QColor(color))
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        painter.drawText(QRectF(0, 69, 112, 22), Qt.AlignmentFlag.AlignCenter, self.title)
        painter.setPen(QColor(MUTED))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(QRectF(0, 108, 112, 22), Qt.AlignmentFlag.AlignCenter, self.detail)



def title_case(text):
    acronyms={'midi':'MIDI','obs':'OBS','cpu':'CPU','ram':'RAM','gpu':'GPU','vram':'VRAM','cc':'CC','usb':'USB','mc6':'MC6','daw':'DAW','fps':'FPS','id':'ID','etw':'ETW','ipc':'IPC'}
    return re.sub(r'\b\w+\b',lambda match:acronyms.get(match.group().lower(),match.group().capitalize()),text)


class EventLine(QLabel):
    def __init__(self):
        super().__init__('')
        self.setFixedHeight(18)
        self.setMinimumWidth(0)
        self.setWordWrap(False)
        # Long exceptions and device names must not dictate scene width.
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
    def sizeHint(self):
        return QSize(180,18)
    def minimumSizeHint(self):
        return QSize(0,18)
    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,QFontMetrics(self.font()).elidedText(self.text(),Qt.TextElideMode.ElideRight,self.width()))


def open_xbox_diagnostics():
    if 'xbox_page' not in globals():
        return
    features.show()
    features.raise_()
    features.tabs.setCurrentWidget(xbox_page)
    # Make the diagnostics readable without forcing a size on other tabs.
    screen=features.screen() or window.screen()
    if screen is not None:
        bounds=screen.availableGeometry()
        features.resize(min(max(features.width(),865),bounds.width()-30),min(max(features.height(),730),bounds.height()-50))
    xbox_page.refresh_ports()


def open_xbox_routing():
    routing_window.show()
    routing_window.raise_()


def create_xbox_rule(slot, name, cc, action=None):
    # These are internal virtual trigger identifiers, not actual MIDI input ports.
    if not 0 <= slot < len(SOURCE_NAMES) or (name,cc) not in [(name,cc) for name,_,cc in BUTTONS]:
        return
    router.rules.append({'id':uuid.uuid4().hex, 'name':f'Xbox {slot+1} · {name}',
                         'enabled':False,'input':SOURCE_NAMES[slot],'channel':1,
                         'cc':cc,'value':127,'edge':True,'actions':[action] if action else []})
    router.save()
    routing_window.current=len(router.rules)-1
    routing_window.refresh_ports()
    routing_window.refresh_rules()
    open_xbox_routing()


def open_troubleshooting():
    features.show()
    features.raise_()
    features.tabs.setCurrentWidget(troubleshooting_window)
    troubleshooting_window.show()
    troubleshooting_window.refresh(True)


class TacticalButton(QPushButton):
    def __init__(self, text, parent=None, accent=BLUE):
        super().__init__(title_case(text), parent)
        self.accent = accent
        self.setMinimumHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setText(self,text):
        super().setText(title_case(text))

    def sizeHint(self):
        return QSize(max(80, QFontMetrics(self.font()).horizontalAdvance(self.text()) + 22), 28)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width()-1, self.height()-1
        cut = 5
        outline = QPolygonF([QPointF(cut,1),QPointF(w-cut,1),QPointF(w,h-cut),
                            QPointF(w-cut,h),QPointF(1,h),QPointF(1,cut)])
        active = self.isChecked() or self.isDown() or self.underMouse()
        selected_view = bool(self.property('viewSelector') and self.isChecked())
        fill = ('#342519' if self.accent == ORANGE else '#173747') if selected_view else ('#10202B' if active else '#03070B')
        painter.setBrush(QColor(fill))
        painter.setPen(QPen(QColor(self.accent if active else '#3A4853'),1))
        painter.drawPolygon(outline)
        painter.setPen(QPen(QColor(self.accent),1.4))
        painter.drawLine(QPointF(2,cut+1),QPointF(cut+1,2))
        painter.drawLine(QPointF(cut+1,2),QPointF(min(w*.32,30),2))
        painter.drawLine(QPointF(w-25,h-1),QPointF(w-cut,h-1))
        painter.drawLine(QPointF(w-cut,h-1),QPointF(w-1,h-cut))
        font=QFont('Segoe UI');font.setPixelSize(11);font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(self.accent if selected_view else WHITE if self.isEnabled() else MUTED))
        if self.property('alignmentIcon'):
            painter.setPen(QPen(QColor(self.accent),1.4))
            left=max(12,(self.width()-70)/2)
            top=(self.height()-12)/2
            for row in range(2):
                for col in range(3):
                    painter.drawRect(QRectF(left+col*6,top+row*7,4,5))
            painter.setPen(QColor(WHITE))
            painter.drawText(self.rect().adjusted(24,2,0,-2),Qt.AlignmentFlag.AlignCenter,self.text())
        else:
            painter.drawText(self.rect().adjusted(5,2,-5,-2),Qt.AlignmentFlag.AlignCenter,self.text())


class PopoutGroupButton(TacticalButton):
    # A launcher and a live state indicator, not a toggle that unexpectedly closes windows.
    def __init__(self,text,accent):
        super().__init__(text,accent=accent)
        self.open_count = 0
        self.split_action = None
        self.setFixedHeight(49)
        self.setAccessibleName(self.text() + ', closed')

    def set_open_count(self,count):
        count = int(count)
        if count != self.open_count:
            self.open_count = count
            self.setAccessibleName(f'{self.text()}, {count} open' if count else self.text()+', closed')
            self.update()

    def attach_split(self,callback):
        # One card with two actions: click the main area to combine, or the
        # inset Split button to open separate readings.
        self.split_action=QPushButton('Split ↗',self)
        self.split_action.setFixedSize(56,20)
        self.split_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.split_action.setAccessibleName('Split system popouts into individual readings')
        self.split_action.setToolTip('Separate CPU, RAM, GPU, VRAM and FPS into independent floating monitors')
        self.split_action.setStyleSheet('QPushButton { background:#173229; border:1px solid #3E755D; border-radius:3px; color:#ACEFD0; font-size:10px; font-weight:700; padding:0; } QPushButton:hover, QPushButton:focus { background:#245742; border-color:#00E676; color:white; } QPushButton:pressed { background:#11261D; }')
        self.split_action.clicked.connect(callback)
        self.position_split()
        self.split_action.show()
        return self.split_action

    def position_split(self):
        if self.split_action is not None:
            self.split_action.move(self.width()-self.split_action.width()-6,self.height()-self.split_action.height()-5)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.position_split()

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h = self.width()-1,self.height()-1
        cut=7
        active = self.open_count > 0
        hot = self.underMouse() or self.isDown() or self.hasFocus()
        outline = QPolygonF([QPointF(cut,1),QPointF(w-cut,1),QPointF(w,h-cut),
                              QPointF(w-cut,h),QPointF(1,h),QPointF(1,cut)])
        gradient=QLinearGradient(0,0,0,h)
        gradient.setColorAt(0,QColor('#182C39' if hot else '#14222D' if active else '#0D1821'))
        gradient.setColorAt(1,QColor('#080F16'))
        painter.setBrush(gradient)
        painter.setPen(QPen(QColor(self.accent if hot or active else '#354959'),1))
        painter.drawPolygon(outline)
        painter.setPen(QPen(QColor(self.accent),2))
        painter.drawLine(QPointF(3,cut),QPointF(cut,3))
        painter.drawLine(QPointF(cut,3),QPointF(min(w*.34,36),3))
        font=QFont('Segoe UI');font.setPixelSize(11);font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(WHITE))
        painter.drawText(QRectF(3,5,w-6,19),Qt.AlignmentFlag.AlignCenter,self.text())
        font.setPixelSize(9)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        status=f'{self.open_count} OPEN' if active else 'CLOSED'
        text_width=QFontMetrics(font).horizontalAdvance(status)
        status_width=self.width()-(self.split_action.width()+11 if self.split_action is not None else 0)
        left=max(4,(status_width-text_width-12)/2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.accent if active else '#53636E'))
        painter.drawEllipse(QPointF(left+3,h-14),3,3)
        painter.setPen(QColor(self.accent if active else '#A9BBC7'))
        painter.drawText(QRectF(left+11,h-22,text_width+2,16),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,status)


class ProfileModeButton(TacticalButton):
    """Raised tactile controls with an inset state while pressed."""
    def __init__(self,text,artwork,accent):
        super().__init__(text,accent=accent)
        self.setText(text)
        source = QPixmap(asset_path(artwork))
        self.artwork = source.scaled(50, 50, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation) if not source.isNull() else source
        self.setCheckable(True)
        self.setFixedSize(142,56)
        self.setAccessibleName(text)

    def setText(self,text):
        QPushButton.setText(self,text)

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w,h=self.width()-2,self.height()-5
        outline=QPolygonF([QPointF(9,2),QPointF(w-8,2),QPointF(w,10),
                          QPointF(w,h-8),QPointF(w-8,h),QPointF(2,h),QPointF(2,10)])
        painter.save();painter.translate(0,3)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor('#010204'))
        painter.drawPolygon(outline);painter.restore()
        pressed=self.isDown()
        active=self.isChecked() or self.underMouse() or self.hasFocus()
        gradient=QLinearGradient(0,2,0,h)
        gradient.setColorAt(0,QColor('#0A1118' if pressed else '#293C4B' if active else '#1B2832'))
        gradient.setColorAt(1,QColor('#14202A' if pressed else '#060B10'))
        painter.setBrush(gradient)
        painter.setPen(QPen(QColor(self.accent if active or pressed else '#51616D'),1.4))
        painter.drawPolygon(outline)
        painter.setPen(QPen(QColor('#8198A6' if not pressed else '#030609'),1))
        painter.drawLine(10,4,int(w-10),4)
        painter.setPen(QPen(QColor(self.accent),2))
        painter.drawLine(3,12,3,25)
        painter.drawLine(int(w-28),int(h-1),int(w-9),int(h-1))
        painter.translate(0,2 if pressed else 0)
        if not self.artwork.isNull():
            painter.drawPixmap(6, round((self.height()-self.artwork.height())/2), self.artwork)
        font=QFont('Segoe UI');font.setPixelSize(12);font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(self.accent if self.isChecked() else WHITE))
        text_left = 59 if not self.artwork.isNull() else 5
        text_rect=self.rect().adjusted(text_left,2,-4,-16 if self.text()=='Gamer Mode' else -2)
        painter.drawText(text_rect,Qt.AlignmentFlag.AlignCenter,self.text())


class PinIndicator(TacticalButton):
    def __init__(self):
        super().__init__('Always On Top: Off', accent=GREEN)
        self.setCheckable(True)
        self.setFixedSize(20,24)
        self.setAccessibleName('Always On Top')

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(GREEN if self.isChecked() else MUTED),1.6))
        painter.setBrush(QColor(GREEN) if self.isChecked() else Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(3,5,14,14))
        painter.setPen(QPen(QColor('#00190A' if self.isChecked() else MUTED),1.4))
        painter.drawLine(7,12,10,9);painter.drawLine(10,9,13,12)
        painter.drawLine(10,9,10,16)


class DraggableHeader(QPushButton):
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'center_identity'):
            panel=self.center_identity
            center=self.section.width()/2-self.x()
            panel_width = min(140, self.width())
            panel.setGeometry(max(0, min(round(center-panel_width/2), self.width()-panel_width)), 0, panel_width, self.height())
        if hasattr(self,'center_title'):
            margin=getattr(self,'title_margin',None)
            title_width=max(1,self.width()-2*(margin if margin is not None else 38))
            # Center against the whole card, including the separate popout controls.
            center=self.section.width()/2-self.x()
            self.center_title.setGeometry(max(0, min(round(center-title_width/2), self.width()-title_width)), 0, title_width, self.height())
            if hasattr(self,'title_center_target'):
                QTimer.singleShot(0,self.align_title_to_target)

    def align_title_to_target(self):
        if not hasattr(self,'title_center_target'):return
        target=self.title_center_target
        center=target.mapTo(self.section,target.rect().center()).x()
        origin=self.mapTo(self.section,self.rect().topLeft()).x()
        self.center_title.move(max(0, min(round(center-origin-self.center_title.width()/2), self.width()-self.center_title.width())), 0)
    def __init__(self, section):
        super().__init__()
        self.section = section
        self.press_position = None
        self.drag_offset = None

    def mousePressEvent(self, event):
        self.drag_offset = None
        if self.section.detached:
            self.press_position = None
            if event.button() == Qt.MouseButton.LeftButton and not preferences['locked']:
                self.drag_offset = begin_overlay_move(self.section.popout)
                if self.drag_offset is not None:
                    super().mousePressEvent(event)
            event.accept()
            return
        self.press_position = event.position().toPoint() if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.section.detached:
            if not preferences['locked'] and self.drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
                self.section.popout.move(QCursor.pos() - self.drag_offset)
            event.accept()
            return
        if (self.press_position is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint() - self.press_position).manhattanLength() >= QApplication.startDragDistance()):
            self.setDown(False)
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData("application/x-ginja-section", self.section.section_id.encode())
            drag.setMimeData(mime)
            self.press_position = None
            drag.exec(Qt.DropAction.MoveAction)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.drag_offset = None
        if self.press_position is None:
            self.setDown(False)
            event.accept()
        else:
            self.press_position = None
            super().mouseReleaseEvent(event)


class ResponsiveImage(QWidget):
    """Aspect-correct artwork centered in a predictable image slot."""
    def __init__(self, maximum=427, height=36):
        super().__init__()
        self.original = QPixmap()
        self.maximum = maximum
        self.image_height = height
        self.setFixedHeight(height)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def setAlignment(self, alignment):
        pass  # Artwork is centered in both directions.

    def setPixmap(self, pixmap):
        self.original = pixmap
        self.update()

    def sizeHint(self):
        return QSize(self.maximum, self.image_height)

    def minimumSizeHint(self):
        return QSize(0, self.image_height)

    def paintEvent(self, event):
        if self.original.isNull():
            return
        image = self.original.scaled(QSize(max(1, min(self.width(), self.maximum)), self.image_height),
                                     Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
        painter = QPainter(self)
        painter.drawPixmap((self.width() - image.width()) // 2, (self.height() - image.height()) // 2, image)


class ResponsiveRow(QWidget):
    def __init__(self, widgets, cell_width=115):
        super().__init__()
        self.widgets = widgets
        self.cell_width = cell_width
        self.columns = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(3)
        self.reflow()

    def resizeEvent(self, event):
        self.reflow()
        super().resizeEvent(event)

    def reflow(self):
        columns = max(1, min(len(self.widgets), self.width() // self.cell_width))
        if len(self.widgets) == 4 and self.cell_width == 115:
            columns = 4 if self.width() >= 350 else 2 if self.width() >= 200 else 1
        if columns == self.columns:
            return
        for i in range(max(columns, self.columns)):
            self.grid.setColumnStretch(i, 0)
        self.columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        for i, widget in enumerate(self.widgets):
            self.grid.addWidget(widget, i // columns, i % columns)
        for i in range(columns):
            self.grid.setColumnStretch(i, 1)


def make_responsive(layout, row):
    widgets = []
    while row.count():
        item = row.takeAt(0)
        if item.widget():
            widgets.append(item.widget())
    layout.removeItem(row)
    row.setParent(None)
    layout.addWidget(ResponsiveRow(widgets))


class DashboardGroup(QWidget):
    def __init__(self, title, accent):
        super().__init__()
        self.layout_main = QVBoxLayout(self)
        self.layout_main.setContentsMargins(0, 0, 0, 0)
        self.layout_main.setSpacing(3)
        self.title = title
        heading = make_label(title, 10, accent, True)
        heading.setContentsMargins(7, 3, 7, 3)
        self.body = QWidget()
        self.cards = QVBoxLayout(self.body)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(3)
        heading.hide()
        self.layout_main.addWidget(self.body)


class DashboardGrid(QWidget):
    """Hardware and software share stable card widths and a saved ordering."""
    def __init__(self, sections):
        super().__init__()
        self.sections = list(sections)
        self.columns = 1
        self.layout_main = QVBoxLayout(self)
        self.layout_main.setContentsMargins(0, 0, 0, 0)
        self.layout_main.setSpacing(4)
        self.groups = {"hardware": DashboardGroup("Hardware / MIDI", BLUE),
                       "software": DashboardGroup("Software", PURPLE)}
        for group in self.groups.values():
            self.layout_main.addWidget(group)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.reflow()

    def reflow(self, force=False):
        selected = (set(preferences.get('dashboard_selected', [card.section_id for card in self.sections]))
                    if (module_view_active() if 'module_view_active' in globals() else dashboard_advanced) else BASIC_DASHBOARD_IDS)
        for group in self.groups.values():
            while group.cards.count():
                group.cards.takeAt(0)
        for section in self.sections:
            if section.section_id not in selected:
                section.hide()
                section.placeholder.hide()
                continue
            if section.detached:
                section.hide()
            if hasattr(section, 'popout_button'):
                section.popout_button.setEnabled(section.available)
                section.compact_popout_button.setEnabled(section.available)
            widget = section.placeholder if section.detached else section
            self.groups[section.group_id].cards.addWidget(widget)
            widget.show()
        visible_groups = False
        for group in self.groups.values():
            visible = group.cards.count() > 0
            group.setVisible(visible)
            visible_groups = visible_groups or visible
        self.setVisible(visible_groups)
        if 'refresh_dashboard_modules' in globals():
            refresh_dashboard_modules()
        if 'schedule_module_relayout' in globals() and modules_are_floating():
            schedule_module_relayout()

    def move_section(self, source, target, after):
        self.sections.remove(source)
        source.group_id = target.group_id
        index = self.sections.index(target) + int(after)
        self.sections.insert(index, source)
        self.reflow(True)


# Overlay windows and routing/settings editors.
class AudioDeviceDiscovery:
    def __init__(self):
        self.process = QProcess(window)
        self.result_path = None
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.timeout = QTimer(window)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.process.kill)
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.poll)
        self.timer.start(5000)

    def poll(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        command = "import json,sounddevice as sd; print(json.dumps({'devices': list(sd.query_devices()), 'hosts': list(sd.query_hostapis())}))"
        runtime = sys.executable
        if runtime.lower().endswith('pythonw.exe') and os.path.exists(runtime[:-11]+'python.exe'):
            runtime = runtime[:-11]+'python.exe'
        self.cleanup_result()
        if getattr(sys, 'frozen', False):
            try:
                fd, self.result_path = tempfile.mkstemp(prefix='ginja-audio-', suffix='.json')
                os.close(fd)
            except OSError as error:
                audio_status.setToolTip('Audio discovery temporary file unavailable: '+str(error))
                return
            self.process.start(runtime, ['--audio-discovery-file', self.result_path])
        else:
            self.process.start(runtime, ['-c', command])
        self.timeout.start(4000)

    def cleanup_result(self):
        if self.result_path:
            try:
                os.unlink(self.result_path)
            except OSError:
                pass
            self.result_path = None

    def shutdown(self):
        self.timer.stop()
        self.timeout.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.cleanup_result()

    def failed(self, *args):
        self.timeout.stop()
        self.cleanup_result()
        detail=bytes(self.process.readAllStandardError()).decode(errors='replace').strip() or self.process.errorString()
        audio_status.setToolTip('Audio device discovery unavailable; retrying: '+detail)
        if 'journal' in globals():
            journal.transition('Audio discovery',detail,'Error')

    def finished(self, code, status):
        global audio_devices, host_apis
        self.timeout.stop()
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            self.failed()
            return
        try:
            if self.result_path:
                with open(self.result_path, encoding='utf-8') as result:
                    payload = json.load(result)
            else:
                payload = json.loads(bytes(self.process.readAllStandardOutput()).decode())
            if not isinstance(payload['devices'], list) or not isinstance(payload['hosts'], list):
                raise ValueError('Unexpected audio discovery data')
            audio_devices, host_apis = payload['devices'], payload['hosts']
            if 'journal' in globals() and 'Audio discovery' in journal.previous:
                journal.transition('Audio discovery','Device discovery recovered','Info')
            refresh_hardware()
        except (OSError, ValueError, KeyError, UnicodeError, TypeError):
            self.failed()
        finally:
            self.cleanup_result()


card_art_cache = {}

def paint_tactical_frame(widget, accent, alpha=255, theme=None, wallpaper=None):
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    w, h = widget.width() - 1, widget.height() - 1
    cut = min(9, h / 4)
    def contour(inset):
        return QPolygonF([QPointF(inset + cut, inset), QPointF(w - cut - inset, inset),
            QPointF(w - inset, cut + inset), QPointF(w - inset, h - cut - inset),
            QPointF(w - cut - inset, h - inset), QPointF(cut + inset, h - inset),
            QPointF(inset, h - cut - inset), QPointF(inset, cut + inset)])
    painter.setBrush(QColor(0, 0, 0, alpha))
    painter.setPen(QPen(QColor('#3C4145'), 1))
    painter.drawPolygon(contour(1))
    if theme:
        painter.save()
        path = QPainterPath()
        path.addPolygon(contour(2))
        painter.setClipPath(path)
        base = QColor({'obs': '#1B2544', 'midi': '#041022', 'audio': '#1C0308', 'ableton': '#071D35', 'discord':'#0D0521','gaming':'#020D16'}.get(theme, '#000000'))
        base.setAlpha(alpha)
        painter.fillRect(widget.rect(), base)
        if wallpaper:
            if wallpaper not in card_art_cache:
                card_art_cache[wallpaper] = QPixmap(asset_path(wallpaper))
            art = card_art_cache[wallpaper]
            if not art.isNull():
                if theme == 'ableton':
                    # The reference's Session grid becomes a fine full-width pattern.
                    # The large wordmark inset is omitted to avoid repeating Ableton.
                    painter.setOpacity(.22 * alpha / 255)
                    painter.drawPixmap(QRectF(1, 1, w, h), art, QRectF(0, 0, art.width(), 210))
                # Fit the whole source into the card height; no enlarged crop.
                scale = min(w / art.width(), h / art.height())
                draw_w, draw_h = art.width()*scale, art.height()*scale
                painter.setOpacity((.14 if theme == 'gaming' else .25 if theme == 'obs' else .38 if theme == 'ableton' else .33) * alpha / 255)
                if theme in ('midi', 'audio', 'discord'):
                    # Small full-art tiles distribute fine motifs across shallow panels.
                    x = 1
                    while x < w:
                        painter.drawPixmap(QRectF(x, (h-draw_h)/2, draw_w, draw_h), art, QRectF(art.rect()))
                        x += max(1, draw_w)
                elif theme != 'ableton':
                    # One proportional full-image inset; no cropped or stretched logo.
                    x = (w-draw_w)/2 if theme == 'ableton' else w-draw_w
                    painter.drawPixmap(QRectF(x, (h-draw_h)/2, draw_w, draw_h), art, QRectF(art.rect()))
                painter.setOpacity(1)
        if theme == 'obs':
            painter.setBrush(QColor(36, 59, 117, round(alpha * .4)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(w, h*.56), QPointF(0, h*.86)]))
        painter.restore()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor('#191C1F'), 1))
    painter.drawPolygon(contour(4))
    painter.setPen(QPen(QColor(accent), 1.5))
    # Long edge rails, bevels and short terminal marks frame the content.
    for a, b in [((cut + 2, 1), (min(w / 3, 72), 1)),
                 ((1, cut + 2), (1, min(h - cut, 25))),
                 ((1, cut + 2), (cut + 2, 1)),
                 ((max(w * .65, w - 72), h - 1), (w - cut - 2, h - 1)),
                 ((w - cut - 2, h - 1), (w - 1, h - cut - 2)),
                 ((w - 1, max(cut, h - 27)), (w - 1, h - cut - 2))]:
        painter.drawLine(QPointF(*a), QPointF(*b))
    dim = QColor(accent)
    dim.setAlpha(90)
    painter.setPen(QPen(dim, 1))
    for x in range(0, 3):
        painter.drawLine(QPointF(w - 21 - x * 5, 3), QPointF(w - 24 - x * 5, 6))
        painter.drawLine(QPointF(21 + x * 5, h - 3), QPointF(24 + x * 5, h - 6))


class MidiFallbackWindow(QWidget):
    """A visible MIDI status overlay even when the hardware card is absent."""
    def __init__(self):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet('background: transparent;')
        self.drag_offset = None
        self.grip = CornerGrip(self)

    def resizeEvent(self, event):
        self.grip.move(self.width() - 15, self.height() - 15)
        self.grip.raise_()
        super().resizeEvent(event)

    def paintEvent(self, event):
        paint_tactical_frame(self, BLUE, round(preferences['background'] * 2.55))

    def apply_options(self):
        self.setWindowOpacity(preferences['opacity'] / 100)
        self.grip.setVisible(not preferences['locked'])
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 30 and not preferences['locked']:
            self.drag_offset = begin_overlay_move(self)
            event.accept()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None and not preferences['locked'] and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(QCursor.pos() - self.drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        self.drag_offset = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        remember_overlay_geometry(self, 'midi-fallback')
        event.accept()


class ScaledSurface(QGraphicsView):
    """Fit a floating canvas, or scroll a readable width-fitted dashboard."""
    def __init__(self, natural_width, parent=None, scrollable=False):
        super().__init__(parent)
        self.natural_width = natural_width
        self.scrollable = scrollable
        self.canvas = None
        self.proxy = None
        self.pending = False
        self.refreshing = False
        self.resize_frame=QTimer(self)
        self.resize_frame.setSingleShot(True)
        self.resize_frame.setInterval(16)
        self.resize_frame.timeout.connect(self.flush_view_resize)
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if scrollable
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | (Qt.AlignmentFlag.AlignTop if scrollable else Qt.AlignmentFlag.AlignVCenter))
        self.setStyleSheet('QGraphicsView { background: transparent; border: none; }'
                           ' QScrollBar:vertical { width: 8px; background: #101923; }'
                           ' QScrollBar::handle:vertical { min-height: 25px; background: #465B6A; border-radius: 3px; }'
                           ' QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }'
                           ' QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }')
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        self.setMinimumSize(1, 1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def insertWidget(self, index, widget):
        widget.setParent(None)
        self.canvas = widget
        self.proxy = self.scene().addWidget(widget)
        # Reparented section widgets may retain their previous local position.
        self.proxy.setPos(0, 0)
        widget.installEventFilter(self)
        widget.show()
        self.refresh()

    def removeWidget(self, widget):
        widget.hide()
        widget.removeEventFilter(self)
        self.proxy.setWidget(None)
        self.scene().removeItem(self.proxy)
        self.proxy = None
        self.canvas = None
        widget.setParent(None)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.LayoutRequest and not self.refreshing and not self.pending:
            self.pending = True
            QTimer.singleShot(0, self.refresh)
        return super().eventFilter(obj, event)

    def natural_size(self):
        if self.canvas is None:
            return QSize(self.natural_width, 40)
        self.refreshing = True
        try:
            layout = self.canvas.layout()
            if layout:
                layout.activate()
            logical_width=self.natural_width
            if self.scrollable:
                # Bounded logical content, not a stretched viewport. Allow a
                # modest increase for larger text but never an error-string width.
                logical_width=max(self.natural_width,min(620,layout.minimumSize().width() if layout else self.natural_width))
                if self.canvas.minimumWidth()!=logical_width or self.canvas.maximumWidth()!=logical_width:
                    self.canvas.setFixedWidth(logical_width)
                    if layout:layout.activate()
            height = max(1, self.canvas.sizeHint().height(), self.canvas.minimumSizeHint().height())
            if self.canvas.size() != QSize(logical_width, height):
                self.canvas.resize(logical_width, height)
                if layout:
                    layout.activate()
            return self.canvas.size()
        finally:
            self.refreshing = False

    def refresh(self):
        self.pending = False
        if self.canvas is None:
            return
        size = self.natural_size()
        if not self.scrollable:
            # An advanced popout's logical content can grow (for example when
            # the text scale changes). Refresh its proportional action rail.
            owner = self.parentWidget()
            if hasattr(owner, 'sync_content_geometry'):
                owner.sync_content_geometry(size)
            elif hasattr(owner, 'close_button') and hasattr(owner, 'position_buttons'):
                owner.position_buttons()
        self.apply_fit(size)

    def apply_fit(self, size):
        # Leave the existing scene and scale alone when their geometry is unchanged.
        rect = QRectF(0, 0, size.width(), size.height())
        if getattr(self, '_applied_scene_rect', None) != rect or self.sceneRect() != rect:
            self.setSceneRect(rect)
            self._applied_scene_rect = rect
        if self.scrollable:
            # Use the no-scrollbar viewport to decide overflow. Reserve the
            # scrollbar only when needed, avoiding a width/height feedback loop.
            maximum = self.maximumViewportSize()
            available_width=max(1,maximum.width())
            factor=min(1.5,available_width/max(1,size.width()))
            if size.height()*factor>maximum.height():
                available_width=max(1,available_width-self.verticalScrollBar().sizeHint().width())
                factor=min(1.5,available_width/max(1,size.width()))
        else:
            factor = min(self.viewport().width() / max(1, size.width()),
                         self.viewport().height() / max(1, size.height()))
        transform = QTransform().scale(max(.01, factor), max(.01, factor))
        if self.transform() != transform:
            self.setTransform(transform)

    def flush_view_resize(self):
        if self.canvas is not None:
            self.apply_fit(self.canvas.size())

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.canvas is None:
            return
        # Coalesce native resize bursts for complex dashboard/tool canvases.
        # Monitoring overlays keep their existing precise frame clock.
        if self.scrollable:
            if not self.resize_frame.isActive():
                self.resize_frame.start()
        else:
            self.flush_view_resize()


class SystemOverlay(QWidget):
    """Combined system bar or independent, movable metric; no fabricated values."""
    def __init__(self, metric=None):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.metric = metric
        self.window_key = 'system' if metric is None else 'metric/' + metric.lower()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet('background: transparent;')
        self.setWindowTitle('Ginja — ' + ('Main System Popout' if metric is None else metric + ' Popout'))
        self.setMinimumSize(44, 30)
        self.drag_offset = None
        self.grip = ProportionalGrip(self)
        self.grip.setFixedSize(14, 14)
        self.close_button = make_popout_close(self, lambda: overlays.set_choice(self.window_key, False),
                                                'Main System Popout' if metric is None else metric + ' Popout')
        # The compact frame has only a close button and corner grip.
        self.setToolTip('Live system readings. A dash means unavailable. Drag the panel to move; use its bottom-right grip to resize.')
        self.apply_options(True)

    def visible_metrics(self):
        if self.metric is not None:
            return [self.metric]
        return [name for name in SYSTEM_METRIC_NAMES if name in preferences.get('system_metrics',SYSTEM_METRIC_NAMES)]

    def metric_width(self):
        return 100 if preferences['system_dials'] else 76

    def base_width(self):
        return max(180, self.metric_width()) if not self.visible_metrics() else len(self.visible_metrics()) * self.metric_width()

    def base_height(self):
        return max(68, min(self.metric_width()-18,preferences['dial_size'] * 2.5) + 38) if preferences['system_dials'] else 40

    def fitted_geometry(self):
        return fitted_popout_geometry(self.width(), self.height(), self.base_width(),
                                      self.base_height(), False)

    def current_scale(self):
        return self.fitted_geometry()[0]

    def size_for_scale(self, scale):
        return natural_popout_size(scale, self.base_width(), self.base_height(), False)

    def apply_options(self, resize=False):
        self.setWindowOpacity(preferences['opacity'] / 100)
        minimum_width = max(44,
                            math.ceil(self.base_width() * .36) + popout_control_metrics(.36)[3])
        self.setMinimumWidth(minimum_width)
        self.grip.setVisible(not preferences['locked'])
        self.close_button.show()
        if resize:
            factor = preferences['overlay_size'] / 100
            self.applied_overlay_scale = preferences['overlay_size']
            self.resize(self.size_for_scale(factor))
        self.position_buttons()
        self.update()

    def show_overlay(self):
        if not self.isVisible():
            saved = settings.value('overlay/' + self.window_key, '')
            if saved:
                self.restoreGeometry(QByteArray.fromHex(str(saved).encode()))
            else:
                offset = 0 if self.metric is None else 76 + SYSTEM_METRIC_NAMES.index(self.metric) * (self.height() + 6)
                self.move(window.frameGeometry().right() + 8, window.frameGeometry().top() + offset)
            self.apply_options(not saved or not saved_overlay_matches_scale(self.window_key))
            self.applied_overlay_scale = preferences['overlay_size']
            clamp_overlay_to_screen(self)
        else:
            self.apply_options(False)
        self.show()
        self.raise_()

    def paintEvent(self, event):
        paint_tactical_frame(self, BLUE if self.metric is None else metric_color(self.metric), round(preferences['background'] * 2.55))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dials = preferences['system_dials']
        base_height = self.base_height()
        base_width = self.base_width()
        scale, controls = self.fitted_geometry()
        reading_width = max(1, self.width() - controls[3])
        painter.translate((reading_width - base_width * scale) / 2, (self.height() - base_height * scale) / 2)
        painter.scale(scale, scale)
        readings={'CPU':cpu_gauge.value,'RAM':ram_gauge.value,'GPU':system_health_strip.percentages.get('gpu_usage'),'VRAM':system_health_strip.percentages.get('gpu_vram'),'FPS':features.frame_metrics['fps'] if 'features' in globals() else None}
        names=self.visible_metrics()
        if not names:
            painter.setPen(QColor(MUTED))
            painter.drawText(QRectF(0,0,base_width,base_height),Qt.AlignmentFlag.AlignCenter,'Choose Readings In Settings')
        for index,name in enumerate(names):
            value=readings[name]
            cell = self.metric_width()
            inner = cell - 12
            x = 6 + index * cell
            color = utilization_color(value, 'system/' + name.lower())
            painter.setPen(QPen(QColor('#303438'), 1))
            if index:
                painter.drawLine(QPointF(x - 4, 9), QPointF(x - 4, base_height - 9))
            painter.setFont(QFont('Segoe UI', 10 if self.metric is not None else 9, QFont.Weight.Bold))
            painter.setPen(QColor(color))
            painter.drawText(QRectF(x, 5, inner, 16), Qt.AlignmentFlag.AlignCenter, name)
            if dials and name!='FPS':
                diameter = min(inner - 6, preferences['dial_size'] * 2.5)
                rect = QRectF(x + (inner - diameter) / 2, 26, diameter, diameter)
                pen = QPen(QColor('#303438'), 4)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawArc(rect, 225 * 16, -270 * 16)
                if value is not None:
                    pen.setColor(QColor(color))
                    painter.setPen(pen)
                    painter.drawArc(rect, 225 * 16, -round(270 * 16 * max(0, min(100, value)) / 100))
                value_rect = QRectF(x, 26 + diameter / 2 - 12, inner, 24)
            else:
                value_rect = QRectF(x, base_height/2-8 if dials else 19, inner, 24 if dials else 17)
            painter.setFont(QFont('Segoe UI', 15 if self.metric is not None else 12 if dials else 10, QFont.Weight.Bold))
            painter.setPen(QColor(WHITE))
            painter.drawText(value_rect, Qt.AlignmentFlag.AlignCenter, '—' if value is None else f'{value:.0f}' + ('' if name=='FPS' else '%'))

    def position_buttons(self):
        scale, _ = self.fitted_geometry()
        position_popout_actions(self, scale)

    def showEvent(self, event):
        super().showEvent(event)
        self.position_buttons()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'close_button'):
            self.position_buttons()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not preferences['locked']:
            self.drag_offset = begin_overlay_move(self)
            event.accept()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None and not preferences['locked'] and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(QCursor.pos() - self.drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        self.drag_offset = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            overlays.set_choice(self.window_key, False)
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        remember_overlay_geometry(self, self.window_key)
        event.accept()


class ClockOverlay(SystemOverlay):
    """Independent seconds clock using the existing popout sizing/movement implementation."""
    def __init__(self):
        # Reuse the tested native interaction and proportional corner grip,
        # but do not register the clock as a system metric or saved favorite.
        super().__init__()
        self.window_key='clock'
        self.setWindowTitle('Ginja — Clock')
        self.close_button.clicked.disconnect()
        self.close_button.clicked.connect(self.close)
        self.close_button.setAccessibleName('Close clock')
        self.close_button.setToolTip('Close the floating clock')
        self.setToolTip('Live clock · drag to move, bottom corner to resize')
        self.apply_options(True)

    def base_width(self):
        return 216

    def base_height(self):
        return 46

    def show_overlay(self):
        fresh=not self.isVisible() and not settings.value('overlay/clock','')
        super().show_overlay()
        if fresh:
            place_new_popouts([('clock',self)])
        refresh_clock_pop_button()

    def paintEvent(self,event):
        paint_tactical_frame(self,BLUE,round(preferences['background']*2.55))
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale,controls=self.fitted_geometry()
        width=max(1,self.width()-controls[3])
        painter.translate((width-self.base_width()*scale)/2,(self.height()-self.base_height()*scale)/2)
        painter.scale(scale,scale)
        font=QFont('Segoe UI')
        font.setPixelSize(29)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(WHITE))
        text=QDateTime.currentDateTime().toString('h:mm:ss AP')
        painter.drawText(QRectF(5,1,self.base_width()-10,self.base_height()-2),Qt.AlignmentFlag.AlignCenter,text)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:
            self.close()
        else:
            QWidget.keyPressEvent(self,event)

    def closeEvent(self,event):
        super().closeEvent(event)
        QTimer.singleShot(0,refresh_clock_pop_button)



class WeatherOverlay(SystemOverlay):
    def __init__(self,monitor):
        super().__init__()
        self.monitor=monitor
        self.window_key='weather';self.setWindowTitle('Ginja — Weather Forecast')
        self.close_button.clicked.disconnect();self.close_button.clicked.connect(self.close)
        self.close_button.setAccessibleName('Close Weather')
        self.setToolTip('7-day forecast from Open-Meteo · drag to move · resize from the corner')
        monitor.changed.connect(self.update)
        self.apply_options(True)
    def base_width(self):return 474
    def base_height(self):return 180
    def show_overlay(self):
        fresh=not self.isVisible() and not settings.value('overlay/weather','')
        super().show_overlay()
        if fresh:place_new_popouts([('weather',self)])
        self.monitor.activate()
        refresh_weather_button()
    def paintEvent(self,event):
        paint_tactical_frame(self,BLUE,round(preferences['background']*2.55))
        painter=QPainter(self)
        scale,controls=self.fitted_geometry()
        reading_width=max(1,self.width()-controls[3])
        painter.translate((reading_width-self.base_width()*scale)/2,(self.height()-self.base_height()*scale)/2)
        painter.scale(scale,scale);paint_forecast(painter,self.monitor)
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:self.close()
        else:QWidget.keyPressEvent(self,event)
    def closeEvent(self,event):
        super().closeEvent(event);QTimer.singleShot(0,refresh_weather_button)

def open_weather_page():
    if 'weather_page' not in globals():return
    features.show();features.raise_();features.tabs.setCurrentWidget(weather_page)
    weather_monitor.activate()

def open_weather_popout():
    weather_overlay.show_overlay()

def toggle_weather_popout():
    if weather_overlay.isVisible():weather_overlay.close()
    else:
        weather_overlay.show_overlay()
        if not weather_monitor.location:open_weather_page()
    refresh_weather_button()

def refresh_weather_button():
    active=weather_overlay.isVisible()
    if 'weather_status_chip' in globals():weather_status_chip.refresh(active)
    if 'weather_button' not in globals():return
    f=weather_monitor.forecast
    label=f'Weather {round(f.temperature)}°F' if f and f.temperature is not None else 'Weather'
    label+= ' ×' if active else ' ↗'
    if weather_button.text()!=label:weather_button.setText(label)
    if weather_button.isChecked()!=active:weather_button.setChecked(active)
    weather_button.setToolTip(weather_monitor.status+' · Click to toggle forecast popout. Set city in Suite → Weather.')

def refresh_clock_pop_button():
    if 'clock_pop_button' in globals() and 'clock_overlay' in globals():
        active=clock_overlay.isVisible()
        if clock_pop_button.isChecked()!=active:
            clock_pop_button.setChecked(active)
        caption='×' if active else '↗'
        if clock_pop_button.text()!=caption:
            clock_pop_button.setText(caption)
        hint='Close the floating clock' if active else 'Pop the clock into its own resizable monitor'
        if clock_pop_button.toolTip()!=hint:
            clock_pop_button.setToolTip(hint)


def toggle_clock_pop():
    if clock_overlay.isVisible():
        clock_overlay.close()
    else:
        clock_overlay.show_overlay()
    refresh_clock_pop_button()


class CompactOverlayCard(QFrame):
    """A compact live view of a subsystem, without its hardware artwork."""
    def __init__(self, section):
        super().__init__()
        self.section = section
        self.setStyleSheet('background: transparent;')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 5)
        layout.setSpacing(3)
        header = DraggableHeader(section)
        header.setMinimumHeight(20)
        header.setStyleSheet('QPushButton { background: transparent; border: none; padding: 0; }')
        title_row = QHBoxLayout(header)
        title_row.setContentsMargins(0, 0, 0, 0)
        title = make_label(section.title.replace('DAW / ', '').replace('STREAM / ', ''), 10, section.accent, True)
        title.setWordWrap(False)
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title_row.addWidget(title, 1)
        self.status = make_label('', 8, GREEN)
        self.status.setWordWrap(False)
        self.status.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title_row.addWidget(self.status)
        row = QHBoxLayout()
        row.setSpacing(3)
        row.addWidget(header, 1)
        layout.addLayout(row)
        key = section.section_id
        specs = {
            'audio': [('RATE', rate_value), ('HOST', host_value), ('OUT', outputs_value), ('LATENCY', latency_value)],
            'controller': [('CH', channel_value), ('CC', cc_value), ('VALUE', midi_value), ('NOTE', note_value), ('VEL', velocity_value)],
            'ableton': [('CPU', ableton_cpu), ('RAM', ableton_memory), ('UPTIME', ableton_uptime), ('BRIDGE', ableton_bridge)],
            'obs': [('SCENE', obs_scene), ('REC', obs_record), ('CPU', obs_cpu), ('LINK', obs_bridge)],
            'gaming': [('FPS',fps_value),('1% LOW',fps_low),('DOWN',network_down),('UP',network_up)],
            'xbox': [('PAD',xbox_slot_value),('LAST',xbox_last_value),('BATTERY',xbox_battery_value),('MODE',xbox_mode_value)],
            'input_devices': [('KEY BAT',input_keyboard_battery),('MOUSE BAT',input_mouse_battery),('SPEED',input_mouse_speed),('PRECISION',input_mouse_accel)],
            'bluetooth': [('RADIO',bt_radio_value),('CONNECTED',bt_count_value),('BATTERY',bt_bat_value)],
            'discord': [('USER',discord_user),('LOAD',discord_process_load),('UPTIME',discord_process_uptime)]
        }
        self.mirrors = []
        boxes = []
        for title, original in specs.get(key,[]):
            box, value = telemetry_box(title, original.text(), section.accent)
            boxes.append(box)
            value.setProperty('dial_title', original.property('dial_title'))
            value.setProperty('dial_key', original.property('dial_key'))
            if key == 'controller':
                value.dial.accent = GREEN
            self.mirrors.append((original, value))
        if boxes:
            layout.addWidget(ResponsiveRow(boxes, 75 if key == 'controller' else 80))
        self.history_labels = []
        if key == 'controller':
            for original in (history_1, history_2):
                value = EventLine()
                set_label_style(value, MUTED, 9)
                layout.addWidget(value)
                self.history_labels.append((original, value))
        if key=='audio':
            self.mixer_drawer=MixerDrawer(native_monitor);layout.addWidget(self.mixer_drawer)
        if key=='gaming':
            self.wifi_panel=WifiPanel(native_monitor);layout.addWidget(self.wifi_panel)
        if key=='xbox':
            self.bt_glyph=BluetoothGlyph();self.bt_glyph.setFixedSize(15,15)
            title_row.insertWidget(1,self.bt_glyph,0,Qt.AlignmentFlag.AlignVCenter)
            self.xbox_live=LivePadPanel()
            layout.addWidget(self.xbox_live)
            test=TacticalButton('Suite',accent=GREEN)
            test.setFixedSize(48,22)
            test.clicked.connect(open_xbox_diagnostics)
            row.insertWidget(1,test)
        if key in ('input_devices','bluetooth'):
            if key=='input_devices':
                self.input_panel=InputLivePanel(globals().get('peripheral_monitor'))
                layout.addWidget(self.input_panel)
            else:
                self.bt_panel=DeviceListPanel(3)
                layout.addWidget(self.bt_panel)
            devices=TacticalButton('Devices',accent=PERIPHERAL_BLUE)
            devices.setFixedSize(57,22);devices.clicked.connect(open_peripheral_diagnostics);row.insertWidget(1,devices)
        if key=='events':
            suite=TacticalButton('Suite')
            suite.setFixedSize(52,22)
            suite.clicked.connect(open_troubleshooting)
            row.insertWidget(1,suite)
            for original in event_lines:
                value=EventLine()
                set_label_style(value,MUTED,11)
                layout.addWidget(value)
                self.history_labels.append((original,value))
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.sync() if self.isVisible() else None)
        self.timer.start(60)
        self.sync()

    def sync(self):
        if hasattr(self,'xbox_live') and 'xbox_monitor' in globals():
            self.xbox_live.set_state(xbox_monitor.states[xbox_monitor.slot])
            self.bt_glyph.set_detected(xbox_monitor.radio=='Radio detected')
        if 'peripheral_monitor' in globals():
            if hasattr(self,'input_panel'):
                self.input_panel.set_monitor(peripheral_monitor);self.input_panel.set_state(peripheral_monitor)
            if hasattr(self,'bt_panel'):self.bt_panel.set_snapshot(peripheral_monitor.snapshot)
        statuses = {'audio': audio_status, 'controller': receiving,
                    'ableton': ableton_status, 'obs': obs_status, 'events': events_status, 'gaming': gaming_status, 'xbox':xbox_status, 'input_devices':input_status, 'bluetooth':bluetooth_status, 'discord':discord_status}
        original = statuses[self.section.section_id]
        if self.status.text() != original.text():
            self.status.setText(original.text())
        if self.status.styleSheet() != original.styleSheet():
            self.status.setStyleSheet(original.styleSheet())
        for original, value in self.mirrors:
            if value.text() != original.text():
                value.setText(original.text())
            style=re.sub(r'font-size:\s*(\d+)px',lambda m:f"font-size: {max(8,round(int(m.group(1))*preferences.get('overlay_text_scale',100)/preferences['text_scale']))}px",original.styleSheet())
            if value.styleSheet() != style:
                value.setStyleSheet(style)
            if value.toolTip() != original.toolTip():
                value.setToolTip(original.toolTip())
            percent = original.property('dial_percent')
            if value.property('dial_percent') != percent:
                value.setProperty('dial_percent', percent)
                value.dial.update()
        for original, value in self.history_labels:
            if value.text() != original.text():
                value.setText(original.text())
            if value.styleSheet()!=original.styleSheet():
                value.setStyleSheet(original.styleSheet())
            if value.toolTip() != original.toolTip():
                value.setToolTip(original.toolTip())
            # Stable rows keep the monitor's size steady as messages arrive.
            if value.isHidden():
                value.show()
        # Children repaint when their readings change. The frame only needs
        # refreshing when its color, theme or background actually changes.
        frame_style = self.frame_style()
        if getattr(self, '_last_frame_style', None) != frame_style:
            self._last_frame_style = frame_style
            self.section.popout.update()

    def frame_style(self):
        theme = {'obs': 'obs', 'controller': 'midi', 'audio': 'audio', 'ableton': 'ableton',
                 'discord': 'discord', 'gaming': 'gaming', 'xbox':'gaming'}.get(self.section.section_id)
        if self.section.section_id == 'audio':
            theme = 'midi' if any(term in audio_display_name.lower() for term in ('quantum','presonus')) else 'audio' if 'focusrite' in audio_display_name.lower() else None
        return self.section.accent, round(preferences['background'] * 2.55), theme

    # The native popout paints one continuous frame, including the controls.


class OverlayWindow(QWidget):
    def __init__(self, section):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.section = section
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet('background: transparent;')
        self.setMinimumSize(175, 30)
        natural_width = POPOUT_CARD_WIDTHS.get(getattr(section, 'section_id', ''), 380)
        self._content_size = QSize(natural_width, 40)
        self._action_rail = popout_control_metrics(1.0)[3]
        self.surface = ScaledSurface(natural_width, self)
        self.content_layout = self.surface
        self.grip = ProportionalGrip(self)
        self.grip.setFixedSize(14, 14)
        self.close_button = make_popout_close(self, lambda: overlays.set_choice(self.section.section_id, False), self.section.title)

    def current_scale(self):
        return fitted_popout_geometry(self.width(), self.height(),
                                      self._content_size.width(), self._content_size.height(),
                                      padding_x=4, padding_y=8)[0]

    def size_for_scale(self, scale):
        return natural_popout_size(scale, self._content_size.width(), self._content_size.height(),
                                  padding_x=4, padding_y=8)

    def sync_content_geometry(self, size):
        if self._content_size != size:
            scale = self.current_scale() if self.isVisible() else preferences['overlay_size'] / 100
            self._content_size = QSize(size)
            self.resize(self.size_for_scale(scale))
            if self.isVisible():
                clamp_overlay_to_screen(self)
        self.position_buttons()

    def apply_options(self, resize=False):
        self.setWindowOpacity(preferences['opacity'] / 100)
        if resize and self.section.detached:
            factor = preferences['overlay_size'] / 100
            self.applied_overlay_scale = preferences['overlay_size']
            size = self.surface.natural_size()
            self._content_size = QSize(size)
            self.resize(self.size_for_scale(factor))
            self.surface.apply_fit(size)
        else:
            self.surface.refresh()
        self.grip.setVisible(not preferences['locked'])
        self.close_button.show()
        self.position_buttons()
        self.update()
        self.section.update()

    def paintEvent(self, event):
        if hasattr(self, 'compact_card'):
            paint_tactical_frame(self, *self.compact_card.frame_style())
        else:
            paint_tactical_frame(self, BLUE, round(preferences['background'] * 2.55))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            overlays.set_choice(self.section.section_id, False)
        else:
            super().keyPressEvent(event)

    def position_buttons(self):
        size = self._content_size
        scale, controls = fitted_popout_geometry(self.width(), self.height(),
                                                  size.width(), size.height(),
                                                  padding_x=4, padding_y=8)
        rail = controls[3]
        self._action_rail = rail
        width, height = max(1, self.width()-4-rail), max(1, self.height()-8)
        # Native viewport geometry changes in a single operation. No full
        # layout activation or recomputation of the logical canvas on ticks.
        if (self.surface.x(), self.surface.y(), self.surface.width(), self.surface.height()) != (4, 4, width, height):
            self.surface.setGeometry(4, 4, width, height)
        position_popout_actions(self, scale)

    def showEvent(self, event):
        super().showEvent(event)
        self.position_buttons()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'close_button'):
            self.position_buttons()

    def closeEvent(self, event):
        if self.section.detached:
            self.section.saved_geometry = self.saveGeometry().toHex().data().decode()
            remember_overlay_geometry(self, self.section.section_id)
            # Let a scaled close-button event finish before unembedding its widget.
            QTimer.singleShot(0, self.section.return_to_dashboard)
        event.accept()


class OverlayManager:
    """Manage a saved set of popouts separately from their open/closed state."""
    def __init__(self):
        self.active = False
        self.all_cards = False
        self.include_system = False
        # Session intent is separate from saved favorites. A one-click group
        # must not unexpectedly launch hardware from a different group.
        self.requested_keys = set()

    def selected(self, key):
        if key == 'system':
            return bool(preferences['system_in_mode'])
        if key.startswith('metric/'):
            return key.split('/', 1)[1].upper() in preferences.get('individual_system_metrics', [])
        return key in preferences['selected']

    def sync_selection_controls(self):
        for key, check in settings_window.selected.items():
            previous = check.blockSignals(True)
            check.setChecked(self.selected(key))
            check.blockSignals(previous)
        previous = settings_window.system_in_mode.blockSignals(True)
        settings_window.system_in_mode.setChecked(self.selected('system'))
        settings_window.system_in_mode.blockSignals(previous)
        if 'workspace_window' in globals() and workspace_window.isVisible():
            workspace_window.refresh()

    def set_choice(self, key, enabled):
        enabled = bool(enabled)
        if key == 'system':
            preferences['system_in_mode'] = enabled
        elif key.startswith('metric/'):
            name = key.split('/', 1)[1].upper()
            if name not in SYSTEM_METRIC_NAMES:
                return
            chosen = set(preferences.get('individual_system_metrics', []))
            if enabled:
                chosen.add(name)
            else:
                chosen.discard(name)
            preferences['individual_system_metrics'] = [name for name in SYSTEM_METRIC_NAMES if name in chosen]
        else:
            chosen = set(preferences['selected'])
            if enabled:
                chosen.add(key)
            else:
                chosen.discard(key)
            preferences['selected'] = [card.section_id for card in dashboard_sections if card.section_id in chosen]
        settings.setValue('appearance', json.dumps(preferences))
        if enabled:
            self.requested_keys.add(key)
            self.open_choice(key)
        else:
            self.requested_keys.discard(key)
        if not enabled and key == 'system':
            system_overlay.close()
        elif not enabled and key in system_metric_popouts:
            system_metric_popouts[key].close()
        elif not enabled:
            section = next((card for card in dashboard_sections if card.section_id == key), None)
            if section is not None and section.detached:
                section.popout.close()
        self.sync_selection_controls()

    def open_choice(self, key):
        if key == 'system' or key in system_metric_popouts:
            panel = system_overlay if key == 'system' else system_metric_popouts[key]
            fresh = not panel.isVisible() and not settings.value('overlay/' + key, '')
            panel.show_overlay()
            if fresh and not getattr(self, '_splitting', False):
                place_new_popouts([(key, panel)])
            return
        section = next((card for card in dashboard_sections if card.section_id == key), None)
        if section is None or not section.available:
            return
        if not section.detached:
            section.show_popout()
        elif not section.popout.isVisible():
            # A recently closed graphics proxy disconnects on the next event turn.
            QTimer.singleShot(0, lambda: self.open_choice(key) if key in self.requested_keys and self.selected(key) and not section.detached else None)

    def toggle_card(self, section):
        self.set_choice(section.section_id, not section.detached)

    def set_mode(self, enabled, all_cards=False):
        self.active = bool(enabled)
        self.all_cards = bool(all_cards)
        self.include_system = bool(enabled)
        if enabled:
            keys = [section.section_id for section in dashboard_sections
                    if section.available and (all_cards or self.selected(section.section_id))]
            if all_cards or self.selected('system'):
                keys.append('system')
            keys.extend(key for key in system_metric_popouts if self.selected(key))
            self.requested_keys = {section.section_id for section in dashboard_sections
                                   if all_cards or self.selected(section.section_id)} | set(keys)
            first_layout = (bool(keys) and not any(panel.isVisible() for _, panel in all_popout_items())
                            and not any(settings.value('overlay/' + key, '') for key in keys))
            for key in keys:
                self.open_choice(key)
            if first_layout:
                position_popouts()
        else:
            self.requested_keys.clear()
            for _, panel in system_popout_items():
                if panel.isVisible():
                    panel.close()
            for section in dashboard_sections:
                if section.detached:
                    section.popout.close()
            popup.close()
            if 'clock_overlay' in globals():
                clock_overlay.close()
            if 'weather_overlay' in globals():weather_overlay.close()
        dashboard_grid.reflow()
        QTimer.singleShot(0, fit_dashboard)
        self.sync_selection_controls()
        settings_window.sync_overlay_size_controls(preferences['overlay_size'])

    def open_group(self, group):
        keys = POPOUT_GROUPS[group]
        self.active = True
        self.all_cards = False
        self.include_system = False
        self.requested_keys.update(keys)
        chosen = set(preferences['selected']) | set(keys)
        preferences['selected'] = [card.section_id for card in dashboard_sections if card.section_id in chosen]
        settings.setValue('appearance', json.dumps(preferences))
        for key in keys:
            self.open_choice(key)
        self.sync_selection_controls()

    def merge_system(self):
        for key,panel in system_metric_popouts.items():
            if panel.isVisible():
                self.set_choice(key,False)
        self.set_choice('system',True)

    def split_system(self):
        # Split exactly the configured system readings. The main command panel
        # owns this action, so no space is wasted in the floating system bar.
        names = list(system_overlay.visible_metrics())
        if not names:
            QToolTip.showText(QCursor.pos(), 'Choose system readings in Settings first.')
            return
        newly_opened = []
        self.set_choice('system', False)
        self._splitting = True
        try:
            for name in names:
                key = 'metric/' + name.lower()
                panel = system_metric_popouts[key]
                already_open = panel.isVisible()
                self.set_choice(key, True)
                if not already_open and panel.isVisible():
                    newly_opened.append((key, panel))
        finally:
            self._splitting = False
        place_new_popouts(newly_opened)
        self.sync_selection_controls()

    def apply(self):
        for section in dashboard_sections:
            section.popout.apply_options()
            section.update()
        for _, panel in system_popout_items():
            panel.apply_options(False)
        if 'clock_overlay' in globals():
            clock_overlay.apply_options(False)
        if 'weather_overlay' in globals():weather_overlay.apply_options(False)
        self.sync_selection_controls()


class PopoutWorkspace(QDialog):
    """Native control center. Choose floating monitors and set one shared scale."""
    def __init__(self):
        super().__init__(window, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle('Ginja — Popout Controls')
        self.setMinimumWidth(690)
        self.resize(750, 410)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)
        root.addWidget(make_label('Popout Controls', 18, WHITE, True))
        root.addWidget(make_label('Select the live readings you want above your work.', 11, MUTED))
        size_row = QHBoxLayout()
        size_row.setSpacing(8)
        size_row.addWidget(make_label('Size', 11, WHITE, True))
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(POPOUT_SCALE_MIN, POPOUT_SCALE_MAX)
        self.size_slider.setSingleStep(1)
        self.size_slider.setPageStep(10)
        self.size_slider.setValue(int(preferences['overlay_size']))
        self.size_slider.setAccessibleName('All Popouts Size')
        self.size_slider.setToolTip('Choose a size, then click Apply Size')
        self.size_slider.setMinimumWidth(125)
        style_popout_slider(self.size_slider)
        size_row.addWidget(self.size_slider, 1)
        self.size_value = make_label(f"{self.size_slider.value()}%", 13, BLUE, True)
        self.size_value.setFixedWidth(54)
        self.size_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        size_row.addWidget(self.size_value)
        self.size_slider.valueChanged.connect(lambda value: self.size_value.setText(f'{value}%'))
        apply_size = TacticalButton('Apply Size')
        apply_size.setToolTip('Resize all open popouts without moving or closing them')
        apply_size.clicked.connect(lambda: settings_window.preview_overlay_size(self.size_slider.value(), force_resize=True))
        size_row.addWidget(apply_size)
        reset = TacticalButton('Reset Size')
        reset.clicked.connect(self.reset_size)
        size_row.addWidget(reset)
        root.addLayout(size_row)
        options = QHBoxLayout()
        self.topmost_check = QCheckBox('Keep popouts above other apps')
        self.topmost_check.setChecked(preferences.get('popouts_on_top', True))
        self.topmost_check.toggled.connect(set_popouts_on_top)
        options.addWidget(self.topmost_check, 1)
        self.lock_check = QCheckBox('Lock positions')
        self.lock_check.setChecked(preferences['locked'])
        self.lock_check.setToolTip('Lock popout movement and resizing; X still closes each panel')
        self.lock_check.toggled.connect(set_popout_lock)
        options.addWidget(self.lock_check)
        self.values_only_check = QCheckBox('Values only')
        self.values_only_check.setChecked(not preferences['system_dials'])
        self.values_only_check.setToolTip('Show compact numeric system popouts without utilization dials')
        self.values_only_check.toggled.connect(set_values_only)
        options.addWidget(self.values_only_check)
        root.addLayout(options)
        groups = QHBoxLayout()
        groups.setSpacing(8)
        self.rows = {}
        for title, names, accent in (
            ('STUDIO', [('audio','Audio Interface'),('controller','MIDI Monitor'),('ableton','Ableton Live'),('obs','OBS Studio')], ORANGE),
            ('ACTIVITY', [('gaming','Gaming / Network'),('xbox','Xbox Controller'),('input_devices','Keyboard / Mouse'),('bluetooth','Bluetooth Devices'),('events','Event Monitor'),('discord','Discord')], PURPLE),
            ('SYSTEM POPOUTS', [('system','Main System Popout')] + [('metric/' + name.lower(), name) for name in SYSTEM_METRIC_NAMES], GREEN),
        ):
            frame = QFrame()
            frame.setObjectName('popoutControlGroup')
            frame.setStyleSheet('QFrame#popoutControlGroup { background: #080E15; border: 1px solid #344552; border-radius: 5px; }')
            group = QVBoxLayout(frame)
            group.setContentsMargins(10, 10, 10, 10)
            group.setSpacing(7)
            heading = make_label(title, 12, accent, True)
            heading.setWordWrap(False)
            group.addWidget(heading)
            for key, name in names:
                row = QHBoxLayout()
                check = QCheckBox(name)
                state = make_label('', 9, MUTED, True)
                state.setWordWrap(False)
                state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                row.addWidget(check, 1)
                row.addWidget(state)
                group.addLayout(row)
                self.rows[key] = (check, state)
                check.toggled.connect(lambda enabled, k=key: self.choose(k, enabled))
            if title == 'SYSTEM POPOUTS':
                split = TacticalButton('Split Main into Metrics')
                split.setToolTip('Close the combined system bar and open each of its selected readings individually')
                split.clicked.connect(self.split_main)
                group.addWidget(split)
            group.addStretch(1)
            groups.addWidget(frame, 1)
        root.addLayout(groups, 1)
        root.addWidget(make_label('Select to open. × removes one from your selection. Close All hides windows without losing selections.', 10, MUTED))
        buttons = QHBoxLayout()
        for text, callback in [('Open Selected', self.open_selected), ('Align', align_popouts), ('Close All', close_all_popouts), ('Done', self.hide)]:
            button = TacticalButton(text)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        root.addLayout(buttons)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)

    def sync_size(self, value):
        previous = self.size_slider.blockSignals(True)
        self.size_slider.setValue(int(value))
        self.size_slider.blockSignals(previous)
        self.size_value.setText(f'{value}%')

    def reset_size(self):
        settings_window.preview_overlay_size(69, force_resize=True)
        self.sync_size(69)

    def open_selected(self):
        overlays.set_mode(True)
        self.raise_()
        self.activateWindow()

    def split_main(self):
        overlays.split_system()
        self.raise_()
        self.activateWindow()

    def choose(self, key, enabled):
        overlays.set_choice(key, enabled)
        self.raise_()
        self.activateWindow()

    def refresh(self):
        for key, (check, state) in self.rows.items():
            if key == 'system':
                available, opened = True, system_overlay.isVisible()
            elif key in system_metric_popouts:
                available, opened = True, system_metric_popouts[key].isVisible()
            else:
                section = next((card for card in dashboard_sections if card.section_id == key), None)
                available = bool(section and section.available)
                opened = bool(section and section.popout.isVisible())
            if check.isChecked() != overlays.selected(key):
                previous = check.blockSignals(True)
                check.setChecked(overlays.selected(key))
                check.blockSignals(previous)
            caption, color = ('OPEN', GREEN) if opened else ('READY', BLUE) if available else ('OFFLINE', MUTED)
            if state.text() != caption:
                state.setText(caption)
                set_label_style(state, color, 9)

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_size(preferences['overlay_size'])
        for check, value in ((self.topmost_check, preferences.get('popouts_on_top', True)),
                             (self.lock_check, preferences['locked']),
                             (self.values_only_check, not preferences['system_dials'])):
            previous = check.blockSignals(True)
            check.setChecked(bool(value))
            check.blockSignals(previous)
        self.refresh()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)


class RouteEngine:
    """One background executor runs ordered actions; Qt receives logs safely."""
    def __init__(self):
        try:
            self.rules = json.loads(settings.value('routing/rules', '[]'))
        except (ValueError, TypeError):
            self.rules = []
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='GinjaRoutes')
        self.cancelled = threading.Event()
        self.previous = {}
        self.running = {}
        self.events = queue.Queue()
        self.poll_timer = QTimer(window)
        self.poll_timer.timeout.connect(self.collect)
        self.poll_timer.start(100)

    def save(self):
        settings.setValue('routing/rules', json.dumps(self.rules))

    def handle(self, message, source):
        if message.type != 'control_change':
            return
        key = (source, message.channel, message.control)
        previous = self.previous.get(key)
        self.previous[key] = message.value
        for rule in self.rules:
            if not rule.get('enabled', False):
                continue
            if rule.get('input') in SOURCE_NAMES:
                continue  # Controller-only virtual rules never match physical MIDI.
            if rule.get('input') not in ('', '*', source):
                continue
            if rule['channel'] != message.channel + 1 or rule['cc'] != message.control:
                continue
            matches = rule['value'] == -1 or message.value == rule['value']
            if matches and (not rule.get('edge', True) or previous != message.value):
                self.run(rule)

    def handle_xbox_button(self, source, cc):
        # Only explicit Xbox sources match; wildcard MIDI rules never see these.
        # Monitor has already checked arming, slot and rising edge.
        if source not in SOURCE_NAMES or cc not in {number for _,_,number in BUTTONS}:
            return
        for rule in self.rules:
            if (rule.get('enabled') and rule.get('input')==source
                    and rule.get('channel')==1 and rule.get('cc')==cc
                    and rule.get('value') in (-1,127) and rule.get('actions')):
                self.run(rule)

    def run(self, rule):
        if self.cancelled.is_set():
            return
        identity = rule['id']
        if identity in self.running:
            self.events.put(f"{rule['name']}: sequence already queued/running")
            return
        snapshot = json.loads(json.dumps(rule))
        configuration = (OBS_HOST, OBS_PORT, OBS_PASSWORD)
        self.running[identity] = self.executor.submit(self.execute, snapshot, configuration)

    def execute(self, rule, configuration):
        self.events.put(f"{rule['name']}: started")
        outputs = {}
        client = None
        try:
            for index, action in enumerate(rule['actions'], 1):
                if self.cancelled.is_set():
                    return
                delay = max(0, min(60000, int(action.get('delay', 0))))
                if self.cancelled.wait(delay / 1000):
                    return
                kind = action['kind']
                if kind in ('CC', 'PROGRAM', 'NOTE ON', 'NOTE OFF'):
                    port = action['target']
                    if not port:
                        raise ValueError('Choose a MIDI output port')
                    if port not in outputs:
                        outputs[port] = mido.open_output(port)
                    channel = int(action['channel']) - 1
                    number, value = int(action['number']), int(action['value'])
                    if kind == 'CC':
                        message = mido.Message('control_change', channel=channel, control=number, value=value)
                    elif kind == 'PROGRAM':
                        message = mido.Message('program_change', channel=channel, program=number)
                    else:
                        message = mido.Message('note_on' if kind == 'NOTE ON' else 'note_off', channel=channel, note=number, velocity=value)
                    outputs[port].send(message)
                elif kind.startswith('OBS'):
                    if not OBSWS_AVAILABLE:
                        raise RuntimeError('Install obsws-python to control OBS')
                    if client is None:
                        host, port, password = configuration
                        client = obs.ReqClient(host=host, port=port, password=password, timeout=1)
                    if kind == 'OBS SCENE':
                        client.set_current_program_scene(action['target'])
                    elif kind == 'OBS START REC':
                        client.start_record()
                    elif kind == 'OBS STOP REC':
                        client.stop_record()
                elif kind != 'WAIT':
                    raise ValueError('Unsupported action: ' + kind)
                self.events.put(f"{rule['name']}: step {index} {kind} OK")
            self.events.put(f"{rule['name']}: complete")
        except Exception as error:
            self.events.put(f"{rule['name']}: stopped — {type(error).__name__}: {error}")
        finally:
            for port in outputs.values():
                try:
                    port.close()
                except Exception:
                    pass
            if client is not None:
                try:
                    client.ws.close()
                except Exception:
                    pass

    def collect(self):
        self.running = {key: future for key, future in self.running.items() if not future.done()}
        while not self.events.empty():
            entry = self.events.get_nowait()
            routing_window.log.appendPlainText(time.strftime('%H:%M:%S ') + entry)
            if 'journal' in globals():
                journal.record('Error' if any(term in entry.lower() for term in ('stopped','unavailable','failed')) else 'Info','MIDI routing',entry)

    def shutdown(self):
        self.cancelled.set()
        self.executor.shutdown(wait=False, cancel_futures=True)


def open_routing_tutorial():
    global routing_tutorial
    if 'routing_tutorial' not in globals():
        from ginja_tutorial import RoutingTutorial
        routing_tutorial=RoutingTutorial(window,asset_path)
    routing_tutorial.show();routing_tutorial.raise_();routing_tutorial.activateWindow()


class RoutingWindow(QDialog):
    KINDS = ['CC', 'PROGRAM', 'NOTE ON', 'NOTE OFF', 'WAIT', 'OBS SCENE', 'OBS START REC', 'OBS STOP REC']

    def __init__(self):
        super().__init__(window, Qt.WindowType.Window)
        self.setWindowTitle('Ginja — Advanced MIDI Routing')
        self.resize(1040, 620)
        self.current = -1
        layout = QVBoxLayout(self)
        intro=make_label('One MIDI CC can trigger a sequence: change sounds, send notes, or control OBS. Create a rule, choose its trigger, then add actions.', 12, WHITE)
        intro.setWordWrap(True)
        layout.addWidget(intro)
        guide_button=TacticalButton('How MIDI Routing Works')
        guide_button.setCheckable(True)
        tutorial_button=TacticalButton('Illustrated MIDI Tutorial ↗')
        tutorial_button.clicked.connect(open_routing_tutorial)
        layout.addWidget(tutorial_button)
        layout.addWidget(guide_button)
        self.routing_guide=make_label('1. Click New Rule and name it. Enable the rule.\n2. Select the input device, MIDI channel and CC number your pedal sends. Trigger Value is the value that starts the sequence; Any Value accepts every value.\n3. Add actions and select the real output port for each MIDI action. Actions run top to bottom. Delay waits BEFORE that action; WAIT adds a pause.\n4. Click Save Rule. Press the pedal to run it. Test Sequence sends the actions immediately, without waiting for the trigger.\nExample: CC 20, channel 1, value 127 → send Program 5 to a synth → wait 100 ms → send CC 7/value 100.\nChannels are 1–16. CC, program and velocity values are 0–127. Each Note On should have a matching Note Off to avoid a held note. OBS actions require the OBS WebSocket connection. Value Changes suppresses repeats of the same value; a release then press can trigger again.', 11, MUTED)
        self.routing_guide.setWordWrap(True)
        self.routing_guide.hide()
        guide_button.toggled.connect(self.routing_guide.setVisible)
        layout.addWidget(self.routing_guide)
        splitter = QSplitter()
        self.rule_list = QListWidget()
        splitter.addWidget(self.rule_list)
        editor = QWidget()
        edit = QVBoxLayout(editor)
        form = QFormLayout()
        self.name = QLineEdit()
        self.enabled = QCheckBox('Rule enabled')
        self.input = QComboBox()
        self.input.setToolTip('Choose an explicit Xbox source for controller rules. Any MIDI input never includes Xbox.')
        self.input.addItem('Any connected MIDI input', '*')
        self.channel = self.spin(1, 16, 1)
        self.cc = self.spin(0, 127, 22)
        self.value = self.spin(-1, 127, 127)
        self.value.setSpecialValueText('Any value')
        self.edge = QCheckBox('Only trigger when the value changes (avoids repeated presses)')
        self.edge.setChecked(True)
        for title, field in [('Name', self.name), ('', self.enabled), ('Input', self.input), ('Channel (1–16)', self.channel), ('CC (0–127)', self.cc), ('Trigger value', self.value), ('', self.edge)]:
            form.addRow(title, field)
        edit.addLayout(form)
        edit.addWidget(make_label('Actions run top to bottom. Delay is before each action. Program numbers are 0–127.', 11, MUTED))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(['Action', 'Output port / OBS scene', 'Channel', 'CC / note / program', 'Value / velocity', 'Delay ms'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        edit.addWidget(self.table, 1)
        controls = QHBoxLayout()
        for title, callback in [('Add action', self.add_action), ('Remove action', self.remove_action), ('↑', lambda: self.move_action(-1)), ('↓', lambda: self.move_action(1)), ('Save rule', self.save_rule), ('Test sequence', self.test_rule)]:
            button = TacticalButton(title)
            button.clicked.connect(callback)
            controls.addWidget(button)
        edit.addLayout(controls)
        splitter.addWidget(editor)
        splitter.setSizes([220, 820])
        layout.addWidget(splitter, 1)
        row = QHBoxLayout()
        for title, callback in [('New rule', self.new_rule), ('Delete rule', self.delete_rule), ('Refresh ports', self.refresh_ports)]:
            button = TacticalButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(250)
        self.log.setMaximumHeight(120)
        layout.addWidget(self.log)
        layout.addWidget(CornerGrip(self), 0, Qt.AlignmentFlag.AlignRight)
        self.rule_list.currentRowChanged.connect(self.load_rule)
        self.refresh_ports()
        self.refresh_rules()

    @staticmethod
    def spin(low, high, value):
        widget = QSpinBox()
        widget.setRange(low, high)
        widget.setValue(value)
        return widget

    def refresh_ports(self):
        previous = self.input.currentData()
        self.input.clear()
        self.input.addItem('Any connected MIDI input', '*')
        try:
            for name in mido.get_input_names():
                self.input.addItem(name, name)
            self.outputs = mido.get_output_names()
        except Exception as error:
            self.outputs = []
            self.log.appendPlainText('MIDI port discovery: ' + str(error))
        for source in SOURCE_NAMES:
            self.input.addItem(source.replace(' [XInput]',' [Gamepad]'),source)
        index = self.input.findData(previous)
        if index >= 0:
            self.input.setCurrentIndex(index)

    def refresh_rules(self):
        self.rule_list.blockSignals(True)
        self.rule_list.clear()
        self.rule_list.addItems([rule['name'] for rule in router.rules])
        self.rule_list.blockSignals(False)
        if router.rules:
            self.rule_list.setCurrentRow(max(0, min(self.current, len(router.rules) - 1)))
            self.load_rule(self.rule_list.currentRow())

    def load_rule(self, index):
        self.current = index
        if not 0 <= index < len(router.rules):
            return
        rule = router.rules[index]
        self.name.setText(rule['name'])
        self.enabled.setChecked(rule['enabled'])
        input_name = rule.get('input', '*')
        found = self.input.findData(input_name)
        if found < 0:
            self.input.addItem(input_name + ' (disconnected)', input_name)
            found = self.input.count() - 1
        self.input.setCurrentIndex(found)
        self.channel.setValue(rule['channel'])
        self.cc.setValue(rule['cc'])
        self.value.setValue(rule['value'])
        self.edge.setChecked(rule.get('edge', True))
        self.table.setRowCount(0)
        for action in rule['actions']:
            self.add_action(action)

    def add_action(self, action=None):
        if not isinstance(action, dict):
            action = {'kind': 'CC', 'target': '', 'channel': 1, 'number': 0, 'value': 127, 'delay': 0}
        row = self.table.rowCount()
        self.table.insertRow(row)
        kind = QComboBox()
        kind.addItems(self.KINDS)
        kind.setCurrentText(action['kind'])
        target = QComboBox()
        target.setEditable(True)
        target.addItems(getattr(self, 'outputs', []))
        target.setCurrentText(action['target'])
        for column, widget in enumerate([kind, target, self.spin(1, 16, action['channel']), self.spin(0, 127, action['number']), self.spin(0, 127, action['value']), self.spin(0, 60000, action['delay'])]):
            self.table.setCellWidget(row, column, widget)
        def update_fields():
            midi = kind.currentText() in ('CC', 'PROGRAM', 'NOTE ON', 'NOTE OFF')
            target.setEnabled(midi or kind.currentText() == 'OBS SCENE')
            # Widgets are captured so moving table rows never changes the targets.
            for widget in fields:
                widget.setEnabled(midi)
            fields[2].setEnabled(midi and kind.currentText() != 'PROGRAM')
        fields = [self.table.cellWidget(row, column) for column in (2, 3, 4)]
        kind.currentTextChanged.connect(update_fields)
        update_fields()

    def actions(self):
        return [{'kind': self.table.cellWidget(row, 0).currentText(), 'target': self.table.cellWidget(row, 1).currentText(), 'channel': self.table.cellWidget(row, 2).value(), 'number': self.table.cellWidget(row, 3).value(), 'value': self.table.cellWidget(row, 4).value(), 'delay': self.table.cellWidget(row, 5).value()} for row in range(self.table.rowCount())]

    def remove_action(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def move_action(self, offset):
        row = self.table.currentRow()
        actions = self.actions()
        target = row + offset
        if row < 0 or not 0 <= target < len(actions):
            return
        actions[row], actions[target] = actions[target], actions[row]
        self.table.setRowCount(0)
        for action in actions:
            self.add_action(action)
        self.table.selectRow(target)

    def new_rule(self):
        router.rules.append({'id': uuid.uuid4().hex, 'name': 'New sequence', 'enabled': False, 'input': '*', 'channel': 1, 'cc': 22, 'value': 127, 'edge': True, 'actions': []})
        self.current = len(router.rules) - 1
        router.save()
        self.refresh_rules()

    def save_rule(self):
        if not 0 <= self.current < len(router.rules):
            return
        rule = router.rules[self.current]
        rule.update(name=self.name.text().strip() or 'Sequence', enabled=self.enabled.isChecked(), input=self.input.currentData(), channel=self.channel.value(), cc=self.cc.value(), value=self.value.value(), edge=self.edge.isChecked(), actions=self.actions())
        router.save()
        self.refresh_rules()
        refresh_route_inputs()
        self.log.appendPlainText('Rule saved')

    def test_rule(self):
        self.save_rule()
        if 0 <= self.current < len(router.rules):
            router.run(router.rules[self.current])

    def delete_rule(self):
        if 0 <= self.current < len(router.rules):
            router.rules.pop(self.current)
            router.save()
            self.refresh_rules()
            refresh_route_inputs()


def arrange_split_metrics(panels, bounds, anchor):
    if not panels:
        return
    # Use the original bar's position when possible, wrap within the screen.
    row_width = sum(panel.width() + 6 for _, panel in panels) - 6
    left = max(bounds.left() + 6, min(anchor.x(), bounds.right() - min(row_width, bounds.width() - 12) - 5))
    x, y, height = left, max(bounds.top() + 6, anchor.y()), 0
    for key, panel in panels:
        if x + panel.width() > bounds.right() - 5 and x > left:
            x, y, height = left, y + height + 6, 0
        panel.move(max(bounds.left(), min(x, bounds.right() - panel.width() + 1)),
                   max(bounds.top(), min(y, bounds.bottom() - panel.height() + 1)))
        panel.raise_()
        remember_overlay_geometry(panel, key)
        x += panel.width() + 6
        height = max(height, panel.height())


def place_new_popouts(panels, remember=True):
    if not panels:
        return
    screen = window.screen() or app.primaryScreen()
    if screen is None:
        return
    bounds = screen.availableGeometry()
    fresh = {key for key, _ in panels}
    occupied = [panel.frameGeometry() for key, panel in all_popout_items() + floating_dashboard_items()
                if key not in fresh and panel.isVisible()]
    if window.isVisible():
        occupied.append(window.frameGeometry())
    gap = 8
    for key, panel in panels:
        clamp_overlay_to_screen(panel)
        w, h = panel.width(), panel.height()
        xs = {bounds.left()+gap, max(bounds.left(), bounds.right()-w+1-gap)}
        ys = {bounds.top()+gap, max(bounds.top(), bounds.bottom()-h+1-gap)}
        for rect in occupied:
            xs.add(rect.right()+1+gap)
            xs.add(rect.left()-w-gap)
            ys.add(rect.bottom()+1+gap)
            ys.add(rect.top()-h-gap)
        candidates = [(x,y) for y in sorted(ys) for x in sorted(xs)
                      if x >= bounds.left() and y >= bounds.top()
                      and x+w-1 <= bounds.right() and y+h-1 <= bounds.bottom()]
        if candidates:
            def overlap(point):
                rect = QRectF(point[0], point[1], w, h)
                return sum(rect.intersected(QRectF(other)).width() *
                           rect.intersected(QRectF(other)).height() for other in occupied)
            x,y = min(candidates, key=lambda point: (overlap(point), point[1], point[0]))
            panel.move(x, y)
        occupied.append(panel.frameGeometry())
        panel.raise_()
        if remember:
            remember_overlay_geometry(panel, key)


def position_popouts(arrange=True):
    slots = all_popout_items()
    slots = [(key, panel) for key, panel in slots if panel.isVisible()]
    if not arrange:
        for key, panel in slots:
            clamp_overlay_to_screen(panel)
        return
    screen = window.screen() or app.primaryScreen()
    if screen is None:
        return
    bounds = screen.availableGeometry()
    left, top = bounds.left() + 6, bounds.top() + 6
    x, y, row_height = left, top, 0
    for key, panel in slots:
        clamp_overlay_to_screen(panel)
        width, height = panel.width(), panel.height()
        if x + width - 1 > bounds.right() - 5 and x > left:
            x, y, row_height = left, y + row_height + 6, 0
        panel.move(max(bounds.left(), min(x, bounds.right() - width + 1)),
                   max(bounds.top(), min(y, bounds.bottom() - height + 1)))
        panel.raise_()
        remember_overlay_geometry(panel, key)
        row_height = max(row_height, height)
        x += width + 6


def close_all_popouts():
    if 'settings_window' in globals():
        settings_window.scale_animator.cancel()
    overlays.set_mode(False)
    # Redock floating tools after the clicked button's signal has returned.
    if 'redock_dashboard_sections' in globals():
        QTimer.singleShot(0,redock_dashboard_sections)
    if 'journal' in globals():
        journal.record('Info','Overlays','All popouts closed; workspace selection retained')
        update_event_monitor()


def update_event_monitor():
    recent=list(reversed(journal.events))[:3]
    for index,line in enumerate(event_lines):
        if index>=len(recent):
            line.hide()
            continue
        event=recent[index]
        text=event['time'][11:19]+' · '+event['source']+' · '+event['message'].replace('\n',' ')
        line.setText(text)
        line.setToolTip(event['time']+' · '+event['level']+' · '+event['source']+'\n'+event['message'])
        color=RED if event['level']=='Error' else ORANGE if event['level']=='Warning' else GREEN if index==0 else MUTED
        set_label_style(line,color,11)
        line.show()
    if recent:
        events_status.setText(recent[0]['level'])
        set_label_style(events_status,RED if recent[0]['level']=='Error' else ORANGE if recent[0]['level']=='Warning' else GREEN,9)


def align_popouts():
    fit_popouts_to_screen()


class RigJournal:
    """Bounded persistent events; background log records reach Qt through a queue."""
    def __init__(self):
        self.events = deque(maxlen=2000)
        self.samples = deque(maxlen=600)
        self.pending = queue.Queue(maxsize=1000)
        self.previous = {}
        self.high_since = {}
        self.alerted = {}
        self.revision = 0
        root = os.path.dirname(settings.fileName()) if os.environ.get('QT_QPA_PLATFORM') == 'offscreen' else QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        self.path = os.path.join(root, 'rig-timeline.jsonl')
        try:
            os.makedirs(root, exist_ok=True)
            if os.path.exists(self.path):
                with open(self.path, encoding='utf-8') as stream:
                    for line in deque(stream, maxlen=2000):
                        try:
                            event = json.loads(line)
                            if all(key in event for key in ('time','level','source','message')):
                                self.events.append(event)
                        except (ValueError, TypeError):
                            pass
        except OSError:
            pass
        self.record('Info', 'Ginja', 'Monitoring session started')

    def record(self, level, source, message):
        event = dict(time=QDateTime.currentDateTime().toString(Qt.DateFormat.ISODateWithMs), level=level, source=source, message=str(message)[:2000])
        self.events.append(event)
        self.revision += 1
        try:
            if os.path.exists(self.path) and os.path.getsize(self.path) > 2_000_000:
                os.replace(self.path, self.path + '.previous')
            with open(self.path, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(event, ensure_ascii=False) + '\n')
        except OSError:
            pass

    def transition(self, source, value, level='Info'):
        if self.previous.get(source) != value:
            self.previous[source] = value
            self.record(level, source, value)

    def poll(self):
        for _ in range(100):
            try:
                level, source, message = self.pending.get_nowait()
                self.transition(source + ' error', message, level)
            except queue.Empty:
                break
        states = {
            'Audio': audio_display_name + (' connected' if audio_detected else ' disconnected'),
            'MIDI': (morningstar_name or 'MC6 disconnected') + (' · input open' if midi_port else ' · input unavailable'),
            'Ableton': ableton_status.text(),
            'OBS': obs_status.text(),
            'OBS WebSocket': 'Connected' if obs_connected else str(obs_bridge.property('connectionError') or 'Disconnected'),
            'OBS scene': obs_scene.toolTip() or obs_scene.text(),
            'OBS recording / streaming': 'Active' if obs_record.text() == '●' else 'Inactive',
        }
        for source, value in states.items():
            was_active=source in self.previous and not any(term in self.previous[source].lower() for term in ('disconnected','offline','unavailable'))
            inactive=any(term in value.lower() for term in ('disconnected','offline','unavailable'))
            self.transition(source,value,'Error' if 'error' in value.lower() else 'Warning' if inactive and was_active else 'Info')
        sample = dict(time=QDateTime.currentDateTime().toString(Qt.DateFormat.ISODateWithMs), CPU=cpu_gauge.value, RAM=ram_gauge.value, GPU=system_health_strip.percentages.get('gpu_usage'), VRAM=system_health_strip.percentages.get('gpu_vram'))
        self.samples.append(sample)
        now = time.monotonic()
        for metric in ('CPU','RAM','GPU','VRAM'):
            value = sample[metric]
            if value is not None and value >= preferences.get('alert_threshold', 95):
                self.high_since.setdefault(metric, now)
                if preferences.get('performance_alerts', False) and now - self.high_since[metric] >= 10 and now - self.alerted.get(metric, -1000) >= 60:
                    message = f'{metric} at {value:.0f}% for at least 10 seconds'
                    self.record('Warning', 'Performance', message)
                    self.alerted[metric] = now
                    if 'tray' in globals() and tray.isVisible():
                        tray.showMessage('Ginja · sustained load', message, QSystemTrayIcon.MessageIcon.Warning, 5000)
            else:
                self.high_since.pop(metric, None)
        if 'tray' in globals():
            values = ' | '.join(f'{key} {sample[key]:.0f}%' if sample[key] is not None else f'{key} —' for key in ('CPU','RAM','GPU','VRAM'))
            tray.setToolTip('Ginja Rig Monitor\n' + values + '\n' + states['Audio'] + '\n' + states['MIDI'])
        update_event_monitor()


class JournalLogHandler(logging.Handler):
    def emit(self, record):
        try:
            journal.pending.put_nowait(('Error' if record.levelno >= logging.ERROR else 'Warning', record.name, self.format(record)))
        except queue.Full:
            pass


class PerformancePlot(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(160)
        self.setToolTip('Up to 10 minutes of actual utilization; gaps indicate unavailable readings. CPU blue · RAM orange · GPU green · VRAM purple.')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(34, 12, max(1,self.width()-48), max(1,self.height()-40))
        for percent in (0,25,50,75,100):
            y = rect.bottom() - rect.height()*percent/100
            painter.setPen(QPen(QColor(BORDER),1))
            painter.drawLine(QPointF(rect.left(),y),QPointF(rect.right(),y))
            painter.setPen(QColor(MUTED))
            painter.drawText(QRectF(0,y-8,30,16),Qt.AlignmentFlag.AlignRight,str(percent))
        samples = list(journal.samples)
        for metric in ('CPU','RAM','GPU','VRAM'):
            path = QPainterPath()
            drawing = False
            for i,sample in enumerate(samples):
                value = sample[metric]
                if value is None:
                    drawing = False
                    continue
                point = QPointF(rect.left()+rect.width()*i/max(1,len(samples)-1),rect.bottom()-rect.height()*value/100)
                if drawing:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
                drawing = True
            painter.setPen(QPen(QColor(metric_color(metric)),2))
            painter.drawPath(path)
        painter.setPen(QColor(MUTED))
        painter.drawText(QRectF(rect.left(),rect.bottom()+5,rect.width(),22),Qt.AlignmentFlag.AlignLeft,'Recent history → now · % utilization')


class TroubleshootingWindow(QDialog):
    def __init__(self):
        super().__init__(window, Qt.WindowType.Window)
        self.setWindowTitle('Ginja — Troubleshooting Suite')
        self.resize(820,500)
        self.last_revision = -1
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        timeline = QWidget()
        tl = QVBoxLayout(timeline)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search events and error details…')
        self.level = QComboBox()
        self.level.addItems(['All levels','Info','Warning','Error'])
        self.source = QComboBox()
        self.source.addItem('All subsystems')
        for widget in (self.search,self.level,self.source):
            filters.addWidget(widget)
        tl.addLayout(filters)
        self.table = QTableWidget(0,4)
        self.table.setHorizontalHeaderLabels(['Time','Level','Subsystem','Details'])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(True)
        tl.addWidget(self.table)
        tl.addWidget(make_label('Latest 2,000 events · saved locally across sessions · newest first',10,MUTED))
        tabs.addTab(timeline,'Rig timeline')
        history_tab = QWidget()
        hl = QVBoxLayout(history_tab)
        self.latest = make_label('',13,WHITE,True)
        hl.addWidget(self.latest)
        self.plot = PerformancePlot()
        hl.addWidget(self.plot,1)
        hl.addWidget(make_label('CPU blue · RAM orange · GPU green · VRAM purple\nHistory covers this session, up to 10 minutes. Missing readings stay unavailable.',11,MUTED))
        tabs.addTab(history_tab,'Performance history')
        export = TacticalButton('Export report')
        export.clicked.connect(self.export)
        layout.addWidget(export,0,Qt.AlignmentFlag.AlignRight)
        layout.addWidget(CornerGrip(self),0,Qt.AlignmentFlag.AlignRight)
        self.search.textChanged.connect(lambda: self.refresh(True))
        self.level.currentTextChanged.connect(lambda: self.refresh(True))
        self.source.currentTextChanged.connect(lambda: self.refresh(True))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)

    def refresh(self, force=False):
        if not self.isVisible() and not force:
            return
        if force or journal.revision != self.last_revision:
            current = self.source.currentText()
            choices = ['All subsystems'] + sorted({event['source'] for event in journal.events})
            self.source.blockSignals(True)
            self.source.clear()
            self.source.addItems(choices)
            self.source.setCurrentText(current if current in choices else choices[0])
            self.source.blockSignals(False)
            query = self.search.text().lower()
            rows = [event for event in reversed(journal.events) if (self.level.currentIndex()==0 or event['level']==self.level.currentText()) and (self.source.currentIndex()==0 or event['source']==self.source.currentText()) and query in (' '.join(str(value) for value in event.values())).lower()]
            self.table.setRowCount(len(rows))
            for row,event in enumerate(rows):
                for column,key in enumerate(('time','level','source','message')):
                    item = QTableWidgetItem(event[key])
                    item.setToolTip(event[key])
                    if key=='level':
                        item.setForeground(QColor(RED if event[key]=='Error' else ORANGE if event[key]=='Warning' else GREEN))
                    self.table.setItem(row,column,item)
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
            self.table.resizeRowsToContents()
            self.last_revision = journal.revision
        if journal.samples:
            sample = journal.samples[-1]
            self.latest.setText('   '.join(f'{key} {sample[key]:.0f}%' if sample[key] is not None else f'{key} —' for key in ('CPU','RAM','GPU','VRAM')))
        self.plot.update()

    def export(self):
        path,_ = QFileDialog.getSaveFileName(self,'Export troubleshooting report','Ginja-rig-report.json','JSON report (*.json);;Event timeline CSV (*.csv)')
        if not path:
            return
        try:
            if path.lower().endswith('.csv'):
                import csv
                with open(path,'w',newline='',encoding='utf-8-sig') as stream:
                    writer=csv.DictWriter(stream,fieldnames=['time','level','source','message'])
                    writer.writeheader()
                    writer.writerows(journal.events)
            else:
                with open(path,'w',encoding='utf-8') as stream:
                    json.dump(dict(events=list(journal.events),performance=list(journal.samples)),stream,indent=2,ensure_ascii=False)
            journal.record('Info','Troubleshooting','Report exported')
        except OSError as error:
            journal.record('Error','Troubleshooting',str(error))
            QMessageBox.warning(self,'Export failed',str(error))


def set_startup(enabled):
    if sys.platform != 'win32':
        return False
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
            if enabled:
                executable = sys.executable
                if executable.lower().endswith('python.exe'):
                    candidate = executable[:-10] + 'pythonw.exe'
                    if os.path.exists(candidate):
                        executable = candidate
                startup_command = f'"{executable}"' if getattr(sys,'frozen',False) else f'"{executable}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(key,'GinjaRigMonitor',0,winreg.REG_SZ,startup_command)
            else:
                try:
                    winreg.DeleteValue(key,'GinjaRigMonitor')
                except FileNotFoundError:
                    pass
        journal.record('Info','Settings','Windows startup ' + ('enabled' if enabled else 'disabled'))
        return True
    except OSError as error:
        journal.record('Error','Settings','Startup setting failed: ' + str(error))
        QMessageBox.warning(settings_window,'Startup setting',str(error))
        return False


def show_dashboard():
    window.showNormal()
    window.raise_()
    window.activateWindow()


def quit_ginja():
    window.force_exit = True
    window.close()


def apply_tray():
    was_visible=tray.isVisible()
    enabled = preferences.get('tray_enabled',False) and QSystemTrayIcon.isSystemTrayAvailable()
    tray.setVisible(enabled)
    app.setQuitOnLastWindowClosed(not enabled)
    if was_visible and not enabled and not window.isVisible():
        show_dashboard()


def build_head_icon():
    image=QPixmap(asset_path('Ginja Head.png'))
    if image.isNull():
        return QIcon()
    tile=QPixmap(128,128)
    tile.fill(Qt.GlobalColor.transparent)
    painter=QPainter(tile)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    fitted=image.scaled(128,128,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
    painter.drawPixmap((128-fitted.width())//2,(128-fitted.height())//2,fitted)
    painter.end()
    return QIcon(tile)


def hardware_app_path(key):
    chosen=settings.value('hardware/app/'+key,'')
    if chosen and os.path.isfile(chosen):return chosen
    if key=='focusrite':
        for base in (os.environ.get('ProgramFiles',r'C:\Program Files'),os.environ.get('ProgramFiles(x86)',r'C:\Program Files (x86)')):
            for folder,filename in (('Focusrite Control','Focusrite Control.exe'),('Focusrite Control 2','Focusrite Control 2.exe')):
                path=os.path.join(base,'Focusrite',folder,filename)
                if os.path.isfile(path):return path
    return ''

def open_hardware_manager(kind):
    key='morningstar' if kind=='controller' else 'focusrite' if 'focusrite' in audio_display_name.lower() else 'quantum' if any(term in audio_display_name.lower() for term in ('quantum','presonus')) else 'generic'
    path=hardware_app_path(key)
    if path:
        success,_=QProcess.startDetached(path,[],os.path.dirname(path))
        if not success:
            QMessageBox.warning(window,'Hardware Link','Could Not Open The Selected Control App. Check Its Location In Settings → Devices.')
        return
    if key=='morningstar':
        QDesktopServices.openUrl(QUrl('https://editor.morningstar.io/'))
        return
    settings_window.show();settings_window.raise_()
    settings_window.findChild(QTabWidget).setCurrentWidget(settings_window.devices_tab)
    settings_window.hardware_paths[key].setFocus()


class SettingsWindow(QDialog):
    def __init__(self):
        super().__init__(window, Qt.WindowType.Window)
        self.setWindowTitle('Ginja — Settings')
        self.resize(560, 470)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        appearance = QWidget()
        form = QFormLayout(appearance)
        self.dashboard_opacity = RoutingWindow.spin(25, 100, preferences['dashboard_opacity'])
        self.opacity = RoutingWindow.spin(25, 100, preferences['opacity'])
        self.background = RoutingWindow.spin(10, 100, preferences['background'])
        self.text_scale = RoutingWindow.spin(85, 125, preferences['text_scale'])
        self.overlay_text_scale = RoutingWindow.spin(75, 150, preferences.get('overlay_text_scale',100))
        self.dial_size = RoutingWindow.spin(12, 34, preferences['dial_size'])
        self.overlay_size = QSlider(Qt.Orientation.Horizontal)
        self.overlay_size.setRange(POPOUT_SCALE_MIN, POPOUT_SCALE_MAX)
        self.overlay_size.setValue(preferences['overlay_size'])
        self.overlay_size.setTracking(False)
        self.overlay_size.setMinimumWidth(100)
        style_popout_slider(self.overlay_size)
        self.overlay_size.setAccessibleName('Popout size percent')
        self.scale_animator = PopoutScaleAnimator(self)
        self.overlay_size_value = make_label(f"{self.overlay_size.value()}%", 12, BLUE, True)
        self.overlay_size.sliderMoved.connect(lambda value: self.overlay_size_value.setText(f'{value}%'))
        dial_row = QHBoxLayout()
        dial_row.addWidget(self.overlay_size)
        dial_row.addWidget(self.overlay_size_value)
        self.reset_overlay_size = TacticalButton('Restore Default')
        self.reset_overlay_size.setFixedSize(104,32)
        self.reset_overlay_size.clicked.connect(lambda: self.overlay_size.setValue(69))
        dial_row.addWidget(self.reset_overlay_size)
        self.align_button = TacticalButton('Align')
        self.align_button.setFixedSize(104,32)
        self.align_button.setToolTip('Arrange visible popouts on the dashboard monitor; shrink only if needed to fit')
        self.align_button.clicked.connect(lambda: align_popouts())
        dial_row.addWidget(self.align_button)
        self.overlay_size.valueChanged.connect(self.preview_overlay_size)
        dial_row.addStretch()
        self.system_dials = QCheckBox('Show small utilization dials in system overlay')
        self.system_dials.setChecked(preferences['system_dials'])
        self.system_in_mode = QCheckBox('Include Main System Popout in selected popouts')
        self.system_in_mode.setChecked(preferences['system_in_mode'])
        self.locked = QCheckBox('Lock overlay movement and resizing')
        self.locked.setChecked(preferences['locked'])
        form.addRow('Dashboard opacity (%)', self.dashboard_opacity)
        form.addRow('Overlay opacity (%)', self.opacity)
        form.addRow('Overlay background (%)', self.background)
        form.addRow('Dashboard Text Size (%)', self.text_scale)
        form.addRow('Overlay Text Size (%)', self.overlay_text_scale)
        form.addRow('Small dial diameter (px)', self.dial_size)
        form.addRow('Popout size (45–225%)', dial_row)
        form.addRow('', self.system_dials)
        form.addRow('', self.system_in_mode)
        form.addRow('', self.locked)
        self.selected = {}
        for section in dashboard_sections:
            check = QCheckBox(section.title)
            check.setChecked(section.section_id in preferences['selected'])
            self.selected[section.section_id] = check
            form.addRow('Overlay card', check)
        form.addRow(make_label('Close or press Esc on an overlay to return it. Unlock in Settings to move and resize.', 11, MUTED))
        tabs.addTab(appearance, 'Appearance / overlays')
        dashboard_tab=QWidget()
        dashboard_form=QVBoxLayout(dashboard_tab)
        note=make_label('Choose Which Cards Appear In Advanced View. Basic View Shows Only System Health. Hidden Cards Keep Monitoring And Can Still Pop Out.',11,MUTED)
        note.setWordWrap(True)
        dashboard_form.addWidget(note)
        self.dashboard_checks={}
        for section in dashboard_sections:
            check=QCheckBox({'audio':'Audio Interface','controller':'MIDI Monitor','ableton':'Ableton Live','obs':'OBS Studio','gaming':'Gaming / Network','events':'Event Monitor','discord':'Discord'}.get(section.section_id,section.title))
            check.setChecked(section.section_id in preferences['dashboard_selected'])
            self.dashboard_checks[section.section_id]=check
            check.toggled.connect(self.preview_dashboard)
            dashboard_form.addWidget(check)
        dashboard_form.addStretch()
        tabs.addTab(dashboard_tab,'Dashboard')
        obs_tab = QWidget()
        obs_form = QFormLayout(obs_tab)
        self.host = QLineEdit(OBS_HOST)
        self.port = RoutingWindow.spin(1, 65535, OBS_PORT)
        self.password = QLineEdit(OBS_PASSWORD)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        obs_form.addRow('OBS host', self.host)
        obs_form.addRow('OBS port', self.port)
        obs_form.addRow('OBS password', self.password)
        obs_form.addRow(make_label('OBS → Tools → WebSocket Server Settings. The password is kept in memory for this run.', 11, MUTED))
        tabs.addTab(obs_tab, 'OBS connection')
        devices = QWidget()
        devices_form = QVBoxLayout(devices)
        self.device_status = make_label('', 12)
        devices_form.addWidget(self.device_status)
        devices_form.addWidget(make_label('Disconnected hardware cards disappear from the dashboard. Routing rules remain saved.', 11, MUTED))
        model_row=QHBoxLayout()
        model_row.addWidget(make_label('Focusrite Model Label',10,MUTED))
        self.focusrite_model=QLineEdit(settings.value('hardware/model/focusrite','Scarlett 18i20'))
        self.focusrite_model.setToolTip('Used when the Windows driver reports only Focusrite USB Audio. Set this to your actual model.')
        self.focusrite_model.editingFinished.connect(lambda:(settings.setValue('hardware/model/focusrite',self.focusrite_model.text().strip()),refresh_hardware()))
        model_row.addWidget(self.focusrite_model,1)
        devices_form.addLayout(model_row)
        self.devices_tab=devices
        self.hardware_paths={}
        devices_form.addWidget(make_label('Hardware Links · Choose A Control App For Each Device',11,BLUE,True))
        for key,title in (('focusrite','Focusrite Control'),('quantum','Quantum Control App'),('morningstar','Morningstar Editor'),('generic','Other Interface')):
            row=QHBoxLayout()
            row.addWidget(make_label(title,10,MUTED))
            path=QLineEdit(hardware_app_path(key))
            path.setReadOnly(True)
            path.setPlaceholderText('Web Editor' if key=='morningstar' else 'Choose App')
            self.hardware_paths[key]=path
            row.addWidget(path,1)
            browse=TacticalButton('Browse');browse.clicked.connect(lambda checked=False,k=key:self.choose_hardware_app(k));row.addWidget(browse)
            reset=TacticalButton('Reset');reset.clicked.connect(lambda checked=False,k=key:self.reset_hardware_app(k));row.addWidget(reset)
            devices_form.addLayout(row)
        devices_form.addStretch()
        tabs.addTab(devices, 'Devices')
        monitoring=QWidget()
        monitoring_form=QFormLayout(monitoring)
        self.tray_enabled=QCheckBox('Show in system tray · keep monitoring when dashboard closes')
        self.tray_enabled.setChecked(preferences.get('tray_enabled',False))
        self.startup_enabled=QCheckBox('Launch Ginja at Windows startup')
        self.startup_enabled.setChecked(preferences.get('startup_enabled',False))
        self.performance_alerts=QCheckBox('Alert for sustained high utilization')
        self.performance_alerts.setChecked(preferences.get('performance_alerts',False))
        self.alert_threshold=RoutingWindow.spin(50,100,preferences.get('alert_threshold',95))
        monitoring_form.addRow(self.tray_enabled)
        monitoring_form.addRow(self.startup_enabled)
        monitoring_form.addRow(self.performance_alerts)
        monitoring_form.addRow('Load threshold (%)',self.alert_threshold)
        monitoring_form.addRow(make_label('Alerts require 10 seconds above the threshold, with a 60-second cooldown. Move the app to its permanent folder before enabling startup.',11,MUTED))
        monitoring_form.addRow(TacticalButton('Technology Suite'))
        monitoring_form.itemAt(monitoring_form.count()-1).widget().clicked.connect(lambda:(features.show(),features.raise_()))
        tabs.addTab(monitoring,'Monitoring / startup')
        overlay_tab=QWidget()
        overlay_form=QVBoxLayout(overlay_tab)
        self.system_readings={}
        overlay_form.addWidget(make_label('Choose Which Readings Appear In The System Popout',13,WHITE,True))
        for metric in ('CPU','RAM','GPU','VRAM','FPS'):
            check=QCheckBox(metric)
            check.setChecked(metric in preferences.get('system_metrics',['CPU','RAM','GPU','VRAM','FPS']))
            self.system_readings[metric]=check
            check.toggled.connect(self.preview_system_readings)
            overlay_form.addWidget(check)
        overlay_form.addWidget(make_label('Changes Apply Immediately. The Bar Fits Your Selected Readings. FPS Requires PresentMon Capture; Unavailable Values Show A Dash.',11,MUTED))
        overlay_form.addStretch()
        tabs.addTab(overlay_tab,'System Overlay')
        apply_button = TacticalButton('Apply settings')
        apply_button.clicked.connect(self.apply)
        layout.addWidget(apply_button)
        layout.addWidget(CornerGrip(self), 0, Qt.AlignmentFlag.AlignRight)

    def preview_system_readings(self,*args):
        preferences['system_metrics']=[metric for metric,check in self.system_readings.items() if check.isChecked()]
        settings.setValue('appearance',json.dumps(preferences))
        system_overlay.apply_options(True)
        position_popouts(False)
        if 'journal' in globals():
            journal.record('Info','Settings','System Overlay Readings: '+(', '.join(preferences['system_metrics']) or 'None'))

    def choose_hardware_app(self,key):
        path,_=QFileDialog.getOpenFileName(self,'Choose Hardware Control App','','Windows Applications (*.exe)')
        if path:
            settings.setValue('hardware/app/'+key,path)
            self.hardware_paths[key].setText(path)

    def reset_hardware_app(self,key):
        settings.remove('hardware/app/'+key)
        self.hardware_paths[key].setText(hardware_app_path(key))

    def preview_dashboard(self, *args):
        preferences['dashboard_selected']=[key for key,check in self.dashboard_checks.items() if check.isChecked()]
        settings.setValue('appearance',json.dumps(preferences))
        if 'features' in globals():
            features.update_profile_buttons()
        dashboard_grid.reflow()
        dashboard_surface.refresh()
        QTimer.singleShot(0,fit_dashboard)

    def sync_overlay_size_controls(self, value):
        value = max(POPOUT_SCALE_MIN, min(POPOUT_SCALE_MAX, int(value)))
        previous = self.overlay_size.blockSignals(True)
        if self.overlay_size.value() != value:
            self.overlay_size.setValue(value)
        self.overlay_size.blockSignals(previous)
        self.overlay_size_value.setText(f'{value}%')
        if 'workspace_window' in globals():
            workspace_window.sync_size(value)
        if 'dashboard_size_dial' in globals():
            previous = dashboard_size_dial.blockSignals(True)
            if dashboard_size_dial.value() != value:
                dashboard_size_dial.setValue(value)
            dashboard_size_dial.blockSignals(previous)
            dashboard_size_dial.update()
        if 'scale_preset_buttons' in globals():
            for preset,button in scale_preset_buttons.items():
                if button.isChecked() != (preset == value):
                    button.setChecked(preset == value)

    def preview_overlay_size(self, value, force_resize=False, fit_screen=False):
        value = max(POPOUT_SCALE_MIN, min(POPOUT_SCALE_MAX, int(value)))
        changed = preferences['overlay_size'] != value
        preferences['overlay_size'] = value
        self.sync_overlay_size_controls(value)
        if changed or force_resize:
            self.scale_animator.request(value,fit_screen=fit_screen)

    def resize_visible_popouts(self):
        self.scale_animator.request(preferences['overlay_size'])

    def apply(self):
        global OBS_HOST, OBS_PORT, OBS_PASSWORD, obs_connected, obs_client
        startup=self.startup_enabled.isChecked()
        if startup != preferences.get('startup_enabled',False):
            if set_startup(startup):
                preferences['startup_enabled']=startup
            else:
                self.startup_enabled.setChecked(preferences.get('startup_enabled',False))
        preferences.update(system_metrics=[metric for metric,check in self.system_readings.items() if check.isChecked()],tray_enabled=self.tray_enabled.isChecked(),performance_alerts=self.performance_alerts.isChecked(),alert_threshold=self.alert_threshold.value())
        if 'tray' in globals():
            apply_tray()
        if 'journal' in globals():
            journal.record('Info','Settings','Monitoring / appearance settings applied')
        previous_selection = set(preferences['selected'])
        set_values_only(not self.system_dials.isChecked())
        preferences.update(dial_size=self.dial_size.value(), overlay_size=self.overlay_size.value(), system_dials=self.system_dials.isChecked(), system_in_mode=self.system_in_mode.isChecked(), dashboard_opacity=self.dashboard_opacity.value(), opacity=self.opacity.value(), background=self.background.value(), text_scale=self.text_scale.value(), overlay_text_scale=self.overlay_text_scale.value(), locked=self.locked.isChecked(), selected=[key for key, value in self.selected.items() if value.isChecked()])
        settings.setValue('appearance', json.dumps(preferences))
        OBS_HOST, OBS_PORT, OBS_PASSWORD = self.host.text().strip() or 'localhost', self.port.value(), self.password.text()
        settings.setValue('obs/host', OBS_HOST)
        settings.setValue('obs/port', OBS_PORT)
        if obs_client:
            try:
                obs_client.ws.close()
            except Exception:
                pass
        obs_client, obs_connected = None, False
        apply_text_scale()
        apply_dial_sizes()
        overlays.apply()
        window.setWindowOpacity(preferences['dashboard_opacity'] / 100)
        popup.apply_options()
        for section in dashboard_sections:
            section.popout.apply_options(False)
        system_overlay.apply_options(False)
        dashboard_surface.refresh()
        if overlays.active or overlays.requested_keys:
            selected_keys = set(preferences['selected'])
            overlays.requested_keys.difference_update(previous_selection - selected_keys)
            overlays.requested_keys.update(selected_keys - previous_selection)
            if overlays.include_system:
                if overlays.all_cards or preferences['system_in_mode']:
                    system_overlay.show_overlay()
                else:
                    system_overlay.close()
            for section in dashboard_sections:
                if section.detached and not overlays.all_cards and section.section_id not in preferences['selected']:
                    section.popout.close()
                elif section.available and not section.detached and section.section_id in overlays.requested_keys and section.section_id in selected_keys:
                    section.show_popout()
        QTimer.singleShot(0, fit_dashboard)


def apply_text_scale():
    main_roots=[content]+[section.body for section in globals().get('main_dashboard_sections',{}).values() if section.detached]
    for root in main_roots + [popup] + [section.popout.compact_card for section in dashboard_sections if hasattr(section.popout, 'compact_card')]:
        for label in root.findChildren(QLabel):
            if label.property('fixedControlLabel'):
                continue
            base = label.property('baseStyle')
            if base is None:
                base = label.styleSheet()
                label.setProperty('baseStyle', base)
            label.setStyleSheet(re.sub(r'font-size:\s*(\d+)px', lambda match: f"font-size: {max(8, round(int(match.group(1)) * (preferences['text_scale'] if root in main_roots else preferences.get('overlay_text_scale',100)) / 100))}px", base))
    for section in dashboard_sections:
        if hasattr(section.header,'center_identity'):
            identity=section.header.center_identity
            identity.layout().activate()
            section.header.setMinimumHeight(max(46,identity.layout().minimumSize().height()+2))


def native_dock_height():
    if 'navigation_dock' not in globals():
        return 0
    # Only the navigation/status masthead remains fixed above the scrollable workbench.
    return navigation_dock.sizeHint().height() + max(0, outer_layout.spacing())


def fit_dashboard():
    if (not window.isVisible() or globals().get('_closing',False)
            or window.isMaximized() or window.isFullScreen() or window.isMinimized()):
        return
    screen = window.screen() or app.primaryScreen()
    if screen is None:
        return
    available = screen.availableGeometry()
    size = dashboard_surface.natural_size()
    frame_extra = max(0, window.frameGeometry().height() - window.height())
    target = round(size.height() * min(1.5,window.width() / max(1, size.width()))) + native_dock_height()
    max_height = max(window.minimumHeight(), available.bottom() - max(available.top(), window.frameGeometry().top()) - frame_extra - 5)
    window.resize(window.width(), max(window.minimumHeight(), min(target, max_height)))
    dashboard_surface.refresh()


route_inputs = {}

def refresh_route_inputs():
    try:
        names = mido.get_input_names()
    except Exception:
        names = []
    wanted = set(names)  # Monitor keyboard notes as well as controller CCs.
    for rule in router.rules:
        if rule.get('enabled'):
            wanted.update(names if rule.get('input', '*') in ('*', '') else [rule['input']])
    wanted.discard(morningstar_name)
    for name in list(route_inputs):
        if name not in wanted or name not in names:
            route_inputs.pop(name).close()
    for name in wanted.intersection(names):
        if name not in route_inputs:
            try:
                route_inputs[name] = mido.open_input(name)
            except Exception as error:
                router.events.put('Input unavailable: ' + name + ': ' + str(error))


def poll_route_inputs():
    for name, port in list(route_inputs.items()):
        try:
            for message in port.iter_pending():
                router.handle(message, name)
                update_midi_message(message, name)
        except Exception:
            port.close()
            route_inputs.pop(name, None)


def refresh_hardware():
    global audio_devices, host_apis, audio_device, audio_host, audio_detected
    global audio_display_name, audio_image_file, audio_accent
    global midi_devices, morningstar_name, morningstar_detected, midi_port
    try:
        audio_device, audio_host = discover_audio_interface()
        audio_detected = audio_device is not None
        audio_display_name, audio_image_file, audio_accent = identify_audio_interface()
    except Exception as error:
        if 'journal' in globals():
            journal.transition('Audio error',str(error),'Error')
        audio_detected = False
        audio_status.setToolTip(str(error))
    audio_section.accent = audio_accent
    audio_title=audio_display_name
    model=''
    if 'focusrite' in audio_title.lower():
        match=re.search(r'(?:\d+i\d+|Solo)',audio_title,re.I)
        model='Scarlett '+match.group() if match else settings.value('hardware/model/focusrite','Scarlett 18i20') if audio_image_file=='Focusrite 18i20 New.png' else ''
        audio_title='Focusrite'
    elif any(term in audio_title.lower() for term in ('quantum','presonus')):
        audio_title='PreSonus'
        model='Quantum HD8' if 'hd8' in audio_display_name.lower() else audio_display_name
    audio_name_label.setText(audio_title if audio_detected else 'Audio Interface')
    audio_model_label.setText(model if audio_detected else '')
    audio_name_label.setToolTip(audio_display_name)
    pixmap = QPixmap(asset_path(audio_image_file)) if audio_detected and audio_image_file else QPixmap()
    audio_image.setPixmap(pixmap)
    audio_image.setVisible(not pixmap.isNull())
    audio_status.setText('● CONNECTED' if audio_detected else '● OFFLINE')
    set_label_style(audio_status, GREEN if audio_detected else MUTED)
    for label, text in [(rate_value, format_rate(audio_device['default_samplerate']) if audio_detected else '--'), (host_value, clean_host_name(audio_host) if audio_detected else '--'), (outputs_value, str(audio_device['max_output_channels']) if audio_detected else '--'), (latency_value, milliseconds(audio_device['default_low_output_latency']) if audio_detected else '--')]:
        label.setText(text)
    try:
        midi_devices = mido.get_input_names()
    except Exception:
        midi_devices = []
    found = next((name for name in midi_devices if is_morningstar_port(name)), None)
    if found != morningstar_name or (found and midi_port is None):
        if midi_port:
            midi_port.close()
        midi_port = None
        morningstar_name = found
        if found:
            if found in route_inputs:
                route_inputs.pop(found).close()
            try:
                midi_port = mido.open_input(found)
                midi_status.setToolTip(found)
            except Exception as error:
                midi_status.setToolTip(str(error))
    if found != globals().get('last_morningstar'):
        router.previous.clear()
    globals()['last_morningstar'] = found
    morningstar_detected = found is not None
    if morningstar_detected and popup.isVisible():
        popup.close()
        QTimer.singleShot(0, show_popup)
    refresh_route_inputs()
    monitored=bool(midi_port or route_inputs)
    midi_name.setText('Morningstar' if found else 'MIDI Input')
    midi_model_label.setText('MC6 Pro' if found else (midi_devices[0] if midi_devices else ''))
    artwork_slot.setVisible(bool(found))
    midi_status.setText('● ACTIVE' if monitored else '● DETECTED' if midi_devices else '● OFFLINE')
    set_label_style(midi_status, GREEN if monitored else YELLOW if midi_devices else MUTED)
    changed = False
    for section, available in [(audio_section, True), (controller_section, bool(midi_devices))]:
        if section.available != available:
            section.available = available
            changed = True
            if not available and section.detached:
                section.popout.close()
            elif available and section.section_id in overlays.requested_keys and overlays.selected(section.section_id):
                overlays.open_choice(section.section_id)
    # Availability changes require a new layout; unchanged devices do not.
    if changed:
        dashboard_grid.reflow()
    settings_window.device_status.setText('Audio: ' + (audio_display_name if audio_detected else 'disconnected') + '\nMorningstar: ' + (found or 'disconnected'))
    refresh_route_inputs()
    if changed:
        QTimer.singleShot(0, fit_dashboard)


def clean_shutdown():
    if globals().get('_closing',False):
        return
    globals()['_closing']=True
    if 'redock_dashboard_sections' in globals():
        redock_dashboard_sections(refresh=False)
    if 'settings_window' in globals():
        settings_window.scale_animator.cancel()
    if 'features' in globals():
        features.shutdown()
    if 'journal' in globals():
        journal.record('Info','Ginja','Monitoring session ended')
        journal_timer.stop()
        troubleshooting_window.timer.stop()
        troubleshooting_window.close()
        tray.hide()
    if 'peripheral_monitor' in globals():
        peripheral_monitor.shutdown()
    if 'native_monitor' in globals():
        native_monitor.shutdown()
    if 'weather_monitor' in globals():weather_monitor.shutdown()
    if 'xbox_monitor' in globals():
        xbox_monitor.shutdown()
    router.shutdown()
    audio_discovery.shutdown()
    if hardware_details:
        hardware_details.timeout.stop()
        hardware_details.process.kill()
    if hardware_sensors:
        hardware_sensors.timer.stop()
        hardware_sensors.cpu_timer.stop()
        hardware_sensors.process.kill()
        hardware_sensors.cpu_process.kill()
    for section in dashboard_sections:
        if section.detached:
            section.popout.close()
            section.return_to_dashboard()
    for port in list(route_inputs.values()) + ([midi_port] if midi_port else []):
        try:
            port.close()
        except Exception:
            pass
    popup.close()
    if 'clock_overlay' in globals():
        clock_overlay.close()
    if 'weather_overlay' in globals():weather_overlay.close()
    for _, panel in system_popout_items():
        if panel.isVisible():
            panel.close()
    if 'workspace_window' in globals():
        workspace_window.close()
    settings_window.close()
    routing_window.close()


def make_undock_button(title):
    button = QPushButton('Pop ↗')
    button.setFixedSize(51, 22)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setStyleSheet('QPushButton { background: #122B3A; color: #9ADFFF; border: 1px solid #4389AC; border-radius: 3px; font-size: 10px; font-weight: 700; padding: 0; } QPushButton:hover, QPushButton:focus { background: #1B4960; border-color: #8DDCFF; color: white; }')
    button.setAccessibleName('Undock ' + title)
    button.setToolTip('Undock this monitor into its own floating window')
    return button


class CollapsibleSection(QFrame):
    """Always-visible compact card; its header supports dragging and detaching."""
    def __init__(self, header_layout, body, accent=BLUE, parent=None):
        super().__init__(parent)
        self.title = " / ".join(header_layout.itemAt(i).widget().text()
                                for i in range(header_layout.count())
                                if isinstance(header_layout.itemAt(i).widget(), QLabel)
                                and not header_layout.itemAt(i).widget().text().startswith("●"))
        self.setAcceptDrops(True)
        self.detached = False
        self.available = True
        self.setObjectName("collapsibleSection")
        self.accent = accent
        self.setStyleSheet("QFrame#collapsibleSection { background: transparent; border: none; } QWidget { background: transparent; }")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.expanded_content=QWidget(self)
        self.root_layout=QVBoxLayout(self)
        self.root_layout.setContentsMargins(0,0,0,0)
        self.root_layout.setSpacing(0)
        self.root_layout.addWidget(self.expanded_content)
        self.content_layout = QVBoxLayout(self.expanded_content)
        self.content_layout.setContentsMargins(3, 3, 18, 3)
        self.content_layout.setSpacing(0)
        self.header = DraggableHeader(self)
        self.header.setMinimumHeight(17)
        self.header.setCursor(Qt.CursorShape.OpenHandCursor)
        self.header.setStyleSheet(f"QPushButton {{ background: transparent; border: none; padding: 0; }} QPushButton:hover {{ background: #141414; }}")
        header_layout.setContentsMargins(8, 1, 2, 1)
        self.header.setLayout(header_layout)
        for i in range(header_layout.count()):
            widget = header_layout.itemAt(i).widget()
            if widget:
                widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 6, 0)
        header_row.setSpacing(3)
        header_row.addWidget(self.header, 1)
        self.popout_button = make_undock_button(self.title)
        header_row.addWidget(self.popout_button)
        self.body = body
        self.content_layout.addLayout(header_row)
        self.content_layout.addWidget(body)
        self.placeholder = make_label(self.title + "  •  FLOATING", 10, MUTED, True)
        self.placeholder.setContentsMargins(8, 5, 8, 5)
        self.placeholder.hide()
        self.popout = OverlayWindow(self)
        self.popout_button.clicked.connect(lambda: overlays.toggle_card(self))
        self.header.setToolTip("Drag to rearrange")
        self.header.setAccessibleName("Drag " + self.title)
        self.is_compact=False
        self.compact_bar=QWidget(self)
        compact_layout=QHBoxLayout(self.compact_bar)
        compact_layout.setContentsMargins(8,3,21,3)
        compact_layout.setSpacing(5)
        self.compact_title=make_label(self.title,10,self.accent,True)
        self.compact_title.setFixedWidth(105)
        self.compact_title.setWordWrap(False)
        self.compact_values=make_label('',9,WHITE)
        self.compact_values.setWordWrap(False)
        self.compact_values.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.compact_status=make_label('',8,GREEN)
        self.compact_status.setFixedWidth(76)
        self.compact_status.setWordWrap(False)
        compact_layout.addWidget(self.compact_title)
        compact_layout.addWidget(self.compact_values,1)
        compact_layout.addWidget(self.compact_status)
        compact_popout = make_undock_button(self.title)
        self.compact_popout_button = compact_popout
        compact_popout.clicked.connect(lambda: overlays.toggle_card(self))
        compact_layout.addWidget(compact_popout)
        self.root_layout.addWidget(self.compact_bar)
        self.compact_bar.hide()
        self.compact_button=QPushButton('−',self)
        self.compact_button.setFixedSize(13,13)
        self.compact_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compact_button.setStyleSheet('QPushButton { background: #03070B; color: #A9BEC9; border: none; font-size: 12px; } QPushButton:hover { color: #00E676; }')
        self.compact_button.setToolTip('Minimize To Numerical Status Bar')
        self.compact_button.clicked.connect(lambda:self.set_compact(not self.is_compact))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'compact_button'):
            self.compact_button.move(self.width()-16,self.height()-16)
            self.compact_button.raise_()
            if self.is_compact and hasattr(self,'compact_values'):
                QTimer.singleShot(0,self.sync_compact)
        if hasattr(self,'left_brand'):
            self.left_brand.move(12,round((self.height()-self.left_brand.height())/2))
            self.left_brand.raise_()
            if hasattr(self.header,'title_center_target'):
                QTimer.singleShot(0,self.header.align_title_to_target)

    def set_compact(self,enabled,save=True,refresh=True):
        self.is_compact=bool(enabled)
        if self.is_compact:
            self.setFixedHeight(28)
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
        self.expanded_content.setVisible(not self.is_compact)
        self.compact_bar.setVisible(self.is_compact)
        if hasattr(self,'left_brand'):
            self.left_brand.setVisible(not self.is_compact)
        self.compact_button.setText('+' if self.is_compact else '−')
        self.compact_button.setToolTip('Expand Card' if self.is_compact else 'Minimize To Numerical Status Bar')
        self.sync_compact()
        if save:
            saved=set(preferences.get('dashboard_collapsed',[]))
            if self.is_compact:saved.add(self.section_id)
            else:saved.discard(self.section_id)
            preferences['dashboard_collapsed']=sorted(saved)
            settings.setValue('appearance',json.dumps(preferences))
        self.updateGeometry()
        if refresh and 'dashboard_surface' in globals():
            if 'schedule_module_relayout' in globals():
                schedule_module_relayout()
            else:
                QTimer.singleShot(0,fit_dashboard)
        if 'refresh_module_card_mode' in globals():
            refresh_module_card_mode()

    def sync_compact(self):
        if not self.is_compact:return
        key=getattr(self,'section_id','')
        status={'audio':audio_status,'controller':midi_status,'ableton':ableton_status,'obs':obs_status,'gaming':gaming_status,'xbox':xbox_status,'input_devices':input_status,'bluetooth':bluetooth_status,'events':events_status,'discord':discord_status}.get(key)
        fields={
            'audio':[('Rate',rate_value),('Out',outputs_value),('Lat',latency_value)],
            'controller':[('Ch',channel_value),('CC',cc_value),('Val',midi_value),('Note',note_value),('Vel',velocity_value)],
            'ableton':[('CPU',ableton_cpu),('RAM',ableton_memory),('Up',ableton_uptime)],
            'obs':[('Scene',obs_scene),('CPU',obs_cpu)],
            'gaming':[('FPS',fps_value),('↓',network_down),('↑',network_up)],
            'xbox':[('Pad',xbox_slot_value),('',xbox_last_value),('',xbox_battery_value),('',xbox_mode_value)],
            'input_devices':[('Key',input_keyboard_battery),('Mouse',input_mouse_battery),('Speed',input_mouse_speed)],
            'bluetooth':[('Radio',bt_radio_value),('Connected',bt_count_value),('Battery',bt_bat_value)],
            'discord':[('',discord_process_load),('',discord_process_uptime)]}.get(key,[])
        text=' · '.join((caption+' '+label.text()).strip() for caption,label in fields)
        if key=='events':
            recent=journal.events[-1] if 'journal' in globals() and journal.events else None
            text=str(len(journal.events))+' Events'+(' · '+recent['time'][11:19] if recent else '') if 'journal' in globals() else '0 Events'
        if key=='obs':text+=' · Rec '+obs_record.text()
        self.compact_values.setToolTip(text)
        available=self.compact_values.contentsRect().width()
        self.compact_values.setText(QFontMetrics(self.compact_values.font()).elidedText(text,Qt.TextElideMode.ElideRight,max(0,available)) if available>0 else text)
        title={'audio':audio_name_label.text(),'controller':midi_name.text(),'ableton':'Ableton Live','obs':'OBS Studio','gaming':'Gaming / Network','events':'Event Monitor','discord':'Discord'}.get(key,self.title)
        self.compact_title.setText(QFontMetrics(self.compact_title.font()).elidedText(title,Qt.TextElideMode.ElideRight,self.compact_title.width()))
        self.compact_title.setToolTip(title)
        if status:
            self.compact_status.setText(status.text())
            self.compact_status.setStyleSheet(status.styleSheet())

    def paintEvent(self,event):
        if self.is_compact:
            painter=QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor('#101A22'))
            painter.setPen(QPen(QColor('#344651'),1))
            painter.drawRoundedRect(QRectF(.5,.5,self.width()-1,self.height()-1),3,3)
            painter.fillRect(QRectF(1,4,2,max(1,self.height()-8)),QColor(self.accent))
            return
        alpha = round(preferences['background'] * 2.55) if self.detached else 255
        key = getattr(self, 'section_id', '')
        theme = {'obs': 'obs', 'controller': 'midi', 'audio': 'audio', 'ableton': 'ableton', 'discord':'discord','gaming':'gaming','xbox':'gaming'}.get(key)
        wallpaper = {'obs': 'OBS Background.png', 'controller': 'MIDI Background.png', 'audio': 'Focusrite Background.png', 'ableton': 'Ableton Background.png', 'discord':'Discord Background.png'}.get(key)
        if key == 'audio':
            if any(term in audio_display_name.lower() for term in ('quantum','presonus')):
                theme,wallpaper='midi','MIDI Background.png'
            elif 'focusrite' not in audio_display_name.lower():
                theme,wallpaper=None,None
        paint_tactical_frame(self, self.accent, alpha, theme, wallpaper)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-ginja-section"):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat("application/x-ginja-section"):
            event.acceptProposedAction()

    def dropEvent(self, event):
        key = bytes(event.mimeData().data("application/x-ginja-section")).decode()
        source = next((section for section in dashboard_sections if section.section_id == key), None)
        if source is not None and source is not self:
            dashboard_grid.move_section(source, self, event.position().y() > self.height() / 2)
            save_section_order()
        event.acceptProposedAction()

    def show_popout(self):
        if self.detached:
            self.popout.close()
            return
        if not self.available:
            return
        fresh_position = not bool(settings.value('overlay/' + self.section_id, ''))
        if not self.detached:
            width = self.width()
            for group in dashboard_grid.groups.values():
                group.cards.removeWidget(self)
            self.detached = True
            if not hasattr(self.popout, 'compact_card'):
                self.popout.compact_card = CompactOverlayCard(self)
            self.popout.compact_card.sync()
            self.popout.surface.natural_width = POPOUT_CARD_WIDTHS.get(self.section_id, 380)
            self.popout.content_layout.insertWidget(0, self.popout.compact_card)
            self.popout.apply_options(True)
            self.popout_button.setText('Close')
            self.compact_popout_button.setText('Close')
            self.popout_button.setToolTip('Close the floating monitor')
            self.popout.apply_options()
            self.body.setStyleSheet('background: transparent;')
            saved = settings.value('overlay/' + self.section_id, '')
            if saved:
                self.popout.restoreGeometry(QByteArray.fromHex(str(saved).encode()))
                if not saved_overlay_matches_scale(self.section_id):
                    self.popout.apply_options(True)
            else:
                offset = 0
                for card in dashboard_sections:
                    if card is self:
                        break
                    if card.available:
                        offset += card.sizeHint().height() + 12
                self.popout.move(window.frameGeometry().right() + 8,
                                 window.frameGeometry().top() + offset)
            self.popout.applied_overlay_scale = preferences['overlay_size']
            clamp_overlay_to_screen(self.popout)
            dashboard_grid.reflow()
            dashboard_surface.refresh()
        self.popout.apply_options(False)
        self.popout.show()
        self.hide()
        self.popout.raise_()
        if fresh_position:
            place_new_popouts([(self.section_id,self.popout)])
        QTimer.singleShot(0,fit_dashboard)

    def return_to_dashboard(self):
        if self.detached:
            self.popout.content_layout.removeWidget(self.popout.compact_card)
            self.detached = False
            self.placeholder.hide()
            self.popout_button.setText('Pop ↗')
            self.compact_popout_button.setText('Pop ↗')
            self.popout_button.setToolTip('Undock this monitor into its own floating window')
            self.popout_button.show()
            dashboard_grid.reflow()
            dashboard_surface.refresh()
            QTimer.singleShot(0, fit_dashboard)



def wrap_card(card, card_layout, header_layout, accent):
    # Move the existing live header into its compact card.
    card_layout.removeItem(header_layout)
    header_layout.setParent(None)
    card.setStyleSheet("QFrame { border: none; background: transparent; }")
    card_layout.setContentsMargins(6, 0, 6, 2)
    main.removeWidget(card)
    return CollapsibleSection(header_layout, card, accent)


def fahrenheit(celsius):
    return f"{float(celsius) * 9 / 5 + 32:.0f} °F"


def short_gpu_name(name):
    text=str(name)
    if 'nvidia' in text.lower():
        model=re.search(r'(?:RTX|GTX|GT|Quadro)\s*([A-Za-z]?\d+\w*(?:\s+(?:Ti|Super))?)',text,re.I)
        return 'Nvidia '+model.group(1) if model else 'Nvidia GPU'
    if 'amd' in text.lower() or 'radeon' in text.lower():
        model=re.search(r'(?:RX|PRO|R\d)\s*(\d+\w*(?:\s+XT)?)',text,re.I)
        return 'AMD '+model.group(1) if model else 'AMD Integrated'
    if 'intel' in text.lower():
        model=re.search(r'Arc\s+([AB]\d+)',text,re.I)
        return 'Intel '+model.group(1) if model else 'Intel Graphics'
    return ' '.join(text.split())[:18]


class DashboardHardwareDetails:
    """One asynchronous, read-only Windows inventory query; dashboard labels only."""
    def __init__(self, parent, cpu_label, ram_label, gpu_label):
        self.labels = cpu_label, ram_label, gpu_label
        self.process = QProcess(parent)
        self.process.finished.connect(self.finished)
        self.timeout = QTimer(parent)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.process.kill)
        cores = psutil.cpu_count(logical=False)
        threads = psutil.cpu_count(logical=True)
        cpu_label.setText(f"{cores or '—'} Cores · {threads or '—'} Threads")
        ram_label.setText(f"{psutil.virtual_memory().total / 1024**3:.1f} GB Installed")
        executable = shutil.which('powershell.exe')
        if sys.platform == 'win32' and executable:
            command = "$ErrorActionPreference='Stop'; $c=@(Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors); $r=@(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,ConfiguredClockSpeed,Speed,SMBIOSMemoryType); $g=@(Get-CimInstance Win32_VideoController | Select-Object Name); @{cpu=$c;ram=$r;gpu=$g} | ConvertTo-Json -Depth 4 -Compress"
            self.process.start(executable, ['-NoProfile','-NonInteractive','-WindowStyle','Hidden','-Command',command])
            self.timeout.start(7000)

    def finished(self, code, status):
        self.timeout.stop()
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            return
        try:
            data = json.loads(bytes(self.process.readAllStandardOutput()).decode('utf-8-sig'))
            self.apply_inventory(data)
        except (ValueError, TypeError, KeyError, UnicodeError):
            pass

    def apply_inventory(self, data):
        def rows(key):
            value=data.get(key, [])
            return [value] if isinstance(value, dict) else value or []
        cpus=rows('cpu'); ram=rows('ram'); gpus=rows('gpu')
        if cpus:
            name=' / '.join(str(row.get('Name','')).strip() for row in cpus if row.get('Name'))
            cores=sum(int(row.get('NumberOfCores') or 0) for row in cpus)
            threads=sum(int(row.get('NumberOfLogicalProcessors') or 0) for row in cpus)
            self.labels[0].setText(name + (f"\n{cores} Cores · {threads} Threads" if cores and threads else ''))
        if ram:
            total=sum(int(row.get('Capacity') or 0) for row in ram)
            speeds=sorted({int(row.get('ConfiguredClockSpeed') or row.get('Speed') or 0) for row in ram} - {0})
            kinds={int(row.get('SMBIOSMemoryType') or 0) for row in ram}
            kind={24:'DDR3',26:'DDR4',34:'DDR5'}.get(next(iter(kinds))) if len(kinds)==1 else None
            details=[f'{total/1024**3:.1f} GB' if total else '', kind or '', '/'.join(map(str,speeds))+' MT/s' if speeds else '', f'{len(ram)} Modules']
            self.labels[1].setText(' · '.join(item for item in details if item))
        names=[str(row.get('Name','')).strip() for row in gpus if row.get('Name')]
        if names:
            selected=next((name for name in names if 'nvidia' in name.lower()),names[0])
            self.labels[2].setText(short_gpu_name(selected))
            self.labels[2].setProperty('full_gpu_name',' / '.join(names))
            self.labels[2].show()
            if 'system_health_strip' in globals() and not system_health_strip.values['gpu_usage'].text():
                system_health_strip.set_sensor('gpu_usage','—')
        for label in self.labels:
            label.setToolTip(label.property('full_gpu_name') or label.text())
        if 'dashboard_surface' in globals():
            dashboard_surface.refresh()
            QTimer.singleShot(0, fit_dashboard)


class SystemHealthStrip(QFrame):
    """Show only sensor values supplied by real hardware providers."""
    def __init__(self):
        super().__init__()
        self.values = {}
        self.percentages = {}
        self.boxes = {}
        self.hero_keys=set()
        self.layout_row = QVBoxLayout(self)
        self.layout_row.setContentsMargins(0, 0, 0, 0)
        self.row = ResponsiveRow([], 100)
        self.layout_row.addWidget(self.row)
        for key, title in (("cpu_temp", "CPU TEMP"), ("gpu_usage", "GPU"),
                           ("gpu_temp", "GPU TEMP"), ("gpu_vram", "VRAM")):
            box, value = telemetry_box(title, "", BLUE)
            box.setStyleSheet("QFrame#readoutCell { background: rgba(0,0,0,180); border: none; }")
            value.dial.system_spec = True
            value.dial.apply_size()
            box.setFixedHeight(max(28, value.dial.height() + 4))
            self.values[key] = value
            self.boxes[key] = box
            box.setParent(self.row)
            box.hide()
        self.hide()

    def set_sensor(self, key, value=None, percent=None):
        self.percentages[key] = percent
        self.values[key].setProperty('dial_percent', percent)
        self.values[key].setProperty('dial_key', 'system/gpu' if key == 'gpu_usage' else 'system/vram' if key == 'gpu_vram' else key)
        visible_system_popouts_update()
        self.values[key].setText("" if value is None else f"{percent:.0f}%" if key=='gpu_vram' and percent is not None else str(value))
        self.values[key].setToolTip('' if value is None else str(value))
        self.boxes[key].setVisible(value is not None and key!='gpu_temp')
        visible = [box for k, box in self.boxes.items() if self.values[k].text() and k!='gpu_temp' and k not in self.hero_keys]
        if self.row.widgets != visible:
            self.row.widgets = visible
            self.row.columns = -1
            self.row.reflow()
        if self.row.columns>=len(visible):
            for index,box in enumerate(visible):
                stretch = 2 if box is self.boxes['gpu_usage'] else 1
                if self.row.grid.columnStretch(index) != stretch:
                    self.row.grid.setColumnStretch(index, stretch)
        self.setVisible(bool(visible))


class HardwareSensors:
    """Asynchronous NVIDIA query; unsupported readings are hidden, never fabricated."""
    def __init__(self, strip):
        self.strip = strip
        self.executable = shutil.which("nvidia-smi")
        if not self.executable:
            candidate = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "nvidia-smi.exe")
            if os.path.isfile(candidate):
                self.executable = candidate
        self.process = QProcess(strip)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.timeout = QTimer(strip)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.process.kill)
        self.cpu_process = QProcess(strip)
        self.cpu_process.finished.connect(self.cpu_finished)
        self.cpu_process.errorOccurred.connect(self.cpu_failed)
        self.cpu_timeout = QTimer(strip)
        self.cpu_timeout.setSingleShot(True)
        self.cpu_timeout.timeout.connect(self.cpu_process.kill)
        self.cpu_timer = QTimer(strip)
        self.cpu_timer.timeout.connect(self.poll_windows_temperature)
        self.cpu_timer.start(15000)
        self.poll_windows_temperature()
        self.timer = QTimer(strip)
        self.timer.timeout.connect(self.poll)
        self.timer.start(3000)
        self.poll()

    def poll(self):
        temperature = None
        provider = getattr(psutil, "sensors_temperatures", None)
        if provider:
            try:
                readings = provider()
                candidates = [entry.current for group, entries in readings.items()
                              if any(term in group.lower() for term in ("coretemp", "k10temp", "cpu"))
                              for entry in entries if entry.current is not None and math.isfinite(entry.current)]
                if candidates:
                    temperature = fahrenheit(max(candidates))
            except (OSError, psutil.Error):
                pass
        if sys.platform != "win32":
            self.strip.set_sensor("cpu_temp", temperature)
        if self.executable and self.process.state() == QProcess.ProcessState.NotRunning:
            self.process.start(self.executable, ["--id=0", "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"])
            self.timeout.start(2000)

    def poll_windows_temperature(self):
        if sys.platform != "win32" or self.cpu_process.state() != QProcess.ProcessState.NotRunning:
            return
        executable = shutil.which("powershell.exe")
        if not executable:
            return
        # Read only CPU temperature sensors exposed by an already-running monitor.
        # ACPI thermal zones are deliberately excluded: they need not be CPU sensors.
        command = ("$ErrorActionPreference='Stop'; "
                   "foreach ($ns in @('root/LibreHardwareMonitor','root/OpenHardwareMonitor')) { "
                   "try { $s = @(Get-CimInstance -Namespace $ns -ClassName Sensor | "
                   "Where-Object { $_.SensorType -eq 'Temperature' -and "
                   "$_.Identifier -match '^/(amdcpu|intelcpu)/' }); "
                   "if ($s.Count -gt 0) { ConvertTo-Json -Compress -InputObject @($s | "
                   "Select-Object Name,Value); break } } catch {} }")
        self.cpu_process.start(executable, ["-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", command])
        self.cpu_timeout.start(4000)

    def cpu_failed(self, *args):
        self.cpu_timeout.stop()
        self.strip.set_sensor("cpu_temp")

    def cpu_finished(self, exit_code, exit_status):
        self.cpu_timeout.stop()
        try:
            if exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
                raise ValueError("Sensor process unavailable")
            rows = json.loads(bytes(self.cpu_process.readAllStandardOutput()).decode("utf-8-sig"))
            if isinstance(rows, dict):
                rows = [rows]
            readings = [float(row["Value"]) for row in rows if row.get("Value") is not None]
            readings = [value for value in readings if math.isfinite(value)]
            self.strip.set_sensor("cpu_temp", fahrenheit(max(readings)) if readings else None)
            self.strip.boxes["cpu_temp"].setToolTip("Highest reported CPU temperature from Libre/Open Hardware Monitor")
        except (ValueError, TypeError, KeyError, UnicodeError):
            self.cpu_failed()

    def failed(self, *args):
        self.timeout.stop()
        for key in ("gpu_usage", "gpu_temp", "gpu_vram"):
            self.strip.set_sensor(key)

    def finished(self, exit_code, exit_status):
        self.timeout.stop()
        if exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            self.failed()
            return
        try:
            line = bytes(self.process.readAllStandardOutput()).decode().strip().splitlines()[0]
            fields = line.split(",")
            numbers = []
            for field in fields:
                try:
                    number = float(field.strip())
                    numbers.append(number if math.isfinite(number) and number >= 0 else None)
                except ValueError:
                    numbers.append(None)
            usage, temp, used, total = numbers
            self.strip.set_sensor("gpu_usage", None if usage is None else f"{usage:.0f}%", usage)
            self.strip.set_sensor("gpu_temp", None if temp is None else fahrenheit(temp))
            self.strip.set_sensor("gpu_vram", None if used is None or total is None else f"{used / 1024:.1f} / {total / 1024:.1f} GB", None if used is None or total is None or total <= 0 else used / total * 100)
        except (ValueError, IndexError):
            self.failed()


try:
    audio_devices = sd.query_devices()
    host_apis = sd.query_hostapis()
except Exception:
    audio_devices, host_apis = [], []
def discover_audio_interface():
    try:
        default_output = int(sd.default.device[1])
    except (AttributeError,TypeError,ValueError):
        default_output = -1
    candidates = []
    for index, device in enumerate(audio_devices):
        if device.get('max_output_channels',0) <= 0:
            continue
        name = str(device.get('name',''))
        lower = name.lower()
        if any(term in lower for term in ('sound mapper','primary sound','loopback')):
            continue
        try:
            host = host_apis[device['hostapi']]['name']
        except (IndexError,KeyError,TypeError):
            host = 'Unknown host'
        known = any(term in lower for term in ('focusrite','quantum','presonus'))
        external = any(term in lower for term in ('usb','audient','motu','rme','behringer','steinberg','ssl','m-audio','tascam','zoom'))
        score = (1000 if known else 300 if external else 0)
        score += 200 if 'ASIO' in host else 100 if 'WASAPI' in host else 0
        score += 20 if device.get('max_input_channels',0)>0 else 0
        score += 10 if index==default_output else 0
        candidates.append((score,-index,device,host))
    if not candidates:
        return None,None
    _,_,device,host=max(candidates,key=lambda entry:(entry[0],entry[1]))
    return device,host

audio_device, audio_host = discover_audio_interface()
audio_detected = audio_device is not None
def identify_audio_interface():
    if not audio_detected:
        return 'No audio interface',None,MUTED
    actual_name = str(audio_device.get('name','Audio interface'))
    name = actual_name.lower()
    if 'focusrite' in name:
        # Focusrite USB is the confirmed driver alias on the existing 18i20 rig.
        recognized = '18i20' in name or 'focusrite usb' in name
        return ('Focusrite Scarlett 18i20' if '18i20' in name or name.strip() == 'focusrite usb' else actual_name,
                'Focusrite 18i20 New.png' if recognized else None,RED)
    if 'quantum' in name or 'presonus' in name:
        recognized = 'hd8' in name.replace(' ','')
        return ('PreSonus Quantum HD8' if recognized else actual_name,
                'Quantum HD8 New.png' if recognized else None,BLUE)
    return actual_name,None,BLUE

audio_display_name, audio_image_file, audio_accent = (
    identify_audio_interface()
)
# ============================================================
# MIDI DISCOVERY
# ============================================================
try:
    midi_devices = mido.get_input_names()
except Exception:
    midi_devices = []
morningstar_name = None
for device in midi_devices:
    if is_morningstar_port(device):
        morningstar_name = device
        break
morningstar_detected = (
    morningstar_name is not None
)
# ============================================================
# APPLICATION DISCOVERY
# ============================================================
def find_process_startswith(prefix):
    prefix = prefix.lower()
    for process in psutil.process_iter(
        ["pid", "name", "create_time"]
    ):
        try:
            name = process.info["name"]
            if (
                name
                and name.lower().startswith(prefix)
            ):
                return process
        except (
            psutil.NoSuchProcess,
            psutil.AccessDenied,
            psutil.ZombieProcess
        ):
            pass
    return None
def find_ableton():
    """
    Find actual Ableton Live application.
    Ignore:
      Ableton Index
      Ableton Plugin Scanner
      Ableton Web Connector
    """
    for process in psutil.process_iter(
        ["pid", "name", "create_time"]
    ):
        try:
            name = process.info["name"]
            if not name:
                continue
            lower = name.lower()
            if (
                lower.startswith("ableton live")
                and lower.endswith(".exe")
            ):
                return process
        except (
            psutil.NoSuchProcess,
            psutil.AccessDenied,
            psutil.ZombieProcess
        ):
            pass
    return None
def ableton_display_name(process):
    if not process:
        return "Ableton Live"
    try:
        name = process.name()
        if name.lower().endswith(".exe"):
            name = name[:-4]
        return name
    except Exception:
        return "Ableton Live"
def find_obs():
    for process in psutil.process_iter(
        ["pid", "name", "create_time"]
    ):
        try:
            name = process.info["name"]
            if (
                name
                and name.lower() == "obs64.exe"
            ):
                return process
        except (
            psutil.NoSuchProcess,
            psutil.AccessDenied,
            psutil.ZombieProcess
        ):
            pass
    return None
ableton_process = find_ableton()
obs_process = find_obs()
if ableton_process:
    try:
        ableton_process.cpu_percent(None)
    except Exception:
        pass
if obs_process:
    try:
        obs_process.cpu_percent(None)
    except Exception:
        pass
# ============================================================
# OBS CONNECTION
# ============================================================
obs_client = None
obs_connected = False
def connect_obs():
    global obs_client
    global obs_connected
    if not OBSWS_AVAILABLE:
        obs_connected = False
        return
    if obs_process is None:
        obs_connected = False
        obs_client = None
        return
    try:
        obs_client = obs.ReqClient(
            host=OBS_HOST,
            port=OBS_PORT,
            password=OBS_PASSWORD,
            timeout=1
        )
        obs_client.get_version()
        obs_connected = True
        obs_bridge.setProperty("connectionError", None)
        obs_bridge.setToolTip("OBS WebSocket connected")
    except Exception as error:
        obs_connected = False
        obs_client = None
        obs_bridge.setProperty("connectionError", f"OBS WebSocket {OBS_HOST}:{OBS_PORT}: {type(error).__name__}: {error}")
        obs_bridge.setToolTip(obs_bridge.property("connectionError"))
# ============================================================
# MIDI HISTORY
# ============================================================
history = deque(maxlen=3)
# ============================================================
# MAIN WINDOW
# ============================================================
class MainWindow(QWidget):
    def closeEvent(self, event):
        if not getattr(self,'force_exit',False) and 'tray' in globals() and tray.isVisible():
            self.hide()
            event.ignore()
            return
        if 'router' in globals():
            clean_shutdown()
        event.accept()
        app.quit()

window = MainWindow()
native_monitor=NativeMonitor(window)
weather_monitor=WeatherMonitor(settings,window)
window.setWindowTitle(
    "Ginja — Live Rig Monitor"
)
window.resize(
    940,
    760
)
window.setMinimumSize(420, 175)
# ============================================================
# SCROLLABLE MAIN AREA
# ============================================================
outer_layout = QVBoxLayout(window)
outer_layout.setContentsMargins(0, 0, 0, 0)
scroll = QScrollArea()
scroll.setWidgetResizable(True)
scroll.setFrameShape(
    QFrame.Shape.NoFrame
)
scroll.setHorizontalScrollBarPolicy(
    Qt.ScrollBarPolicy.ScrollBarAlwaysOff
)
content = QWidget()
main = QVBoxLayout(content)
main.setContentsMargins(8, 4, 8, 4)
main.setSpacing(3)
scroll.setWidget(content)
outer_layout.addWidget(scroll)
# ============================================================
# LOGO
# ============================================================
class FullResolutionLogo(QWidget):
    """Paint original-resolution brand artwork directly at the current display scale."""
    def __init__(self, pixmap, logical_width=187):
        super().__init__()
        self.original=pixmap
        self.logical_width=logical_width
        self.setFixedWidth(logical_width)
        self.setMinimumHeight(65)
        self.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Expanding)
        self.setAccessibleName('Ginja logo')

    def sizeHint(self):
        h=round(self.logical_width*self.original.height()/max(1,self.original.width())) if not self.original.isNull() else 90
        return QSize(self.logical_width,max(65,h))

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self.original.isNull():
            font=QFont('Segoe UI');font.setPixelSize(28);font.setWeight(QFont.Weight.Bold)
            painter.setFont(font);painter.setPen(QColor(BLUE))
            painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'GINJA')
            return
        factor=min(self.width()/max(1,self.original.width()),self.height()/max(1,self.original.height()))
        w,h=self.original.width()*factor,self.original.height()*factor
        painter.drawPixmap(QRectF((self.width()-w)/2,(self.height()-h)/2,w,h),self.original,QRectF(self.original.rect()))


logo_pixmap=QPixmap(asset_path('Ginja-Rig-Monitor-logo.png') if os.path.exists(asset_path('Ginja-Rig-Monitor-logo.png')) else asset_path('Ginja Logo.png'))
logo=FullResolutionLogo(logo_pixmap)
cpu_gauge = ArcGauge("CPU")
ram_gauge = ArcGauge("RAM")
hero = QHBoxLayout()
hero.setSpacing(7)
cpu_details = make_label('', 9, MUTED)
ram_details = make_label('', 9, MUTED)
for gauge, detail in ((cpu_gauge,cpu_details),(ram_gauge,ram_details)):
    detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
    detail.setWordWrap(True)
    detail.setMinimumWidth(0)
    detail.setFixedHeight(36)
    column=QVBoxLayout()
    column.setSpacing(3)
    column.setAlignment(Qt.AlignmentFlag.AlignTop)
    gauge.setFixedHeight(94)
    column.addWidget(gauge)
    column.addWidget(detail)
    if gauge is cpu_gauge:
        cpu_column=column
        hero.addLayout(column,1)
        hero.addWidget(logo)
    else:
        ram_column=column
        hero.addLayout(column,1)
main.addLayout(hero)
clock_label = make_label("", 18, WHITE, True)
date_label = make_label("", 10, MUTED)
for label in (clock_label, date_label):
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    main.addWidget(label)
system_health_strip = SystemHealthStrip()
hardware_sensors = HardwareSensors(system_health_strip)
gpu_details = make_label('', 9, GREEN)
gpu_details.setWordWrap(False)
gpu_details.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
gpu_details.setMinimumWidth(0)
gpu_details.hide()
# GPU identity is attached to the logo column after the dashboard is assembled.
hardware_details = DashboardHardwareDetails(content, cpu_details, ram_details, gpu_details)
main.addWidget(system_health_strip)
subtitle = make_label(
    "LIVE RIG SYSTEM MONITOR  •  MIDI CONTROL",
    9,
    MUTED,
    True
)
subtitle.setAlignment(
    Qt.AlignmentFlag.AlignCenter
)
main.addWidget(subtitle)
main.addSpacing(3)
# ============================================================
# AUDIO INTERFACE CARD
# ============================================================
audio_card = QFrame()
audio_card.setStyleSheet(f"""
    QFrame {{
        background-color: {CARD};
        border: 1px solid {audio_accent};
        border-radius: 10px;
    }}
""")
audio_layout = QVBoxLayout(
    audio_card
)
audio_layout.setContentsMargins(10, 7, 10, 8)
audio_layout.setSpacing(3)
audio_header = QHBoxLayout()
audio_title = make_label(
    "Audio interface",
    9,
    audio_accent,
    True
)
audio_header.addWidget(
    audio_title
)
audio_header.addStretch()
if audio_detected:
    audio_status = make_label(
        "● DETECTED",
        9,
        GREEN,
        True
    )
else:
    audio_status = make_label(
        "● OFFLINE",
        9,
        MUTED,
        True
    )
audio_header.addWidget(
    audio_status
)
audio_layout.addLayout(
    audio_header
)
# ============================================================
# AUDIO IMAGE
# ============================================================
audio_image = ResponsiveImage()
audio_image.setAlignment(
    Qt.AlignmentFlag.AlignCenter
)
if (
    audio_image_file
    and os.path.exists(asset_path(audio_image_file))
):
    audio_pixmap = QPixmap(asset_path(audio_image_file))
    if not audio_pixmap.isNull():
        audio_pixmap = (
            audio_pixmap.scaledToWidth(
                430,
                Qt.TransformationMode.SmoothTransformation
            )
        )
        audio_image.setPixmap(QPixmap(asset_path(audio_image_file)))
audio_layout.addWidget(
    audio_image
)
audio_name_label = make_label(
    audio_display_name,
    13,
    WHITE if audio_detected else MUTED,
    True
)
audio_name_label.setAlignment(
    Qt.AlignmentFlag.AlignCenter
)
audio_layout.addWidget(
    audio_name_label
)
# ============================================================
# AUDIO TELEMETRY
# ============================================================
audio_telemetry = QHBoxLayout()
audio_telemetry.setSpacing(4)
if audio_detected:
    audio_rate = format_rate(
        audio_device["default_samplerate"]
    )
    audio_host_display = clean_host_name(
        audio_host
    )
    audio_outputs = str(
        audio_device["max_output_channels"]
    )
    audio_latency = milliseconds(
        audio_device["default_low_output_latency"]
    )
else:
    audio_rate = "--"
    audio_host_display = "--"
    audio_outputs = "--"
    audio_latency = "--"
rate_box, rate_value = telemetry_box(
    "DEFAULT RATE",
    audio_rate,
    GREEN if audio_detected else MUTED
)
host_box, host_value = telemetry_box(
    "HOST",
    audio_host_display,
    BLUE
)
outputs_box, outputs_value = telemetry_box(
    "OUTPUTS",
    audio_outputs,
    BLUE
)
latency_box, latency_value = telemetry_box(
    "LOW LATENCY",
    audio_latency,
    ORANGE
)
audio_telemetry.addWidget(rate_box)
audio_telemetry.addWidget(host_box)
audio_telemetry.addWidget(outputs_box)
audio_telemetry.addWidget(latency_box)
audio_layout.addLayout(
    audio_telemetry
)
main.addWidget(
    audio_card
)
# ============================================================
# ABLETON CARD
# ============================================================
ableton_card = QFrame()
ableton_card.setStyleSheet(f"""
    QFrame {{
        background-color: {CARD};
        border: 1px solid {PURPLE};
        border-radius: 10px;
    }}
""")
ableton_layout = QVBoxLayout(
    ableton_card
)
ableton_layout.setContentsMargins(9, 6, 9, 7)
ableton_layout.setSpacing(4)
ableton_header = QHBoxLayout()
ableton_type = make_label(
    "DAW",
    8,
    PURPLE,
    True
)
ableton_name_label = make_label(
    ableton_display_name(
        ableton_process
    ),
    12,
    WHITE,
    True
)
ableton_status = make_label(
    "● CHECKING",
    9,
    MUTED,
    True
)
ableton_header.addWidget(
    ableton_type
)
ableton_header.addSpacing(6)
ableton_header.addWidget(
    ableton_name_label
)
ableton_header.addStretch()
ableton_header.addWidget(
    ableton_status
)
ableton_layout.addLayout(
    ableton_header
)
ableton_telemetry = QHBoxLayout()
ableton_telemetry.setSpacing(4)
cpu_box, ableton_cpu = telemetry_box(
    "CPU",
    "--",
    PURPLE
)
memory_box, ableton_memory = telemetry_box(
    "MEMORY",
    "--",
    BLUE
)
uptime_box, ableton_uptime = telemetry_box(
    "UPTIME",
    "--",
    WHITE
)
bridge_box, ableton_bridge = telemetry_box(
    "LIVE BRIDGE",
    "✕",
    YELLOW
)
ableton_telemetry.addWidget(
    cpu_box
)
ableton_telemetry.addWidget(
    memory_box
)
ableton_telemetry.addWidget(
    uptime_box
)
ableton_telemetry.addWidget(
    bridge_box
)
ableton_layout.addLayout(
    ableton_telemetry
)
main.addWidget(
    ableton_card
)
# ============================================================
# OBS CARD
# ============================================================
obs_card = QFrame()
obs_card.setStyleSheet(f"""
    QFrame {{
        background-color: {CARD};
        border: 1px solid {ORANGE};
        border-radius: 10px;
    }}
""")
obs_layout = QVBoxLayout(
    obs_card
)
obs_layout.setContentsMargins(9, 6, 9, 7)
obs_layout.setSpacing(4)
obs_header = QHBoxLayout()
obs_type = make_label(
    "STREAM",
    8,
    ORANGE,
    True
)
obs_name = make_label(
    "OBS Studio",
    12,
    WHITE,
    True
)
obs_status = make_label(
    "● CHECKING",
    9,
    MUTED,
    True
)
obs_header.addWidget(
    obs_type
)
obs_header.addSpacing(6)
obs_header.addWidget(
    obs_name
)
obs_header.addStretch()
obs_header.addWidget(
    obs_status
)
obs_layout.addLayout(
    obs_header
)
obs_telemetry = QHBoxLayout()
obs_telemetry.setSpacing(4)
obs_scene_box, obs_scene = telemetry_box(
    "CURRENT SCENE",
    "--",
    BLUE
)
obs_record_box, obs_record = telemetry_box(
    "RECORDING",
    "--",
    RED
)
obs_cpu_box, obs_cpu = telemetry_box(
    "CPU",
    "--",
    ORANGE
)
obs_bridge_box, obs_bridge = telemetry_box(
    "OBS LINK",
    "--",
    YELLOW
)
obs_telemetry.addWidget(
    obs_scene_box
)
obs_telemetry.addWidget(
    obs_record_box
)
obs_telemetry.addWidget(
    obs_cpu_box
)
obs_telemetry.addWidget(
    obs_bridge_box
)
obs_layout.addLayout(
    obs_telemetry
)
main.addWidget(
    obs_card
)
# ============================================================
# MORNINGSTAR CARD
# ============================================================
midi_card = QFrame()
midi_card.setStyleSheet(f"""
    QFrame {{
        background-color: {CARD};
        border: 1px solid {BLUE};
        border-radius: 10px;
    }}
""")
midi_layout = QHBoxLayout(
    midi_card
)
midi_layout.setContentsMargins(8, 6, 8, 6)
midi_layout.setSpacing(9)
mc6_image = ResponsiveImage(112, 46)
mc6_pixmap = QPixmap(
    asset_path('MC6 Pro New.png')
)
if not mc6_pixmap.isNull():
    mc6_pixmap = (
        mc6_pixmap.scaledToWidth(
            81,
            Qt.TransformationMode.SmoothTransformation
        )
    )
    mc6_image.setPixmap(QPixmap(asset_path('MC6 Pro Teal.png')) if os.path.exists(asset_path('MC6 Pro Teal.png')) else QPixmap(asset_path('MC6 Pro New.png')))
midi_layout.addWidget(
    mc6_image
)
midi_info = QVBoxLayout()
midi_info.setSpacing(1)
midi_type = make_label(
    "MIDI CONTROLLER",
    8,
    BLUE,
    True
)
midi_name = make_label(
    "Morningstar MC6 Pro",
    13,
    WHITE if morningstar_detected else MUTED,
    True
)
if morningstar_detected:
    midi_ports = make_label(
        f"{len(midi_devices)} MIDI ports detected",
        9,
        MUTED
    )
else:
    midi_ports = make_label(
        "Device not detected",
        9,
        MUTED
    )
midi_info.addWidget(
    midi_type
)
midi_info.addWidget(
    midi_name
)
midi_info.addWidget(
    midi_ports
)
midi_layout.addLayout(
    midi_info
)
midi_layout.addStretch()
if morningstar_detected:
    midi_status = make_label(
        "● ACTIVE",
        9,
        GREEN,
        True
    )
else:
    midi_status = make_label(
        "● OFFLINE",
        9,
        MUTED,
        True
    )
midi_layout.addWidget(
    midi_status
)
main.addWidget(
    midi_card
)
# ============================================================
# RIG HEALTH
# ============================================================
health_card = QFrame()
health_card.setStyleSheet(f"""
    QFrame {{
        background-color: {CARD_DARK};
        border: 1px solid {BORDER};
        border-radius: 7px;
    }}
""")
health_layout = QHBoxLayout(
    health_card
)
health_layout.setContentsMargins(8, 4, 8, 4)
health_title = make_label(
    "RIG HEALTH",
    9,
    MUTED,
    True
)
health_status = make_label(
    "● CHECKING",
    9,
    MUTED,
    True
)
health_layout.addWidget(
    health_title
)
health_layout.addStretch()
health_layout.addWidget(
    health_status
)
main.addWidget(
    health_card
)
# ============================================================
# MIDI MONITOR HEADER
# ============================================================
monitor_header = QHBoxLayout()
monitor_title = make_label(
    "MIDI INPUT",
    10,
    WHITE,
    True
)
receiving = make_label(
    "● WAITING",
    8,
    MUTED,
    True
)
monitor_header.addWidget(
    monitor_title
)
monitor_header.addStretch()
monitor_header.addWidget(
    receiving
)
main.addLayout(
    monitor_header
)
# ============================================================
# MIDI VALUE BOXES
# ============================================================
current_card = QFrame()
current_card.setStyleSheet(f"""
    QFrame {{
        background-color: {CARD};
        border: 1px solid {BLUE};
        border-radius: 8px;
    }}
""")
current_layout = QHBoxLayout(
    current_card
)
current_layout.setContentsMargins(5, 5, 5, 5)
current_layout.setSpacing(4)
def create_value_box(title, accent):
    frame, value = telemetry_box(title, "--", accent)
    set_label_style(value, GREEN, 18)
    value.dial.accent = GREEN
    return frame, value
channel_box, channel_value = (
    create_value_box(
        "CHANNEL",
        BLUE
    )
)
cc_box, cc_value = (
    create_value_box(
        "CC",
        ORANGE
    )
)
value_box, midi_value = (
    create_value_box(
        "VALUE",
        BLUE
    )
)
current_layout.addWidget(
    channel_box
)
current_layout.addWidget(
    cc_box
)
current_layout.addWidget(
    value_box
)
note_box, note_value = create_value_box('NOTE', GREEN)
velocity_box, velocity_value = create_value_box('VEL', GREEN)
current_layout.addWidget(note_box)
current_layout.addWidget(velocity_box)
main.addWidget(current_card)
# ============================================================
# MIDI HISTORY
# ============================================================
history_card = QFrame()
history_card.setStyleSheet(f"""
    QFrame {{
        background-color: {CARD_DARK};
        border: 1px solid {BORDER};
        border-radius: 3px;
    }}
""")
history_layout = QVBoxLayout(
    history_card
)
history_layout.setContentsMargins(8, 3, 8, 3)
history_layout.setSpacing(0)
history_1 = make_label(
    "",
    9,
    "#91A4B1"
)
history_2 = make_label(
    "",
    8,
    DIM
)
history_layout.addWidget(
    history_1
)
history_layout.addWidget(
    history_2
)
main.addWidget(
    history_card
)
# ============================================================
# POP OUT
# ============================================================
popup = MidiFallbackWindow()
popup.setWindowTitle(
    "Ginja Monitor"
)
popup.setWindowFlags(
    Qt.WindowType.Window |
    Qt.WindowType.FramelessWindowHint |
    Qt.WindowType.WindowStaysOnTopHint
)
popup.resize(
    300,
    135
)
popup.setMinimumSize(
    140,
    65
)
popup_layout = QVBoxLayout(
    popup
)
popup_layout.setContentsMargins(8, 6, 8, 6)
popup_layout.setSpacing(2)
popup_header = make_label(
    "GINJA  •  MIDI",
    8,
    BLUE,
    True
)
popup_header.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
popup_title_row = QHBoxLayout()
popup_title_row.addWidget(popup_header, 1)
popup_close = PopoutActionButton('×', popup, close=True)
popup_close.set_visual_scale(1.)
popup_close.setToolTip('Close MIDI Overlay')
popup_close.setAccessibleName('Close MIDI Overlay')
popup_close.clicked.connect(popup.close)
popup_title_row.addWidget(popup_close)
popup_layout.addLayout(popup_title_row)
popup_current = make_label(
    "Waiting for MIDI...",
    18,
    WHITE,
    True
)
set_label_style(popup_current, GREEN, 18)
popup_current.setAlignment(
    Qt.AlignmentFlag.AlignCenter
)
popup_layout.addWidget(
    popup_current
)
popup_history_1 = make_label(
    "",
    9,
    "#8FA1AE"
)
popup_history_1.setAlignment(
    Qt.AlignmentFlag.AlignCenter
)
popup_history_2 = make_label(
    "",
    8,
    DIM
)
popup_history_2.setAlignment(
    Qt.AlignmentFlag.AlignCenter
)
popup_layout.addWidget(
    popup_history_1
)
popup_layout.addWidget(
    popup_history_2
)
# ============================================================
# BUTTONS
# ============================================================
button_row = QHBoxLayout()
button_row.setSpacing(5)
popup_button = TacticalButton(
    "POP ↗"
)
settings_button = TacticalButton(
    "Settings"
)
button_style = f"""
    QPushButton {{
        background-color: #000000;
        color: #DCE8F0;
        border: 1px solid #383838;
        border-radius: 3px;
        padding: 4px;
        font-size: 9px;
        font-weight: 700;
    }}
    QPushButton:hover {{
        background-color: #141414;
        border: 1px solid {BLUE};
    }}
    QPushButton:pressed {{
        background-color: #000000;
    }}
"""
popup_button.setStyleSheet(
    button_style
)
settings_button.setStyleSheet(
    button_style
)
def show_popup():
    refresh_hardware()
    if controller_section.available:
        popup.close()
        if controller_section.detached:
            controller_section.popout.show()
            controller_section.popout.raise_()
            controller_section.popout.activateWindow()
        else:
            controller_section.show_popout()
        return
    popup_current.setText('No MC6 connected')
    popup_current.setToolTip('Connect a Morningstar MC6 MIDI input to see its live messages.')
    popup_history_1.hide()
    popup_history_2.hide()
    saved = settings.value('overlay/midi-fallback', '')
    if saved:
        popup.restoreGeometry(QByteArray.fromHex(str(saved).encode()))
    else:
        popup.move(window.frameGeometry().right() + 8, window.frameGeometry().top())
    if not saved or not saved_overlay_matches_scale('midi-fallback'):
        scale = preferences['overlay_size'] / 100
        popup.resize(round(300 * scale), round(135 * scale))
    popup.applied_overlay_scale = preferences['overlay_size']
    screen = QApplication.screenAt(popup.frameGeometry().center()) or window.screen()
    if screen:
        bounds = screen.availableGeometry()
        popup.move(max(bounds.left(), min(popup.x(), bounds.right() - popup.width() + 1)),
                   max(bounds.top(), min(popup.y(), bounds.bottom() - popup.height() + 1)))
    popup.apply_options()
    popup.show()
    popup.raise_()
    popup.activateWindow()
popup_button.clicked.connect(
    show_popup
)
button_row.addWidget(
    popup_button
)
button_row.addWidget(
    settings_button
)
main.addLayout(
    button_row
)
# ============================================================
# OPEN MIDI PORT
# ============================================================
midi_port = None
if morningstar_name:
    try:
        midi_port = mido.open_input(
            morningstar_name
        )
    except Exception as error:
        print(
            "Could not open MIDI port:",
            error
        )
# ============================================================
# MIDI HISTORY UPDATE
# ============================================================
def update_history():
    history_card.hide()
    combined_body.setMinimumHeight(0)
    messages = list(history)
    if len(messages) > 1:
        previous = messages[1]
        history_1.setText(
            f"Previous     CH {previous[0]}     "
            f"CC {previous[1]}     "
            f"VALUE {previous[2]}"
        )
        popup_history_1.setText(
            f"Previous   CH {previous[0]}   "
            f"CC {previous[1]}   "
            f"VAL {previous[2]}"
        )
    else:
        history_1.setText(
            ""
        )
        popup_history_1.setText("")
    if len(messages) > 2:
        older = messages[2]
        history_2.setText(
            f"Earlier        CH {older[0]}     "
            f"CC {older[1]}     "
            f"VALUE {older[2]}"
        )
        popup_history_2.setText(
            f"Earlier      CH {older[0]}   "
            f"CC {older[1]}   "
            f"VAL {older[2]}"
        )
    else:
        history_2.setText("")
        popup_history_2.setText("")
# ============================================================
# MIDI ACTIVITY
# ============================================================
activity_timer = QTimer()
activity_timer.setSingleShot(
    True
)
def reset_activity():
    receiving.setText(
        "● WAITING"
    )
    set_label_style(
        receiving,
        MUTED,
        8
    )
activity_timer.timeout.connect(
    reset_activity
)
# ============================================================
# MIDI POLLING
# ============================================================
midi_message_history = deque(maxlen=3)

def update_midi_message(message, source):
    if message.type not in ('control_change','note_on','note_off'):
        return
    channel=message.channel+1
    channel_value.setText(str(channel))
    if message.type == 'control_change':
        history.appendleft((channel,message.control,message.value))
        cc_value.setText(str(message.control))
        midi_value.setText(str(message.value))
        text=f'CH {channel}   CC {message.control}   VALUE {message.value}'
        receiving.setText('● RECEIVING')
    else:
        name=('C','C#','D','D#','E','F','F#','G','G#','A','A#','B')[message.note%12]+str(message.note//12-1)
        on=message.type=='note_on' and message.velocity>0
        note_value.setText(name)
        velocity_value.setText(str(message.velocity if on else 0))
        text=f"CH {channel}   NOTE {name} ({message.note})   {'ON' if on else 'OFF'}   VEL {message.velocity}"
        receiving.setText('● NOTE ON' if on else '● NOTE OFF')
    for label in (receiving,note_value,velocity_value):
        label.setToolTip(source+' · '+text)
    set_label_style(receiving,GREEN,8)
    activity_timer.start(600)
    popup_current.setText(text)
    midi_message_history.appendleft(text)
    update_history()
    for index,(dash,pop) in enumerate(((history_1,popup_history_1),(history_2,popup_history_2)),1):
        value=('Previous' if index==1 else 'Earlier')+'   '+midi_message_history[index] if len(midi_message_history)>index else ''
        dash.setText(value);pop.setText(value)

def read_midi_monitor():
    if not midi_port:
        return
    for message in midi_port.iter_pending():
        router.handle(message,morningstar_name)
        update_midi_message(message,morningstar_name)
# ============================================================
# ABLETON MONITOR
# ============================================================
def update_ableton():
    global ableton_process
    if ableton_process is None:
        ableton_process = find_ableton()
        if ableton_process:
            try:
                ableton_process.cpu_percent(None)
            except Exception:
                pass
    if ableton_process is None:
        ableton_name_label.setText(
            "Ableton Live"
        )
        ableton_status.setText(
            "● OFFLINE"
        )
        set_label_style(
            ableton_status,
            MUTED
        )
        ableton_cpu.setText("--")
        ableton_memory.setText("--")
        ableton_uptime.setText("--")
        ableton_bridge.setText(
            "✕"
        )
        set_label_style(
            ableton_bridge,
            RED,
            16
        )
        return
    try:
        ableton_name_label.setText(
            ableton_display_name(
                ableton_process
            )
        )
        cpu = (
            ableton_process.cpu_percent(None)
        )
        memory = (
            ableton_process
            .memory_info()
            .rss
        )
        start_time = (
            ableton_process.create_time()
        )
        ableton_status.setText(
            "● RUNNING"
        )
        set_label_style(
            ableton_status,
            GREEN
        )
        ableton_cpu.setText(
            f"{cpu:.1f}%"
        )
        ableton_memory.setText(
            format_memory(memory)
        )
        ableton_uptime.setText(
            format_uptime(start_time)
        )
        ableton_bridge.setText(
            "✕"
        )
        set_label_style(
            ableton_bridge,
            RED,
            16
        )
    except (
        psutil.NoSuchProcess,
        psutil.AccessDenied,
        psutil.ZombieProcess
    ):
        ableton_process = None
# ============================================================
# OBS MONITOR
# ============================================================
obs_reconnect_counter = 0
def update_obs():
    global obs_process
    global obs_connected
    global obs_client
    global obs_reconnect_counter
    # --------------------------------------------------------
    # Find OBS process
    # --------------------------------------------------------
    if obs_process is None:
        obs_process = find_obs()
        if obs_process:
            try:
                obs_process.cpu_percent(None)
            except Exception:
                pass
    # --------------------------------------------------------
    # OBS OFFLINE
    # --------------------------------------------------------
    if obs_process is None:
        obs_status.setText(
            "● OFFLINE"
        )
        set_label_style(
            obs_status,
            MUTED
        )
        obs_scene.setText("--")
        obs_record.setText("○")
        set_label_style(obs_record, MUTED, 18)
        obs_cpu.setText("--")
        obs_bridge.setText(
            "✕"
        )
        set_label_style(
            obs_bridge,
            RED,
            16
        )
        obs_connected = False
        obs_client = None
        return
    # --------------------------------------------------------
    # OBS PROCESS IS RUNNING
    # --------------------------------------------------------
    try:
        cpu = obs_process.cpu_percent(None)
        obs_cpu.setText(
            f"{cpu:.1f}%"
        )
        obs_status.setText(
            "● RUNNING"
        )
        set_label_style(
            obs_status,
            GREEN
        )
    except (
        psutil.NoSuchProcess,
        psutil.AccessDenied,
        psutil.ZombieProcess
    ):
        obs_process = None
        obs_connected = False
        obs_client = None
        return
    # --------------------------------------------------------
    # TRY OBS WEBSOCKET CONNECTION
    # --------------------------------------------------------
    if not obs_connected:
        obs_reconnect_counter += 1
        # Try every 5 seconds instead of hammering OBS.
        if obs_reconnect_counter >= 5:
            obs_reconnect_counter = 0
            connect_obs()
    # --------------------------------------------------------
    # OBS RUNNING BUT NO INTERNAL CONNECTION
    # --------------------------------------------------------
    if not obs_connected:
        obs_scene.setText(
            "--"
        )
        obs_record.setText('○')
        set_label_style(obs_record, MUTED, 18)
        obs_bridge.setText(
            "✕"
        )
        set_label_style(
            obs_bridge,
            RED,
            16
        )
        return
    # --------------------------------------------------------
    # READ OBS INTERNAL STATE
    # --------------------------------------------------------
    try:
        scene_response = (
            obs_client
            .get_current_program_scene()
        )
        current_scene = (
            scene_response
            .current_program_scene_name
        )
        record_response = (
            obs_client
            .get_record_status()
        )
        recording = (
            record_response
            .output_active
        )
        # Display the 1-based scene position; retain the scene name in its tooltip.
        try:
            scenes = obs_client.get_scene_list().scenes
            scenes = sorted(scenes, key=lambda scene: scene.get('sceneIndex', scene.get('scene_index', 0)))
            number = next((index + 1 for index, scene in enumerate(scenes)
                           if scene.get('sceneName', scene.get('scene_name')) == current_scene), None)
            obs_scene.setText(str(number) if number is not None else '--')
        except Exception:
            obs_scene.setText('--')
        obs_scene.setToolTip('Current OBS scene: ' + current_scene)
        try:
            streaming = bool(obs_client.get_stream_status().output_active)
        except Exception:
            streaming = None
        obs_record.setText('●' if recording or streaming else '○')
        set_label_style(obs_record, RED if recording or streaming else MUTED, 18)
        obs_record.setToolTip('Recording: ' + ('active' if recording else 'off') +
                              '; streaming: ' + ('unavailable' if streaming is None else 'active' if streaming else 'off'))
        obs_bridge.setText(
            "✓"
        )
        set_label_style(
            obs_bridge,
            GREEN,
            16
        )
    except Exception:
        obs_connected = False
        obs_client = None
        obs_bridge.setText(
            "✕"
        )
        set_label_style(
            obs_bridge,
            RED,
            16
        )
# ============================================================
# RIG HEALTH
# ============================================================
def update_rig_health():
    ableton_running = (
        ableton_process is not None
    )
    obs_running = (
        obs_process is not None
    )
    core_total = 3
    core_online = sum([
        audio_detected,
        morningstar_detected,
        ableton_running
    ])
    # OBS is treated as optional.
    # Your music rig can still be ready without streaming.
    if core_online == core_total:
        if obs_running:
            text = "● SYSTEM READY  •  OBS ONLINE"
        else:
            text = "● SYSTEM READY"
        health_status.setText(
            text
        )
        set_label_style(
            health_status,
            GREEN
        )
    elif core_online > 0:
        health_status.setText(
            f"● PARTIAL  •  {core_online}/{core_total} CORE"
        )
        set_label_style(
            health_status,
            YELLOW
        )
    else:
        health_status.setText(
            "● CORE SYSTEMS OFFLINE"
        )
        set_label_style(
            health_status,
            MUTED
        )
# ============================================================
# TIMERS
# ============================================================

for parent_layout, telemetry_row in ((audio_layout, audio_telemetry),
                                     (ableton_layout, ableton_telemetry),
                                     (obs_layout, obs_telemetry)):
    make_responsive(parent_layout, telemetry_row)

audio_section = wrap_card(audio_card, audio_layout, audio_header, audio_accent)
audio_mixer_drawer=MixerDrawer(native_monitor)
audio_layout.addWidget(audio_mixer_drawer)
ableton_section = wrap_card(ableton_card, ableton_layout, ableton_header, PURPLE)
obs_section = wrap_card(obs_card, obs_layout, obs_header, ORANGE)
controller_header = QHBoxLayout()
controller_header.addWidget(make_label("Morningstar", 12, BLUE, True))
controller_header.addStretch()
midi_layout.removeWidget(midi_status)
controller_header.addWidget(midi_status)
main.removeWidget(midi_card)
midi_card.setStyleSheet("QFrame { border: none; background: transparent; }")
# Reuse the existing live MIDI labels and history inside the Morningstar card.
main.removeItem(monitor_header)
monitor_header.setParent(None)
monitor_header.removeWidget(receiving)
monitor_title.hide()
controller_header.addWidget(receiving)
combined_body = QWidget()
combined_layout = QVBoxLayout(combined_body)
combined_layout.setContentsMargins(8, 0, 8, 4)
combined_layout.setSpacing(2)
midi_layout.removeWidget(mc6_image)
midi_info.removeWidget(midi_name)
artwork_slot = QWidget()
artwork_slot.setFixedHeight(46)
artwork_layout = QHBoxLayout(artwork_slot)
artwork_layout.setContentsMargins(0, 0, 0, 0)
artwork_layout.addWidget(mc6_image)
combined_layout.addWidget(artwork_slot)
midi_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
combined_layout.addWidget(midi_name)
mc6_image.setToolTip(midi_ports.text())
for card in (current_card, history_card):
    main.removeWidget(card)
    combined_layout.addWidget(card)
combined_body.setMinimumHeight(0)
history_card.hide()

current_card.setStyleSheet("QFrame { background: transparent; border: none; }")
current_layout.setContentsMargins(0, 1, 0, 1)
history_card.setStyleSheet("QFrame { background: transparent; border: none; }")
history_layout.setContentsMargins(2, 1, 2, 1)
controller_section = CollapsibleSection(controller_header, combined_body, BLUE)
controller_section.title = 'MIDI Monitor'
# Old construction containers are no longer displayed; callbacks keep the same labels.
midi_card.hide()
monitor_section = controller_section
# Remove the aggregate Rig Health block; keep the individual live readouts.
main.removeWidget(health_card)
health_card.hide()
ableton_badge = SoftwareBadge('Ableton')
obs_badge = SoftwareBadge('OBS')
ableton_section.header.layout().insertWidget(0, ableton_badge)
obs_section.header.layout().insertWidget(0, obs_badge)
# The pictures replace the old DAW/STREAM prefix; keep the application names.
for section in (ableton_section, obs_section):
    for label in section.header.findChildren(QLabel):
        if label.text() in ('DAW', 'STREAM'):
            label.hide()
for section,label in ((ableton_section,ableton_name_label),(obs_section,obs_name)):
    section.header.layout().removeWidget(label)
    label.setParent(section.header)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(False)
    section.header.center_title=label
    section.header.setMinimumHeight(30)
    label.show()
# Device identity already appears in the body; remove redundant category headings.
for section in (audio_section,controller_section):
    for label in section.header.findChildren(QLabel):
        if label.text().strip().lower() in ('audio interface','morningstar'):
            label.hide()
events_header=QHBoxLayout()
event_badge=ResponsiveImage(maximum=32,height=32)
event_badge.setFixedWidth(32)
event_badge.setPixmap(QPixmap(asset_path('Event Monitor.png')))
events_header.addWidget(event_badge)
event_title=make_label('Event Monitor',12,BLUE,True)
events_header.addWidget(event_title)
events_header.addStretch()
events_status=make_label('Monitoring',9,GREEN,True)
events_header.addWidget(events_status)
events_body=QWidget()
events_layout=QVBoxLayout(events_body)
events_layout.setContentsMargins(7,0,7,3)
events_layout.setSpacing(0)
event_lines=[EventLine() for _ in range(2)]
for line in event_lines:
    set_label_style(line,MUTED,11)
    events_layout.addWidget(line)
events_section=CollapsibleSection(events_header,events_body,BLUE)
events_section.title='Event Monitor'
events_section.placeholder.setText('Event Monitor · Open In Popout')
suite_button=TacticalButton('Suite')
suite_button.setToolTip('Open Troubleshooting Suite: full timeline, filters, history and export')
suite_button.setFixedSize(52,22)
suite_button.clicked.connect(open_troubleshooting)
events_section.content_layout.itemAt(0).layout().insertWidget(1,suite_button)
gaming_header=QHBoxLayout()
gaming_header.addWidget(make_label('Gaming / Network',11,GREEN,True))
gaming_header.addStretch()
gaming_status=make_label('Monitoring',8,MUTED,True)
gaming_header.addWidget(gaming_status)
gaming_body=QWidget()
gaming_outer=QVBoxLayout(gaming_body);gaming_outer.setContentsMargins(5,0,5,3);gaming_outer.setSpacing(3)
gaming_layout=QHBoxLayout();gaming_outer.addLayout(gaming_layout)
gaming_layout.setContentsMargins(5,0,5,3)
gaming_layout.setSpacing(2)
gaming_values=[]
for title in ('FPS','1% LOW','DOWN','UP'):
    box,value=telemetry_box(title,'—',GREEN if title in ('FPS','1% LOW') else BLUE)
    gaming_layout.addWidget(box)
    gaming_values.append(value)
fps_value,fps_low,network_down,network_up=gaming_values
wifi_dashboard_panel=WifiPanel(native_monitor);gaming_outer.addWidget(wifi_dashboard_panel)
fps_value.setToolTip('Displayed FPS from optional PresentMon capture; unavailable until frames arrive.')
gaming_section=CollapsibleSection(gaming_header,gaming_body,GREEN)
gaming_section.title='Gaming / Network'
gaming_tools_button=TacticalButton('Tools')
gaming_tools_button.setFixedSize(52,22)
gaming_tools_button.clicked.connect(lambda:(features.show(),features.raise_(),features.tabs.setCurrentIndex(1)))
gaming_section.content_layout.itemAt(0).layout().insertWidget(1,gaming_tools_button)
discord_header=QHBoxLayout()
discord_title=make_label('Discord',12,'#8993FF',True)
discord_header.addWidget(discord_title,1)
discord_header.addStretch()
discord_status=make_label('● CLOSED',9,MUTED,True)
# Connection state lives below Setup at the right.
discord_avatar=QLabel()
discord_avatar.setFixedSize(28,28)
discord_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
discord_avatar.setPixmap(QPixmap(asset_path('Discord.png')).scaled(28,28,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
discord_body=QWidget()
discord_row=QHBoxLayout(discord_body)
discord_row.setContentsMargins(8,0,8,2)
discord_row.setSpacing(6)
discord_brand=QLabel()
discord_brand.setFixedSize(48,48)
discord_brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
discord_brand.setPixmap(QPixmap(asset_path('Discord.png')).scaled(48,48,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
discord_brand.setToolTip('Discord')
discord_user=make_label('Connect In Setup',9,'#8993FF',True)
discord_user.setAlignment(Qt.AlignmentFlag.AlignCenter)
discord_user.setMinimumWidth(0)
discord_account_status=make_label('Status Unavailable',8,MUTED)
discord_account_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
discord_account_status.setToolTip('Discord does not provide Online, Invisible, Idle, or DND through this profile connection.')
discord_brand_slot=QWidget()
discord_brand_layout=QHBoxLayout(discord_brand_slot)
discord_brand_layout.setContentsMargins(0,0,0,0)
discord_brand_layout.addWidget(discord_brand,0,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
discord_brand_layout.addStretch()
discord_row.addWidget(discord_brand_slot,1)
avatar_column=QVBoxLayout()
avatar_column.setSpacing(0)
avatar_column.addWidget(discord_avatar,0,Qt.AlignmentFlag.AlignHCenter)
avatar_column.addWidget(discord_user,0,Qt.AlignmentFlag.AlignHCenter)
discord_account_status.hide()
discord_row.addLayout(avatar_column,1)
discord_spacer=QWidget()
discord_metrics=QVBoxLayout(discord_spacer)
discord_metrics.setContentsMargins(0,0,0,0)
discord_metrics.setSpacing(1)
discord_process_load=make_label('CPU — · RAM —',9,'#B6BFFF')
discord_process_load.setAlignment(Qt.AlignmentFlag.AlignRight)
discord_process_uptime=make_label('Uptime —',9,MUTED)
discord_process_uptime.setAlignment(Qt.AlignmentFlag.AlignRight)
discord_metrics.addWidget(discord_process_load)
discord_metrics.addWidget(discord_process_uptime)
discord_row.addWidget(discord_spacer,1)
discord_section=CollapsibleSection(discord_header,discord_body,'#8993FF')
discord_brand_layout.removeWidget(discord_brand)
discord_brand.setParent(discord_section)
discord_section.left_brand=discord_brand
discord_brand.show()
discord_section.title='Discord'
discord_setup=TacticalButton('Setup')
discord_setup.setFixedSize(52,18)
discord_setup.clicked.connect(lambda:(features.show(),features.raise_(),features.tabs.setCurrentIndex(5)))
discord_tools=QVBoxLayout()
discord_tools.setSpacing(1)
discord_tools.addWidget(discord_setup,0,Qt.AlignmentFlag.AlignRight)
discord_status.setAlignment(Qt.AlignmentFlag.AlignRight)
discord_tools.addWidget(discord_status,0,Qt.AlignmentFlag.AlignRight)
discord_section.content_layout.itemAt(0).layout().insertLayout(1,discord_tools)
for section,title in ((events_section,event_title),(discord_section,discord_title)):
    section.header.layout().removeWidget(title)
    title.setParent(section.header)
    title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    title.setWordWrap(False)
    title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    section.header.center_title=title
    title.show()
for section in (events_section,ableton_section,obs_section):
    section.header.setMinimumHeight(36)
discord_section.header.setMinimumHeight(30)
discord_section.header.title_center_target=discord_avatar
# Xbox is an independent, modular hardware-input surface.
xbox_header=QHBoxLayout()
xbox_header.addWidget(make_label('Xbox Controller',11,GREEN,True))
xbox_header.addStretch()
xbox_bt_icon=BluetoothGlyph()
xbox_bt_icon.setFixedSize(15,15)
xbox_bt_icon.setToolTip('Windows Bluetooth radio status (not controller transport)')
xbox_header.addWidget(xbox_bt_icon,0,Qt.AlignmentFlag.AlignVCenter)
xbox_status=make_label('● SCANNING',9,MUTED,True)
xbox_header.addWidget(xbox_status)
xbox_body=QWidget()
xbox_outer=QVBoxLayout(xbox_body)
xbox_outer.setContentsMargins(8,1,0,4)
xbox_outer.setSpacing(4)
xbox_layout=QHBoxLayout()
xbox_layout.setContentsMargins(0,0,0,0)
xbox_layout.setSpacing(5)
xbox_outer.addLayout(xbox_layout)
xbox_photo=QLabel()
xbox_photo.setFixedSize(98,69)
xbox_photo.setPixmap(blended_controller_pixmap(asset_path('Xbox_Controller.png')).scaled(98,69,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
xbox_photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
xbox_photo.setStyleSheet('background:transparent; border:none;')
xbox_layout.addWidget(xbox_photo)
xbox_fields=QGridLayout()
xbox_fields.setContentsMargins(0,0,0,0)
xbox_fields.setSpacing(2)
xbox_pad_box,xbox_slot_value=telemetry_box('PAD','1 / 0',GREEN)
xbox_last_box,xbox_last_value=telemetry_box('LAST','—',GREEN)
xbox_battery_box,xbox_battery_value=telemetry_box('BATTERY','—',GREEN)
xbox_mode_box,xbox_mode_value=telemetry_box('MODE','MONITOR',GREEN)
for i,cell in enumerate((xbox_pad_box,xbox_last_box,xbox_battery_box,xbox_mode_box)):
    xbox_fields.addWidget(cell,i//2,i%2)
xbox_fields.setColumnStretch(0,1)
xbox_fields.setColumnStretch(1,1)
xbox_layout.addLayout(xbox_fields,1)
xbox_controls_live=LivePadPanel()
xbox_outer.addWidget(xbox_controls_live)
xbox_section=CollapsibleSection(xbox_header,xbox_body,GREEN)
xbox_section.title='Xbox Controller'
xbox_test_button=TacticalButton('Suite',accent=GREEN)
xbox_test_button.setFixedSize(50,22)
xbox_test_button.setToolTip('Open live Xbox controller diagnostics and Bluetooth status')
xbox_test_button.clicked.connect(open_xbox_diagnostics)
xbox_section.content_layout.itemAt(0).layout().insertWidget(1,xbox_test_button)

def xbox_battery_reading(monitor):
    state=monitor.states[monitor.slot]
    if state is None:return '—','Controller disconnected'
    snapshot=globals().get('peripheral_monitor')
    if snapshot is not None and sum(p is not None for p in monitor.states)==1:
        candidates=[d for d in snapshot.snapshot.devices if d.connected is True and d.kind=='Controller']
        # Only attribute an Xbox-specific endpoint when both sides are unambiguous.
        if len(candidates)==1 and 'xbox' in candidates[0].name.casefold() and candidates[0].battery is not None:
            return f'{candidates[0].battery}%',candidates[0].source+' · '+candidates[0].name
    if state.battery not in ('Unavailable','Unknown','Wired'):
        return state.battery,'XInput battery level (coarse device-reported reading)'
    return ('Wired / no %' if state.battery=='Wired' else 'Not reported'),'Battery level unavailable from Windows or device driver'


def update_xbox_dashboard(monitor):
    state=monitor.states[monitor.slot]
    xbox_controls_live.set_state(state)
    status='● CONNECTED' if state else '● OFFLINE' if monitor.ready else '● SCANNING'
    if monitor.driver in ('Polling unavailable','XInput requires Windows'):
        status='● UNAVAILABLE'
    changed=xbox_status.text()!=status
    if changed:
        xbox_status.setText(status)
        set_label_style(xbox_status,GREEN if state else MUTED,9)
    xbox_bt_icon.set_detected(monitor.radio=='Radio detected')
    tooltip=f'{monitor.driver} · Bluetooth: {monitor.radio} (adapter only)\n{monitor.diagnostics}'
    if xbox_status.toolTip()!=tooltip:
        xbox_status.setToolTip(tooltip)
    last=monitor.last[monitor.slot]
    updates=((xbox_slot_value,f'{monitor.slot+1} / {sum(p is not None for p in monitor.states)}'),
             (xbox_last_value,last),
             (xbox_battery_value,xbox_battery_reading(monitor)[0]),
             (xbox_mode_value,'ARMED' if monitor.armed else 'MONITOR'))
    for label,value in updates:
        if label.text()!=value:
            label.setText(value)
            label.setToolTip(value)
            changed=True
    battery_tip=xbox_battery_reading(monitor)[1]
    if xbox_battery_value.toolTip()!=battery_tip:xbox_battery_value.setToolTip(battery_tip)
    pad_tip=f'Selected controller slot {monitor.slot+1} · {sum(p is not None for p in monitor.states)} of 4 connected'
    if xbox_slot_value.toolTip()!=pad_tip:xbox_slot_value.setToolTip(pad_tip)
    if changed:
        xbox_section.sync_compact()
    xbox_page.refresh(monitor)

def open_peripheral_diagnostics():
    if 'peripheral_page' not in globals():return
    features.show();features.raise_();features.tabs.setCurrentWidget(peripheral_page)
    screen=features.screen() or window.screen()
    if screen:
        bounds=screen.availableGeometry()
        features.resize(min(max(features.width(),825),bounds.width()-30),min(max(features.height(),700),bounds.height()-50))


def make_peripheral_section(title,accent,status,body):
    header=QHBoxLayout()
    header.addWidget(make_label(title,11,accent,True))
    header.addStretch(1)
    header.addWidget(status)
    section=CollapsibleSection(header,body,accent)
    section.title=title
    tools=TacticalButton('Devices',accent=accent)
    tools.setFixedSize(58,22)
    tools.clicked.connect(open_peripheral_diagnostics)
    section.content_layout.itemAt(0).layout().insertWidget(1,tools)
    return section

PERIPHERAL_BLUE='#49CFFF'
input_status=make_label('● LIVE',9,PERIPHERAL_BLUE,True)
input_body=QWidget();input_layout=QVBoxLayout(input_body)
input_layout.setContentsMargins(8,1,0,4);input_layout.setSpacing(4)
input_fields=QGridLayout();input_fields.setSpacing(2)
input_kbox,input_keyboard_battery=telemetry_box('KEY BAT','—',PERIPHERAL_BLUE)
input_mbox,input_mouse_battery=telemetry_box('MOUSE BAT','—',PERIPHERAL_BLUE)
input_sbox,input_mouse_speed=telemetry_box('SPEED','—',PERIPHERAL_BLUE)
input_abox,input_mouse_accel=telemetry_box('PRECISION','—',PERIPHERAL_BLUE)
for i,cell in enumerate((input_kbox,input_mbox,input_sbox,input_abox)):
    input_fields.addWidget(cell,i//2,i%2)
input_fields.setColumnStretch(0,1);input_fields.setColumnStretch(1,1)
input_layout.addLayout(input_fields)
input_live=InputLivePanel();input_layout.addWidget(input_live)
input_section=make_peripheral_section('Keyboard / Mouse',PERIPHERAL_BLUE,input_status,input_body)

bluetooth_status=make_label('● SCANNING',9,MUTED,True)
bt_body=QWidget();bt_layout=QVBoxLayout(bt_body)
bt_layout.setContentsMargins(8,1,0,4);bt_layout.setSpacing(4)
bt_stats=QHBoxLayout();bt_stats.setSpacing(3)
bt_rad_box,bt_radio_value=telemetry_box('RADIO','—',PERIPHERAL_BLUE)
bt_count_box,bt_count_value=telemetry_box('CONNECTED','—',PERIPHERAL_BLUE)
bt_bat_box,bt_bat_value=telemetry_box('BATTERY','—',PERIPHERAL_BLUE)
for cell in (bt_rad_box,bt_count_box,bt_bat_box):bt_stats.addWidget(cell,1)
bt_layout.addLayout(bt_stats)
bt_list=DeviceListPanel(3);bt_layout.addWidget(bt_list)
bluetooth_section=make_peripheral_section('Bluetooth Devices','#6BA7FF',bluetooth_status,bt_body)

def update_peripheral_dashboard(monitor):
    def assign(label,value,tip=None):
        changed=label.text()!=value
        if changed:label.setText(value)
        if tip and label.toolTip()!=tip:label.setToolTip(tip)
        return changed
    snapshot=monitor.snapshot
    k,ks=device_battery(snapshot,'Keyboard');m,ms=device_battery(snapshot,'Mouse')
    # Compact values keep long explanations in tooltips.
    short=lambda v:'N/R' if v=='Not reported' else v
    dx,dy,rate,buttons,speed,accel=monitor.sample
    changed=assign(input_keyboard_battery,short(k),ks)
    changed=assign(input_mouse_battery,short(m),ms) or changed
    changed=assign(input_mouse_speed,f'{speed}/20' if speed is not None else '—','Windows pointer speed, not hardware DPI') or changed
    changed=assign(input_mouse_accel,'ON' if accel else 'OFF' if accel is not None else '—','Enhance pointer precision') or changed
    input_live.set_state(monitor)
    if changed:input_section.sync_compact()
    radio=getattr(globals().get('xbox_monitor'),'radio','Checking…')
    assign(bt_radio_value,'DETECTED' if radio=='Radio detected' else '—',radio)
    count=sum(d.connected is True for d in snapshot.devices)
    stats=assign(bt_count_value,str(count) if snapshot.authoritative else f'{count}+' if count else '—',snapshot.status)
    stats=assign(bt_bat_value,str(sum(d.battery is not None for d in snapshot.devices)), 'Devices with reported battery percentages') or stats
    status=('● CONNECTED' if count else '● READY') if snapshot.authoritative else ('● PARTIAL' if count else '● SCANNING' if snapshot.status.startswith('Scanning') else '● CHECK API')
    if assign(bluetooth_status,status,snapshot.status):
        set_label_style(bluetooth_status,GREEN if count else MUTED,9);stats=True
    bt_list.set_snapshot(snapshot)
    if stats:bluetooth_section.sync_compact()
    if 'peripheral_page' in globals():peripheral_page.refresh(monitor)
    if 'xbox_monitor' in globals():
        # Re-evaluate battery on inventory changes, not every mouse sample.
        if globals().get('_last_battery_snapshot')!=snapshot:
            globals()['_last_battery_snapshot']=snapshot
            update_xbox_dashboard(xbox_monitor)

dashboard_sections = [audio_section, controller_section, ableton_section, obs_section, gaming_section, xbox_section, input_section, bluetooth_section, events_section, discord_section]
for key, section in zip(("audio", "controller", "ableton", "obs", "gaming", "xbox", "input_devices", "bluetooth", "events", "discord"), dashboard_sections):
    section.section_id = key
    if key == 'ableton':
        section.accent = '#38BCEB'
    elif key == 'obs':
        section.accent = '#7CA9F5'
    elif key == 'controller':
        section.accent = '#219DFF'
    section.group_id = "software" if key in ("ableton", "obs", "gaming", "xbox", "events", "discord") else "hardware"
settings = QSettings("Ginja", "LiveRigMonitor")
saved_order = settings.value("dashboard/order", [])
if not isinstance(saved_order, list):
    saved_order = []
ordered_sections = sorted(dashboard_sections, key=lambda section: saved_order.index(section.section_id)
                          if section.section_id in saved_order else len(saved_order) + dashboard_sections.index(section))
saved_groups = settings.value("dashboard/groups", {})
if isinstance(saved_groups, dict):
    for section in ordered_sections:
        if saved_groups.get(section.section_id) in ("hardware", "software"):
            section.group_id = saved_groups[section.section_id]
for section in dashboard_sections:
    if section.section_id in preferences.get('dashboard_collapsed',[]):
        section.set_compact(True,save=False)
dashboard_grid = DashboardGrid(ordered_sections)
main.insertWidget(main.count() - 1, dashboard_grid)
# Compact artwork remains visible alongside the live readings.
# Keep both real device images visible as compact identification cues.
audio_layout.removeWidget(audio_image)
audio_layout.removeWidget(audio_name_label)
audio_identity = QHBoxLayout()
audio_identity.setSpacing(7)
audio_identity.addWidget(audio_image, 1)
audio_layout.insertWidget(0, audio_name_label)
audio_name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
audio_layout.insertLayout(0, audio_identity)
audio_layout.setSpacing(1)
audio_section.content_layout.setContentsMargins(2, 0, 2, 2)
audio_section.header.setMinimumHeight(17)
audio_image.show()
mc6_image.show()
audio_name_label.setWordWrap(True)
set_label_style(audio_name_label, WHITE if audio_detected else MUTED, 11)
midi_layout.setContentsMargins(7, 0, 7, 5)
midi_layout.setSpacing(2)

# Place artwork directly against the upper card interior, before the title/status row.
audio_identity.removeWidget(audio_image)
combined_layout.removeWidget(artwork_slot)
for section,picture,name_label in ((audio_section,audio_image,audio_name_label),(controller_section,artwork_slot,midi_name)):
    if section is audio_section:
        audio_layout.removeWidget(name_label)
    else:
        combined_layout.removeWidget(name_label)
    name_label.setWordWrap(False)
    name_label.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
    name_label.setMinimumWidth(0)
    section.header.layout().insertWidget(0,name_label,1)
    section.header.layout().insertWidget(0,picture)
    section.content_layout.setContentsMargins(6,3,6,3)
    section.content_layout.setSpacing(1)
    section.header.setMinimumHeight(40)
hardware_link_buttons={}
audio_model_label=make_label('',9,MUTED)
midi_model_label=make_label('MC6 Pro',9,MUTED)
for section,key,title,model in ((audio_section,'audio',audio_name_label,audio_model_label),(controller_section,'controller',midi_name,midi_model_label)):
    section.header.layout().removeWidget(title)
    identity_panel=QWidget(section.header)
    identity=QVBoxLayout(identity_panel)
    identity.setContentsMargins(0,0,0,0)
    identity.setSpacing(0)
    for label in (title,model):
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setMinimumWidth(0)
        label.setWordWrap(False)
        identity.addWidget(label)
    link=TacticalButton('Hardware Link')
    link.setFixedSize(90,18)
    link.setToolTip('Open The Device Control App · Configure In Settings → Devices')
    link.clicked.connect(lambda checked=False,k=key:open_hardware_manager(k))
    identity.addWidget(link,0,Qt.AlignmentFlag.AlignHCenter)
    section.header.center_identity=identity_panel
    identity_panel.show()
    section.header.setMinimumHeight(46)
    hardware_link_buttons[key]=link
artwork_slot.setFixedSize(70,36)
mc6_image.image_height=33
mc6_image.setFixedSize(70,33)
audio_image.image_height=31
audio_image.setFixedSize(95,31)
class DashboardSectionFloat(QWidget):
    """A resizable tool window with its own scrollable live canvas."""
    def __init__(self,section):
        flags=Qt.WindowType.Window
        if preferences.get('popouts_on_top',True):
            flags|=Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None,flags)
        self.section=section
        self.setWindowTitle('Ginja — '+section.title)
        self.setObjectName('sectionFloatSurface')
        self.setStyleSheet('QWidget#sectionFloatSurface { background:#070D13; }')
        self.setMinimumSize(300,95)
        self.body_layout=QVBoxLayout(self)
        self.body_layout.setContentsMargins(5,5,5,5)
        self.body_layout.setSpacing(0)
        self.surface=ScaledSurface(464,self,scrollable=True)
        self.body_layout.addWidget(self.surface)

    def attach(self,body):
        self.surface.insertWidget(0,body)

    def detach(self,body):
        self.surface.removeWidget(body)

    def fit_content(self):
        if self.surface.canvas is None or not self.isVisible():
            return
        self.surface.refresh()
        size=self.surface.natural_size()
        screen=self.screen() or window.screen() or app.primaryScreen()
        if screen is None:
            return
        bounds=screen.availableGeometry()
        extra=max(0,self.frameGeometry().height()-self.height())
        desired=math.ceil(size.height()*max(1,self.width()-10)/max(1,size.width()))+10
        limit=max(self.minimumHeight(),bounds.height()-extra-10)
        self.resize(self.width(),max(self.minimumHeight(),min(desired,limit)))
        clamp_overlay_to_screen(self)

    def closeEvent(self,event):
        self.section.redock()
        event.accept()

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)



def place_dashboard_home():
    if window.isMaximized() or window.isFullScreen():window.showNormal()
    screen=window.screen() or app.primaryScreen()
    if not screen:return
    bounds=screen.availableGeometry()
    # Leave the upper ~21% free; fit or scroll the modular deck below it.
    headroom=min(240,max(0,round(bounds.height()*.21)))
    headroom=min(headroom,max(0,bounds.height()-window.minimumHeight()-45))
    window.move(bounds.left()+4,bounds.top()+headroom)
    fit_dashboard()
    dashboard_surface.refresh()
    dashboard_surface.verticalScrollBar().setValue(0)

def apply_dashboard_size(width):
    if window.isMaximized() or window.isFullScreen():window.showNormal()
    screen=window.screen() or app.primaryScreen()
    if screen:
        bounds=screen.availableGeometry()
        width=min(width,max(window.minimumWidth(),bounds.width()-12))
        x=min(max(window.x(),bounds.left()),max(bounds.left(),bounds.right()-width-8))
        y=min(max(window.y(),bounds.top()),max(bounds.top(),bounds.bottom()-window.minimumHeight()-40))
        window.move(x,y)
    window.resize(width,window.height())
    fit_dashboard()
    dashboard_surface.refresh()

def save_popout_snapshot():
    saved={}
    for key,panel in all_popout_items():
        if panel.isVisible() and key!='midi-fallback':
            g=panel.geometry()
            saved[key]=[g.x(),g.y(),g.width(),g.height()]
    if not saved:
        QToolTip.showText(QCursor.pos(),'Open one or more popouts first; nothing saved.')
        return
    settings.setValue('workspace/popout_snapshot',json.dumps(saved))
    QToolTip.showText(QCursor.pos(),f'Saved {len(saved)} popout positions and sizes.')
    if 'journal' in globals():journal.record('Info','Overlays',f'Saved workspace snapshot ({len(saved)} popouts)')

def recall_popout_snapshot():
    try:saved=json.loads(settings.value('workspace/popout_snapshot','{}'))
    except (TypeError,ValueError):return
    known=dict(all_popout_items())
    if not isinstance(saved,dict):return
    for key,g in saved.items():
        if key not in known or not isinstance(g,list) or len(g)!=4 or not all(isinstance(v,int) for v in g):continue
        panel=known[key]
        if not panel.isVisible():
            if key=='clock':clock_overlay.show_overlay()
            elif key=='weather':weather_overlay.show_overlay()
            else:overlays.set_choice(key,True)
        if panel.isVisible():
            panel.setGeometry(*g);clamp_overlay_to_screen(panel)
            remember_overlay_geometry(panel,key)
    QToolTip.showText(QCursor.pos(),'Reopened saved popouts. Other open monitors were preserved.')
    if 'journal' in globals():journal.record('Info','Overlays','Recalled workspace snapshot')

class DockableDashboardSection(QFrame):
    """Collapsible workbench section, with a single live widget that can float."""
    def __init__(self,key,title,body,accent=BLUE):
        super().__init__()
        self.key,self.title,self.body,self.accent=key,title,body,accent
        self.summary=''
        self.floating_active=False
        self.detached=False
        self.floating=None
        stored=preferences.get('main_sections_collapsed',[])
        self.collapsed=key in stored if isinstance(stored,list) else False
        self.setObjectName('dashboardWorkbenchSection')
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Maximum)
        self.setStyleSheet('QFrame#dashboardWorkbenchSection { background:#080E15; border:1px solid #304451; border-radius:5px; }')
        self.stack=QVBoxLayout(self)
        self.stack.setContentsMargins(5,4,5,4)
        self.stack.setSpacing(4)
        header=QWidget()
        header.setStyleSheet('background:transparent;')
        line=QHBoxLayout(header)
        line.setContentsMargins(0,0,0,0);line.setSpacing(3)
        left=QWidget()
        left.setFixedWidth(158 if key=='modules' else 134 if key=='system' else 122)
        left_line=QHBoxLayout(left);left_line.setContentsMargins(0,0,0,0);left_line.setSpacing(4)
        self.collapse_button=QPushButton()
        self.collapse_button.setFixedSize(25,24)
        self.collapse_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_button.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        left_line.addWidget(self.collapse_button)
        # Global collapse/expand only appears in the first section header.
        if key=='system':
            self.all_button=QPushButton('All −')
            self.all_button.setFixedSize(43,24)
            self.all_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.all_button.setStyleSheet('QPushButton { background:#10202B; border:1px solid #3A5364; color:#A3DFF5; border-radius:3px; font-size:11px; font-weight:700; padding:0; } QPushButton:hover, QPushButton:focus { border-color:#00A8FF; color:white; }')
            self.all_button.clicked.connect(toggle_workbench_compact)
            left_line.addWidget(self.all_button)
            self.home_button=QPushButton('Home')
            self.home_button.setFixedSize(49,24)
            self.home_button.setToolTip('Return dashboard to the left, below the top popout area')
            self.home_button.clicked.connect(lambda:place_dashboard_home())
            left_line.addWidget(self.home_button)
        if key=='popouts':
            self.save_layout_button=QPushButton('Save')
            self.save_layout_button.setFixedSize(42,24)
            self.save_layout_button.setToolTip('Save the current open popouts and their individual positions and sizes')
            self.save_layout_button.clicked.connect(save_popout_snapshot)
            left_line.addWidget(self.save_layout_button)
            self.top_button=QPushButton('Pin')
            self.top_button.setFixedSize(36,24);self.top_button.setCheckable(True)
            self.top_button.setChecked(bool(preferences.get('popouts_on_top',True)))
            self.top_button.setToolTip('Keep all monitoring popouts above other windows. Independent of main dashboard Pin.')
            self.top_button.toggled.connect(set_popouts_on_top)
            left_line.addWidget(self.top_button)
        if key=='modules':
            self.module_show_all=RoundModuleAction('+','Show all dashboard modules',GREEN,diameter=22)
            self.module_hide_all=RoundModuleAction('−','Hide all dashboard modules',MUTED,diameter=22)
            self.module_show_all.clicked.connect(lambda:set_all_modules(True))
            self.module_hide_all.clicked.connect(lambda:set_all_modules(False))
            left_line.addWidget(self.module_show_all)
            left_line.addWidget(self.module_hide_all)
            self.module_count=make_label('0/10',10,MUTED,True)
            self.module_count.setFixedWidth(40)
            self.module_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.module_count.setToolTip('Selected dashboard modules')
            left_line.addWidget(self.module_count)
        left_line.addStretch(1)
        line.addWidget(left)
        self.title_button=QPushButton(title.upper())
        self.title_button.setFixedHeight(24)
        self.title_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title_button.clicked.connect(lambda:self.set_collapsed(not self.collapsed))
        title_size=11 if key=='modules' else 12
        self.title_button.setStyleSheet(f'QPushButton {{ background:transparent; border:none; color:{WHITE}; font-size:{title_size}px; font-weight:700; padding:0; }} QPushButton:hover, QPushButton:focus {{ color:{accent}; }}')
        line.addWidget(self.title_button,1)
        right=QWidget();right.setFixedWidth(158 if key=='modules' else 134 if key=='system' else 122)
        right_line=QHBoxLayout(right);right_line.setContentsMargins(0,0,0,0);right_line.setSpacing(3)
        right_line.addStretch(1)
        if key=='system':
            # The live WLAN chip belongs to system health, not the clock.
            self.wifi_status_chip=WifiStatusChip(native_monitor)
            self.wifi_status_chip.setFixedSize(76,24)
            right_line.addWidget(self.wifi_status_chip)
            global wifi_status_chip
            wifi_status_chip=self.wifi_status_chip
        if key=='popouts':
            self.recall_layout_button=QPushButton('Recall')
            self.recall_layout_button.setFixedSize(48,24)
            self.recall_layout_button.setToolTip('Reopen and reposition the saved popouts')
            self.recall_layout_button.clicked.connect(recall_popout_snapshot)
            right_line.addWidget(self.recall_layout_button)
        if key=='modules':
            self.module_simple=make_module_mode_button(True,compact_control=True)
            self.module_detailed=make_module_mode_button(False,compact_control=True)
            right_line.addWidget(self.module_simple)
            right_line.addWidget(self.module_detailed)
        self.float_button=QPushButton()
        self.float_button.setFixedSize(51 if key in ('modules','system','popouts') else 63,24)
        self.float_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.float_button.clicked.connect(self.toggle_float)
        right_line.addWidget(self.float_button)
        line.addWidget(right)
        action_style=f'QPushButton {{ background:#10202B; border:1px solid #3A5364; color:#C8DFEA; border-radius:3px; font-size:11px; font-weight:600; padding:0; }} QPushButton:hover, QPushButton:focus {{ border-color:{accent}; color:white; background:#203845; }} QPushButton:disabled {{ color:#53636C; border-color:#26333C; }}'
        self.collapse_button.setStyleSheet(action_style)
        self.float_button.setStyleSheet(action_style)
        for control in ([self.home_button] if key=='system' else [self.save_layout_button,self.top_button,self.recall_layout_button] if key=='popouts' else []):
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.setStyleSheet(action_style+' QPushButton:checked {background:#194052;color:#89E0FF;border-color:#33B2E5;}')
        self.stack.addWidget(header)
        self.stack.addWidget(body)
        self.update_header()
        body.setVisible(not self.collapsed)

    def set_summary(self,text):
        if text!=self.summary:
            self.summary=text
            self.update_header()

    def update_header(self):
        caption='+' if self.collapsed else '−'
        if self.collapse_button.text()!=caption:
            self.collapse_button.setText(caption)
        self.collapse_button.setEnabled(not self.detached)
        self.title_button.setEnabled(not self.detached)
        if self.key=='modules':
            for control in (self.module_show_all,self.module_hide_all,self.module_simple,self.module_detailed):
                control.setEnabled(not self.detached)
        self.collapse_button.setToolTip(('Expand ' if self.collapsed else 'Collapse ')+self.title)
        self.title_button.setToolTip(self.collapse_button.toolTip())
        self.collapse_button.setAccessibleName(self.collapse_button.toolTip())
        label='Dock ↙' if self.detached else 'Pop ↗'
        if self.float_button.text()!=label:
            self.float_button.setText(label)
        self.float_button.setToolTip(('Return ' if self.detached else 'Float ')+self.title+(' to the dashboard' if self.detached else ' as an independent tool window'))
        self.float_button.setAccessibleName(self.float_button.toolTip())

    def set_collapsed(self,collapsed,save=True,refresh=True):
        if self.detached:
            return
        self.collapsed=bool(collapsed)
        self.body.setVisible(not self.collapsed)
        self.update_header()
        if save:
            save_dashboard_collapse_state()
        if refresh:
            schedule_dashboard_relayout()

    def toggle_float(self):
        # Queue the reparent: a native/graphics-proxy button may be midway
        # through delivering its release event.
        QTimer.singleShot(0,self.redock if self.detached else self.undock)

    def undock(self):
        if self.detached or globals().get('_closing',False):
            return
        if self.floating is None:
            self.floating=DashboardSectionFloat(self)
        if self.key=='modules':
            self.floating_active=bool(preferences.get('dashboard_selected',[]))
            floating_module_tools.show()
        self.detached=True
        if self.key=='modules':
            # A detached module deck opens its saved readings, even when
            # the main workbench is currently in Basic View.
            dashboard_grid.reflow()
        body_width=max(400,self.body.width(),self.body.minimumSizeHint().width())
        self.stack.removeWidget(self.body)
        self.body.hide()
        self.body.setParent(None)
        self.floating.attach(self.body)
        size=self.floating.surface.natural_size()
        self.floating.resize(body_width+10,max(95,size.height()+10))
        saved=settings.value('dashboard/float/'+self.key,'')
        if saved:
            self.floating.restoreGeometry(QByteArray.fromHex(str(saved).encode()))
        self.floating.show()
        self.floating.raise_()
        self.floating.fit_content()
        if saved:
            clamp_overlay_to_screen(self.floating)
        else:
            place_new_popouts([('panel/'+self.key,self.floating)],remember=False)
        self.update_header()
        if self.key=='modules':
            refresh_dashboard_modules()
        schedule_dashboard_relayout()

    def redock(self,refresh=True):
        global dashboard_advanced
        if not self.detached:
            return
        floating=self.floating
        settings.setValue('dashboard/float/'+self.key,floating.saveGeometry().toHex().data().decode())
        floating.detach(self.body)
        self.body.hide()
        self.body.setParent(self)
        self.stack.addWidget(self.body)
        self.detached=False
        floating.hide()
        if self.key=='modules':
            floating_module_tools.hide()
            dashboard_advanced=dashboard_advanced and self.floating_active
            dashboard_grid.reflow()
            refresh_dashboard_modules()
        self.body.setVisible(not self.collapsed)
        self.update_header()
        if refresh:
            schedule_dashboard_relayout()


def save_dashboard_collapse_state():
    preferences['main_sections_collapsed']=[key for key,section in globals().get('main_dashboard_sections',{}).items() if section.collapsed]
    settings.setValue('appearance',json.dumps(preferences))


def schedule_dashboard_relayout():
    if globals().get('_closing',False):
        return
    if 'refresh_workbench_status' in globals():
        refresh_workbench_status()
    if 'dashboard_surface' in globals():
        # Coalesce size changes when multiple sections collapse together.
        if not globals().get('_workbench_relayout_pending',False):
            globals()['_workbench_relayout_pending']=True
            QTimer.singleShot(0,finish_dashboard_relayout)


def finish_dashboard_relayout():
    globals()['_workbench_relayout_pending']=False
    if globals().get('_closing',False):
        return
    dashboard_surface.refresh()
    fit_dashboard()


def redock_dashboard_sections(refresh=True):
    for section in globals().get('main_dashboard_sections',{}).values():
        section.redock(refresh=False)
    if refresh:
        schedule_dashboard_relayout()


def toggle_workbench_compact():
    sections=[section for section in globals().get('main_dashboard_sections',{}).values() if not section.detached]
    if not sections:
        return
    collapse=any(not section.collapsed for section in sections)
    for section in sections:
        section.set_collapsed(collapse,save=False,refresh=False)
    save_dashboard_collapse_state()
    schedule_dashboard_relayout()


def refresh_workbench_status():
    sections=globals().get('main_dashboard_sections',{})
    hero_panel=sections.get('system')
    if hero_panel is not None:
        docked=[section for section in sections.values() if not section.detached]
        compact=bool(docked) and all(section.collapsed for section in docked)
        label='All +' if compact else 'All −'
        if hero_panel.all_button.text()!=label:
            hero_panel.all_button.setText(label)
        hint='Expand all docked sections' if compact else 'Collapse all docked sections'
        hero_panel.all_button.setToolTip(hint)
        hero_panel.all_button.setAccessibleName(hint)
        if hero_panel.all_button.isEnabled()!=bool(docked):
            hero_panel.all_button.setEnabled(bool(docked))


class RoundModuleAction(QPushButton):
    """Compact, recognizable +/- controls for showing and hiding every module."""
    def __init__(self,symbol,tooltip,accent,diameter=25):
        super().__init__(symbol)
        self.setFixedSize(diameter,diameter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tooltip)
        self.setToolTip(tooltip)
        self.setStyleSheet(f'QPushButton {{ background:#132431; border:1px solid #52707F; border-radius:{diameter//2}px; color:{accent}; font-size:{17 if diameter<25 else 18}px; font-weight:700; padding:0; }} QPushButton:hover, QPushButton:focus {{ border-color:{accent}; color:white; background:#234151; }} QPushButton:pressed {{ background:#0A1720; }}')


def make_module_mode_button(simple,compact_control=False):
    button=QPushButton('Simple' if simple else 'Detailed')
    button.setCheckable(True)
    button.setFixedSize((48 if simple else 52) if compact_control else 75,22 if compact_control else 25)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAccessibleName('Simple module readings' if simple else 'Detailed module readings')
    button.setToolTip('Simple: compact numeric readings without artwork' if simple else 'Detailed: full monitoring views with graphics')
    button.setStyleSheet('QPushButton { background:#101E29; border:1px solid #375064; border-radius:4px; color:#A9C3D0; font-size:'+('10px' if compact_control else '11px')+'; font-weight:600; padding:0; } QPushButton:checked { background:#1C3D4E; border-color:#00A8FF; color:white; } QPushButton:hover, QPushButton:focus { border-color:#90D8F6; } QPushButton:disabled { color:#53636C; border-color:#26333C; }')
    button.clicked.connect(lambda checked=False,mode=simple:set_dashboard_card_mode(mode))
    return button


class DashboardModuleButton(QPushButton):
    """One independent docked monitoring card, never a floating-window launcher."""
    def __init__(self, key, caption, accent, artwork=None):
        super().__init__(caption)
        self.key, self.accent = key, accent
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(55)
        self.setMinimumWidth(48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(caption + ' dashboard module')
        self.artwork = QPixmap(asset_path(artwork)) if artwork else QPixmap()
        if not self.artwork.isNull():
            # The supplied Ableton asset is a wordmark; use its symbol.
            if key == 'ableton':
                bounds = QRegion(self.artwork.mask()).boundingRect()
                if not bounds.isEmpty():
                    bounds.setWidth(max(1, round(bounds.width() * .32)))
                    self.artwork = self.artwork.copy(bounds)
            elif key == 'obs' and self.artwork.width() >= 682 and self.artwork.height() >= 360:
                self.artwork = self.artwork.copy(398,76,284,284)
        self.clicked.connect(lambda checked: toggle_dashboard_module(self.key,solo=bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)))

    def paint_symbol(self, painter, cx, cy):
        color = QColor(WHITE if self.isChecked() else '#ACC2D0')
        painter.setPen(QPen(color, 1.65))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.key == 'audio':
            # Recognizable headphone mark, rather than an anonymous rack box.
            pen=QPen(color,2.15);pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(QRectF(cx-10,cy-10,20,20),0,180*16)
            painter.drawLine(QPointF(cx-10,cy),QPointF(cx-10,cy+5))
            painter.drawLine(QPointF(cx+10,cy),QPointF(cx+10,cy+5))
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(cx-11,cy+1,5,9),2,2)
            painter.drawRoundedRect(QRectF(cx+6,cy+1,5,9),2,2)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        elif self.key == 'controller':
            painter.drawRoundedRect(QRectF(cx-11,cy-8,22,16),2,2)
            for i in range(3):
                painter.drawEllipse(QPointF(cx-7+i*7,cy+3),1.6,1.6)
            painter.drawLine(QPointF(cx-6,cy-3),QPointF(cx+6,cy-3))
        elif self.key == 'ableton':
            for i in range(4):
                painter.drawLine(QPointF(cx-11+i*3,cy-8),QPointF(cx-11+i*3,cy+8))
                painter.drawLine(QPointF(cx+1,cy-7+i*4),QPointF(cx+11,cy-7+i*4))
        elif self.key == 'obs':
            painter.drawEllipse(QPointF(cx,cy),10,10)
            for a in (0,120,240):
                painter.save(); painter.translate(cx,cy); painter.rotate(a)
                painter.drawArc(QRectF(-7,-2,12,10),180*16,210*16)
                painter.restore()
        elif self.key == 'xbox':
            # Dedicated, recognizable Xbox-style controller mark at icon size.
            painter.setPen(QPen(QColor('#53E398' if self.isChecked() else '#96D4B0'),1.8))
            painter.drawEllipse(QPointF(cx,cy),10,10)
            painter.drawLine(QPointF(cx-6,cy-6),QPointF(cx+6,cy+6))
            painter.drawLine(QPointF(cx+6,cy-6),QPointF(cx-6,cy+6))
        elif self.key == 'gaming':
            painter.drawRoundedRect(QRectF(cx-12,cy-6,24,13),5,5)
            painter.drawLine(QPointF(cx-8,cy-1),QPointF(cx-2,cy-1))
            painter.drawLine(QPointF(cx-5,cy-4),QPointF(cx-5,cy+2))
            painter.drawEllipse(QPointF(cx+5,cy-2),1.5,1.5)
            painter.drawEllipse(QPointF(cx+9,cy+1),1.5,1.5)
        elif self.key == 'input_devices':
            painter.drawRoundedRect(QRectF(cx-12,cy-7,24,14),2,2)
            for r in range(2):
                for c in range(4):
                    painter.drawPoint(QPointF(cx-8+5*c,cy-3+5*r))
            painter.drawLine(QPointF(cx-5,cy+5),QPointF(cx+5,cy+5))
        elif self.key == 'bluetooth':
            painter.setPen(QPen(QColor('#49CFFF'),1.8))
            painter.drawLine(QPointF(cx,cy-10),QPointF(cx,cy+10))
            for a,b in [((cx,cy-10),(cx+7,cy-4)),((cx+7,cy-4),(cx-7,cy+6)),((cx,cy+10),(cx+7,cy+4)),((cx+7,cy+4),(cx-7,cy-6))]:
                painter.drawLine(QPointF(*a),QPointF(*b))
        elif self.key == 'events':
            painter.drawRoundedRect(QRectF(cx-9,cy-10,18,20),2,2)
            for i in range(3):
                painter.drawLine(QPointF(cx-5,cy-5+5*i),QPointF(cx+5,cy-5+5*i))
        else:
            painter.drawRoundedRect(QRectF(cx-11,cy-8,22,15),5,5)
            painter.drawEllipse(QPointF(cx-4,cy),1.5,1.5)
            painter.drawEllipse(QPointF(cx+4,cy),1.5,1.5)
            painter.drawLine(QPointF(cx-5,cy+7),QPointF(cx-8,cy+11))

    def paintEvent(self, event):
        painter=QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        w,h=self.width(),self.height()
        active=self.isChecked()
        hot=self.underMouse() or self.hasFocus() or self.isDown()
        painter.setBrush(QColor('#19313E' if active else '#13212B' if hot else '#0B141C'))
        painter.setPen(QPen(QColor(self.accent if active or hot else '#263A47'),1))
        painter.drawRoundedRect(QRectF(.5,.5,w-1,h-1),5,5)
        painter.setBrush(QColor('#203A47' if active else '#14232D'))
        painter.setPen(QPen(QColor(self.accent if active else '#354C59'),1))
        painter.drawEllipse(QPointF(w/2,20),16,16)
        if active:
            painter.fillRect(QRectF(8,h-4,w-16,2),QColor(self.accent))
        if self.artwork.isNull():
            self.paint_symbol(painter,w/2,20)
        else:
            pix=self.artwork.scaled(QSize(26,23),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
            painter.setOpacity(1. if active or hot else .78)
            painter.drawPixmap(round((w-pix.width())/2),round(20-pix.height()/2),pix)
            painter.setOpacity(1.)
        font=QFont('Segoe UI');font.setPixelSize(10);font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font);painter.setPen(QColor(WHITE if active else '#A5B8C5'))
        if self.key=='gaming':
            font.setPixelSize(9);painter.setFont(font)
            caption='Gaming / Network'
            if QFontMetrics(font).horizontalAdvance(caption)>w-4:
                painter.drawText(QRectF(1,33,w-2,9),Qt.AlignmentFlag.AlignCenter,'Gaming')
                painter.drawText(QRectF(1,42,w-2,9),Qt.AlignmentFlag.AlignCenter,'/ Network')
            else:painter.drawText(QRectF(1,37,w-2,15),Qt.AlignmentFlag.AlignCenter,caption)
        else:painter.drawText(QRectF(1,37,w-2,15),Qt.AlignmentFlag.AlignCenter,self.text())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.accent if active else '#45555F'))
        painter.drawEllipse(QPointF(w-7,7),2.2,2.2)

# The clock and an independent module selector replace the large mode artwork.
for label in (clock_label, date_label):
    main.removeWidget(label)
date_label.hide()
# ginja_features.py still updates this legacy readout; keep it as a hidden
# compatibility label so existing projects need no companion-module changes.
gamer_fps_readout = QLabel('FPS —', content)
gamer_fps_readout.hide()
clock_label.setStyleSheet(f"color: {WHITE}; font-size: 15px; font-weight: 700; background: transparent;")
clock_label.setWordWrap(False)
clock_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
clock_label.show()
module_strip = QFrame()
module_strip.setObjectName('dashboardModuleStrip')
module_strip.setStyleSheet('QFrame#dashboardModuleStrip { background:transparent; border:none; }')
module_layout=QVBoxLayout(module_strip)
module_layout.setContentsMargins(1,1,1,2)
module_layout.setSpacing(5)
floating_module_tools=QWidget()
floating_module_tools.setStyleSheet('background:transparent;')
module_tools=QHBoxLayout(floating_module_tools)
module_tools.setContentsMargins(1,0,1,0)
module_tools.setSpacing(4)
show_all_modules_button=RoundModuleAction('+','Show all dashboard modules',GREEN)
hide_all_modules_button=RoundModuleAction('−','Hide all dashboard modules',MUTED)
show_all_modules_button.clicked.connect(lambda:set_all_modules(True))
hide_all_modules_button.clicked.connect(lambda:set_all_modules(False))
module_tools.addWidget(show_all_modules_button)
module_tools.addStretch(1)
module_rows_button=make_module_mode_button(True)
module_cards_button=make_module_mode_button(False)
module_tools.addWidget(module_rows_button)
module_tools.addWidget(module_cards_button)
module_tools.addStretch(1)
module_tools.addWidget(hide_all_modules_button)
module_layout.addWidget(floating_module_tools)
floating_module_tools.hide()
module_row=QGridLayout()
module_row.setSpacing(4)
dashboard_module_buttons={}
specs=(
    ('audio','Audio',None),('controller','MIDI',None),('ableton','Ableton','Ableton.png'),
    ('obs','OBS','OBS.png'),('discord','Discord','Discord.png'),
    ('gaming','Gaming / Network',None),('xbox','Xbox',None),('input_devices','Key / Mouse',None),
    ('bluetooth','Bluetooth',None),('events','Events','Event Monitor.png'))
for index,(key,caption,artwork) in enumerate(specs):
    accent=GREEN if key=='xbox' else PERIPHERAL_BLUE if key in ('input_devices','bluetooth') else ORANGE if key in POPOUT_GROUPS['studio'] else PURPLE
    tile=DashboardModuleButton(key,caption,accent,artwork)
    tile.setFixedHeight(51)
    dashboard_module_buttons[key]=tile
    module_row.addWidget(tile,index//5,index%5)
for col in range(5):module_row.setColumnStretch(col,1)
module_layout.addLayout(module_row)
# Both selector and readings are one live body; they travel together.
main.removeWidget(dashboard_grid)
module_layout.addWidget(dashboard_grid)
# Build the system hero as one detachable live body. Its widgets and all
# existing signal connections stay intact when the body leaves the dashboard.
main.removeItem(hero)
hero.setParent(None)
main.removeWidget(system_health_strip)
hero_body=QWidget()
hero_body_layout=QVBoxLayout(hero_body)
hero_body_layout.setContentsMargins(2,0,2,1)
hero_body_layout.setSpacing(3)
hero_body_layout.addLayout(hero)
hero_body_layout.addWidget(system_health_strip)
main_dashboard_sections={}
midi_type.hide()
midi_name.setWordWrap(False)
main.removeWidget(subtitle)
subtitle.hide()
# An optional pinned mode makes the compact monitor useful over other apps.
pin_button = TacticalButton('Pin', accent=GREEN)
pin_button.setCheckable(True)
pin_button.setAccessibleName('Pin Dashboard Above Other Windows')
pin_button.setFixedWidth(52)
pin_button.setProperty('viewSelector',True)
pin_button.setToolTip("Keep Ginja visible above other windows")
pin_button.setStyleSheet(button_style)
always_on_top=False
def toggle_pin(enabled):
    global always_on_top
    always_on_top=bool(enabled)
    geometry, visible = window.geometry(), window.isVisible()
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, always_on_top)
    window.setGeometry(geometry)
    if visible:
        window.show()
    pin_button.setText('Pinned' if enabled else 'Pin')
    pin_button.setToolTip(('Unpin' if enabled else 'Pin') + ' the main dashboard. Popouts have their own always-on-top control.')
pin_button.toggled.connect(toggle_pin)
button_row.insertWidget(0, pin_button)
scroll.setStyleSheet(f"QScrollBar:vertical {{ background: {BG}; width: 7px; }} QScrollBar::handle:vertical {{ background: {BORDER}; min-height: 28px; border-radius: 3px; }} QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}")

def save_section_order():
    order = dashboard_grid.sections
    settings.setValue("dashboard/order", [section.section_id for section in order])
    settings.setValue("dashboard/groups", {section.section_id: section.group_id for section in order})

main.addStretch()

psutil.cpu_percent(interval=None)  # Prime before the first timed sample.

def update_clock():
    now = QDateTime.currentDateTime()
    clock_text = now.toString("h:mm:ss AP")
    date_text = now.toString("MM/dd/yy")
    if clock_label.text() != clock_text:
        clock_label.setText(clock_text)
    if date_label.text() != date_text:
        date_label.setText(date_text)
        long_date=now.toString("dddd, MMMM d, yyyy")
        clock_label.setToolTip(long_date)
        date_label.setToolTip(long_date)
    if 'clock_overlay' in globals() and clock_overlay.isVisible():
        clock_overlay.update()

def update_system_health():
    try:
        cpu_gauge.set_value(psutil.cpu_percent(interval=None), '')
    except (OSError, psutil.Error):
        cpu_gauge.set_value(None, "Unavailable")
    try:
        memory = psutil.virtual_memory()
        ram_gauge.set_value(memory.percent, '')
        ram_gauge.setToolTip(f'{memory.used / 1024**3:.1f} / {memory.total / 1024**3:.1f} GB Used')
    except (OSError, psutil.Error):
        ram_gauge.set_value(None, "Unavailable")
    visible_system_popouts_update()
    for section in globals().get('dashboard_sections',[]):
        section.sync_compact()

clock_timer = QTimer(window)
clock_timer.timeout.connect(update_clock)
clock_timer.start(1000)
telemetry_timer = QTimer(window)
telemetry_timer.timeout.connect(update_system_health)
telemetry_timer.start(1000)
update_clock()


def check_midi():
    global midi_port
    try:
        read_midi_monitor()
    except Exception as error:
        if midi_port:
            try:
                midi_port.close()
            except Exception:
                pass
        midi_port = None
        receiving.setText('● DISCONNECTED')
        receiving.setToolTip(str(error))
        if 'journal' in globals():
            journal.transition('MIDI error',str(error),'Error')

router = RouteEngine()
system_overlay = SystemOverlay()
system_metric_popouts = {'metric/' + name.lower(): SystemOverlay(name) for name in SYSTEM_METRIC_NAMES}
clock_overlay=ClockOverlay()
weather_overlay=WeatherOverlay(weather_monitor)
routing_window = RoutingWindow()
settings_window = SettingsWindow()
overlays = OverlayManager()
studio_popouts_button = PopoutGroupButton('Studio Popouts', accent=ORANGE)
studio_popouts_button.setToolTip('Open Audio Interface, MIDI Monitor, Ableton Live and OBS Studio (detected hardware only)')
studio_popouts_button.clicked.connect(lambda: overlays.open_group('studio'))
activity_popouts_button = PopoutGroupButton('Activity Popouts', accent=PURPLE)
activity_popouts_button.setToolTip('Open Gaming, Xbox, Keyboard / Mouse, Bluetooth, Events and Discord')
activity_popouts_button.clicked.connect(lambda: overlays.open_group('activity'))
routing_button = TacticalButton('MIDI routing')
routing_button.setStyleSheet(button_style)
routing_button.clicked.connect(lambda: (routing_window.show(), routing_window.raise_()))
button_row.addWidget(routing_button)
while button_row.count():
    button_row.takeAt(0)
system_overlay_button = PopoutGroupButton('System Popouts', accent=GREEN)
system_overlay_button.setStyleSheet(button_style)
system_overlay_button.clicked.connect(lambda: overlays.merge_system())
workspace_window = PopoutWorkspace()
manage_popouts_button = QPushButton('Popout Controls')
manage_popouts_button.setToolTip('Choose individual readings, adjust size, or split the system bar')
manage_popouts_button.clicked.connect(lambda: (workspace_window.show(), workspace_window.raise_(), workspace_window.activateWindow()))
lock_layout_button = QPushButton('Lock Layout')
lock_layout_button.setCheckable(True)
lock_layout_button.setProperty('viewSelector',True)
lock_layout_button.setChecked(bool(preferences['locked']))
lock_layout_button.toggled.connect(set_popout_lock)
lock_layout_button.setToolTip('Lock movement and corner resizing of monitoring popouts. Floating tool sections have independent native controls.')
close_popouts_button=QPushButton('Close All')
close_popouts_button.setToolTip('Close monitoring popouts and return floating dashboard sections to their docks. Retains your saved selections.')
close_popouts_button.clicked.connect(close_all_popouts)
navigation_dock = QFrame(window)
navigation_dock.setObjectName('nativeNavigationDock')
navigation_dock.setStyleSheet('QFrame#nativeNavigationDock { background: #080F16; border-bottom: 1px solid #344552; }')
navigation_dock.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
navigation_layout=QVBoxLayout(navigation_dock)
navigation_layout.setContentsMargins(8,4,8,5)
navigation_layout.setSpacing(4)
# Equal-width flanks keep the time centered at every dashboard width.
status_row=QGridLayout()
status_row.setContentsMargins(0,0,0,0)
status_row.setHorizontalSpacing(4)
status_row.setVerticalSpacing(0)
status_row.setColumnStretch(0,1)
status_row.setColumnStretch(1,0)
status_row.setColumnStretch(2,1)
status_row.setColumnMinimumWidth(0,135)
status_row.setColumnMinimumWidth(2,135)
date_label.setStyleSheet("QLabel {color:#9BB1BE;font-size:11px;font-weight:600;background:transparent;border:none;}")
date_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
date_label.setFixedSize(52,25)
date_label.setWordWrap(False)
date_label.setText(QDateTime.currentDateTime().toString('MM/dd/yy'))
date_label.setToolTip(QDateTime.currentDateTime().toString('dddd, MMMM d, yyyy'))
clock_label.setToolTip(date_label.toolTip())
date_label.show()
status_left=QHBoxLayout();status_left.setContentsMargins(0,0,0,0);status_left.setSpacing(2)
status_left.addWidget(date_label,0,Qt.AlignmentFlag.AlignVCenter)
weather_status_chip=WeatherStatusChip(weather_monitor,open_weather_page)
weather_status_chip.clicked.connect(toggle_weather_popout)
status_left.addWidget(weather_status_chip,0,Qt.AlignmentFlag.AlignVCenter)
status_left.addStretch(1)
status_row.addLayout(status_left,0,0)
clock_label.setStyleSheet(f"QLabel {{color:#EDF5FA;font-size:20px;font-weight:700;background:transparent;border:none;}}")
clock_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
clock_label.setFixedSize(124,27)
clock_label.setText(QDateTime.currentDateTime().toString('h:mm:ss AP'))
# Mount the text directly on the masthead. No opaque intermediate widget,
# frame or box, and equal flanks keep the actual clock readout centered.
status_row.addWidget(clock_label,0,1,Qt.AlignmentFlag.AlignCenter)
status_actions=QHBoxLayout()
status_actions.setContentsMargins(0,0,0,0)
status_actions.setSpacing(2)
clock_pop_button=QPushButton('↗')
clock_pop_button.setFixedSize(16,16)
clock_pop_button.setCheckable(True)
clock_pop_button.setCursor(Qt.CursorShape.PointingHandCursor)
clock_pop_button.setToolTip('Pop the clock into its own resizable monitor')
clock_pop_button.setAccessibleName('Pop clock')
clock_pop_button.setStyleSheet('QPushButton { background:transparent; color:#89A8BA; border:1px solid transparent; border-radius:3px; font-size:11px; font-weight:700; padding:0; } QPushButton:checked { color:#8DEBFC; border-color:#32718E; background:#113343; } QPushButton:hover, QPushButton:focus { border-color:#00A8FF; color:white; }')
clock_pop_button.clicked.connect(toggle_clock_pop)
status_actions.addWidget(clock_pop_button,0,Qt.AlignmentFlag.AlignTop)
dashboard_size_buttons={}
for label,width,tooltip in (('S',420,'Small'),('M',490,'Medium'),('L',650,'Large')):
    button=QPushButton(label);button.setCheckable(True);button.setFixedSize(21,22)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip(tooltip+' main dashboard width')
    button.setAccessibleName(tooltip+' dashboard size')
    button.setStyleSheet('QPushButton {background:#132430;color:#C8DFEA;border:1px solid #365364;border-radius:3px;font-size:11px;font-weight:700;padding:0;} QPushButton:checked {background:#1D3F51;color:#8DEBFC;border-color:#00A8FF;} QPushButton:hover {border-color:#77BAE4;}')
    button.clicked.connect(lambda checked,w=width:apply_dashboard_size(w))
    dashboard_size_buttons[width]=button;status_actions.addWidget(button)
status_actions.addStretch(1)
pin_button.setFixedSize(44,24)
status_actions.addWidget(pin_button,0,Qt.AlignmentFlag.AlignVCenter)
status_row.addLayout(status_actions,0,2)
navigation_layout.addLayout(status_row)
popout_console_body=QWidget()
popout_console_body.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
toolbar=QVBoxLayout(popout_console_body)
toolbar.setContentsMargins(0,0,0,0)
toolbar.setSpacing(4)
popup_button.hide()
# Keep GPU and VRAM beneath their corresponding main gauges, independent
# of the sensor strip's responsive reflow and asynchronous sensor updates.
system_health_strip.hero_keys={'gpu_usage','gpu_vram','cpu_temp'}
gpu_box=system_health_strip.boxes['gpu_usage']
gpu_readout_layout=gpu_box.layout()
gpu_caption=gpu_readout_layout.itemAt(0).widget()
while gpu_readout_layout.count():
    gpu_readout_layout.takeAt(0)
gpu_readout_layout.setContentsMargins(0,0,0,0)
gpu_box.setProperty('gpuHeroReadout', True)
gpu_readout_layout.addWidget(system_health_strip.values['gpu_usage'].dial, 0, Qt.AlignmentFlag.AlignVCenter)
gpu_identity=QWidget()
gpu_identity.setStyleSheet('background: transparent;')
gpu_identity_layout=QVBoxLayout(gpu_identity)
# Lower the GPU name and percentage together by a few pixels so the
# green reading sits closer to the gauge center, not the top of the card.
gpu_identity_layout.setContentsMargins(0,14,0,0)
gpu_identity_layout.setSpacing(0)
gpu_identity_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
gpu_number_row=QHBoxLayout()
gpu_number_row.setContentsMargins(0,0,0,0)
gpu_caption.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
gpu_number_row.addWidget(gpu_caption, 0, Qt.AlignmentFlag.AlignVCenter)
gpu_number_row.addWidget(system_health_strip.values['gpu_usage'], 1, Qt.AlignmentFlag.AlignVCenter)
gpu_identity_layout.addLayout(gpu_number_row)
gpu_identity_layout.addWidget(gpu_details)
gpu_readout_layout.addWidget(gpu_identity,1,Qt.AlignmentFlag.AlignVCenter)
for key,column in (('gpu_usage',cpu_column),('gpu_vram',ram_column)):
    box=system_health_strip.boxes[key]
    system_health_strip.row.grid.removeWidget(box)
    dial=system_health_strip.values[key].dial
    dial.size_factor=1.15
    dial.apply_size()
    box.setFixedHeight(44 if key == 'gpu_usage' else 42)
    column.addWidget(box)
cpu_temperature_box=system_health_strip.boxes['cpu_temp']
system_health_strip.row.grid.removeWidget(cpu_temperature_box)
cpu_temperature_box.setFixedHeight(24)
cpu_column.addWidget(cpu_temperature_box)
system_health_strip.set_sensor('gpu_temp',None)

def modules_are_floating():
    section=globals().get('main_dashboard_sections',{}).get('modules')
    return bool(section and section.detached)


def module_view_active():
    if modules_are_floating():
        return main_dashboard_sections['modules'].floating_active
    return dashboard_advanced


def refresh_module_card_mode():
    if 'module_cards_button' not in globals():
        return
    selected=set(preferences.get('dashboard_selected',[]))
    cards=[section for section in dashboard_sections if section.section_id in selected] or dashboard_sections
    controls=[(module_cards_button,False),(module_rows_button,True)]
    dock=globals().get('main_dashboard_sections',{}).get('modules')
    if dock is not None:
        controls.extend([(dock.module_detailed,False),(dock.module_simple,True)])
    for button,compact in controls:
        active=bool(cards) and all(section.is_compact==compact for section in cards)
        if button.isChecked()!=active:
            button.setChecked(active)


def schedule_module_relayout():
    if globals().get('_closing',False):
        return
    if modules_are_floating():
        section=main_dashboard_sections['modules']
        if section.floating is not None:
            if not globals().get('_module_relayout_pending',False):
                globals()['_module_relayout_pending']=True
                QTimer.singleShot(0,finish_module_relayout)
    else:
        schedule_dashboard_relayout()


def finish_module_relayout():
    globals()['_module_relayout_pending']=False
    if not globals().get('_closing',False) and modules_are_floating():
        panel=main_dashboard_sections['modules'].floating
        panel.fit_content()
        # A queued layout request can arrive after the selection changes.
        QTimer.singleShot(24,panel.fit_content)


def refresh_dashboard_modules():
    if 'dashboard_module_buttons' not in globals():
        return
    floating=modules_are_floating()
    selected=set(preferences.get('dashboard_selected',[])) if module_view_active() else set()
    module_panel=globals().get('main_dashboard_sections',{}).get('modules')
    if module_panel is not None:module_panel.module_count.setText(f'{len(selected)}/{len(dashboard_sections)}')
    for section in dashboard_sections:
        button=dashboard_module_buttons[section.section_id]
        active=section.section_id in selected
        if button.isChecked()!=active:
            button.setChecked(active)
        tooltip=f"{'Hide' if active else 'Show'} {section.title} in the {'floating' if floating else 'docked'} module panel"
        if not section.available:
            tooltip+=' · device offline'
        if section.detached:
            tooltip+=' · currently floating separately'
        tooltip+='\nShift-click: show only this module'
        if button.toolTip()!=tooltip:
            button.setToolTip(tooltip)
    if 'basic_view_button' in globals():
        for button,checked in ((basic_view_button,not dashboard_advanced),
                               (advanced_view_button,dashboard_advanced)):
            if button.isChecked()!=checked:
                button.setChecked(checked)
            if button.isEnabled()==floating:
                button.setEnabled(not floating)
            hint=('Modules are floating; use their own controls or Dock them' if floating
                  else 'Show system health only' if button is basic_view_button
                  else 'Show your selected module cards')
            if button.toolTip()!=hint:
                button.setToolTip(hint)
    refresh_module_card_mode()
    if 'refresh_workbench_status' in globals():
        refresh_workbench_status()


def set_dashboard_advanced(enabled,force=False):
    """Main navigation only controls docked cards, not a floating module panel."""
    global dashboard_advanced
    if modules_are_floating():
        return
    changed=dashboard_advanced!=bool(enabled)
    dashboard_advanced=bool(enabled)
    if dashboard_advanced and not preferences.get('dashboard_selected'):
        preferences['dashboard_selected']=[section.section_id for section in dashboard_sections]
        settings.setValue('appearance',json.dumps(preferences))
        sync_dashboard_checks()
    refresh_dashboard_modules()
    if not changed and not force and 'dashboard_surface' in globals():
        return
    dashboard_grid.reflow()
    if 'dashboard_surface' in globals():
        schedule_dashboard_relayout()


def sync_dashboard_checks():
    if 'settings_window' in globals():
        selected=set(preferences.get('dashboard_selected',[]))
        for key,check in settings_window.dashboard_checks.items():
            previous=check.blockSignals(True)
            check.setChecked(key in selected)
            check.blockSignals(previous)


def set_module_selection(chosen):
    global dashboard_advanced
    preferences['dashboard_selected']=[section.section_id for section in dashboard_sections if section.section_id in chosen]
    settings.setValue('appearance',json.dumps(preferences))
    sync_dashboard_checks()
    if modules_are_floating():
        main_dashboard_sections['modules'].floating_active=bool(chosen)
    else:
        dashboard_advanced=bool(chosen)
    # Preserve the previous main navigation state while the panel is floated.
    dashboard_grid.reflow()
    refresh_dashboard_modules()
    schedule_module_relayout()


def toggle_dashboard_module(key,solo=False):
    if key not in dashboard_module_buttons:
        return
    if solo:
        set_module_selection({key})
        return
    chosen=set(preferences.get('dashboard_selected',[])) if module_view_active() else set()
    if key in chosen:
        chosen.remove(key)
    else:
        chosen.add(key)
    set_module_selection(chosen)


def set_all_modules(show):
    dock=globals().get('main_dashboard_sections',{}).get('modules')
    if show and dock is not None and not dock.detached and dock.collapsed:
        dock.set_collapsed(False,refresh=False)
    set_module_selection({section.section_id for section in dashboard_sections} if show else set())


def set_dashboard_card_mode(compact):
    # Choose a uniform presentation for all modules (including ones opened later);
    # individual card minus/plus controls still allow mixed layouts.
    for section in dashboard_sections:
        section.set_compact(compact,save=False,refresh=False)
    preferences['dashboard_collapsed']=[section.section_id for section in dashboard_sections if section.is_compact]
    settings.setValue('appearance',json.dumps(preferences))
    refresh_module_card_mode()
    schedule_module_relayout()


class PopoutScaleDial(QDial):
    # The rim behaves like a physical rotary control; the center is a
    # fine-adjustment drag surface. Keyboard, wheel and preset inputs still work.
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setRange(POPOUT_SCALE_MIN,POPOUT_SCALE_MAX)
        self.setSingleStep(1)
        self.setPageStep(25)
        self.setWrapping(False)
        self.setTracking(True)
        self.setFixedSize(100,100)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName('Universal Popout Size Dial')
        self.setToolTip('45–225% · grab the illuminated grip and turn · drag center up/down for fine adjustment · double-click for 100%')
        self._drag_mode=None
        self._drag_value=0.
        self._drag_angle=0.
        self._drag_y=0.
        self.sliderMoved.connect(lambda _value:self.update())
        self.valueChanged.connect(lambda _value:self.update())

    def _point(self,event):
        return event.position() if hasattr(event,'position') else event.localPos()

    def _polar(self,pos):
        dx,dy=pos.x()-self.width()/2,pos.y()-self.height()/2
        return math.degrees(math.atan2(dy,dx))%360, math.hypot(dx,dy)

    def _set_drag_value(self,value):
        self._drag_value=max(self.minimum(),min(self.maximum(),float(value)))
        self.setSliderPosition(round(self._drag_value))
        self.update()

    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        pos=self._point(event)
        angle,distance=self._polar(pos)
        self._drag_mode='linear' if distance<17 else 'angular'
        self._drag_value=float(self.value())
        self._drag_angle=angle
        self._drag_y=pos.y()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setSliderDown(True)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        # Click the outer calibrated track to select a position. Grabbing
        # the knob itself is relative and never jumps to another value.
        if distance>=min(self.width(),self.height())/2-11:
            phase=(angle-120)%360
            if phase>300:
                phase=300 if phase<330 else 0
            self._set_drag_value(self.minimum()+(self.maximum()-self.minimum())*phase/300)
        event.accept()

    def mouseMoveEvent(self,event):
        if self._drag_mode is None:
            super().mouseMoveEvent(event)
            return
        pos=self._point(event)
        if self._drag_mode=='linear':
            delta=self._drag_y-pos.y()
            self._drag_y=pos.y()
            self._set_drag_value(self._drag_value+delta*.7)
        else:
            angle,distance=self._polar(pos)
            if distance>=9:
                delta=(angle-self._drag_angle+180)%360-180
                self._drag_angle=angle
                self._set_drag_value(self._drag_value+delta*(self.maximum()-self.minimum())/300)
        event.accept()

    def mouseReleaseEvent(self,event):
        if self._drag_mode is not None and event.button()==Qt.MouseButton.LeftButton:
            self._drag_mode=None
            self.setSliderDown(False)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.update()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._drag_mode=None
            self.setSliderDown(False)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if self.value()==100:
                settings_window.preview_overlay_size(100,force_resize=True)
            else:
                self.setValue(100)
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx,cy=self.width()/2,self.height()/2
        radius=min(cx,cy)-12
        knob=radius-8
        arc=QRectF(cx-radius,cy-radius,radius*2,radius*2)
        span=max(1,self.maximum()-self.minimum())
        ratio=max(0.,min(1.,(self.sliderPosition()-self.minimum())/span))
        # Recessed track, calibrated ticks, and a high-contrast active arc.
        ring=QPen(QColor('#071018'),9)
        ring.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(ring)
        painter.drawArc(arc,240*16,-300*16)
        ring.setColor(QColor('#415969'));ring.setWidthF(4)
        painter.setPen(ring)
        painter.drawArc(arc,240*16,-300*16)
        if ratio>0:
            glow=QPen(QColor('#10475F'),9);glow.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(glow);painter.drawArc(arc,240*16,-round(300*16*ratio))
            progress=QPen(QColor(BLUE),4);progress.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(progress);painter.drawArc(arc,240*16,-round(300*16*ratio))
        for pct in (POPOUT_SCALE_MIN,)+POPOUT_SCALE_PRESETS:
            r=(pct-self.minimum())/span
            angle=math.radians(240-300*r)
            inner,outer=radius+5,radius+9
            color=ORANGE if pct==100 else (BLUE if r<=ratio else '#67808D')
            painter.setPen(QPen(QColor(color),2 if pct==100 else 1.3))
            painter.drawLine(QPointF(cx+inner*math.cos(angle),cy-inner*math.sin(angle)),
                             QPointF(cx+outer*math.cos(angle),cy-outer*math.sin(angle)))
        # Raised machined rim and knurled edge rotate with the reading.
        outer=QLinearGradient(0,cy-knob,0,cy+knob)
        outer.setColorAt(0,QColor('#708894'));outer.setColorAt(.26,QColor('#344B59'))
        outer.setColorAt(.70,QColor('#182B36'));outer.setColorAt(1,QColor('#080E14'))
        painter.setBrush(outer)
        painter.setPen(QPen(QColor('#050A0F'),2))
        painter.drawEllipse(QPointF(cx,cy),knob,knob)
        for step in range(28):
            theta=math.radians(step*360/28+300*ratio)
            inner,outer_r=knob-4,knob-1.5
            painter.setPen(QPen(QColor('#79919C' if step%2==0 else '#121E26'),1.15))
            painter.drawLine(QPointF(cx+inner*math.cos(theta),cy+inner*math.sin(theta)),
                             QPointF(cx+outer_r*math.cos(theta),cy+outer_r*math.sin(theta)))
        face=knob-6
        gradient=QLinearGradient(0,cy-face,0,cy+face)
        gradient.setColorAt(0,QColor('#243C4B' if self.isSliderDown() else '#1D303D'))
        gradient.setColorAt(1,QColor('#08131D'))
        painter.setBrush(gradient)
        painter.setPen(QPen(QColor(BLUE if self.hasFocus() or self.isSliderDown() else '#526A79'),1))
        painter.drawEllipse(QPointF(cx,cy),face,face)
        # A visible raised grip points to the exact scale angle.
        painter.save()
        painter.translate(cx,cy)
        painter.rotate(120+300*ratio)
        grip=QRectF(knob-10,-5,13,10)
        painter.setBrush(QColor('#062737'));painter.setPen(QPen(QColor('#06131B'),1))
        painter.drawRoundedRect(grip.adjusted(-1,-1,1,1),3,3)
        painter.setBrush(QColor('#D9F8FF' if self.isSliderDown() else BLUE))
        painter.setPen(QPen(QColor('#86DFFF'),1))
        painter.drawRoundedRect(grip,2,2)
        painter.setPen(QPen(QColor('#0D6E9B'),1.2))
        for x in (knob-6,knob-3):
            painter.drawLine(QPointF(x,-3),QPointF(x,3))
        painter.restore()
        font=QFont('Segoe UI');font.setPixelSize(17);font.setWeight(QFont.Weight.Bold)
        painter.setFont(font);painter.setPen(QColor(WHITE))
        painter.drawText(QRectF(cx-face,cy-13,2*face,26),Qt.AlignmentFlag.AlignCenter,f'{self.sliderPosition()}%')


class ScaleConsole(QFrame):
    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h=self.width()-1,self.height()-1
        cut=9
        outline=QPolygonF([QPointF(cut,1),QPointF(w-cut,1),QPointF(w,cut),
            QPointF(w,h-cut),QPointF(w-cut,h),QPointF(cut,h),QPointF(1,h-cut),QPointF(1,cut)])
        gradient=QLinearGradient(0,0,w,h)
        gradient.setColorAt(0,QColor('#162C3A'))
        gradient.setColorAt(.5,QColor('#101E29'))
        gradient.setColorAt(1,QColor('#08131C'))
        painter.setBrush(gradient)
        painter.setPen(QPen(QColor('#36596E'),1))
        painter.drawPolygon(outline)
        painter.setPen(QPen(QColor('#00B6E9'),1.6))
        painter.drawLine(QPointF(2,cut),QPointF(cut,2))
        painter.drawLine(QPointF(cut,2),QPointF(min(w*.34,135),2))
        painter.drawLine(QPointF(w-42,h-1),QPointF(w-cut,h-1))
        painter.drawLine(QPointF(w-cut,h-1),QPointF(w-1,h-cut))
        painter.setPen(QPen(QColor('#2F4857'),1))
        painter.drawLine(QPointF(119,14),QPointF(119,h-14))


def make_scale_preset(text,fit=False):
    button=QPushButton(text)
    button.setMinimumSize(46,25)
    button.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setCheckable(not fit)
    accent='#86F1BB' if fit else '#CBDFEB'
    button.setStyleSheet(f'QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #162735,stop:1 #09141E); border: 1px solid #3A5364; border-radius: 3px; color: {accent}; font-size: 11px; font-weight: 600; padding: 2px; }} QPushButton:hover, QPushButton:focus {{ background: #19384D; border-color: #55BAEB; color: white; }} QPushButton:checked {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1A526C,stop:1 #10364B); border: 1px solid #00B9FF; color: white; }} QPushButton:pressed {{ background: #21556D; }}')
    return button


def style_console_action(button, accent, height=30):
    button.setFixedHeight(height)
    button.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    text_color = {'Align':'#B4EACF','Close All':'#FFB7BE'}.get(button.text(),'#D6E5EF')
    button.setStyleSheet(f'QPushButton {{ background: #101D27; color: {text_color}; border: 1px solid #3A5261; border-radius: 3px; font-size: 11px; font-weight: 600; padding: 3px; }} QPushButton:hover, QPushButton:focus {{ border-color: {accent}; background: #233D4B; }} QPushButton:checked {{ color: {accent}; background: #1D323E; border-color: {accent}; }} QPushButton:pressed {{ background: #274656; }}')
    return button


def refresh_popout_dock_state():
    # Only repaint when an actual visible-window count or lock state changes.
    if 'lock_layout_button' not in globals():
        return
    visible={key for key,panel in all_popout_items() if panel.isVisible()}
    panels=globals().get('main_dashboard_sections',{})
    if 'dashboard_size_buttons' in globals():
        for width,b in dashboard_size_buttons.items():
            wanted=abs(window.width()-width)<=4 and not window.isMaximized()
            if wanted!=b.isChecked():b.setChecked(wanted)
    if 'popouts' in panels:
        p=panels['popouts']
        saved=bool(settings.value('workspace/popout_snapshot',''))
        p.recall_layout_button.setEnabled(saved)
        top=bool(preferences.get('popouts_on_top',True))
        if p.top_button.isChecked()!=top:
            previous=p.top_button.blockSignals(True);p.top_button.setChecked(top);p.top_button.blockSignals(previous)
    refresh_weather_button()
    system_overlay_button.set_open_count(sum(key=='system' or key.startswith('metric/') for key in visible))
    studio_popouts_button.set_open_count(sum(key in POPOUT_GROUPS['studio'] or key=='midi-fallback' for key in visible))
    activity_popouts_button.set_open_count(sum(key in POPOUT_GROUPS['activity'] for key in visible))
    refresh_clock_pop_button()
    locked=bool(preferences['locked'])
    if lock_layout_button.isChecked()!=locked:
        previous=lock_layout_button.blockSignals(True)
        lock_layout_button.setChecked(locked)
        lock_layout_button.blockSignals(previous)
    label='Layout Locked' if locked else 'Lock Layout'
    if lock_layout_button.text()!=label:
        lock_layout_button.setText(label)
    lock_name='Unlock manual popout movement' if locked else 'Lock manual popout movement'
    if lock_layout_button.accessibleName()!=lock_name:
        lock_layout_button.setAccessibleName(lock_name)
    if 'values_only_button' in globals():
        enabled=not preferences['system_dials']
        if values_only_button.isChecked()!=enabled:
            previous=values_only_button.blockSignals(True)
            values_only_button.setChecked(enabled)
            values_only_button.blockSignals(previous)
        if 'workspace_window' in globals() and workspace_window.values_only_check.isChecked()!=enabled:
            previous=workspace_window.values_only_check.blockSignals(True)
            workspace_window.values_only_check.setChecked(enabled)
            workspace_window.values_only_check.blockSignals(previous)


basic_view_button = TacticalButton('Basic View', accent=BLUE)
advanced_view_button = TacticalButton('Advanced View', accent=ORANGE)
for button, advanced in ((basic_view_button, False), (advanced_view_button, True)):
    button.setCheckable(True)
    button.setProperty('viewSelector', True)
    button.setToolTip('Show system health only' if not advanced else 'Show your selected hardware and software monitoring cards')
    button.clicked.connect(lambda checked=False, value=advanced: set_dashboard_advanced(value))

# All floating-window actions share a single dedicated console.
dashboard_size_dial=PopoutScaleDial()
dashboard_size_dial.setValue(int(preferences['overlay_size']))
dashboard_size_dial.valueChanged.connect(lambda value: settings_window.preview_overlay_size(value,force_resize=True))
size_cluster=ScaleConsole()
size_cluster.setObjectName('popoutScaleControl')
size_cluster.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
size_cluster_layout=QHBoxLayout(size_cluster)
size_cluster_layout.setContentsMargins(8,5,9,5)
size_cluster_layout.setSpacing(15)
dial_column=QVBoxLayout()
dial_column.setSpacing(0)
size_caption=make_label('POPOUT SIZE',10,WHITE,True)
size_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
size_caption.setWordWrap(False)
dial_column.addWidget(size_caption)
dial_column.addWidget(dashboard_size_dial,0,Qt.AlignmentFlag.AlignHCenter)
size_cluster_layout.addLayout(dial_column)
preset_area=QVBoxLayout()
preset_area.setContentsMargins(0,0,0,0)
preset_area.setSpacing(4)
management=QHBoxLayout()
management.setSpacing(4)
for button,accent,minimum in ((lock_layout_button,ORANGE,88),(close_popouts_button,RED,60)):
    style_console_action(button,accent,27)
    button.setMinimumWidth(minimum);management.addWidget(button,1)
preset_area.addLayout(management)
direction_row=QHBoxLayout();direction_row.setContentsMargins(0,0,0,0);direction_row.setSpacing(3)
align_label=make_label('ALIGN',10,'#9DDCC1',True);align_label.setFixedWidth(37);direction_row.addWidget(align_label)
direction_buttons={}
for caption,direction in (('↑ Top','top'),('↓ Bottom','bottom'),('← Left','left'),('→ Right','right')):
    button=QPushButton(caption);style_console_action(button,GREEN,25)
    button.setMinimumWidth(40)
    button.setToolTip('Align visible monitors to the '+direction+' of the current screen. Preserve individual sizes if possible.')
    button.clicked.connect(lambda checked=False,d=direction:align_popouts_edge(d))
    direction_buttons[direction]=button;direction_row.addWidget(button,1)
preset_area.addLayout(direction_row)
preset_grid=QGridLayout()
preset_grid.setContentsMargins(0,0,0,0)
preset_grid.setSpacing(4)
scale_preset_buttons={}
for index,percent in enumerate(POPOUT_SCALE_PRESETS):
    button=make_scale_preset(f'{percent}%')
    button.setAccessibleName(f'Set all popouts to {percent} percent')
    button.setToolTip(f'Scale all popouts to {percent}%. Keeps their positions where possible.')
    button.setChecked(percent==dashboard_size_dial.value())
    button.clicked.connect(lambda _checked=False,value=percent: settings_window.preview_overlay_size(value,force_resize=True))
    scale_preset_buttons[percent]=button
    preset_grid.addWidget(button,index//4,index%4)
for column in range(4):
    preset_grid.setColumnStretch(column,1)
preset_area.addLayout(preset_grid)
options_row=QHBoxLayout()
options_row.setSpacing(4)
values_only_button=QPushButton('Values Only')
values_only_button.setCheckable(True)
values_only_button.setChecked(not preferences['system_dials'])
values_only_button.setToolTip('Toggle compact numerical system popouts instead of utilization dials')
values_only_button.toggled.connect(set_values_only)
style_console_action(values_only_button,GREEN,25)
style_console_action(manage_popouts_button,BLUE,25)
options_row.addWidget(values_only_button,1)
options_row.addWidget(manage_popouts_button,1)
weather_button=QPushButton('Weather ↗');weather_button.setCheckable(True)
style_console_action(weather_button,BLUE,25)
weather_button.clicked.connect(toggle_weather_popout);options_row.addWidget(weather_button,1)
weather_monitor.changed.connect(refresh_weather_button);refresh_weather_button()
preset_area.addLayout(options_row)
size_cluster_layout.addLayout(preset_area,1)

navigation=QHBoxLayout()
navigation.setSpacing(4)
control_font=QFont('Segoe UI')
control_font.setPixelSize(11)
control_font.setWeight(QFont.Weight.DemiBold)
control_metrics=QFontMetrics(control_font)
# The same troubleshooting entry point is now available in Basic View too.
# Keep the existing event-card shortcut as well for those using its popout.
main_suite_button=TacticalButton('Suite',accent=PURPLE)
main_suite_button.setAccessibleName('Open Technology and Troubleshooting Suite')
main_suite_button.setToolTip('Open the Technology Suite at Troubleshooting: timeline, filters, diagnostics and export')
main_suite_button.clicked.connect(open_troubleshooting)
for button in (basic_view_button,advanced_view_button,settings_button,routing_button,main_suite_button):
    button.setMinimumWidth(control_metrics.horizontalAdvance(button.text())+12)
    button.setFixedHeight(30)
    navigation.addWidget(button,1)
navigation_layout.addLayout(navigation)

toolbar.addWidget(size_cluster)

popout_controls_panel=QFrame()
popout_controls_panel.setObjectName('popoutCommandGroup')
popout_controls_panel.setStyleSheet('QFrame#popoutCommandGroup { background: #09131B; border: 1px solid #293D4C; border-radius: 5px; }')
popout_controls_layout=QHBoxLayout(popout_controls_panel)
popout_controls_layout.setContentsMargins(4,4,4,4)
popout_controls_layout.setSpacing(5)
system_overlay_button.setToolTip('Open the combined system monitor; reunite any currently split readings')
# System Split is inset inside the System Popouts card, not an unrelated
# fourth button awkwardly inserted between the three launcher groups.
system_overlay_button.setMinimumWidth(139)
split_system_button=system_overlay_button.attach_split(lambda:overlays.split_system())
popout_controls_layout.addWidget(system_overlay_button,1)
for button in (studio_popouts_button,activity_popouts_button):
    button.setMinimumWidth(control_metrics.horizontalAdvance(button.text())+9)
    popout_controls_layout.addWidget(button,1)
toolbar.addWidget(popout_controls_panel)
# Stable order: live logo/system readings, floating monitor console, dashboard
# module selector, and then the existing hardware/software monitoring cards.
for index,(key,title,body,accent) in enumerate((
    ('system','System Overview',hero_body,BLUE),
    ('popouts','Popout Console',popout_console_body,GREEN),
    ('modules','Dashboard Modules',module_strip,PURPLE))):
    section=DockableDashboardSection(key,title,body,accent)
    main_dashboard_sections[key]=section
    main.insertWidget(index,section)
refresh_workbench_status()
refresh_module_card_mode()
# Cheap, state-only synchronization; no polling of sensors or hardware.
popout_dock_timer=QTimer(navigation_dock)
popout_dock_timer.timeout.connect(refresh_popout_dock_state)
popout_dock_timer.start(220)
refresh_popout_dock_state()
settings_window.sync_overlay_size_controls(preferences['overlay_size'])
set_dashboard_advanced(False)
main.removeItem(button_row)
button_row.setParent(None)
settings_button.clicked.connect(lambda: (settings_window.show(), settings_window.raise_()))
popup_button.setText('MIDI overlay')
audio_discovery = AudioDeviceDiscovery()
hardware_timer = QTimer(window)
hardware_timer.timeout.connect(refresh_hardware)
hardware_timer.start(3000)
route_input_timer = QTimer(window)
route_input_timer.timeout.connect(poll_route_inputs)
route_input_timer.start(30)
outer_layout.removeWidget(scroll)
scroll.takeWidget()
scroll.hide()
dashboard_surface = ScaledSurface(490, window, scrollable=True)
dashboard_surface.insertWidget(0, content)
outer_layout.setSpacing(0)
outer_layout.addWidget(navigation_dock, 0)
outer_layout.addWidget(dashboard_surface, 1)
refresh_hardware()
window.setWindowOpacity(preferences['dashboard_opacity'] / 100)
popup.apply_options()
apply_text_scale()

midi_timer = QTimer()
midi_timer.timeout.connect(
    check_midi
)
midi_timer.start(
    30
)
system_timer = QTimer()
system_timer.timeout.connect(
    update_ableton
)
system_timer.timeout.connect(
    update_obs
)
system_timer.start(
    1000
)
# ============================================================
# INITIAL CHECK
# ============================================================
update_ableton()
update_obs()
# ============================================================
# RUN
# ============================================================
def open_left_overlay():
    screen = app.primaryScreen()
    if screen is None:
        window.show()
        return
    available = screen.availableGeometry()
    width = min(490, available.width())
    # First show below the screen limit so native frame margins can be measured.
    window.resize(width, max(300, available.height() - 90))
    window.show()
    app.processEvents()
    frame = window.frameGeometry()
    frame_extra = max(0, frame.height() - window.height())
    # A small margin absorbs fractional-DPI rounding in the Windows window manager.
    natural=dashboard_surface.natural_size()
    usable_height = max(1, available.height() - frame_extra - native_dock_height() - 6)
    width=min(width,max(window.minimumWidth(),round(usable_height*natural.width()/max(1,natural.height()))))
    window.resize(width,max(window.minimumHeight(),round(natural.height()*width/max(1,natural.width()))+native_dock_height()))
    # Reserve a useful strip of desktop above the dashboard for new popouts.
    headroom = min(195, round(available.height() * .21))
    headroom = max(0, min(headroom, available.height() - window.frameGeometry().height() - 8))
    window.move(available.left(), available.top() + headroom)
    def fit_startup_height():
        fit_dashboard()
    fit_startup_height()
    QTimer.singleShot(250, fit_startup_height)
    QTimer.singleShot(1200, fit_dashboard)

head_icon=build_head_icon()
app.setWindowIcon(head_icon)
window.setWindowIcon(head_icon)
if sys.platform=='win32' and os.environ.get('QT_QPA_PLATFORM')!='offscreen':
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Ginja.RigMonitor')
    except (AttributeError,OSError):
        pass
journal=RigJournal()
troubleshooting_window=TroubleshootingWindow()
from ginja_features import FeatureSuite
features=FeatureSuite(globals())
def activate_dashboard_preset(name):
    selected = ([section.section_id for section in dashboard_sections
                 if section.section_id not in ('discord', 'gaming', 'xbox','input_devices','bluetooth')]
                if name == 'Studio' else ['gaming', 'xbox', 'input_devices','bluetooth','events', 'discord'])
    preferences['dashboard_selected'] = selected
    settings.setValue('appearance', json.dumps(preferences))
    features.config['profile'] = name
    features.save_config()
    features.profile.setCurrentText(name)
    features.profile_status.setText('Dashboard · ' + name)
    for key, check in settings_window.dashboard_checks.items():
        previous = check.blockSignals(True)
        check.setChecked(key in selected)
        check.blockSignals(previous)
    features.update_profile_buttons()
    if dashboard_advanced:
        dashboard_grid.reflow()
        dashboard_surface.refresh()
        dashboard_surface.verticalScrollBar().setValue(0)
        QTimer.singleShot(0, fit_dashboard)
    else:
        set_dashboard_advanced(True)
    journal.record('Info', 'Profiles', 'Dashboard Profile: ' + name)

features.update_profile_buttons()
troubleshooting_window.setParent(features.tabs)
troubleshooting_window.setWindowFlags(Qt.WindowType.Widget)
features.tabs.addTab(troubleshooting_window,'Troubleshooting')
xbox_page=XboxDiagnostics(asset_path('Xbox_Controller.png'),create_xbox_rule,open_xbox_routing,mido.get_output_names,xbox_battery_reading)
features.tabs.addTab(xbox_page,'Xbox Controller')
xbox_monitor=XboxMonitor(window,update_xbox_dashboard,router.handle_xbox_button,journal.record)
peripheral_monitor=PeripheralMonitor(window,update_peripheral_dashboard)
input_live.set_monitor(peripheral_monitor)
peripheral_page=PeripheralDiagnostics(peripheral_monitor)
features.tabs.addTab(peripheral_page,'Peripherals / Bluetooth')
weather_page=WeatherPage(weather_monitor,open_weather_popout)
features.tabs.addTab(weather_page,'Weather')
update_xbox_dashboard(xbox_monitor)
update_peripheral_dashboard(peripheral_monitor)
log_handler=JournalLogHandler(logging.WARNING)
obs_logger.addHandler(log_handler)
logging.getLogger().addHandler(log_handler)
original_exception_hook=sys.excepthook
def rig_exception_hook(kind,value,trace):
    import traceback
    journal.record('Error','Ginja',''.join(traceback.format_exception(kind,value,trace)))
    original_exception_hook(kind,value,trace)
sys.excepthook=rig_exception_hook
tray=QSystemTrayIcon(head_icon,window)
tray_menu=QMenu()
for label,callback in [('Show dashboard',show_dashboard),('Popout Controls',lambda:(workspace_window.show(),workspace_window.raise_(),workspace_window.activateWindow())),('Align popouts',align_popouts),('Settings',lambda:settings_window.show()),('Technology Suite',lambda:(features.show(),features.raise_())),('Troubleshooting Suite',open_troubleshooting),('Quit Ginja',quit_ginja)]:
    action=tray_menu.addAction(title_case(label))
    action.triggered.connect(callback)
tray.setContextMenu(tray_menu)
tray.activated.connect(lambda reason:show_dashboard() if reason in (QSystemTrayIcon.ActivationReason.DoubleClick,QSystemTrayIcon.ActivationReason.Trigger) else None)
apply_tray()
journal_timer=QTimer(window)
journal_timer.timeout.connect(journal.poll)
journal_timer.start(1000)
journal.poll()
toggle_pin(False)
set_popouts_on_top(preferences.get('popouts_on_top', True))
for tabs in app.allWidgets():
    if isinstance(tabs,QTabWidget):
        for index in range(tabs.count()):
            tabs.setTabText(index,title_case(tabs.tabText(index)))
    elif isinstance(tabs,QCheckBox):
        tabs.setText(title_case(tabs.text()))
app.aboutToQuit.connect(clean_shutdown)
open_left_overlay()
QTimer.singleShot(0,xbox_monitor.start)
QTimer.singleShot(0,peripheral_monitor.start)
QTimer.singleShot(0,native_monitor.start)
QTimer.singleShot(0,weather_monitor.start)

sys.exit(
    app.exec()
)





