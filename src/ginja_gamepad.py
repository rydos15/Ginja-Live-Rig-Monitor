"""Ginja Xbox/XInput and Windows.Gaming.Input diagnostics. Windows-only APIs are optional and isolated.
No game hooks, device emulation, or input interception. Routing is opt-in.
"""
import ctypes
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from PyQt6.QtCore import Qt, QRectF, QPointF, QSize, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap, QFont, QDesktopServices, QLinearGradient
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
                             QPushButton, QComboBox, QCheckBox, QProgressBar,
                             QFrame, QSizePolicy, QScrollArea, QSpinBox, QLineEdit)

# Standard XINPUT_GAMEPAD flags; Share/Guide are not available through
# the public XInputGetState API. No undocumented exports are used.
BUTTONS = (
    ('A',0x1000,80), ('B',0x2000,81), ('X',0x4000,82), ('Y',0x8000,83),
    ('LB',0x0100,84), ('RB',0x0200,85),
    ('D-pad Up',0x0001,86), ('D-pad Down',0x0002,87),
    ('D-pad Left',0x0004,88), ('D-pad Right',0x0008,89),
    ('View',0x0020,90), ('Menu',0x0010,91), ('L3',0x0040,92), ('R3',0x0080,93),
    ('LT',0,94), ('RT',0,95), # analog trigger threshold events, not XInput flags
)
SOURCE_NAMES = tuple(f'Xbox Controller {i+1} [XInput]' for i in range(4))
GREEN='#00E676'; BLUE='#00A8FF'; ORANGE='#FF9D46'; WHITE='#F4F7FA'; MUTED='#91A4B2'

class XInputGamepad(ctypes.Structure):
    _fields_=[('buttons',ctypes.c_uint16),('lt',ctypes.c_uint8),('rt',ctypes.c_uint8),
              ('lx',ctypes.c_int16),('ly',ctypes.c_int16),('rx',ctypes.c_int16),('ry',ctypes.c_int16)]

class XInputState(ctypes.Structure):
    _fields_=[('packet',ctypes.c_uint32),('gamepad',XInputGamepad)]

class XInputBattery(ctypes.Structure):
    _fields_=[('kind',ctypes.c_uint8),('level',ctypes.c_uint8)]

@dataclass(frozen=True)
class PadState:
    packet:int=0
    buttons:int=0
    lt:int=0
    rt:int=0
    lx:int=0
    ly:int=0
    rx:int=0
    ry:int=0
    battery:str='Unavailable'
    identity:str=''

def axis(value):
    return max(-1.,min(1.,value/(32768. if value<0 else 32767.)))

def names(mask):
    return [name for name, flag, _ in BUTTONS if mask & flag]

def pressed_edges(previous,current):
    return [(name,cc) for name,flag,cc in BUTTONS if current & flag and not previous & flag]

