"""Local peripherals diagnostics. Read-only Windows settings and Bluetooth APIs.
Opt-in transient physical-key feedback only; no key log, typed text, pairing or injection.
"""
from dataclasses import dataclass
import asyncio
import ctypes
import json
import math
import re
import subprocess
import sys
import time
import uuid
import weakref
from concurrent.futures import ThreadPoolExecutor
from PyQt6.QtCore import Qt,QObject,QTimer,QRectF,QPointF,QSize,QUrl
from PyQt6.QtGui import QColor,QPainter,QPen,QFont,QFontMetrics,QKeySequence,QCursor,QDesktopServices
from PyQt6.QtWidgets import (QWidget,QLabel,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,
                             QPushButton,QScrollArea,QSizePolicy)
CYAN='#49CFFF'; GREEN='#54E69B'; MUTED='#91A7B6'; WHITE='#E5F3FB'; ORANGE='#FFC46B'
OFF='#13232E'; BG='#0B1720'
WGI_PACKAGES='winrt-Windows.Devices.Bluetooth winrt-Windows.Devices.Enumeration winrt-Windows.Devices.Bluetooth.GenericAttributeProfile winrt-Windows.Storage.Streams'

@dataclass(frozen=True)
class Device:
    name:str
    kind:str
    transport:str
    connected:bool|None
    battery:int|None=None
    source:str=''
    identity:str=''
    address:str=''
    container:str=''

@dataclass(frozen=True)
class Snapshot:
    devices:tuple=()
    status:str='Scanning Windows Bluetooth…'
    authoritative:bool=False

def device_kind(name):
    s=name.casefold()
    if re.search(r'xbox|gamepad|game pad|wireless controller|dualshock|dualsense|joystick',s):return 'Controller'
    if re.search(r'keyboard|keychron|mx keys|keypad',s):return 'Keyboard'
    if re.search(r'mouse|trackball|trackpad|magic mouse|mx master|mx anywhere',s):return 'Mouse'
    if re.search(r'headphone|headset|earbud|earphone|airpods|speaker|audio|buds|sound',s):return 'Audio'
    if re.search(r'iphone|android|phone|pixel|galaxy',s):return 'Phone'
    return 'Device'

def battery_percent(value):
    # Accept real percentages only; never convert unknown 255 to a reading.
    try:
        if value is None or isinstance(value,bool):return None
        v=int(value)
        return v if 0<=v<=100 else None
    except (TypeError,ValueError,OverflowError):return None

def norm_address(value):
    s=re.sub(r'[^0-9a-fA-F]','',str(value or '')).lower()
    return s if len(s)==12 else ''

def address_from_id(value):
    match=re.search(r'(?:DEV_|BLUETOOTHDEVICE_|BLUETOOTHLEDEVICE_)([0-9a-f]{12})',str(value),re.I)
    if match:return match.group(1).lower()
    match=re.search(r'([0-9a-f]{2}(?::[0-9a-f]{2}){5})',str(value),re.I)
    return norm_address(match.group(1)) if match else ''

def prop(info,key):
    try:
        v=info.properties[key]
        if isinstance(v,(str,int,float,bool,uuid.UUID)):return v
        for attr in ('get_string','get_guid','get_uint8','get_uint32','get_boolean'):
            try:return getattr(v,attr)()
            except Exception:pass
        return v
    except Exception:return None

def open_setting(uri):
    if sys.platform=='win32':QDesktopServices.openUrl(QUrl(uri))

