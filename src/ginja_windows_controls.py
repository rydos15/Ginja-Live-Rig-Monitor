"""Optional, native Windows endpoint and WLAN controls. All native calls run
on workers. No web weather scraping, no external requests or location access."""
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
import sys
import time
import weakref
from PyQt6.QtCore import QObject,QTimer,Qt,QUrl,QRectF
from PyQt6.QtGui import QColor,QPainter,QPen,QFont,QDesktopServices
from PyQt6.QtWidgets import QWidget,QLabel,QPushButton,QVBoxLayout,QHBoxLayout,QSlider,QSizePolicy,QFrame

BLUE='#49CFFF'; GREEN='#54E69B'; MUTED='#93A9B6'; WHITE='#E5F3FB'; ORANGE='#FFC46B'
PANEL_STYLE='QFrame#nativeMonitor {background:#0C1923;border:1px solid #395361;border-radius:5px;}'
BUTTON_STYLE='QPushButton {background:#152834;color:#C6DDEB;border:1px solid #3C5B6B;border-radius:3px;padding:2px 5px;font-size:10px;font-weight:600;} QPushButton:checked {background:#194235;color:#88F6B2;border-color:#41AE80;} QPushButton:hover {border-color:#49CFFF;} QPushButton:disabled {color:#627785;}'

@dataclass(frozen=True)
class WifiState:
    status:str='Scanning…'
    signal:int|None=None
    receive:int|None=None
    transmit:int|None=None
    detail:str='Windows WLAN API'

@dataclass(frozen=True)
class Endpoint:
    level:int|None=None
    mute:bool|None=None
    name:str=''
    detail:str='Checking Windows audio…'

@dataclass(frozen=True)
class MixerState:
    output:Endpoint=Endpoint()
    microphone:Endpoint=Endpoint()

# WLAN API types. Windows ULONG/DWORD are 32-bit even on 64-bit Windows.
U32=ctypes.c_uint32
class GUID(ctypes.Structure):
    _fields_=[('Data1',U32),('Data2',ctypes.c_uint16),('Data3',ctypes.c_uint16),('Data4',ctypes.c_ubyte*8)]
class InterfaceInfo(ctypes.Structure):
    _fields_=[('guid',GUID),('description',ctypes.c_wchar*256),('state',U32)]
class InterfaceList(ctypes.Structure):
    _fields_=[('count',U32),('index',U32),('items',InterfaceInfo*1)]
class SSID(ctypes.Structure):
    _fields_=[('length',U32),('value',ctypes.c_ubyte*32)]
class Association(ctypes.Structure):
    _fields_=[('ssid',SSID),('bss_type',U32),('mac',ctypes.c_ubyte*6),('phy_type',U32),('phy_index',U32),
              ('quality',U32),('rx',U32),('tx',U32)]
class Connection(ctypes.Structure):
    _fields_=[('state',U32),('mode',U32),('profile',ctypes.c_wchar*256),('association',Association),
              ('security_enabled',U32),('one_x',U32),('auth',U32),('cipher',U32)]

def query_wifi():
    if sys.platform!='win32':return WifiState('Unavailable',detail='Windows WLAN API required')
    handle=ctypes.c_void_p();interfaces=ctypes.c_void_p();dll=None
    try:
        dll=ctypes.WinDLL('wlanapi.dll',winmode=0x800)
        dll.WlanOpenHandle.argtypes=[U32,ctypes.c_void_p,ctypes.POINTER(U32),ctypes.POINTER(ctypes.c_void_p)]
        dll.WlanEnumInterfaces.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.POINTER(ctypes.c_void_p)]
        dll.WlanQueryInterface.argtypes=[ctypes.c_void_p,ctypes.POINTER(GUID),U32,ctypes.c_void_p,ctypes.POINTER(U32),ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(U32)]
        dll.WlanFreeMemory.argtypes=[ctypes.c_void_p];dll.WlanFreeMemory.restype=None
        dll.WlanCloseHandle.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
        for name in ('WlanOpenHandle','WlanEnumInterfaces','WlanQueryInterface','WlanCloseHandle'):getattr(dll,name).restype=U32
        version=U32()
        err=dll.WlanOpenHandle(2,None,ctypes.byref(version),ctypes.byref(handle))
        if err:return WifiState('Unavailable',detail=f'Windows WLAN service returned {err}')
        err=dll.WlanEnumInterfaces(handle,None,ctypes.byref(interfaces))
        if err:return WifiState('Unavailable',detail=f'Windows interface enumeration returned {err}')
        if not interfaces.value:return WifiState('No adapter')
        head=ctypes.cast(interfaces,ctypes.POINTER(InterfaceList)).contents
        if head.count==0:return WifiState('No adapter',detail='Windows reports no wireless interfaces')
        array=(InterfaceInfo*min(head.count,64)).from_address(interfaces.value+InterfaceList.items.offset)
        connected=[item for item in array if item.state==1]
        if not connected:return WifiState('Disconnected',detail='Wi-Fi adapter present; no associated connection')
        results=[];error=None
        for item in connected:
            data=ctypes.c_void_p();size=U32();kind=U32()
            try:
                rc=dll.WlanQueryInterface(handle,ctypes.byref(item.guid),7,None,ctypes.byref(size),ctypes.byref(data),ctypes.byref(kind))
                if rc or not data.value or size.value<ctypes.sizeof(Connection):
                    error=rc;continue
                a=ctypes.cast(data,ctypes.POINTER(Connection)).contents.association
                if 0<=a.quality<=100:results.append(WifiState('Connected',int(a.quality),round(a.rx/1000),round(a.tx/1000),'Windows WLAN link quality; negotiated link rates, not internet throughput'))
            finally:
                if data.value:dll.WlanFreeMemory(data)
        if results:return max(results,key=lambda r:r.signal)
        return WifiState('Connected',detail='Windows restricts signal details (location permission may be required)' if error==5 else 'Connected; Windows did not report signal strength')
    except Exception as exc:return WifiState('Unavailable',detail='Windows WLAN API: '+str(exc)[:90])
    finally:
        if dll and interfaces.value:dll.WlanFreeMemory(interfaces)
        if dll and handle.value:dll.WlanCloseHandle(handle,None)