class NativeXInputBackend:
    """Single worker owns native calls. Disconnected slots are scanned slowly."""
    def __init__(self):
        self.states=[None]*4
        self.results=[None]*4
        self.next_scan=[0.]*4
        self.next_battery=[0.]*4
        self.radio='Checking…'
        self.next_radio=0.
        self.get_state=None
        self.get_battery=None
        self.driver='XInput unavailable'
        self.radio_api=None
        self.kernel=None
        if sys.platform!='win32':
            self.radio='Windows only'
            self.driver='XInput requires Windows'
            return
        for candidate in ('xinput1_4.dll','xinput1_3.dll','xinput9_1_0.dll'):
            try:
                lib=ctypes.WinDLL(candidate,winmode=0x800)
                fn=lib.XInputGetState
                fn.argtypes=[ctypes.c_uint32,ctypes.POINTER(XInputState)]
                fn.restype=ctypes.c_uint32
                self.lib=lib
                self.get_state=fn
                self.driver=candidate
                battery=getattr(lib,'XInputGetBatteryInformation',None)
                if battery is not None:
                    battery.argtypes=[ctypes.c_uint32,ctypes.c_uint8,ctypes.POINTER(XInputBattery)]
                    battery.restype=ctypes.c_uint32
                    self.get_battery=battery
                break
            except (OSError,AttributeError,TypeError):
                continue
        try:
            cpl=ctypes.WinDLL('bthprops.cpl',winmode=0x800)
            kernel=ctypes.WinDLL('kernel32.dll',winmode=0x800)
            cpl.BluetoothFindFirstRadio.argtypes=[ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_void_p)]
            cpl.BluetoothFindFirstRadio.restype=ctypes.c_void_p
            cpl.BluetoothFindRadioClose.argtypes=[ctypes.c_void_p]
            cpl.BluetoothFindRadioClose.restype=ctypes.c_int
            kernel.CloseHandle.argtypes=[ctypes.c_void_p]
            kernel.CloseHandle.restype=ctypes.c_int
            self.radio_api=cpl
            self.kernel=kernel
        except (OSError,AttributeError,TypeError):
            self.radio='Adapter status unavailable'

    def read_radio(self):
        if self.radio_api is None:
            return self.radio
        radio_handle=ctypes.c_void_p()
        # BLUETOOTH_FIND_RADIO_PARAMS comprises a single DWORD dwSize.
        params=ctypes.c_uint32(ctypes.sizeof(ctypes.c_uint32))
        search=None
        try:
            search=self.radio_api.BluetoothFindFirstRadio(ctypes.byref(params),ctypes.byref(radio_handle))
            return 'Radio detected' if search else 'No radio detected'
        except (OSError,ValueError,TypeError):
            return 'Adapter status unavailable'
        finally:
            if radio_handle.value:
                self.kernel.CloseHandle(radio_handle)
            if search:
                self.radio_api.BluetoothFindRadioClose(search)

    def battery(self,index):
        if self.get_battery is None:
            return 'Unavailable'
        info=XInputBattery()
        try:
            if self.get_battery(index,0,ctypes.byref(info))!=0:
                return 'Unavailable'
            if info.kind==1:
                return 'Wired'
            if info.kind in (2,3):
                return {0:'Empty',1:'Low',2:'Medium',3:'Full'}.get(info.level,'Unknown')
        except (OSError,ValueError,TypeError):
            pass
        return 'Unavailable'

    def poll(self):
        now=time.monotonic()
        if now>=self.next_radio:
            self.next_radio=now+8
            self.radio=self.read_radio()
        if self.get_state is not None:
            for index in range(4):
                if now<self.next_scan[index]:
                    continue
                previous=self.states[index]
                raw=XInputState()
                try:
                    result=self.get_state(index,ctypes.byref(raw))
                except (OSError,ValueError,TypeError):
                    result=1
                self.results[index]=result
                if result!=0:
                    self.states[index]=None
                    self.next_scan[index]=now+0.8
                    self.next_battery[index]=0.
                    continue
                self.next_scan[index]=now+0.015
                battery=previous.battery if previous else 'Unavailable'
                if now>=self.next_battery[index]:
                    battery=self.battery(index)
                    self.next_battery[index]=now+6
                g=raw.gamepad
                self.states[index]=PadState(raw.packet,g.buttons,g.lt,g.rt,g.lx,g.ly,g.rx,g.ry,battery,f'xinput:{index}')
        return tuple(self.states),self.radio,self.driver

# Windows.Gaming.Input uses a different bitmask than XInput. Normalize it
# before forwarding to the shared, backend-independent monitoring and routing code.
WGI_BUTTONS=((1,0x0010),(2,0x0020),(4,0x1000),(8,0x2000),(16,0x4000),(32,0x8000),
             (64,0x0001),(128,0x0002),(256,0x0004),(512,0x0008),(1024,0x0100),
             (2048,0x0200),(4096,0x0040),(8192,0x0080))

def wgi_reading(reading,identity):
    mask=int(reading.buttons)
    buttons=sum(xinput for winrt,xinput in WGI_BUTTONS if mask&winrt)
    def stick(v):
        v=max(-1.,min(1.,float(v)))
        return round(v*(32768 if v<0 else 32767))
    def trigger(v):
        return round(max(0.,min(1.,float(v)))*255)
    return PadState(0,buttons,trigger(reading.left_trigger),trigger(reading.right_trigger),
                    stick(reading.left_thumbstick_x),stick(reading.left_thumbstick_y),
                    stick(reading.right_thumbstick_x),stick(reading.right_thumbstick_y),
                    'Unavailable',identity)

class WindowsGamingInput:
    """WinRT Gamepad supports devices not presented through legacy XInput.
    Import and initialize in the same dedicated native-polling thread.
    """
    def __init__(self):
        self.gamepad=None
        self.raw=None
        self.attempted=False
        self.status='Not checked'
        self.next_scan=0.
        self.states=(None,)*4
        self.slots={}
        self.session=0

    def initialize(self):
        if self.attempted:return
        self.attempted=True
        if sys.platform!='win32':
            self.status='Windows only'
            return
        try:
            import winrt.runtime as runtime
            init=getattr(runtime,'init_apartment',None)
            if init:
                try:init()
                except TypeError:
                    apartment=getattr(runtime,'ApartmentType',None)
                    init(getattr(apartment,'MULTI_THREADED',1))
            from winrt.windows.gaming.input import Gamepad,RawGameController
            self.gamepad=Gamepad
            self.raw=RawGameController
            self.status='Ready'
        except ImportError as exc:
            self.status='Install winrt-Windows.Gaming.Input'
            self.error=str(exc)[:160]
        except Exception as exc:
            self.status='WGI unavailable: '+str(exc)[:110]

    def poll(self):
        self.initialize()
        if self.gamepad is None:return self.states
        now=time.monotonic()
        if now<self.next_scan:return self.states
        try:
            pads=list(self.gamepad.gamepads)
            # Identities remain stable even when Windows reorders Gamepad.gamepads.
            found=[]
            for idx,pad in enumerate(pads[:4]):
                try:
                    raw=self.raw.from_game_controller(pad)
                    identity=str(raw.non_roamable_id)
                    if not identity:raise ValueError('empty device id')
                    identity='wgi:'+identity
                except Exception:
                    # Index-only identity is monitored but NOT armed for routing:
                    # an unplug/reorder could otherwise trigger the wrong device.
                    identity=f'wgi-unverified:{idx}'
                found.append((identity,pad))
            active={identity for identity,_ in found}
            self.slots={identity:slot for identity,slot in self.slots.items() if identity in active}
            for identity,pad in found:
                if identity not in self.slots:
                    self.slots[identity]=next(slot for slot in range(4) if slot not in self.slots.values())
            current=[None]*4
            for identity,pad in found:
                current[self.slots[identity]]=wgi_reading(pad.get_current_reading(),identity)
            self.states=tuple(current)
            self.status=f'{len(found)} controller'+('s' if len(found)!=1 else '')
            self.next_scan=now+(.025 if found else .7)
        except Exception as exc:
            self.states=(None,)*4
            self.slots.clear()
            self.status='WGI error: '+str(exc)[:120]
            self.next_scan=now+.8
        return self.states