# Read Windows' cached PnP battery property for Bluetooth/HID devices. Present
# PnP nodes are not proof of a live connection; these records are battery sources.
PNP_SCRIPT=r"""
$ErrorActionPreference='SilentlyContinue'
$devices = @(Get-PnpDevice -PresentOnly | Where-Object {
  $_.InstanceId -match '^(BTHENUM|BTHLEDEVICE|BTHLE|HID)\\'
} | Select-Object -First 160)
if (-not $devices) { '[]'; exit }
$ids = @($devices | ForEach-Object { $_.InstanceId })
$key = '{104EA319-6EE2-4701-BD47-8D26DBFDD0D2} 2'
$properties = @(Get-PnpDeviceProperty -InstanceId $ids -KeyName $key,'DEVPKEY_Device_ContainerId' -ErrorAction SilentlyContinue)
$byId = @{}
foreach ($p in $properties) {
  if (-not $byId.ContainsKey($p.InstanceId)) { $byId[$p.InstanceId] = @{} }
  $byId[$p.InstanceId][$p.KeyName] = $p.Data
}
$result = @(foreach ($d in $devices) {
  $props=$byId[$d.InstanceId]
  $battery=$null; $container=$null
  if ($props) {
    foreach ($k in $props.Keys) {
      if ($k -eq $key -or $k -match 'BatteryLevel|BatteryLife') { $battery=$props[$k] }
      if ($k -eq 'DEVPKEY_Device_ContainerId') { $container=[string]$props[$k] }
    }
  }
  if ($null -ne $battery -or $d.InstanceId -match '^BTH(ENUM|LEDEVICE|LE)\\') {
    [pscustomobject]@{ name=$d.FriendlyName; id=$d.InstanceId; battery=$battery; container=$container }
  }
})
ConvertTo-Json -InputObject @($result) -Compress -Depth 3
"""

def pnp_inventory():
    if sys.platform!='win32':return [],'Windows only'
    try:
        cmd=['powershell.exe','-NoProfile','-NonInteractive','-Command',
             '[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; '+PNP_SCRIPT]
        out=subprocess.run(cmd,capture_output=True,timeout=12,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                           encoding='utf-8',errors='replace')
        if out.returncode:return [],'Windows PnP unavailable'
        data=json.loads(out.stdout.strip() or '[]')
        return data if isinstance(data,list) else [data],'Windows PnP cache'
    except Exception:return [],'Windows PnP unavailable'

def battery_match(device,records):
    """Match by Bluetooth address or container; exact unique name only as last resort."""
    found=[]
    for rec in records:
        if not isinstance(rec,dict):continue
        batt=battery_percent(rec.get('battery'))
        if batt is None:continue
        addr=address_from_id(rec.get('id',''))
        cid=str(rec.get('container') or '').strip('{}').casefold()
        if (device.address and addr==device.address) or (device.container and cid==device.container):
            found.append(batt)
    if found:return found[0] if len(set(found))==1 else None
    name=device.name.strip().casefold()
    matches=[rec for rec in records if isinstance(rec,dict) and str(rec.get('name') or '').strip().casefold()==name and battery_percent(rec.get('battery')) is not None]
    return battery_percent(matches[0]['battery']) if len(matches)==1 else None

