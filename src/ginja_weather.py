"""Optional weather forecast. Explicit city selection; Open-Meteo HTTPS API.
No GPS, Windows widget scraping, or third-party location detection.
"""
import json, time, math
from dataclasses import dataclass
from datetime import date,datetime
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from concurrent.futures import ThreadPoolExecutor
from PyQt6.QtCore import QObject,QTimer,QRectF,QPointF,Qt,QUrl,pyqtSignal,QSize
from PyQt6.QtGui import QPainter,QColor,QPen,QFont,QFontMetrics,QDesktopServices,QBrush,QPainterPath
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QComboBox,QFrame,QSizePolicy

BLUE='#4BCFFF'; WHITE='#E5F3FB'; MUTED='#9AB2C0'; GOLD='#FFC16C'; GREEN='#59E49D'; BORDER='#365767'
API='https://api.open-meteo.com/v1/forecast'
GEO='https://geocoding-api.open-meteo.com/v1/search'

@dataclass(frozen=True)
class Location:
    name:str
    latitude:float
    longitude:float
@dataclass(frozen=True)
class Day:
    day:str
    code:int
    high:float|None
    low:float|None
    chance:int|None
@dataclass(frozen=True)
class Forecast:
    place:str
    temperature:float|None
    feels:float|None
    humidity:int|None
    wind:float|None
    code:int
    days:tuple
    updated:str

def api_json(url,params):
    req=Request(url+'?'+urlencode(params),headers={'User-Agent':'GinjaWeather/1.0 (non-commercial dashboard)'})
    with urlopen(req,timeout=9) as f:
        payload=f.read(1_000_001)
    if len(payload)>1_000_000:raise ValueError('Weather response too large')
    result=json.loads(payload)
    if not isinstance(result,dict) or result.get('error'):raise ValueError('Weather service returned an error')
    return result

def find_locations(city):
    result=api_json(GEO,{'name':city,'count':8,'language':'en','format':'json'})
    locations=[]
    for item in result.get('results',[])[:8]:
        try:
            lat=float(item['latitude']);lon=float(item['longitude'])
            if not math.isfinite(lat) or not math.isfinite(lon) or not (-90<=lat<=90 and -180<=lon<=180):continue
            name=', '.join(dict.fromkeys(str(item.get(k) or '').strip() for k in ('name','admin1','country') if item.get(k)))
            locations.append(Location(name[:120],lat,lon))
        except (KeyError,ValueError,TypeError):pass
    return locations

def number(value,integer=False):
    try:
        n=float(value)
        if math.isfinite(n):return round(n) if integer else n
    except (ValueError,TypeError):pass
    return None

def fetch_forecast(location):
    result=api_json(API,{'latitude':round(location.latitude,3),'longitude':round(location.longitude,3),
        'current':'temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m',
        'daily':'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max',
        'temperature_unit':'fahrenheit','wind_speed_unit':'mph','timezone':'auto','forecast_days':7})
    cur=result.get('current') or {}; daily=result.get('daily') or {}; days=[]
    def item(key,i):
        values=daily.get(key) or []
        return values[i] if i<len(values) else None
    for i,day in enumerate((daily.get('time') or [])[:7]):
        try:
            date.fromisoformat(day)
            code=number(item('weather_code',i),True)
            days.append(Day(day,code if code is not None else -1,number(item('temperature_2m_max',i)),number(item('temperature_2m_min',i)),number(item('precipitation_probability_max',i),True)))
        except (ValueError,TypeError):continue
    temp=number(cur.get('temperature_2m'));code=number(cur.get('weather_code'),True)
    if temp is None or not days:raise ValueError('Forecast did not contain current temperature and daily forecast')
    # Timestamp is retrieval time on the computer, not an inferred observation time.
    return Forecast(location.name,temp,number(cur.get('apparent_temperature')),number(cur.get('relative_humidity_2m'),True),number(cur.get('wind_speed_10m')),code if code is not None else -1,tuple(days),datetime.now().strftime('%I:%M %p').lstrip('0'))

def condition(code):
    if code==0:return 'Clear'
    if code in (1,2):return 'Partly cloudy'
    if code==3:return 'Overcast'
    if code in (45,48):return 'Fog'
    if code in (51,53,55,56,57):return 'Drizzle'
    if code in (61,63,65,66,67,80,81,82):return 'Rain'
    if code in (71,73,75,77,85,86):return 'Snow'
    if code in (95,96,99):return 'Thunderstorm'
    return 'Not reported'