class WindowsXboxBackend:
    """Use one provider at a time, preventing duplicated controller inputs.

    XInput stays active while it sees controllers; WGI takes over if XInput
    sees none. A connected WGI device stays selected until it disappears.
    Both providers expose the same PadState contract.
    """
    def __init__(self,xinput=None,wgi=None):
        self.xinput=xinput or NativeXInputBackend()
        self.wgi=wgi or WindowsGamingInput()
        self.provider=None
        self.diagnostics='Checking both Windows input APIs…'

    def poll(self):
        try:
            xs,radio,driver=self.xinput.poll()
        except Exception as exc:
            xs,radio,driver=(None,)*4,'Adapter status unavailable','XInput error: '+str(exc)[:100]
        ws=self.wgi.poll() if self.provider=='WGI' or not any(xs) else (None,)*4
        if self.provider=='WGI' and any(ws) or (not any(xs) and any(ws)):
            selected=ws;self.provider='WGI'; label='Windows.Gaming.Input'
        elif any(xs):
            selected=xs;self.provider='XInput';label=driver
        else:
            selected=(None,)*4;self.provider=None;label='No gamepad input'
        codes=getattr(self.xinput,'results',None)
        code_text=' · slots '+','.join(str(code) if code is not None else '—' for code in codes) if codes else ''
        self.diagnostics=f'XInput: {sum(p is not None for p in xs)} ({driver}){code_text} | Windows.Gaming.Input: {self.wgi.status}'
        return selected,radio,label,self.diagnostics