class PeripheralBackend:
    """One worker owns WinRT. All scans are bounded and run away from Qt."""
    def __init__(self):
        self.initialized=False
        self.api=None
        self.problem=''
        self.gatt_cache={}
    def initialize(self):
        if self.initialized:return
        self.initialized=True
        if sys.platform!='win32':
            self.problem='Windows Bluetooth APIs not available on this platform';return
        try:
            import winrt.runtime as rt
            init=getattr(rt,'init_apartment',None)
            if init:
                try:init()
                except TypeError:init(getattr(getattr(rt,'ApartmentType',None),'MULTI_THREADED',1))
            from winrt.windows.devices.bluetooth import BluetoothDevice,BluetoothLEDevice,BluetoothConnectionStatus,BluetoothCacheMode
            from winrt.windows.devices.enumeration import DeviceInformation,DeviceInformationKind
            self.api=(BluetoothDevice,BluetoothLEDevice,BluetoothConnectionStatus,BluetoothCacheMode,DeviceInformation,DeviceInformationKind)
        except ImportError:self.problem='Install optional Windows Bluetooth packages'
        except Exception as exc:self.problem='Bluetooth API unavailable: '+str(exc)[:100]

    async def gatt_battery(self,identifier,LE,status,cache):
        """Read the standard cached Battery Service only on an already connected LE device.
        Do not pair or explicitly initiate connections. Failure returns None.
        """
        device=None;services=[];characteristics=[]
        try:
            from winrt.windows.storage.streams import DataReader
            device=await LE.from_id_async(identifier)
            if not device or device.connection_status!=status.CONNECTED:return None
            result=await device.get_gatt_services_for_uuid_async(uuid.UUID('0000180f-0000-1000-8000-00805f9b34fb'),cache.CACHED)
            services=list(result.services)
            for svc in services[:1]:
                response=await svc.get_characteristics_for_uuid_async(uuid.UUID('00002a19-0000-1000-8000-00805f9b34fb'),cache.CACHED)
                characteristics=list(response.characteristics)
                for ch in characteristics[:1]:
                    reading=await ch.read_value_async(cache.CACHED)
                    if reading is not None and int(reading.status)==0 and reading.value is not None:
                        reader=DataReader.from_buffer(reading.value)
                        try:
                            if reader.unconsumed_buffer_length:return battery_percent(reader.read_byte())
                        finally:
                            close=getattr(reader,'close',None)
                            if close:close()
        except Exception:pass
        finally:
            for obj in characteristics+services+([device] if device else []):
                try:
                    close=getattr(obj,'close',None)
                    if close:close()
                except Exception:pass
        return None

    async def enumerate(self,records):
        B,LE,status,cache,Info,Kind=self.api
        rows=[]
        failures=0
        props=['System.Devices.Aep.DeviceAddress','System.Devices.ContainerId','System.Devices.Aep.IsConnected','System.Devices.BatteryLife']
        for cls,transport in ((B,'Bluetooth'),(LE,'Bluetooth LE')):
            try:
                selector=cls.get_device_selector_from_connection_status(status.CONNECTED)
                try:
                    devices=await asyncio.wait_for(Info.find_all_async(selector,props,Kind.ASSOCIATION_ENDPOINT),5)
                except Exception:
                    devices=await asyncio.wait_for(Info.find_all_async(selector,['System.Devices.Aep.DeviceAddress'],Kind.ASSOCIATION_ENDPOINT),5)
                for info in list(devices)[:16]:
                    if not info.name:continue
                    name=str(info.name)
                    address=norm_address(prop(info,'System.Devices.Aep.DeviceAddress')) or address_from_id(info.id)
                    container=str(prop(info,'System.Devices.ContainerId') or '').strip('{}').casefold()
                    bat=battery_percent(prop(info,'System.Devices.BatteryLife'))
                    row=Device(name,device_kind(name),transport,True,bat,'Windows battery' if bat is not None else '',str(info.id),address,container)
                    if bat is None:
                        bat=battery_match(row,records)
                        if bat is not None:row=Device(name,row.kind,transport,True,bat,'Windows PnP battery',row.identity,address,container)
                    rows.append(row)
            except Exception:failures+=1
        # Merge classic/LE endpoints by actual Bluetooth address only; prefer known battery.
        unique={}
        for row in rows:
            key=row.address or row.container or row.identity
            if key not in unique or (unique[key].battery is None and row.battery is not None):unique[key]=row
            elif row.transport=='Bluetooth LE' and unique[key].battery is None:unique[key]=row
        result=list(unique.values())
        # Use standard Battery Service only as a fallback, at most three attempts per scan.
        attempts=0
        for index,row in enumerate(result):
            if row.battery is not None or row.transport!='Bluetooth LE':continue
            cached=self.gatt_cache.get(row.identity)
            now=time.monotonic()
            if cached and now-cached[0]<45:
                bat=cached[1]
            elif attempts<3:
                attempts+=1
                try:bat=await asyncio.wait_for(self.gatt_battery(row.identity,LE,status,cache),2.0)
                except Exception:bat=None
                self.gatt_cache[row.identity]=(now,bat)
            else:continue
            if bat is not None:result[index]=Device(row.name,row.kind,row.transport,True,bat,'BLE Battery Service',row.identity,row.address,row.container)
        self.gatt_cache={k:v for k,v in self.gatt_cache.items() if time.monotonic()-v[0]<120}
        return result,failures

    def poll(self):
        self.initialize()
        records,pnp_status=pnp_inventory()
        if self.api:
            try:
                rows,failures=asyncio.run(self.enumerate(records))
                if failures<2:
                    return Snapshot(tuple(sorted(rows,key=lambda d:(d.kind,d.name.casefold()))),
                                    'Windows connected endpoints'+(' · partial query' if failures else ''),failures==0)
                self.problem='Connected-endpoint query unavailable'
            except Exception as exc:self.problem='Bluetooth query unavailable: '+str(exc)[:80]
        # A cached battery on a present PnP entry is useful, but not a connection claim.
        rows=[]
        seen=set()
        for rec in records:
            if not isinstance(rec,dict):continue
            name=str(rec.get('name') or '').strip()
            bat=battery_percent(rec.get('battery'))
            addr=address_from_id(rec.get('id'))
            if not name or not addr or addr in seen or bat is None:continue
            seen.add(addr)
            rows.append(Device(name,device_kind(name),'Bluetooth cache',None,bat,'Windows PnP battery',str(rec.get('id','')),addr))
        return Snapshot(tuple(rows),self.problem+' · '+pnp_status,False)