def audio_operation(changes):
    # Direct Windows COM avoids pycaw's version-dependent GetMicrophone()
    # and wrapper-vs-raw-device differences from the previous build.
    from ginja_coreaudio import native_audio_operation
    output,mic=native_audio_operation(changes)
    return MixerState(Endpoint(output.level,output.mute,output.name,output.detail),
                      Endpoint(mic.level,mic.mute,mic.name,mic.detail))

def styled_label(value,color=WHITE,size=11,bold=False):
    label=QLabel(value);label.setStyleSheet(f'color:{color};font-size:{size}px;font-weight:{700 if bold else 400};background:transparent;')
    label.setProperty('fixedControlLabel',True);label.setMinimumWidth(0);label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
    return label

class NativeMonitor(QObject):
    def __init__(self,parent=None,audio_reader=audio_operation,wifi_reader=query_wifi):
        super().__init__(parent);self.audio_reader=audio_reader;self.wifi_reader=wifi_reader
        self.audio=MixerState();self.wifi=WifiState();self.panels=weakref.WeakSet();self.pending={}
        self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='GinjaWindows')
        self.audio_job=None;self.wifi_job=None;self.inflight={};self.next_audio=0;self.next_wifi=0;self.stopped=False
        self.timer=QTimer(self);self.timer.setInterval(200);self.timer.timeout.connect(self.tick)
    def start(self):self.timer.start();self.tick()
    def attach(self,panel):self.panels.add(panel);panel.sync(self)
    def refresh_audio(self):self.next_audio=0
    def request(self,kind,field,value):
        self.pending[(kind,field)]=value;self.next_audio=0
    def tick(self):
        if self.stopped:return
        now=time.monotonic();changed=False
        if self.audio_job is not None and self.audio_job.done():
            try:self.audio=self.audio_job.result()
            except Exception:self.audio=MixerState(Endpoint(detail='Audio query failed'),Endpoint(detail='Audio query failed'))
            self.audio_job=None;self.inflight={};self.next_audio=now+.65;changed=True
        if self.wifi_job is not None and self.wifi_job.done():
            try:self.wifi=self.wifi_job.result()
            except Exception:self.wifi=WifiState('Unavailable',detail='WLAN query failed')
            self.wifi_job=None;self.next_wifi=now+4;changed=True
        if self.audio_job is None and (self.pending or now>=self.next_audio):
            changes=self.pending;self.pending={};self.inflight=changes;self.audio_job=self.pool.submit(self.audio_reader,changes)
        if self.wifi_job is None and now>=self.next_wifi:self.wifi_job=self.pool.submit(self.wifi_reader)
        if changed:
            for panel in list(self.panels):panel.sync(self)
    def shutdown(self):
        self.stopped=True;self.timer.stop();self.pending.clear();self.pool.shutdown(wait=False,cancel_futures=True)

class SignalBars(QWidget):
    def __init__(self):
        super().__init__();self.value=None;self.setFixedSize(36,24)
    def set_value(self,value):
        if value!=self.value:self.value=value;self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i,h in enumerate((5,10,15,20)):
            active=self.value is not None and self.value>(i*25)
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(GREEN if active else '#2B4352'))
            p.drawRoundedRect(QRectF(2+8*i,22-h,6,h),1.5,1.5)