class XboxMonitor:
    """Main-thread state and edge gate; one worker owns polling."""
    def __init__(self,parent,on_update,on_press,on_event,backend=None):
        self.on_update=on_update
        self.on_press=on_press
        self.on_event=on_event
        self.backend=backend or WindowsXboxBackend()
        self.states=(None,)*4
        self.radio='Checking…'
        self.driver='Checking…'
        self.diagnostics='Checking Windows input APIs…'
        self.slot=0
        self.armed=False
        self.last=['—']*4
        self.trigger_latched=[(False,False) for _ in range(4)]
        self.future=None
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='GinjaXbox')
        self.timer=QTimer(parent)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self.tick)
        self.stopped=False
        self.ready=False
        self.last_error=None

    def start(self):
        if not self.stopped:
            self.timer.start()
            self.tick()

    def update(self):
        self.on_update(self)

    def select_slot(self,index):
        if not 0<=index<4 or index==self.slot:
            return
        self.disarm('Controller selection changed')
        self.slot=index
        self.update()

    def disarm(self,reason=''):
        if self.armed:
            self.armed=False
            self.on_event('Info','Xbox routing',f'Disarmed · {reason}' if reason else 'Disarmed')

    def set_armed(self,enabled):
        state=self.states[self.slot]
        if enabled and state is not None and not state.identity.startswith('wgi-unverified:'):
            if not self.armed:
                self.armed=True
                self.on_event('Info','Xbox routing',f'Armed · Controller {self.slot+1}')
        else:
            self.disarm('Manual or unavailable controller')
        self.update()

    def accept(self,states,radio,driver,diagnostics=''):
        old=self.states
        topology=tuple(p.identity if p is not None else None for p in states)
        previous_topology=tuple(p.identity if p is not None else None for p in old)
        changed=(states!=old or radio!=self.radio or driver!=self.driver or diagnostics!=self.diagnostics or not self.ready)
        # Disarm before inspecting edges on any backend/topology change.
        reset=driver!=self.driver or topology!=previous_topology
        if reset:self.disarm('Input provider or controller topology changed')
        self.states=states
        self.radio=radio
        self.driver=driver
        self.diagnostics=diagnostics
        self.ready=True
        if reset and states[self.slot] is None and any(p is not None for p in states):
            self.slot=next(i for i,p in enumerate(states) if p is not None)
        for index,(before,after) in enumerate(zip(old,states)):
            prior=self.trigger_latched[index]
            values=(after.lt,after.rt) if after is not None else (0,0)
            if reset or before is None or after is None:
                latch=tuple(value>=128 for value in values)
                trigger_edges=[]
            else:
                # Hysteresis: engage at 50%; release below 25%. Holding does
                # not retrigger, including a held trigger when arming.
                latch=tuple(value>=128 or (was and value>=64) for value,was in zip(values,prior))
                trigger_edges=[(name,cc) for name,cc,was,now in zip(('LT','RT'),(94,95),prior,latch) if now and not was]
            self.trigger_latched[index]=latch
            if before is None and after is not None:
                self.last[index]='Connected'
                self.on_event('Info','Xbox controller',f'Controller {index+1} connected via {driver}')
                # Initial held input establishes baseline; never fire on connect.
            elif before is not None and after is None:
                self.last[index]='Disconnected'
                self.on_event('Warning','Xbox controller',f'Controller {index+1} disconnected')
                if index==self.slot:
                    self.disarm('Controller disconnected')
            elif before is not None and after is not None and not reset:
                edges=pressed_edges(before.buttons,after.buttons)+trigger_edges
                if edges:
                    self.last[index]=' + '.join(name for name,_ in edges)
                    if self.armed and index==self.slot:
                        for _,cc in edges:
                            self.on_press(SOURCE_NAMES[index],cc)
                elif before.lt<30<=after.lt:
                    self.last[index]='LT'
                elif before.rt<30<=after.rt:
                    self.last[index]='RT'
        if changed:
            self.update()

    def tick(self):
        if self.stopped:
            return
        if self.future is not None:
            if not self.future.done():
                return
            try:
                self.accept(*self.future.result())
                self.last_error=None
                if self.timer.interval()!=25:self.timer.setInterval(25)
            except Exception as error:
                self.disarm('Polling error')
                self.states=(None,)*4
                self.driver='Polling unavailable'
                detail=str(error)[:200]
                self.diagnostics=detail
                if self.last_error!=detail:
                    self.last_error=detail
                    self.on_event('Warning','Xbox monitoring',detail)
                self.update()
                if self.timer.interval()!=500:self.timer.setInterval(500)
            self.future=None
        self.future=self.pool.submit(self.backend.poll)

    def shutdown(self):
        self.stopped=True
        self.timer.stop()
        self.armed=False
        self.pool.shutdown(wait=False,cancel_futures=True)

def blended_controller_pixmap(path):
    """Feather original artwork at its edges for native tactical cards."""
    image=QPixmap(path)
    if image.isNull():return image
    result=QPixmap(image.size());result.fill(Qt.GlobalColor.transparent)
    p=QPainter(result);p.drawPixmap(0,0,image)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    for horizontal in (True,False):
        gradient=QLinearGradient(0,0,image.width() if horizontal else 0,0 if horizontal else image.height())
        for at,alpha in ((0,0),(.08,255),(.92,255),(1,0)):
            gradient.setColorAt(at,QColor(255,255,255,alpha))
        p.fillRect(result.rect(),gradient)
    p.end();return result

class ControllerArtwork(QWidget):
    """The original roadmap image, with live input highlights over real controls."""
    # Coordinates in the 740×520 source crop from 02:24 of the launch video.
    POINTS={0x1000:(549,199,23),0x2000:(595,154,23),0x4000:(503,154,23),
            0x8000:(549,109,23),0x0020:(319,150,15),0x0010:(420,150,15),
            0x0001:(278,229,15),0x0002:(278,295,15),0x0004:(247,262,15),
            0x0008:(310,262,15),0x0040:(188,155,42),0x0080:(462,251,42),
            0x0100:(205,29,15),0x0200:(530,29,15)}
    def __init__(self,asset):
        super().__init__()
        self.pix=blended_controller_pixmap(asset)
        self.state=None
        self.setMinimumSize(280,195)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setAccessibleName('Xbox controller live button and analog-stick visualization')

    def set_state(self,state):
        if state!=self.state:
            self.state=state
            self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(),QColor('#080F16'))
        if self.pix.isNull():
            p.setPen(QColor(MUTED))
            p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'Controller artwork unavailable')
            return
        scale=min(self.width()/740,self.height()/520)
        p.translate((self.width()-740*scale)/2,(self.height()-520*scale)/2)
        p.scale(scale,scale)
        p.drawPixmap(QRectF(0,0,740,520),self.pix,QRectF(self.pix.rect()))
        if self.state is None:
            return
        s=self.state
        for flag,(x,y,r) in self.POINTS.items():
            if s.buttons&flag:
                color={0x1000:'#67D678',0x2000:'#FF606A',0x4000:'#44AFFF',0x8000:'#FFD65A'}.get(flag,GREEN)
                glow=QColor(color);glow.setAlpha(75)
                p.setPen(QPen(QColor(color),4))
                p.setBrush(glow)
                p.drawEllipse(QPointF(x,y),r,r)
        for x,y,dx,dy in ((188,155,s.lx,s.ly),(462,251,s.rx,s.ry)):
            p.setPen(QPen(QColor(BLUE),3))
            p.setBrush(QColor(20,168,255,75))
            p.drawEllipse(QPointF(x+axis(dx)*28,y-axis(dy)*28),12,12)
            p.drawLine(QPointF(x,y),QPointF(x+axis(dx)*28,y-axis(dy)*28))