def device_battery(snapshot,kind,sole_controller=False):
    # Do not attribute a cached or ambiguous peripheral reading to an input.
    matched=[d for d in snapshot.devices if d.kind==kind and d.connected is True]
    if len(matched)==1 and matched[0].battery is not None:return f'{matched[0].battery}%',matched[0].source
    if len(matched)>1:return 'Multiple','See Bluetooth device list'
    return 'Not reported','Windows/device did not expose an attributable percentage'

class NativePointer:
    def __init__(self):
        self.user=None
        self.previous=None
        self.settings_at=0
        self.speed=None
        self.acceleration=None
        if sys.platform=='win32':
            try:
                self.user=ctypes.WinDLL('user32.dll',winmode=0x800)
                self.user.GetAsyncKeyState.argtypes=[ctypes.c_int]
                self.user.GetAsyncKeyState.restype=ctypes.c_short
                self.user.SystemParametersInfoW.argtypes=[ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32]
                self.user.SystemParametersInfoW.restype=ctypes.c_int
            except Exception:self.user=None
    def read(self):
        now=time.monotonic()
        pos=QCursor.pos()
        px,py=pos.x(),pos.y()
        if self.previous:
            x,y,t=self.previous
            dt=max(.01,now-t)
            dx,dy=px-x,py-y
            rate=round(math.hypot(dx,dy)/dt)
        else:dx=dy=rate=0
        self.previous=(px,py,now)
        buttons=0
        if self.user:
            # Mouse activity is independent of optional keyboard feedback.
            for bit,vk in enumerate((0x01,0x02,0x04,0x05,0x06)):
                if self.user.GetAsyncKeyState(vk)&0x8000:buttons|=1<<bit
            if now>=self.settings_at:
                self.settings_at=now+3
                value=ctypes.c_int()
                mouse=(ctypes.c_int*3)()
                self.speed=value.value if self.user.SystemParametersInfoW(0x0070,0,ctypes.byref(value),0) else None
                self.acceleration=bool(mouse[2]) if self.user.SystemParametersInfoW(0x0003,0,ctypes.byref(mouse),0) else None
        return (dx,dy,min(rate,999999),buttons,self.speed,self.acceleration)

    def held_keyboard(self):
        # Only physical key labels, not Unicode/text translation, and only
        # while the explicitly enabled feedback panel remains visible.
        if not self.user:return ()
        keys = [(0x08,'Backspace'),(0x09,'Tab'),(0x0D,'Enter'),(0x1B,'Esc'),(0x20,'Space'),
                (0x21,'PgUp'),(0x22,'PgDn'),(0x23,'End'),(0x24,'Home'),(0x25,'←'),(0x26,'↑'),
                (0x27,'→'),(0x28,'↓'),(0x2D,'Ins'),(0x2E,'Del'),
                (0x10,'Shift'),(0x11,'Ctrl'),(0x12,'Alt'),(0x5B,'L Win'),(0x5C,'R Win')]
        keys += [(n,chr(n)) for n in range(0x30,0x3A)]
        keys += [(n,chr(n)) for n in range(0x41,0x5B)]
        keys += [(0x70+i,'F'+str(i+1)) for i in range(24)]
        keys += [(0x60+i,'Num '+str(i)) for i in range(10)]
        keys += [(0xBA,';'),(0xBB,'='),(0xBC,','),(0xBD,'-'),(0xBE,'.'),(0xBF,'/'),(0xC0,'~'),(0xDB,'['),(0xDC,'\\'),(0xDD,']'),(0xDE,"'")]
        return tuple(label for vk,label in keys if self.user.GetAsyncKeyState(vk)&0x8000)