class WifiPanel(QFrame):
    def __init__(self,monitor):
        super().__init__();self.setObjectName('nativeMonitor');self.setStyleSheet(PANEL_STYLE);self.setFixedHeight(44)
        row=QHBoxLayout(self);row.setContentsMargins(7,3,7,3);row.setSpacing(6)
        self.bars=SignalBars();row.addWidget(self.bars)
        text=QVBoxLayout();text.setSpacing(1)
        self.title=styled_label('WI-FI  ·  SCANNING',BLUE,10,True)
        self.link=styled_label('Link rate —',MUTED,10)
        text.addWidget(self.title);text.addWidget(self.link);row.addLayout(text,1)
        self.level=styled_label('—',GREEN,17,True);self.level.setAlignment(Qt.AlignmentFlag.AlignCenter);self.level.setFixedWidth(54);self.level.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Preferred);row.addWidget(self.level)
        self.settings=QPushButton('Wi-Fi');self.settings.setStyleSheet(BUTTON_STYLE);self.settings.setFixedSize(48,23)
        self.settings.setToolTip('Open Windows Wi-Fi settings')
        self.settings.clicked.connect(lambda:QDesktopServices.openUrl(QUrl('ms-settings:network-wifi')) if sys.platform=='win32' else None)
        row.addWidget(self.settings)
        monitor.attach(self)
    def sync(self,monitor):
        w=monitor.wifi
        self.title.setText('WI-FI  ·  '+w.status.upper());self.bars.set_value(w.signal)
        self.level.setText(f'{w.signal}%' if w.signal is not None else '—')
        self.link.setText(f'RX {w.receive} / TX {w.transmit} Mbps' if w.receive is not None else ('Signal not reported' if w.status=='Connected' else 'Wireless adapter status'))
        self.setToolTip(w.detail)

class AudioMixerPanel(QFrame):
    def __init__(self,monitor):
        super().__init__();self.monitor=monitor;self.setObjectName('nativeMonitor');self.setStyleSheet(PANEL_STYLE)
        root=QVBoxLayout(self);root.setContentsMargins(7,4,7,4);root.setSpacing(4)
        head=QHBoxLayout();title=styled_label('WINDOWS MIXER',BLUE,10,True);head.addWidget(title,1)
        refresh=QPushButton('Refresh');refresh.setFixedSize(54,21);refresh.setStyleSheet(BUTTON_STYLE);refresh.clicked.connect(monitor.refresh_audio);head.addWidget(refresh)
        settings=QPushButton('Sound');settings.setFixedSize(53,21);settings.setStyleSheet(BUTTON_STYLE)
        settings.clicked.connect(lambda:QDesktopServices.openUrl(QUrl('ms-settings:sound')) if sys.platform=='win32' else None)
        head.addWidget(settings);root.addLayout(head)
        self.controls={}
        for kind,name in [('output','System'),('microphone','Mic')]:
            row=QHBoxLayout();row.setSpacing(5)
            label=styled_label(name,WHITE,11,True);label.setFixedWidth(44);label.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Preferred);row.addWidget(label)
            slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(0,100)
            slider.setStyleSheet('QSlider::groove:horizontal {height:5px;background:#2B4351;border-radius:2px;} QSlider::sub-page:horizontal {background:#42BEEB;border-radius:2px;} QSlider::handle:horizontal {background:#D0F4FF;border:1px solid #3EA1C6;width:12px;margin:-5px 0;border-radius:5px;}')
            slider.setAccessibleName(name+' Windows volume')
            row.addWidget(slider,1)
            level=styled_label('—',GREEN,12,True);level.setFixedWidth(42);level.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Preferred);level.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter);row.addWidget(level)
            mute=QPushButton('Mute');mute.setCheckable(True);mute.setFixedSize(47,22);mute.setStyleSheet(BUTTON_STYLE);row.addWidget(mute)
            self.controls[kind]=(slider,level,mute,label)
            slider.valueChanged.connect(lambda value,k=kind:self.change(k,value))
            mute.clicked.connect(lambda checked,k=kind:self.change_mute(k,checked))
            root.addLayout(row)
        self.note=styled_label('Checking default Windows endpoints…',MUTED,10)
        root.addWidget(self.note)
        monitor.attach(self)
    def change(self,kind,value):
        self.controls[kind][1].setText(f'{value}%')
        self.monitor.request(kind,'level',value)
    def change_mute(self,kind,checked):
        self.controls[kind][2].setText('Muted' if checked else 'Mute')
        self.monitor.request(kind,'mute',checked)
    def sync(self,monitor):
        for kind in ('output','microphone'):
            endpoint=getattr(monitor.audio,kind);slider,level,mute,label=self.controls[kind]
            available=endpoint.level is not None
            slider.setEnabled(available);mute.setEnabled(available and endpoint.mute is not None)
            if not slider.isSliderDown() and (kind,'level') not in monitor.pending and (kind,'level') not in monitor.inflight:
                slider.blockSignals(True);slider.setValue(endpoint.level if available else 0);slider.blockSignals(False)
                level.setText(f'{endpoint.level}%' if available else '—')
            if (kind,'mute') not in monitor.pending and (kind,'mute') not in monitor.inflight:
                mute.blockSignals(True);mute.setChecked(bool(endpoint.mute));mute.blockSignals(False)
                mute.setText('Muted' if endpoint.mute else 'Mute')
            label.setToolTip((endpoint.name+' · ' if endpoint.name else '')+endpoint.detail)
            slider.setToolTip(label.toolTip())
        missing=[name for kind,name in [('output','System'),('microphone','Mic')] if getattr(monitor.audio,kind).level is None]
        if not missing:
            readout='Windows Core Audio  ·  connected'
            if any('Set endpoint' in getattr(monitor.audio,k).detail for k in ('output','microphone')):readout='Volume write rejected · hover for details'
        else:readout=', '.join(missing)+' unavailable · Refresh / Sound'
        self.note.setText(readout)
        self.note.setToolTip(monitor.audio.output.detail+' / '+monitor.audio.microphone.detail)