class BluetoothGlyph(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(28,28)
        self.ok=False
    def set_detected(self,ok):
        if self.ok!=ok:
            self.ok=ok
            self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.width()/28,self.height()/28)
        p.setPen(QPen(QColor('#35BBFF' if self.ok else MUTED),2))
        p.setBrush(QColor('#142D40'))
        p.drawRoundedRect(QRectF(1,1,26,26),6,6)
        p.drawLine(QPointF(14,5),QPointF(14,23))
        for a,b in [((14,5),(20,10)),((20,10),(8,19)),((14,23),(20,18)),((20,18),(8,9))]:
            p.drawLine(QPointF(*a),QPointF(*b))

FACE_COLORS={'A':'#67D678','B':'#FF606A','X':'#44AFFF','Y':'#FFD65A'}
DIGITAL_FLAGS={name:flag for name,flag,_ in BUTTONS}

class LivePadPanel(QWidget):
    """Stable logical geometry. Only paint changed controller states."""
    selected=pyqtSignal(str)
    FACE_ORDER=('A','B','X','Y')
    def __init__(self,interactive=False):
        super().__init__()
        self.state=None
        self.interactive=interactive
        self.chosen=''
        self.setFixedHeight(76)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.setAccessibleName('Live Xbox face buttons, bumpers and trigger pressure')
        if interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip('Click a face button, bumper or trigger to select its routing input. LT/RT trigger at 50% pressure.')
        else:self.setToolTip('Live controller inputs · LT and RT show actual trigger pressure')

    def sizeHint(self):return QSize(440,76)
    def minimumSizeHint(self):return QSize(245,76)

    def set_state(self,state):
        # Ignore packet, stick and battery changes in this particular readout.
        old=self.state
        self.state=state
        if (old is None)!=(state is None) or (old and state and (old.buttons,old.lt,old.rt)!=(state.buttons,state.lt,state.rt)):
            self.update()

    def set_chosen(self,name):
        if name!=self.chosen:
            self.chosen=name
            self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale=min(self.width()/440,self.height()/76)
        p.translate((self.width()-440*scale)/2,(self.height()-76*scale)/2)
        p.scale(scale,scale)
        s=self.state
        mask=s.buttons if s else 0
        p.setBrush(QColor('#0B171F'))
        p.setPen(QPen(QColor('#344A56'),1))
        p.drawRoundedRect(QRectF(.5,.5,439,75),7,7)
        def text(rect,label,color,size=11,bold=True):
            p.setPen(QColor(color))
            font=QFont('Segoe UI')
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.drawText(rect,Qt.AlignmentFlag.AlignCenter,label)
        def digital(name,rect,color,roundness):
            active=bool(mask&DIGITAL_FLAGS[name])
            border=QColor(color)
            if not active:border.setAlpha(175 if s else 85)
            if active:
                glow=QColor(color);glow.setAlpha(52)
                p.setBrush(glow);p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(rect.adjusted(-3,-3,3,3),roundness+3,roundness+3)
            p.setBrush(QColor(color if active else '#17242C'))
            p.setPen(QPen(border,2 if active else 1.25))
            p.drawRoundedRect(rect,roundness,roundness)
            text(rect,name,'#071219' if active else color,21 if name in FACE_COLORS else 12)
            if self.chosen==name and self.interactive:
                p.setPen(QPen(QColor('#FFFFFF'),1.5));p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect.adjusted(-3,-3,3,3),roundness+3,roundness+3)
        def trigger(name,x,val):
            rect=QRectF(x,41,86,25)
            p.setPen(QPen(QColor('#365567'),1))
            p.setBrush(QColor('#13232E'));p.drawRoundedRect(rect,4,4)
            frac=val/255
            if frac:
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#209DCC'))
                p.drawRoundedRect(QRectF(x+2,43,max(1,82*frac),21),3,3)
            text(rect,f'{name} {round(frac*100)}%' if s else f'{name} —','#E8F4FA' if frac else '#91B4C6',11)
            if self.chosen==name and self.interactive:
                p.setPen(QPen(QColor('#FFFFFF'),1.5));p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect.adjusted(-2,-2,2,2),5,5)
        digital('LB',QRectF(8,8,86,25),'#85D9F0',5)
        digital('RB',QRectF(346,8,86,25),'#85D9F0',5)
        trigger('LT',8,s.lt if s else 0);trigger('RT',346,s.rt if s else 0)
        for i,name in enumerate(self.FACE_ORDER):
            digital(name,QRectF(108+58*i,16,46,46),FACE_COLORS[name],23)
        p.end()

    def mousePressEvent(self,event):
        if self.interactive and event.button()==Qt.MouseButton.LeftButton:
            pos=event.position() if hasattr(event,'position') else event.localPos()
            scale=min(self.width()/440,self.height()/76)
            if scale>0:
                x=(pos.x()-(self.width()-440*scale)/2)/scale
                y=(pos.y()-(self.height()-76*scale)/2)/scale
                name=None
                if 8<=x<=94 and 8<=y<=33:name='LB'
                elif 346<=x<=432 and 8<=y<=33:name='RB'
                elif 8<=x<=94 and 41<=y<=66:name='LT'
                elif 346<=x<=432 and 41<=y<=66:name='RT'
                elif 16<=y<=62:
                    for i,button in enumerate(self.FACE_ORDER):
                        if 108+58*i<=x<=154+58*i:name=button;break
                if name:self.selected.emit(name);event.accept();return
        super().mousePressEvent(event)