class PeripheralMonitor(QObject):
    def __init__(self,parent,callback):
        super().__init__(parent)
        self.callback=callback
        self.snapshot=Snapshot()
        self.pointer=NativePointer()
        self.sample=(0,0,0,0,None,None)
        self.keys=()
        self.key_owner=None
        self.keyboard_enabled=False
        self.panels=weakref.WeakSet()
        self.key_pulse=''
        self.pulse_until=0
        self.wheel=0
        self.wheel_until=0
        self.backend=PeripheralBackend()
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='GinjaPeripherals')
        self.future=None
        self.next_scan=0
        self.stopped=False
        self.timer=QTimer(self);self.timer.setInterval(33);self.timer.timeout.connect(self.tick)
    def start(self):
        if not self.stopped:self.timer.start();self.tick()
    def refresh(self):self.next_scan=0
    def set_keyboard_enabled(self,enabled):
        self.keyboard_enabled=bool(enabled)
        self.keys=();self.key_pulse='';self.pulse_until=0
        self.callback(self)
    def set_keys(self,owner,keys,pulse=''):
        if not self.keyboard_enabled:return
        self.key_owner=owner;self.keys=tuple(keys)[:6]
        if pulse:self.key_pulse=pulse;self.pulse_until=time.monotonic()+1.20
        self.callback(self)
    def clear_keys(self,owner):
        if self.key_owner is owner:
            self.key_owner=None;self.keys=();self.key_pulse='';self.callback(self)
    def mark_wheel(self,direction):
        self.wheel=direction;self.wheel_until=time.monotonic()+.35;self.callback(self)
    def tick(self):
        if self.stopped:return
        changed=False;now=time.monotonic()
        sample=self.pointer.read()
        if sample!=self.sample:self.sample=sample;changed=True
        if self.keyboard_enabled:
            # Do not monitor in an invisible/background-only window.
            if not any(panel.isVisible() for panel in list(self.panels)):
                self.keyboard_enabled=False;self.keys=();self.key_pulse='';self.key_owner=None;changed=True
            elif self.pointer.user:
                held=self.pointer.held_keyboard()
                if held!=self.keys:
                    pressed=[key for key in held if key not in self.keys]
                    if pressed:self.key_pulse=pressed[-1];self.pulse_until=now+1.20
                    self.keys=held;changed=True
        if self.key_pulse and now>=self.pulse_until:self.key_pulse='';changed=True
        if self.wheel and now>=self.wheel_until:self.wheel=0;changed=True
        if self.future is not None and self.future.done():
            try:self.snapshot=self.future.result()
            except Exception as exc:self.snapshot=Snapshot((),f'Peripheral scan unavailable: {str(exc)[:90]}',False)
            self.future=None;self.next_scan=now+16;changed=True
        if self.future is None and now>=self.next_scan:self.future=self.pool.submit(self.backend.poll)
        if changed:self.callback(self)
    def shutdown(self):
        self.stopped=True;self.keyboard_enabled=False;self.keys=();self.key_pulse='';self.timer.stop();self.pool.shutdown(wait=False,cancel_futures=True)

def colored_label(text='',color=WHITE,size=12,bold=False):
    label=QLabel(text)
    label.setStyleSheet(f'color:{color};font-size:{size}px;font-weight:{700 if bold else 400};background:transparent;')
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
    return label