class WeatherMonitor(QObject):
    changed=pyqtSignal()
    locations_ready=pyqtSignal(object)
    def __init__(self,settings,parent=None,forecast_reader=fetch_forecast,location_reader=find_locations):
        super().__init__(parent);self.settings=settings;self.forecast_reader=forecast_reader;self.location_reader=location_reader
        self.location=None;self.forecast=None;self.status='Set location to load weather';self.search_status='Search for a city';self.locations=[]
        self.pool=ThreadPoolExecutor(1,thread_name_prefix='GinjaWeather');self.job=None;self.search_job=None
        self.next_update=0;self.generation=0;self.requested=False;self.stopped=False
        self.timer=QTimer(self);self.timer.setInterval(350);self.timer.timeout.connect(self.tick)
        try:
            saved=json.loads(str(settings.value('weather/location','{}')))
            loc=Location(str(saved['name'])[:120],float(saved['latitude']),float(saved['longitude']))
            if math.isfinite(loc.latitude) and math.isfinite(loc.longitude) and -90<=loc.latitude<=90 and -180<=loc.longitude<=180:self.location=loc
        except (ValueError,TypeError,KeyError):pass
    def start(self):
        if not self.stopped:self.timer.start();self.activate()
    def search(self,city):
        city=city.strip()[:100]
        if not city or self.search_job is not None:return
        self.search_status='Searching…';self.locations=[]
        self.search_job=self.pool.submit(self.location_reader,city);self.changed.emit()
    def set_location(self,location):
        if location is None:return
        self.location=location;self.generation+=1;self.forecast=None
        self.settings.setValue('weather/location',json.dumps({'name':location.name,'latitude':location.latitude,'longitude':location.longitude}))
        self.status='Loading forecast…';self.requested=True;self.next_update=0;self.changed.emit();self.tick()
    def refresh(self):
        if self.location:
            self.requested=True;self.next_update=0
            if self.job is None:self.status='Refreshing…';self.changed.emit();self.tick()
    def activate(self):
        if self.location and not self.requested:self.refresh()
    def tick(self):
        if self.stopped:return
        now=time.monotonic()
        if self.search_job is not None and self.search_job.done():
            try:
                self.locations=self.search_job.result();self.search_status='Choose a matching city' if self.locations else 'No matching city'
            except Exception as exc:self.locations=[];self.search_status='Location search unavailable: '+str(exc)[:100]
            self.search_job=None;self.locations_ready.emit(self.locations);self.changed.emit()
        if self.job is not None and self.job.done():
            generation=self.job_generation
            try:
                f=self.job.result()
                if generation==self.generation:self.forecast=f;self.status='Updated '+f.updated;self.next_update=now+1800
            except Exception as exc:
                if generation==self.generation:self.status=('Stale forecast · ' if self.forecast else '')+'Forecast unavailable: '+str(exc)[:95];self.next_update=now+120
            self.job=None;self.changed.emit()
        if self.requested and self.location and self.job is None and now>=self.next_update:
            self.job_generation=self.generation;self.job=self.pool.submit(self.forecast_reader,self.location)
    def shutdown(self):
        self.stopped=True;self.timer.stop();self.pool.shutdown(wait=False,cancel_futures=True)

def paint_icon(p,code,x,y,size):
    s=size/30;p.save();p.translate(x,y);p.scale(s,s)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cond=condition(code)
    if cond in ('Clear','Partly cloudy'):
        p.setPen(QPen(QColor(GOLD),1.6));p.setBrush(QColor('#F8B84E'))
        p.drawEllipse(QRectF(9,7,12,12))
        for a in range(0,360,45):
            r=math.radians(a)
            from PyQt6.QtCore import QPointF
            p.drawLine(QPointF(15+8.5*math.cos(r),13+8.5*math.sin(r)),QPointF(15+11.5*math.cos(r),13+11.5*math.sin(r)))
    if cond not in ('Clear','Not reported'):
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#9FBFCF'))
        p.drawEllipse(QRectF(3,12,12,11));p.drawEllipse(QRectF(10,8,12,15));p.drawEllipse(QRectF(18,13,10,10));p.drawRoundedRect(QRectF(5,17,22,7),3,3)
        if cond in ('Rain','Drizzle','Thunderstorm'):
            p.setPen(QPen(QColor(BLUE),1.3))
            from PyQt6.QtCore import QPointF
            for a in (9,15,21):p.drawLine(QPointF(a,25),QPointF(a-2,29))
        elif cond=='Snow':
            p.setBrush(QColor(WHITE))
            for a in (7,14,21):p.drawEllipse(QRectF(a,26,3,3))
        elif cond=='Fog':
            p.setPen(QPen(QColor(MUTED),1.2))
            from PyQt6.QtCore import QPointF
            p.drawLine(QPointF(4,27),QPointF(26,27))
    if cond=='Not reported':
        p.setPen(QColor(MUTED));p.drawText(QRectF(0,0,30,30),Qt.AlignmentFlag.AlignCenter,'—')
    p.restore()