class XboxDiagnostics(QWidget):
    """Technology Suite page. All callbacks are injected by Ginja."""
    def __init__(self,asset,make_rule,open_routing,output_ports=None,battery_provider=None):
        super().__init__()
        self.monitor=None
        self.make_rule=make_rule
        self.output_ports=output_ports or (lambda:[])
        self.battery_provider=battery_provider or (lambda m:(m.states[m.slot].battery if m.states[m.slot] else "—","XInput"))
        root=QVBoxLayout(self)
        root.setContentsMargins(5,5,5,5)
        root.setSpacing(5)
        # Scroll if the user keeps the suite at its previous compact size.
        scroller=QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(scroller)
        content=QWidget()
        scroller.setWidget(content)
        outer=QVBoxLayout(content)
        outer.setContentsMargins(8,6,8,6)
        outer.setSpacing(7)
        header=QHBoxLayout()
        self.connection=QLabel('Scanning for controllers…')
        self.connection.setStyleSheet(f'color:{BLUE};font-size:15px;font-weight:700;')
        header.addWidget(self.connection,1)
        self.slot=QComboBox()
        for index in range(4):self.slot.addItem(f'Controller {index+1} (offline)',index)
        self.slot.currentIndexChanged.connect(lambda index:self.monitor.select_slot(index) if self.monitor else None)
        header.addWidget(self.slot)
        outer.addLayout(header)
        bt=QFrame()
        bt.setStyleSheet('QFrame { background:#101E2B;border:1px solid #344B5A;border-radius:5px; } QLabel { border:0;background:transparent; }')
        btl=QHBoxLayout(bt);btl.setContentsMargins(6,3,6,3)
        self.bt_icon=BluetoothGlyph();btl.addWidget(self.bt_icon)
        self.bt_label=QLabel('Bluetooth · checking adapter')
        btl.addWidget(self.bt_label,1)
        pair=QPushButton('Pair / Manage Devices')
        pair.setToolTip('Open Windows Bluetooth & devices settings')
        pair.clicked.connect(lambda:QDesktopServices.openUrl(QUrl('ms-settings:bluetooth')))
        btl.addWidget(pair)
        outer.addWidget(bt)
        details=QHBoxLayout()
        self.art=ControllerArtwork(asset)
        details.addWidget(self.art,3)
        diag=QVBoxLayout()
        self.buttons=QLabel('Buttons: —')
        self.buttons.setWordWrap(True)
        self.last=QLabel('Last input: —')
        self.battery=QLabel('Battery: —')
        for label in (self.buttons,self.last,self.battery):
            label.setStyleSheet('color:#F4F7FA;font-size:12px;')
            diag.addWidget(label)
        self.axes=QLabel('Sticks · disconnected')
        self.axes.setStyleSheet('color:#9ADFFF;font-size:12px;')
        self.axes.setWordWrap(True)
        diag.addWidget(self.axes)
        self.triggers=[]
        for label in ('LT','RT'):
            row=QHBoxLayout()
            row.addWidget(QLabel(label))
            bar=QProgressBar();bar.setRange(0,255);bar.setValue(0);bar.setFormat('%p%')
            bar.setStyleSheet('QProgressBar { background:#10202C;border:1px solid #345364;text-align:center;border-radius:3px;height:16px; } QProgressBar::chunk { background:#1685AC; }')
            row.addWidget(bar,1);diag.addLayout(row);self.triggers.append(bar)
        self.driver_label=QLabel('Backend: checking')
        self.driver_label.setWordWrap(True)
        self.driver_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.driver_label.setStyleSheet(f'color:{MUTED};font-size:11px;')
        diag.addWidget(self.driver_label)
        diag.addStretch(1)
        details.addLayout(diag,2)
        outer.addLayout(details,1)
        live_title=QLabel('LIVE INPUT  ·  click a control to select its mapping')
        live_title.setStyleSheet('color:#83CAE8;font-size:11px;font-weight:700;')
        outer.addWidget(live_title)
        self.live=LivePadPanel(True)
        self.live.setFixedHeight(92)
        outer.addWidget(self.live)
        self.route=QFrame()
        self.route.setStyleSheet('QFrame#xboxRoute { background:#101E2B;border:1px solid #3C5361;border-radius:5px; }')
        self.route.setObjectName('xboxRoute')
        route=QVBoxLayout(self.route);route.setContentsMargins(8,6,8,6);route.setSpacing(5)
        top=QHBoxLayout()
        self.arm=QCheckBox('Arm Xbox Routing')
        self.arm.setStyleSheet('font-size:12px;font-weight:700;color:#FFB263;')
        self.arm.toggled.connect(lambda enabled:self.monitor.set_armed(enabled) if self.monitor else None)
        top.addWidget(self.arm,1)
        router=QPushButton('Open MIDI Routing');router.clicked.connect(open_routing);top.addWidget(router)
        route.addLayout(top)
        tip=QLabel('Monitor-only by default. When armed, a new button press can run a saved Xbox-specific MIDI/OBS rule, even while gaming. Disconnect or change controller to disarm. Ginja never intercepts game input.')
        tip.setWordWrap(True);tip.setStyleSheet(f'color:{MUTED};font-size:11px;')
        route.addWidget(tip)
        controls=QHBoxLayout()
        controls.addWidget(QLabel('Button'))
        self.mapping=QComboBox()
        for name,_,cc in BUTTONS:
            self.mapping.addItem(f'{name}  ·  CC {cc}'+(' (50% pull)' if name in ('LT','RT') else ''),(name,cc))
        controls.addWidget(self.mapping,1)
        self.kind=QComboBox()
        for title,kind in [('MIDI CC','CC'),('Program change','PROGRAM'),('MIDI note on','NOTE ON'),
                           ('MIDI note off','NOTE OFF'),('OBS scene','OBS SCENE'),('Empty sequence','')]:
            self.kind.addItem(title,kind)
        controls.addWidget(self.kind,1)
        route.addLayout(controls)
        action_row=QHBoxLayout()
        self.target=QComboBox();self.target.setEditable(True)
        self.target.setMinimumContentsLength(10)
        self.target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target.setToolTip('Select a MIDI output port, or type an OBS scene name')
        action_row.addWidget(QLabel('Target'));action_row.addWidget(self.target,1)
        refresh=QPushButton('Refresh Ports');refresh.clicked.connect(self.refresh_ports);action_row.addWidget(refresh)
        route.addLayout(action_row)
        fields=QHBoxLayout()
        self.channel=QSpinBox();self.channel.setRange(1,16);self.channel.setValue(1)
        self.number=QSpinBox();self.number.setRange(0,127);self.number.setValue(22)
        self.value=QSpinBox();self.value.setRange(0,127);self.value.setValue(127)
        self.channel_label=QLabel('Channel')
        self.number_label=QLabel('CC')
        self.value_label=QLabel('Value')
        for label,field in ((self.channel_label,self.channel),(self.number_label,self.number),(self.value_label,self.value)):
            fields.addWidget(label);fields.addWidget(field)
        fields.addStretch(1)
        create=QPushButton('Save Disabled Mapping')
        create.setStyleSheet('QPushButton {color:#A9F5C5;background:#123126;border:1px solid #398D5D;padding:6px;font-weight:700;} QPushButton:hover {background:#204C38;}')
        create.setToolTip('Save a disabled rule in MIDI Routing; add more actions and enable it there.')
        create.clicked.connect(self.create_selected)
        fields.addWidget(create)
        route.addLayout(fields)
        self.mapping_status=QLabel('Choose an input and output; the new rule stays disabled until you enable it.')
        self.mapping_status.setWordWrap(True);self.mapping_status.setStyleSheet('color:#91A4B2;font-size:11px;')
        route.addWidget(self.mapping_status)
        self.mapping.currentIndexChanged.connect(lambda _:self.live.set_chosen(self.mapping.currentData()[0]))
        self.live.selected.connect(self.select_button)
        self.kind.currentIndexChanged.connect(self.update_mapping_controls)
        self.live.set_chosen('A')
        self.refresh_ports()
        self.update_mapping_controls()
        outer.addWidget(self.route)
        foot=QLabel('XInput and Windows.Gaming.Input support standard buttons, sticks and triggers. WGI battery readings may be unavailable. Bluetooth radio status does not identify the controller transport. LT/RT routing engages at 50% pull and resets below 25%. Continuous analog MIDI, Guide/Share and vibration are not included.')
        foot.setWordWrap(True);foot.setStyleSheet(f'color:{MUTED};font-size:10px;')
        outer.addWidget(foot)

    def select_button(self,name):
        for i in range(self.mapping.count()):
            if self.mapping.itemData(i)[0]==name:
                self.mapping.setCurrentIndex(i);return

    def refresh_ports(self):
        previous=self.target.currentText()
        self.target.clear()
        self.target.addItem('')
        try:self.target.addItems(list(self.output_ports()))
        except Exception as exc:
            self.mapping_status.setText('MIDI port discovery unavailable: '+str(exc)[:120])
        if previous:self.target.setEditText(previous)

    def update_mapping_controls(self,*args):
        kind=self.kind.currentData()
        midi=kind in ('CC','PROGRAM','NOTE ON','NOTE OFF')
        self.target.setEnabled(bool(kind))
        self.channel.setEnabled(midi);self.number.setEnabled(midi)
        self.value.setEnabled(midi and kind!='PROGRAM')
        self.number_label.setText('CC' if kind=='CC' else 'Program' if kind=='PROGRAM' else 'Note')
        self.value_label.setText('Value' if kind=='CC' else 'Velocity')
        self.target.setEditText('') if kind=='OBS SCENE' else None

    def create_selected(self):
        if self.monitor:
            name,cc=self.mapping.currentData()
            kind=self.kind.currentData()
            target=self.target.currentText().strip()
            if kind and not target:
                self.mapping_status.setText('Select a MIDI output or enter an OBS scene name first.')
                return
            action=dict(kind=kind,target=target,channel=self.channel.value(),number=self.number.value(),
                        value=self.value.value(),delay=0) if kind else None
            self.make_rule(self.monitor.slot,name,cc,action)
            self.mapping_status.setText(f'Saved disabled mapping: Controller {self.monitor.slot+1} · {name}. Configure and enable in MIDI Routing.')

    @staticmethod
    def set_text(label,text):
        if label.text()!=text:label.setText(text)

    def refresh(self,monitor):
        self.monitor=monitor
        s=monitor.states[monitor.slot]
        for index,pad in enumerate(monitor.states):
            display=f'Controller {index+1}  ({"connected" if pad is not None else "offline"})'
            if self.slot.itemText(index)!=display:self.slot.setItemText(index,display)
        old=self.slot.blockSignals(True);self.slot.setCurrentIndex(monitor.slot);self.slot.blockSignals(old)
        shown=monitor.ready
        unavailable=monitor.driver in ('XInput unavailable','XInput requires Windows','Polling unavailable')
        self.set_text(self.connection,f'Controller {monitor.slot+1} · '+('CONNECTED' if s else 'UNAVAILABLE' if unavailable else 'OFFLINE' if shown else 'SCANNING'))
        style=f'color:{GREEN if s else MUTED};font-size:15px;font-weight:700;'
        if self.connection.styleSheet()!=style:self.connection.setStyleSheet(style)
        self.set_text(self.bt_label,'Bluetooth · '+monitor.radio)
        self.bt_icon.set_detected(monitor.radio=='Radio detected')
        self.art.set_state(s)
        self.live.set_state(s)
        self.set_text(self.buttons,'Buttons: '+(' + '.join(names(s.buttons)) or 'None' if s else '—'))
        self.set_text(self.last,'Last input: '+monitor.last[monitor.slot])
        reading,source=self.battery_provider(monitor)
        self.set_text(self.battery,'Battery: '+reading)
        self.battery.setToolTip(source)
        if s:
            # Raw axes normalized to ±100%; nonzero idle drift remains visible.
            self.set_text(self.axes,f'Left stick   X {axis(s.lx):+.0%}  Y {axis(s.ly):+.0%}\nRight stick X {axis(s.rx):+.0%}  Y {axis(s.ry):+.0%}')
        else:self.set_text(self.axes,'Sticks · disconnected')
        for bar,value in zip(self.triggers,(s.lt,s.rt) if s else (0,0)):
            bar.setValue(value)
            bar.setFormat(f'{round(value/255*100)}%')
        self.set_text(self.driver_label,'Backend: '+monitor.driver+'\n'+monitor.diagnostics)
        self.driver_label.setToolTip(monitor.diagnostics)
        old=self.arm.blockSignals(True);self.arm.setChecked(monitor.armed);self.arm.setEnabled(s is not None and not s.identity.startswith('wgi-unverified:'));self.arm.blockSignals(old)
        arm_tip=('Routing disabled: Windows did not provide a stable controller identity.' if s and s.identity.startswith('wgi-unverified:') else 'Arm only after verifying the correct controller and its enabled rules.')
        if self.arm.toolTip()!=arm_tip:self.arm.setToolTip(arm_tip)


if __name__=='__main__':
    backend=WindowsXboxBackend()
    print('Ginja gamepad API probe. Press buttons and move sticks for 12 seconds.',flush=True)
    previous=None
    end=time.monotonic()+12
    while time.monotonic()<end:
        states,radio,driver,detail=backend.poll()
        result=(states,radio,driver,detail)
        if result!=previous:
            print(driver,'|',radio,'|',detail,flush=True)
            for index,pad in enumerate(states):
                if pad is not None:
                    print(f'  Slot {index+1}: {", ".join(names(pad.buttons)) or "idle"}  LT={pad.lt} RT={pad.rt} LX={pad.lx} LY={pad.ly}',flush=True)
            previous=result
        time.sleep(.08)