class InputLivePanel(QWidget):
    """Explicit session-only keyboard feedback. No key history or typed-text reconstruction."""
    def __init__(self,monitor=None):
        super().__init__()
        self.monitor=None
        self.held={}
        self.state=None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.setToolTip('Enable physical-key feedback while this panel is visible. Off by default; no typed text or key history is saved.')
        self.toggle=QPushButton('OFF',self)
        self.toggle.setCheckable(True)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setToolTip('Show physical key labels while this panel is visible. Turn off before entering private information.')
        self.toggle.setStyleSheet('QPushButton {background:#12232F;color:#A2B6C3;border:1px solid #405764;border-radius:3px;font-weight:700;font-size:10px;padding:0;} QPushButton:checked {background:#153A32;color:#6FF4B0;border-color:#38BE8D;}')
        self.toggle.clicked.connect(lambda checked:self.monitor.set_keyboard_enabled(checked) if self.monitor else None)
        self.set_monitor(monitor)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        scale=min(self.width()/440,self.height()/96)
        x=(self.width()-440*scale)/2;y=(self.height()-96*scale)/2
        self.toggle.setGeometry(round(x+188*scale),round(y+4*scale),max(25,round(53*scale)),max(13,round(17*scale)))

    def sizeHint(self):return QSize(440,96)
    def minimumSizeHint(self):return QSize(245,96)
    def set_monitor(self,monitor):
        if monitor is self.monitor:return
        if self.monitor:self.monitor.panels.discard(self)
        self.monitor=monitor
        if monitor:monitor.panels.add(self)
        self.toggle.setEnabled(monitor is not None)
    def set_state(self,monitor):
        dx,dy,rate,buttons,speed,accel=monitor.sample
        value=(dx,dy,rate,buttons,speed,accel,monitor.keys,monitor.key_pulse,monitor.wheel,monitor.keyboard_enabled)
        if self.toggle.isChecked()!=monitor.keyboard_enabled:self.toggle.setChecked(monitor.keyboard_enabled)
        caption='ON' if monitor.keyboard_enabled else 'OFF'
        if self.toggle.text()!=caption:self.toggle.setText(caption)
        if value!=self.state:self.state=value;self.update()
    def mousePressEvent(self,event):
        self.setFocus();self.update();super().mousePressEvent(event)
    def focusInEvent(self,event):self.update();super().focusInEvent(event)
    def focusOutEvent(self,event):
        self.held.clear()
        if self.monitor and not self.monitor.pointer.user:self.monitor.clear_keys(self)
        self.update();super().focusOutEvent(event)
    def keyPressEvent(self,event):
        if not self.monitor or not self.monitor.keyboard_enabled or self.monitor.pointer.user or not self.hasFocus():return
        if not event.isAutoRepeat():
            code=int(event.key())
            try:name=QKeySequence(code).toString() or 'Key'
            except Exception:name='Key'
            name=name[:12];self.held[code]=name
            self.monitor.set_keys(self,self.held.values(),name)
        event.accept()
    def keyReleaseEvent(self,event):
        if self.monitor and self.monitor.keyboard_enabled and not self.monitor.pointer.user and not event.isAutoRepeat():
            self.held.pop(int(event.key()),None);self.monitor.set_keys(self,self.held.values())
        event.accept()
    def wheelEvent(self,event):
        if self.hasFocus() and self.monitor and event.angleDelta().y():
            self.monitor.mark_wheel(1 if event.angleDelta().y()>0 else -1);event.accept()
        else:super().wheelEvent(event)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale=min(self.width()/440,self.height()/96)
        p.translate((self.width()-440*scale)/2,(self.height()-96*scale)/2);p.scale(scale,scale)
        dx,dy,rate,buttons,speed,accel,keys,pulse,wheel,enabled=self.state or (0,0,0,0,None,None,(),'',0,False)
        def text(rect,caption,color=WHITE,size=10,bold=False):
            f=QFont('Segoe UI');f.setPixelSize(size);f.setBold(bold);p.setFont(f);p.setPen(QColor(color))
            value=QFontMetrics(f).elidedText(str(caption),Qt.TextElideMode.ElideRight,max(1,round(rect.width()-3)))
            p.drawText(rect,Qt.AlignmentFlag.AlignCenter,value)
        def panel(rect,active=False):
            p.setBrush(QColor('#142B38' if active else BG));p.setPen(QPen(QColor(CYAN if active else '#40515D'),1))
            p.drawRoundedRect(rect,5,5)
        panel(QRectF(.5,.5,439,95),enabled)
        text(QRectF(8,4,178,16),'KEYBOARD  ·  LIVE FEEDBACK',CYAN,10,True)
        text(QRectF(254,4,179,16),'MOUSE  ·  LIVE',CYAN,10,True)
        visible=(list(keys)+([pulse] if pulse and pulse not in keys else [])) if enabled else []
        for i in range(5):
            rect=QRectF(10+i*47,24,43,27)
            active=i<len(visible)
            panel(rect,active)
            text(rect,visible[i] if active else '—',WHITE if active else MUTED,11,True)
        # Five discrete mouse buttons. Pointer motion is reported as screen pixels/s, not DPI.
        for i,name in enumerate(('L','R','M','4','5')):
            rect=QRectF(256+i*34,24,31,27);panel(rect,bool(buttons&(1<<i)))
            text(rect,name,WHITE if buttons&(1<<i) else MUTED,12,True)
        text(QRectF(10,60,235,22),f'{len(keys)} keys held  ·  {pulse or 'Ready'}' if enabled else 'Keyboard feedback off',GREEN if enabled else MUTED,11,True)
        text(QRectF(254,54,172,19),f'{rate:,} px/s' if rate else 'Idle · 0 px/s',GREEN if rate else MUTED,12,True)
        if wheel:text(QRectF(254,75,172,17),'Wheel ↑' if wheel>0 else 'Wheel ↓',CYAN,10)
        else:text(QRectF(254,75,172,17),f'Windows speed {speed}/20' if speed is not None else 'Speed not reported',MUTED,10)
        p.end()