class MixerDrawer(QWidget):
    """Low-profile mixer summary; sliders expand on demand, independently in each surface."""
    def __init__(self,monitor):
        super().__init__();self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Maximum)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,2,0,0);layout.setSpacing(3)
        self.button=QPushButton('WINDOWS MIXER  ▾   System —  /  Mic —');self.button.setCheckable(True);self.button.setChecked(True)
        self.button.setFixedHeight(27);self.button.setStyleSheet(BUTTON_STYLE+' QPushButton:checked {background:#173949;border-color:#49CFFF;color:#CCF5FF;}')
        self.button.setToolTip('Click to minimize or expand Windows speaker and microphone controls')
        layout.addWidget(self.button)
        self.panel=AudioMixerPanel(monitor);layout.addWidget(self.panel);self.panel.show()
        self.button.toggled.connect(self.panel.setVisible)
        self.button.toggled.connect(lambda checked:self.sync(monitor))
        monitor.attach(self)
    def sync(self,monitor):
        out,mic=monitor.audio.output,monitor.audio.microphone
        def value(e):return ('Muted' if e.mute else f'{e.level}%') if e.level is not None else '—'
        caption=f'WINDOWS MIXER  {"▾" if self.button.isChecked() else "▸"}    System {value(out)}    /    Mic {value(mic)}'
        if caption!=self.button.text():self.button.setText(caption)

class WifiStatusChip(QPushButton):
    def __init__(self,monitor):
        super().__init__('Wi-Fi —');self.setFixedSize(76,24)
        self._wifi_state=None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda:QDesktopServices.openUrl(QUrl('ms-settings:network-wifi')) if sys.platform=='win32' else None)
        monitor.attach(self)
    def sync(self,monitor):
        w=monitor.wifi
        caption=f'Wi-Fi {w.signal}%' if w.signal is not None else 'Wi-Fi ✓' if w.status=='Connected' else 'Wi-Fi ×' if w.status=='Disconnected' else 'Wi-Fi —'
        if caption!=self.text():self.setText(caption)
        if w!=self._wifi_state:
            color=GREEN if w.status=='Connected' else ORANGE if w.status=='Disconnected' else MUTED
            self.setStyleSheet('QPushButton {background:#10202A;color:'+color+';border:1px solid #34505F;border-radius:4px;font-size:10px;font-weight:700;padding:0 2px 2px;} QPushButton:hover,QPushButton:focus {border-color:#49CFFF;color:#F2FAFF;}')
            self._wifi_state=w;self.update()
        self.setAccessibleName('Wi-Fi '+w.status+(f', {w.signal}% signal' if w.signal is not None else ''))
        self.setToolTip(w.status+' · '+w.detail+' · Open Windows Wi-Fi settings')
    def paintEvent(self,event):
        super().paintEvent(event)
        w=self._wifi_state
        if w is None or w.signal is None:return
        # Signal strength is proportional to the native WLAN link quality.
        p=QPainter(self)
        length=self.width()-14
        p.fillRect(QRectF(7,self.height()-4,length,2),QColor('#294653'))
        p.fillRect(QRectF(7,self.height()-4,length*max(0,min(100,w.signal))/100,2),QColor(GREEN if w.signal>=60 else ORANGE))