def paint_forecast(p,monitor):
    """Logical canvas 474×180; same renderer in the weather tab and popout."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    def text(rect,s,px,color=WHITE,bold=False,align=Qt.AlignmentFlag.AlignCenter):
        font=QFont('Segoe UI');font.setPixelSize(px);font.setBold(bold);p.setFont(font);p.setPen(QColor(color))
        s=QFontMetrics(font).elidedText(str(s),Qt.TextElideMode.ElideRight,max(1,int(rect.width())))
        p.drawText(rect,align|Qt.AlignmentFlag.AlignVCenter,s)
    def temp(value):return '—' if value is None else f'{round(value)}°'
    f=monitor.forecast
    p.setPen(QPen(QColor(BORDER),1));p.setBrush(QColor('#0C1923'));p.drawRoundedRect(QRectF(1,1,472,178),6,6)
    if not f:
        text(QRectF(12,8,450,25),'WEATHER  /  7-DAY FORECAST',15,BLUE,True)
        text(QRectF(12,45,450,38),monitor.status,13,WHITE)
        text(QRectF(12,96,450,27),'Choose a city in Technology Suite → Weather',11,MUTED)
        text(QRectF(12,140,450,25),'Source: Open-Meteo  ·  location selection required',10,MUTED)
        return
    text(QRectF(12,5,315,19),f.place.upper(),12,BLUE,True,Qt.AlignmentFlag.AlignLeft)
    text(QRectF(327,5,135,19),condition(f.code),11,WHITE,True,Qt.AlignmentFlag.AlignRight)
    paint_icon(p,f.code,14,27,41)
    text(QRectF(63,24,111,43),temp(f.temperature)+'F',32,WHITE,True,Qt.AlignmentFlag.AlignLeft)
    text(QRectF(185,28,270,19),f'Feels {temp(f.feels)}  ·  Humidity {str(f.humidity)+"%" if f.humidity is not None else "—"}',11,MUTED,False,Qt.AlignmentFlag.AlignRight)
    text(QRectF(185,47,270,18),f'Wind {str(round(f.wind))+" mph" if f.wind is not None else "—"}',11,MUTED,False,Qt.AlignmentFlag.AlignRight)
    for i,d in enumerate(f.days[:7]):
        x=9+i*65.2
        p.setPen(QPen(QColor('#344C5A'),1));p.setBrush(QColor('#142C37' if i==0 else '#101F2A'));p.drawRoundedRect(QRectF(x,74,61,79),4,4)
        text(QRectF(x,77,61,15),'TODAY' if i==0 else date.fromisoformat(d.day).strftime('%a').upper(),10,BLUE,True)
        paint_icon(p,d.code,x+19,94,23)
        text(QRectF(x,117,61,17),temp(d.high)+' / '+temp(d.low),12,WHITE,True)
        text(QRectF(x,135,61,13),str(d.chance)+'% precip' if d.chance is not None else '—',9,MUTED)
    text(QRectF(10,157,454,17),'Open-Meteo  ·  '+monitor.status,10,MUTED,False,Qt.AlignmentFlag.AlignLeft)

class WeatherStatusChip(QPushButton):
    """Compact current-conditions readout; click for forecast, right-click to set city."""
    def __init__(self,monitor,configure):
        super().__init__()
        self.monitor=monitor
        self.configure=configure
        self.setCheckable(True)
        self.setFixedSize(79,27)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet('QPushButton {background:transparent;border:none;padding:0;}')
        self._caption=''
        self._code=-1
        self._state='unset'
        self.refresh(False)

    def refresh(self,active):
        forecast=self.monitor.forecast
        status=self.monitor.status
        if forecast and forecast.temperature is not None:
            caption=f'{round(forecast.temperature)}°F'
            code=forecast.code
            state='stale' if status.startswith('Stale forecast') else 'live'
        elif not self.monitor.location:
            caption,code,state='Set',-1,'unset'
        elif 'unavailable' in status.lower():
            caption,code,state='—°F',-1,'unavailable'
        else:
            caption,code,state='—°F',-1,'loading'
        fields=(caption,code,state)
        if fields!=(self._caption,self._code,self._state):
            self._caption,self._code,self._state=fields
            self.setText(caption)
            self.update()
        if self.isChecked()!=active:
            self.setChecked(active)
            self.update()
        description=(f'{forecast.place} · {condition(code)} · {caption}' if forecast else
                     self.monitor.location.name if self.monitor.location else 'Choose a weather location')
        self.setAccessibleName('Weather '+caption+' — '+('close forecast' if active else 'open forecast'))
        self.setToolTip(description+' · '+status+'\nClick: forecast | Right-click: weather setup')

    def contextMenuEvent(self,event):
        self.configure()
        event.accept()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active=self.isChecked()
        if active or self.underMouse() or self.hasFocus():
            p.setPen(QPen(QColor('#3D728C' if active or self.hasFocus() else '#2D4B5E'),1))
            p.setBrush(QColor('#112D3C' if active else '#12212B'))
            p.drawRoundedRect(QRectF(.5,1,self.width()-1,self.height()-2),5,5)
        if self._code>=0:
            paint_icon(p,self._code,2,2,23)
        else:
            # Neutral outline identifies the weather feature without inventing conditions.
            path=QPainterPath(QPointF(5,19))
            path.cubicTo(1,14,6,9,10,12)
            path.cubicTo(11,5,21,5,22,13)
            path.cubicTo(29,13,28,20,23,20)
            path.lineTo(9,20);path.cubicTo(7,20,6,20,5,19)
            p.setPen(QPen(QColor(MUTED),1.25));p.setBrush(Qt.BrushStyle.NoBrush);p.drawPath(path)
        font=QFont('Segoe UI');font.setPixelSize(13);font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(WHITE if self._state=='live' else GOLD if self._state=='stale' else MUTED))
        p.drawText(QRectF(26,1,42,25),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,self._caption)
        p.setPen(QPen(QColor(BLUE if active or self.underMouse() else '#8AB0C4'),1.25))
        if active:
            p.drawLine(QPointF(70,10),QPointF(76,16));p.drawLine(QPointF(76,10),QPointF(70,16))
        else:
            p.drawLine(QPointF(70,16),QPointF(76,10))
            p.drawLine(QPointF(71.5,10),QPointF(76,10));p.drawLine(QPointF(76,10),QPointF(76,14.5))
        if self._state=='stale':
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(GOLD));p.drawEllipse(QRectF(22,20,4,4))

class ForecastCanvas(QWidget):
    def __init__(self,monitor):
        super().__init__();self.monitor=monitor;self.setMinimumHeight(180);self.setMaximumHeight(260);self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred);monitor.changed.connect(self.update)
    def sizeHint(self):return QSize(474,180)
    def paintEvent(self,event):
        p=QPainter(self);scale=min(self.width()/474,self.height()/180)
        p.translate((self.width()-474*scale)/2,(self.height()-180*scale)/2);p.scale(scale,scale);paint_forecast(p,self.monitor)

class WeatherPage(QWidget):
    def __init__(self,monitor,open_popout):
        super().__init__();self.monitor=monitor
        root=QVBoxLayout(self);root.setContentsMargins(12,12,12,12);root.setSpacing(9)
        title=QLabel('WEATHER  /  LOCATION & FORECAST');title.setStyleSheet('color:#49CFFF;font-size:15px;font-weight:700;');root.addWidget(title)
        row=QHBoxLayout();self.city=QLineEdit();self.city.setPlaceholderText('Enter city, e.g. Hartford');self.city.setMaxLength(100);row.addWidget(self.city,1)
        self.search=QPushButton('Search');row.addWidget(self.search);root.addLayout(row)
        self.search.clicked.connect(lambda:monitor.search(self.city.text()));self.city.returnPressed.connect(lambda:monitor.search(self.city.text()))
        row=QHBoxLayout();self.matches=QComboBox();row.addWidget(self.matches,1);self.use=QPushButton('Use Location');self.use.setEnabled(False);row.addWidget(self.use);root.addLayout(row)
        self.use.clicked.connect(lambda:monitor.set_location(self.matches.currentData()))
        self.status=QLabel('');self.status.setWordWrap(True);self.status.setStyleSheet('color:#9AB2C0;font-size:11px;');root.addWidget(self.status)
        row=QHBoxLayout()
        for label,action in [('Refresh Forecast',monitor.refresh),('Weather Popout',open_popout),('MSN Weather ↗',lambda:QDesktopServices.openUrl(QUrl('https://www.msn.com/en-us/weather/forecast')))]:
            button=QPushButton(label);button.clicked.connect(action);row.addWidget(button)
        root.addLayout(row)
        self.preview=ForecastCanvas(monitor);root.addWidget(self.preview)
        note=QLabel('Forecasts use Open-Meteo for the selected city. Windows Widgets does not provide a supported public feed for direct synchronization. Select the same city as MSN Weather if desired. Temperature is °F, speed is mph.');note.setWordWrap(True);note.setStyleSheet('color:#9AB2C0;font-size:11px;');root.addWidget(note)
        root.addStretch(1)
        monitor.changed.connect(self.refresh);monitor.locations_ready.connect(self.update_locations);self.refresh()
    def update_locations(self,locations):
        self.matches.clear()
        for loc in locations:self.matches.addItem(loc.name,loc)
        self.use.setEnabled(bool(locations))
    def refresh(self):
        loc=self.monitor.location.name if self.monitor.location else 'No city selected'
        self.status.setText(loc+' · '+self.monitor.search_status+' · '+self.monitor.status)
        self.search.setEnabled(self.monitor.search_job is None)