class DeviceListPanel(QWidget):
    """A bounded display; card and popout show top rows, Suite shows all."""
    def __init__(self,limit=3):
        super().__init__();self.limit=limit;self.snapshot=Snapshot()
        self.setFixedHeight(31*(limit or 1)+40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    def sizeHint(self):return QSize(440,self.height())
    def minimumSizeHint(self):return QSize(245,self.height())
    def set_snapshot(self,snapshot):
        if snapshot==self.snapshot:return
        self.snapshot=snapshot
        if self.limit is None:self.setFixedHeight(max(55,31*max(1,len(snapshot.devices))+24))
        self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w=self.width();rows=self.snapshot.devices if self.limit is None else self.snapshot.devices[:self.limit]
        p.setPen(QPen(QColor('#355260'),1));p.setBrush(QColor(BG));p.drawRoundedRect(QRectF(.5,.5,w-1,self.height()-1),5,5)
        def draw(rect,s,color,size=10,bold=False,alignment=Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter):
            f=QFont('Segoe UI');f.setPixelSize(size);f.setBold(bold);p.setFont(f);p.setPen(QColor(color))
            p.drawText(rect,alignment,QFontMetrics(f).elidedText(str(s),Qt.TextElideMode.ElideRight,max(1,round(rect.width()))))
        caption='CONNECTED DEVICES' if self.snapshot.authoritative else ('CONNECTED ENDPOINTS  ·  PARTIAL SCAN' if any(d.connected is True for d in rows) else 'DEVICE INVENTORY  ·  CONNECTION UNVERIFIED')
        draw(QRectF(9,2,w-18,19),caption,CYAN,10,True)
        if not rows:
            draw(QRectF(9,25,w-18,24),'No connected endpoints' if self.snapshot.authoritative else self.snapshot.status,MUTED,11)
        for i,d in enumerate(rows):
            y=22+31*i
            p.setPen(QPen(QColor('#263D4A'),1));p.drawLine(QPointF(8,y+28),QPointF(w-8,y+28))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(GREEN if d.connected else MUTED));p.drawEllipse(QPointF(13,y+14),3,3)
            draw(QRectF(22,y,w-184,16),d.name,WHITE,11,True)
            draw(QRectF(22,y+15,w-184,12),d.kind+' · '+d.transport,MUTED,9)
            percent=d.battery
            if percent is None:draw(QRectF(w-150,y+1,140,25),'Battery not reported',MUTED,10,False,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
            else:
                rect=QRectF(w-111,y+9,58,10)
                p.setPen(QPen(QColor('#526774'),1));p.setBrush(QColor(OFF));p.drawRoundedRect(rect,2,2)
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(GREEN if percent>20 else ORANGE));p.drawRoundedRect(QRectF(rect.x()+1,rect.y()+1,max(0,(rect.width()-2)*percent/100),8),1,1)
                draw(QRectF(w-48,y,39,28),f'{percent}%',GREEN if percent>20 else ORANGE,11,True,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        if self.limit is not None and len(self.snapshot.devices)>self.limit:
            draw(QRectF(10,self.height()-16,w-20,13),f'+{len(self.snapshot.devices)-self.limit} more · open Devices',MUTED,9)
        p.end()

class PeripheralDiagnostics(QWidget):
    def __init__(self,monitor):
        super().__init__();self.monitor=monitor
        outer=QVBoxLayout(self);outer.setContentsMargins(5,5,5,5)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);outer.addWidget(scroll)
        body=QWidget();scroll.setWidget(body);root=QVBoxLayout(body);root.setContentsMargins(8,8,8,8);root.setSpacing(8)
        title=colored_label('PERIPHERALS  /  HARDWARE VISIBILITY',CYAN,15,True);root.addWidget(title)
        self.input=InputLivePanel(monitor);self.input.setFixedHeight(116);root.addWidget(self.input)
        self.status=colored_label('Reading Windows pointer settings…',MUTED,12);root.addWidget(self.status)
        self.battery=colored_label('Keyboard / mouse battery: waiting for Bluetooth inventory',WHITE,12);root.addWidget(self.battery)
        controls=QHBoxLayout()
        for caption,uri in [('Mouse Settings','ms-settings:mousetouchpad'),('Keyboard / Typing','ms-settings:typing'),('Bluetooth Settings','ms-settings:bluetooth')]:
            btn=QPushButton(caption);btn.clicked.connect(lambda _,u=uri:open_setting(u));controls.addWidget(btn)
        root.addLayout(controls)
        note=colored_label('Enable live feedback to view physical keys while a feedback panel is visible. Keyboard feedback starts off each session. Mouse movement is screen pixels per second, not sensor DPI.',MUTED,11);root.addWidget(note)
        row=QHBoxLayout();row.addWidget(colored_label('BLUETOOTH  /  DEVICE INVENTORY',CYAN,14,True),1)
        refresh=QPushButton('Refresh Devices');refresh.clicked.connect(monitor.refresh);row.addWidget(refresh);root.addLayout(row)
        self.inventory=DeviceListPanel(None);root.addWidget(self.inventory)
        self.api_status=colored_label('',MUTED,11);root.addWidget(self.api_status)
        root.addStretch(1)
        self.refresh(monitor)
    def refresh(self,monitor):
        self.input.set_state(monitor);self.inventory.set_snapshot(monitor.snapshot)
        _,_,rate,_,speed,accel=monitor.sample
        k,ks=device_battery(monitor.snapshot,'Keyboard');m,ms=device_battery(monitor.snapshot,'Mouse')
        value=f'Windows pointer speed: {str(speed)+"/20" if speed is not None else "Not reported"}   ·   Enhance pointer precision: {"On" if accel else "Off" if accel is not None else "Not reported"}'
        if self.status.text()!=value:self.status.setText(value)
        value=f'Keyboard battery: {k}  ·  Mouse battery: {m}'
        if self.battery.text()!=value:self.battery.setText(value)
        self.battery.setToolTip(ks+' · '+ms)
        message=monitor.snapshot.status
        if self.api_status.text()!=message:self.api_status.setText(message)
