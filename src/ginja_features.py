"""Process, gaming, network, profiles, sessions and optional Discord integrations."""
import asyncio
import importlib.util
import json
import os
import re
import shutil
import struct
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PyQt6.QtCore import QTimer,QProcess,QDateTime,Qt,QUrl
from PyQt6.QtGui import QPixmap,QPainter,QColor,QPainterPath,QDesktopServices
from PyQt6.QtNetwork import QNetworkAccessManager,QNetworkRequest,QNetworkReply
from PyQt6.QtWidgets import (QWidget,QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QTabWidget,QTableWidget,QTableWidgetItem,QHeaderView,QLineEdit,QComboBox,QCheckBox,QLabel,QFileDialog,QMessageBox)
from ginja_core import FrameTracker,ProcessSampler,session_summary


def value_text(value,suffix='',decimals=1):
    return '—' if value is None else f'{value:.{decimals}f}{suffix}'


def saved_dict(settings,key):
    try:
        value=json.loads(settings.value(key,'{}') or '{}')
        return value if isinstance(value,dict) else {}
    except (ValueError,TypeError):
        return {}


def identity_presence(client_id):
    from pypresence import Presence
    from pypresence.utils import get_ipc_path
    class ProfilePresence(Presence):
        async def handshake(self):
            path=get_ipc_path(self.pipe)
            if not path:
                raise RuntimeError('Desktop Discord Is Not Running')
            await self.create_reader_writer(path)
            self.send_data(0,{'v':1,'client_id':self.client_id})
            header=await asyncio.wait_for(self.sock_reader.readexactly(8),5)
            op,length=struct.unpack('<II',header)
            if op!=1 or not 0<length<=1024*1024:
                raise RuntimeError('Discord Handshake Rejected')
            data=json.loads(await asyncio.wait_for(self.sock_reader.readexactly(length),5))
            if data.get('evt')!='READY':
                raise RuntimeError(data.get('message','Discord Application ID Rejected'))
            self.ready_user=dict(data.get('data',{}).get('user') or {})
    return ProfilePresence(client_id,connection_timeout=5,response_timeout=5)


class DiscordWorker:
    """All IPC calls stay on one worker thread, never in Qt's event loop."""
    def __init__(self):
        self.client=None
        self.client_id=None
        self.user={}
        self.sharing=False

    def update(self,enabled,client_id,profile,monitor=False):
        try:
            if self.client and (not (enabled or monitor) or self.client_id!=client_id):
                if self.sharing:self.client.clear()
                self.client.close()
                self.client=None
                self.user={}
                self.sharing=False
            if not (enabled or monitor):
                return 'Disabled'
            if not client_id.isdigit():
                return 'Enter A Discord Application ID'
            if not self.client:
                asyncio.set_event_loop(asyncio.new_event_loop())
                self.client=identity_presence(client_id)
                self.client.connect()
                self.client_id=client_id
                self.user=dict(getattr(self.client,'ready_user',{}) or {})
            if not enabled:
                if self.sharing:self.client.clear()
                self.sharing=False
                return 'Profile Connected · Sharing Off'
            # Share only this user-selected mode; never hardware names or metrics.
            self.client.update(details='Ginja Rig Monitor',state=profile+' Session')
            self.sharing=True
            return 'Connected · '+profile
        except ImportError:
            return 'Install Optional pypresence Package'
        except Exception as error:
            if self.client:
                try:
                    self.client.close()
                except Exception:
                    pass
            self.client=None
            self.user={}
            self.sharing=False
            return 'Unavailable · '+str(error)[:120]


class FeatureSuite(QDialog):
    def __init__(self,g):
        super().__init__(g['window'],Qt.WindowType.Window)
        self.g=g
        self.setWindowTitle('Ginja — Technology Suite')
        self.resize(880,570)
        self.config=saved_dict(g['settings'],'suite/config')
        self.config.setdefault('profile','Studio')
        self.config.setdefault('watch','ableton,obs,discord')
        self.sampler=ProcessSampler()
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='GinjaMonitor')
        self.discord_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='GinjaDiscord')
        self.discord_worker=DiscordWorker()
        self.future=None
        self.discord_future=None
        self.last_discord=0
        self.discord_running=False
        self.discord_user_data={}
        self.avatar_key=None
        self.avatar_reply=None
        self.avatar_manager=QNetworkAccessManager(self)
        self.rows=[]
        self.network={'down':None,'up':None}
        self.ping_ms=None
        self.frames=FrameTracker()
        self.frame_metrics=self.frames.metrics()
        self.frame_history=deque(maxlen=120)
        self.session=None
        self.session_files=[]
        self.session_root=Path(g['journal'].path).parent/'sessions'
        self.layout_main=QVBoxLayout(self)
        self.tabs=QTabWidget()
        self.layout_main.addWidget(self.tabs)
        self.build_process_page()
        self.build_gaming_page()
        self.build_profiles_page()
        self.build_sessions_page()
        self.build_network_page()
        self.build_discord_page()
        self.fps_process=QProcess(self)
        self.fps_process.readyReadStandardOutput.connect(self.read_frames)
        self.fps_process.readyReadStandardError.connect(self.read_fps_error)
        self.fps_process.errorOccurred.connect(lambda *args:self.fps_status.setText('Capture Error · '+self.fps_process.errorString()))
        self.fps_process.finished.connect(self.fps_finished)
        self.capture_name=None
        self.fps_cleanup=QProcess(self)
        self.ping_process=QProcess(self)
        self.ping_process.finished.connect(self.ping_finished)
        self.ping_process.errorOccurred.connect(lambda *args:self.ping_status.setText('Ping Unavailable'))
        self.ping_timeout=QTimer(self)
        self.ping_timeout.setSingleShot(True)
        self.ping_timeout.timeout.connect(self.ping_process.kill)
        self.last_ping=0
        self.last_bar_width=480
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()

    def button(self,text,callback):
        button=self.g['TacticalButton'](text)
        button.clicked.connect(callback)
        return button

    def page(self,title):
        page=QWidget()
        layout=QVBoxLayout(page)
        self.tabs.addTab(page,title)
        return layout

    def note(self,layout,text):
        label=self.g['make_label'](text,11,self.g['MUTED'])
        layout.addWidget(label)

    def build_process_page(self):
        layout=self.page('Process Monitor')
        controls=QHBoxLayout()
        self.process_search=QLineEdit()
        self.process_search.setPlaceholderText('Filter By Application Name…')
        self.watched=QCheckBox('Watched Apps Only')
        self.watch_names=QLineEdit(self.config['watch'])
        self.watch_names.setPlaceholderText('Watched Names, Comma Separated')
        self.sort=QComboBox()
        self.sort.addItems(['CPU Usage','RAM Usage','Disk Activity','Name'])
        for widget in (self.process_search,self.watched,self.sort):
            controls.addWidget(widget)
        layout.addLayout(controls)
        layout.addWidget(self.watch_names)
        self.table=QTableWidget(0,7)
        self.table.setHorizontalHeaderLabels(['Application','PID','CPU %','RAM MB','Disk MB/s','Uptime','Threads'])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        self.detail=QLabel('Select An Application To Inspect Or Capture Its FPS.')
        layout.addWidget(self.detail)
        self.table.itemSelectionChanged.connect(self.selected_process)
        layout.addWidget(self.button('Use Selected App For FPS',self.use_selected_game))
        self.note(layout,'CPU is normalized across logical processors. Disk activity is per-process read + write throughput. Warm-up or protected readings show —. Monitoring is read-only.')
        for widget,signal in ((self.process_search,'textChanged'),(self.watch_names,'textChanged'),(self.watched,'toggled'),(self.sort,'currentIndexChanged')):
            getattr(widget,signal).connect(lambda *args:self.refresh_processes())

    def selected_pid(self):
        row=self.table.currentRow()
        item=self.table.item(row,1)
        return int(item.text()) if item else None

    def selected_process(self):
        pid=self.selected_pid()
        row=next((row for row in self.rows if row['pid']==pid),None)
        if row:
            self.detail.setText(f"{row['name']} · PID {pid} · {value_text(row['cpu'],'%')} CPU · {row['memory']:.1f} MB RAM · {row['threads']} Threads")
        else:
            self.detail.setText('Select An Application To Inspect Or Capture Its FPS.')

    def refresh_processes(self):
        if not self.isVisible() and self.rows:
            return
        selected=self.selected_pid()
        query=self.process_search.text().lower()
        names=[name.strip().lower() for name in self.watch_names.text().split(',') if name.strip()]
        rows=[row for row in self.rows if query in row['name'].lower() and (not self.watched.isChecked() or any(name in row['name'].lower() for name in names))]
        key=('cpu','memory','io','name')[self.sort.currentIndex()]
        rows.sort(key=lambda row:row[key] if row[key] is not None else -1,reverse=key!='name')
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setCurrentCell(-1,-1)
        self.table.setRowCount(len(rows))
        for index,row in enumerate(rows):
            seconds=int(row['uptime'])
            values=(row['name'],str(row['pid']),value_text(row['cpu']),value_text(row['memory']),value_text(row['io'],decimals=2),f'{seconds//3600}:{seconds//60%60:02}:{seconds%60:02}',str(row['threads']))
            for column,value in enumerate(values):
                self.table.setItem(index,column,QTableWidgetItem(value))
            if row['pid']==selected:
                self.table.selectRow(index)
        self.table.blockSignals(False)
        self.selected_process()

    def build_gaming_page(self):
        layout=self.page('Gaming Performance')
        form=QFormLayout()
        self.presentmon=QLineEdit(self.config.get('presentmon',''))
        browse=self.button('Browse',self.browse_presentmon)
        pathrow=QHBoxLayout();pathrow.addWidget(self.presentmon);pathrow.addWidget(browse)
        form.addRow('PresentMon Console Executable',pathrow)
        self.game=QComboBox()
        form.addRow('Game / Graphics Application',self.game)
        layout.addLayout(form)
        controls=QHBoxLayout()
        controls.addWidget(self.button('Refresh Apps',self.refresh_games))
        controls.addWidget(self.button('Start FPS Capture',self.start_fps))
        controls.addWidget(self.button('Stop Capture',self.stop_fps))
        layout.addLayout(controls)
        self.fps_readout=self.g['make_label']('FPS —   1% Low —   Frame Time —',20,self.g['GREEN'],True)
        layout.addWidget(self.fps_readout)
        self.fps_status=QLabel('Choose A Running Game And The Optional PresentMon Console Executable.')
        self.fps_status.setWordWrap(True)
        layout.addWidget(self.fps_status)
        self.fps_chart=FramePlot(self)
        layout.addWidget(self.fps_chart,1)
        self.note(layout,'Displayed FPS and frame times come from PresentMon 2.x, using the busiest recent swap chain. The rolling window is 5 seconds; 1% low requires 100 frames. No frames means no FPS reading. Exclusive fullscreen may cover desktop overlays.')

    def refresh_games(self):
        pid=self.game.currentData()
        self.game.clear()
        for row in sorted(self.rows,key=lambda row:row['name'].lower()):
            self.game.addItem(f"{row['name']} · {row['pid']}",row['pid'])
        index=self.game.findData(pid)
        if index>=0:self.game.setCurrentIndex(index)

    def use_selected_game(self):
        pid=self.selected_pid()
        if pid is None:
            self.detail.setText('Select A Process First.')
            return
        self.refresh_games()
        self.game.setCurrentIndex(self.game.findData(pid))
        self.tabs.setCurrentIndex(1)

    def browse_presentmon(self):
        path,_=QFileDialog.getOpenFileName(self,'Select PresentMon Console Executable','','Executables (*.exe)')
        if path:self.presentmon.setText(path)

    def start_fps(self):
        path=self.presentmon.text().strip()
        pid=self.game.currentData()
        if not os.path.isfile(path) or pid is None:
            self.fps_status.setText('Select An Existing PresentMon Console Executable And A Running App.')
            return
        if self.fps_process.state()!=QProcess.ProcessState.NotRunning:
            self.fps_status.setText('Stop The Current Capture Before Starting Another.')
            return
        self.frames=FrameTracker()
        self.frame_history.clear()
        self.config['presentmon']=path
        self.save_config()
        self.capture_name='Ginja-'+uuid.uuid4().hex[:8]
        self.fps_process.start(path,['--process_id',str(pid),'--output_stdout','--no_console_stats','--v2_metrics','--session_name',self.capture_name,'--terminate_on_proc_exit'])
        self.fps_status.setText('Waiting For Displayed Frames · '+self.game.currentText())
        self.g['journal'].record('Info','Gaming','FPS capture requested for '+self.game.currentText())

    def read_frames(self):
        self.frames.feed(bytes(self.fps_process.readAllStandardOutput()).decode(errors='replace'))

    def read_fps_error(self):
        detail=bytes(self.fps_process.readAllStandardError()).decode(errors='replace').strip()
        if detail:
            self.fps_status.setText(detail[:400])
            self.g['journal'].transition('PresentMon',detail,'Warning')

    def fps_finished(self,code,*args):
        self.read_frames()
        self.frames=FrameTracker()
        self.fps_status.setText('Capture Stopped' if code==0 else 'Capture Ended · Check Executable Version / ETW Access In Event Monitor')
        self.g['journal'].record('Info' if code==0 else 'Warning','Gaming','FPS capture ended · exit '+str(code))

    def stop_fps(self):
        if self.fps_process.state()!=QProcess.ProcessState.NotRunning:
            # Terminate only our uniquely named trace session, never another tool's capture.
            if self.capture_name:
                self.fps_cleanup.start(self.presentmon.text().strip(),['--session_name',self.capture_name,'--terminate_existing_session'])
                self.fps_cleanup.waitForFinished(750)
                if self.fps_cleanup.state()!=QProcess.ProcessState.NotRunning:self.fps_cleanup.kill()
            self.fps_process.kill()
        self.frames=FrameTracker()

    def build_profiles_page(self):
        layout=self.page('Profiles')
        self.profile=QComboBox()
        self.profiles=saved_dict(self.g['settings'],'suite/profiles')
        self.profile.addItems(['Studio','Gaming','Streaming']+sorted(self.profiles))
        self.profile.setCurrentText(self.config['profile'])
        layout.addWidget(self.profile)
        layout.addWidget(self.button('Apply Profile',self.apply_profile))
        self.profile_name=QLineEdit();self.profile_name.setPlaceholderText('Name This Layout…')
        layout.addWidget(self.profile_name)
        layout.addWidget(self.button('Save Current Layout',self.save_profile))
        self.profile_status=QLabel('Profiles Save Appearance, Watched Apps, Card Order And Open Overlay Positions.')
        self.profile_status.setWordWrap(True);layout.addWidget(self.profile_status)
        self.note(layout,'Studio selects music, MIDI and streaming monitors. Gaming selects system and events. Streaming selects OBS and events. Apply switches overlay selection; it does not change routing rules, startup, tray settings or Discord sharing.')
        layout.addStretch()

    def save_profile(self):
        name=self.profile_name.text().strip()
        if not name or name in ('Studio','Gaming','Streaming'):
            self.profile_status.setText('Choose A New Custom Profile Name.')
            return
        appearance={key:self.g['preferences'][key] for key in ('dial_size','overlay_size','system_dials','system_metrics','system_in_mode','opacity','background','dashboard_opacity','text_scale','overlay_text_scale','dashboard_selected','selected','locked')}
        positions={section.section_id:section.popout.saveGeometry().toHex().data().decode() for section in self.g['dashboard_sections'] if section.detached}
        if self.g['system_overlay'].isVisible():positions['system']=self.g['system_overlay'].saveGeometry().toHex().data().decode()
        self.profiles[name]=dict(appearance=appearance,positions=positions,order=[section.section_id for section in self.g['dashboard_grid'].sections],groups={section.section_id:section.group_id for section in self.g['dashboard_sections']},watch=self.watch_names.text())
        self.g['settings'].setValue('suite/profiles',json.dumps(self.profiles))
        if self.profile.findText(name)<0:self.profile.addItem(name)
        self.profile.setCurrentText(name)
        self.profile_status.setText('Saved · '+name)
        self.g['journal'].record('Info','Profiles','Saved '+name)

    def apply_profile(self):
        from PyQt6.QtCore import QByteArray
        name=self.profile.currentText()
        self.g['close_all_popouts']()
        # Closing graphics proxies is deferred until the current UI event completes.
        def apply():
            profile=self.profiles.get(name)
            prefs=self.g['preferences']
            if profile:
                prefs.update(profile['appearance'])
                self.watch_names.setText(profile.get('watch',''))
                order=profile.get('order',[])
                self.g['dashboard_grid'].sections.sort(key=lambda section:order.index(section.section_id) if section.section_id in order else len(order))
                for section in self.g['dashboard_sections']:
                    section.group_id=profile.get('groups',{}).get(section.section_id,section.group_id)
            else:
                prefs['selected']={'Studio':[section.section_id for section in self.g['dashboard_sections'] if section.section_id not in ('discord','gaming','xbox','input_devices','bluetooth')],'Gaming':['gaming','xbox','input_devices','bluetooth','events','discord'],'Streaming':['obs','gaming','xbox','input_devices','bluetooth','events']}[name]
                prefs['dashboard_selected']=list(prefs['selected'])
                prefs['overlay_size']=69
                prefs['system_in_mode']=True
            self.g['settings'].setValue('appearance',json.dumps(prefs))
            self.g['apply_text_scale']();self.g['apply_dial_sizes']()
            self.g['window'].setWindowOpacity(prefs['dashboard_opacity']/100)
            self.g['dashboard_grid'].reflow()
            self.g['overlays'].set_mode(True, all_cards=False)
            if profile:
                self.g['settings_window'].overlay_size.setValue(profile['appearance']['overlay_size'])
                for key,geometry in profile.get('positions',{}).items():
                    panel=self.g['system_overlay'] if key=='system' else next((section.popout for section in self.g['dashboard_sections'] if section.section_id==key),None)
                    if panel and panel.isVisible():
                        panel.restoreGeometry(QByteArray.fromHex(geometry.encode()))
                        bounds=(self.g['window'].screen()).availableGeometry()
                        panel.move(max(bounds.left(),min(panel.x(),bounds.right()-panel.width()+1)),max(bounds.top(),min(panel.y(),bounds.bottom()-panel.height()+1)))
            self.config['profile']=name;self.save_config()
            self.profile_status.setText('Applied · '+name)
            self.g['journal'].record('Info','Profiles','Applied '+name)
            self.sync_settings()
            self.update_profile_buttons()
        QTimer.singleShot(0,apply)

    def update_profile_buttons(self):
        prefs=self.g['preferences']
        if prefs.get('studio_layout_version')!=1:
            if self.config.get('profile')=='Studio':
                prefs['dashboard_selected']=[key for key in prefs['dashboard_selected'] if key not in ('gaming','discord','xbox','input_devices','bluetooth')]
            prefs['studio_layout_version']=1
            self.g['settings'].setValue('appearance',json.dumps(prefs))
            self.sync_settings()
            self.g['dashboard_grid'].reflow()
        visible=set(self.g['preferences']['dashboard_selected'])
        all_cards={section.section_id for section in self.g['dashboard_sections'] if section.section_id not in ('discord','gaming','xbox','input_devices','bluetooth')}
        for key,selected in (('studio_mode_button',visible==all_cards),('gamer_mode_button',visible=={'gaming','xbox','input_devices','bluetooth','events','discord'})):
            button=self.g.get(key)
            if button:
                button.blockSignals(True);button.setChecked(selected);button.blockSignals(False)

    def activate_dashboard_profile(self,name):
        """Dashboard presets do not launch overlays or change live monitoring."""
        self.g['close_all_popouts']()
        def apply():
            prefs=self.g['preferences']
            selected=[section.section_id for section in self.g['dashboard_sections'] if section.section_id not in ('discord','gaming','xbox','input_devices','bluetooth')] if name=='Studio' else ['gaming','xbox','input_devices','bluetooth','events','discord']
            prefs['dashboard_selected']=selected
            prefs['system_metrics']=['CPU','RAM','GPU','VRAM','FPS']
            self.config['profile']=name;self.save_config()
            self.profile.setCurrentText(name)
            self.g['settings'].setValue('appearance',json.dumps(prefs))
            self.sync_settings()
            self.update_profile_buttons()
            self.g['dashboard_grid'].reflow()
            QTimer.singleShot(0,self.g['fit_dashboard'])
            self.g['journal'].record('Info','Profiles','Dashboard Profile: '+('Studio Mode' if name=='Studio' else 'Gamer'))
        QTimer.singleShot(0,apply)

    def sync_settings(self):
        settings=self.g['settings_window'];prefs=self.g['preferences']
        for key in ('dial_size','overlay_size','dashboard_opacity','opacity','background','text_scale','overlay_text_scale'):
            getattr(settings,key).setValue(prefs[key])
        for key in ('system_dials','system_in_mode','locked'):
            getattr(settings,key).setChecked(prefs[key])
        for key,checkbox in settings.system_readings.items():
            checkbox.blockSignals(True);checkbox.setChecked(key in prefs['system_metrics']);checkbox.blockSignals(False)
        for key,checkbox in settings.selected.items():checkbox.setChecked(key in prefs['selected'])
        for key,check in settings.dashboard_checks.items():
            check.blockSignals(True)
            check.setChecked(key in prefs.get('dashboard_selected',[section.section_id for section in self.g['dashboard_sections']]))
            check.blockSignals(False)

    def build_sessions_page(self):
        layout=self.page('Session Reports')
        self.session_name=QLineEdit();self.session_name.setPlaceholderText('Session Name · Game, Recording Or Studio…')
        layout.addWidget(self.session_name)
        row=QHBoxLayout();row.addWidget(self.button('Start Session',self.start_session));row.addWidget(self.button('Stop & Save',self.stop_session));layout.addLayout(row)
        self.session_status=QLabel('No Session Recording');layout.addWidget(self.session_status)
        self.session_picker=QComboBox();layout.addWidget(self.session_picker)
        self.session_picker.currentIndexChanged.connect(self.show_session_summary)
        self.session_details=QLabel('Session Reports Combine Metrics With Rig Events And FPS When Available.')
        self.session_details.setWordWrap(True);layout.addWidget(self.session_details)
        layout.addWidget(self.button('Export Selected Report',self.export_session))
        self.note(layout,'One-second metrics, up to two hours per session. Events are captured from session start rather than inferred. Reports are saved locally on Stop & Save or normal exit.')
        layout.addStretch();self.refresh_sessions()

    def start_session(self):
        if self.session:
            self.session_status.setText('A Session Is Already Recording')
            return
        self.session=dict(name=self.session_name.text().strip() or self.config['profile']+' Session',started=QDateTime.currentDateTime().toString(Qt.DateFormat.ISODateWithMs),profile=self.config['profile'],samples=[],events=[],retention='Latest 7200 one-second samples; latest 2000 events',id=uuid.uuid4().hex[:8])
        self.g['journal'].record('Info','Sessions','Started '+self.session['name'])
        self.session_status.setText('Recording · '+self.session['name'])

    def stop_session(self):
        if not self.session:return
        report=self.session
        report['ended']=QDateTime.currentDateTime().toString(Qt.DateFormat.ISODateWithMs)
        report['summary']=session_summary(report['samples'])
        try:
            self.session_root.mkdir(parents=True,exist_ok=True)
            path=self.session_root/(report['started'][:19].replace(':','-')+'-'+report['id']+'.json')
            path.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
            self.session=None
            self.session_status.setText('Saved · '+report['name'])
            self.g['journal'].record('Info','Sessions','Saved '+report['name'])
            self.refresh_sessions()
        except OSError as error:
            self.session_status.setText('Save Failed · '+str(error))
            self.g['journal'].record('Error','Sessions',str(error))

    def refresh_sessions(self):
        self.session_files=sorted(self.session_root.glob('*.json'),reverse=True) if self.session_root.exists() else []
        self.session_picker.clear()
        for path in self.session_files:self.session_picker.addItem(path.stem)
        self.show_session_summary()

    def show_session_summary(self,*args):
        index=self.session_picker.currentIndex()
        if not 0<=index<len(self.session_files):return
        try:
            report=json.loads(self.session_files[index].read_text(encoding='utf-8'))
            summary=report['summary']
            text=[report['name'],report['started']+' → '+report['ended'],str(len(report['samples']))+' Samples · '+str(len(report['events']))+' Events']
            for key in ('CPU','RAM','GPU','VRAM','fps','low'):
                item=summary.get(key)
                if item:text.append(f"{key}: Average {item['average']:.1f} · Peak {item['peak']:.1f}")
            self.session_details.setText('\n'.join(text))
        except (OSError,ValueError,KeyError) as error:self.session_details.setText('Report Unavailable · '+str(error))

    def export_session(self):
        index=self.session_picker.currentIndex()
        if not 0<=index<len(self.session_files):return
        path,_=QFileDialog.getSaveFileName(self,'Export Session',self.session_files[index].name,'JSON (*.json)')
        if path:
            try:
                if Path(path).resolve()!=self.session_files[index].resolve():shutil.copy2(self.session_files[index],path)
            except OSError as error:QMessageBox.warning(self,'Export Failed',str(error))

    def build_network_page(self):
        layout=self.page('Network Monitor')
        self.network_status=self.g['make_label']('Download —   Upload —',18,self.g['BLUE'],True)
        layout.addWidget(self.network_status)
        self.ping_enabled=QCheckBox('Measure Latency To A Chosen Host')
        self.ping_host=QLineEdit(self.config.get('ping_host','1.1.1.1'))
        layout.addWidget(self.ping_enabled);layout.addWidget(self.ping_host)
        self.ping_status=QLabel('Latency Monitoring Disabled');layout.addWidget(self.ping_status)
        self.note(layout,'Traffic is system-wide, summed across network interfaces; virtual adapters can affect totals. Latency is ICMP round-trip time to the selected host, sampled every ten seconds. It is not the game server ping.')
        layout.addStretch()

    def ping_finished(self,code,*args):
        self.ping_timeout.stop()
        output=bytes(self.ping_process.readAllStandardOutput()).decode(errors='replace')
        match=re.search(r'(?:time|temps|zeit)[=<]\s*([\d.,]+)\s*ms',output,re.I)
        self.ping_ms=float(match.group(1).replace(',','.')) if code==0 and match else None
        self.ping_status.setText('Host RTT · '+value_text(self.ping_ms,' ms') if self.ping_ms is not None else 'No ICMP Response / Unsupported Output Language')

    def build_discord_page(self):
        layout=self.page('Discord Presence')
        self.discord_enabled=QCheckBox('Share My Ginja Profile With Discord Rich Presence')
        self.discord_profile=QCheckBox('Connect My Discord Profile And Avatar')
        # Migrate older disabled-on-launch installations once; later opt-outs persist.
        if self.config.get('discord_autosync_version')!=1:
            self.config.update(discord_profile_enabled=True,discord_sharing_enabled=True,discord_autosync_version=1)
            self.g['settings'].setValue('suite/config',json.dumps(self.config))
        self.discord_enabled.setChecked(bool(self.config.get('discord_sharing_enabled',True)))
        self.discord_profile.setChecked(bool(self.config.get('discord_profile_enabled',True)))
        self.discord_id=QLineEdit(self.config.get('discord_id',''))
        self.discord_id.setPlaceholderText('Discord Application ID · Not A Token')
        layout.addWidget(self.discord_profile);layout.addWidget(self.discord_enabled);layout.addWidget(self.discord_id)
        self.discord_status=QLabel('Connecting…' if self.discord_profile.isChecked() or self.discord_enabled.isChecked() else 'Disabled');layout.addWidget(self.discord_status)
        layout.addWidget(self.button('Apply Integration',self.apply_discord))
        layout.addWidget(self.button('Setup Guide',self.discord_guide))
        layout.addWidget(self.button('Open Discord Developer Portal',lambda:QDesktopServices.openUrl(QUrl('https://discord.com/developers/applications'))))
        self.note(layout,'Optional desktop Discord integration using pypresence. Create a Discord application, enter its Application ID, and keep Discord running. Your connection and sharing choices are saved and restored on launch. The card shows connection state and measured Discord process CPU, RAM and uptime. Online/Invisible status and notifications are not available through this profile connection.')
        layout.addStretch()

    def discord_guide(self):
        QMessageBox.information(self,'Discord Setup Guide','1. Install the optional dependency: python -m pip install -r requirements-optional.txt\n2. Open the Discord Developer Portal and create an application named Ginja. Copy its Application ID.\n3. Keep the Discord desktop app open and signed in. Paste the Application ID here. Never enter a token or password.\n4. Check Connect My Discord Profile And Avatar and click Apply Integration. The dashboard will show the user and avatar returned by Discord.\n5. Optionally enable Rich Presence to share your selected Ginja profile publicly. Profile connection alone does not publish an activity.\nRunning means the desktop process is detected, not that your account is online or in a voice call. Your saved connection and sharing choices are restored each launch.')

    def apply_discord(self):
        self.config['discord_id']=self.discord_id.text().strip()
        self.save_config();self.last_discord=0
        self.discord_status.setText('Connecting…' if self.discord_enabled.isChecked() or self.discord_profile.isChecked() else 'Disabling…')
        if not (self.discord_enabled.isChecked() or self.discord_profile.isChecked()):
            self.discord_user_data={}
            self.sync_discord_dashboard()

    def save_config(self):
        self.config['watch']=self.watch_names.text()
        if hasattr(self,'discord_profile'):
            self.config['discord_profile_enabled']=self.discord_profile.isChecked()
            self.config['discord_sharing_enabled']=self.discord_enabled.isChecked()
            self.config['discord_id']=self.discord_id.text().strip()
        self.g['settings'].setValue('suite/config',json.dumps(self.config))

    def tick(self):
        if self.future is None:
            self.future=self.pool.submit(self.sampler.sample)
        elif self.future.done():
            try:
                result=self.future.result();self.rows=result['processes'];self.network=result['network']
                self.discord_running=any(str(row.get('name','')).lower() in ('discord.exe','discordcanary.exe','discordptb.exe','discord','discordcanary','discordptb') for row in self.rows)
                self.refresh_processes()
                if self.game.count()==0:self.refresh_games()
            except Exception as error:self.g['journal'].transition('Process Monitor',str(error),'Error')
            self.future=self.pool.submit(self.sampler.sample)
        self.frame_metrics=self.frames.metrics()
        self.frame_history.append(self.frame_metrics['frame_ms'])
        metrics=self.frame_metrics
        self.fps_readout.setText('FPS '+value_text(metrics['fps'],decimals=0)+'   1% Low '+value_text(metrics['low'],decimals=0)+'   Frame Time '+value_text(metrics['frame_ms'],' ms'))
        self.fps_chart.update()
        if metrics['fps'] is not None:
            self.fps_status.setText('Live Displayed FPS · Rolling Five-Second Window')
        elif self.fps_status.text().startswith('Live Displayed'):
            self.fps_status.setText('No Recent Displayed Frames')
        self.network_status.setText('Download '+value_text(None if self.network['down'] is None else self.network['down']/1024,' KB/s')+'   Upload '+value_text(None if self.network['up'] is None else self.network['up']/1024,' KB/s'))
        if self.session:
            snapshot=dict(self.g['journal'].samples[-1]) if self.g['journal'].samples else {}
            snapshot.update(metrics);snapshot.update(self.network);snapshot['ping']=self.ping_ms
            self.session['samples'].append(snapshot)
            self.session['samples']=self.session['samples'][-7200:]
            self.session['events']=[dict(event) for event in self.g['journal'].events if event['time']>=self.session['started']]
            self.session_status.setText('Recording · '+self.session['name']+' · '+str(len(self.session['samples']))+' Samples')
        now=time.monotonic()
        if self.ping_enabled.isChecked() and now-self.last_ping>=10 and self.ping_process.state()==QProcess.ProcessState.NotRunning:
            host=self.ping_host.text().strip()
            if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]{0,252}',host):
                ping=shutil.which('ping.exe') or shutil.which('ping')
                if ping:
                    self.ping_process.start(ping,['-n','1','-w','1000',host] if os.name=='nt' else ['-c','1','-W','1',host])
                    self.ping_timeout.start(2500)
                else:self.ping_status.setText('Ping Executable Unavailable')
            else:self.ping_status.setText('Enter A Valid Hostname Or IP Address')
            self.last_ping=now
        if not self.ping_enabled.isChecked():self.ping_ms=None
        if self.discord_future and self.discord_future.done():
            self.discord_status.setText(self.discord_future.result())
            self.discord_user_data=dict(self.discord_worker.user) if (self.discord_enabled.isChecked() or self.discord_profile.isChecked()) and self.discord_running else {}
            self.discord_future=None
        if self.discord_future is None and now-self.last_discord>=20:
            self.discord_future=self.discord_pool.submit(self.discord_worker.update,self.discord_enabled.isChecked() and self.discord_running,self.discord_id.text().strip(),self.config['profile'],self.discord_profile.isChecked() and self.discord_running)
            self.last_discord=now
        self.update_dashboard()

    def sync_discord_dashboard(self):
        g=self.g
        if not self.discord_running:
            self.discord_user_data={}
        user=self.discord_user_data
        linked=bool(user)
        discord_rows=[row for row in self.rows if str(row.get('name','')).lower() in ('discord.exe','discordcanary.exe','discordptb.exe','discord','discordcanary','discordptb')]
        cpu=sum(float(row.get('cpu') or 0) for row in discord_rows)
        ram=sum(float(row.get('memory') or 0) for row in discord_rows)
        uptime=max((float(row.get('uptime') or 0) for row in discord_rows),default=0)
        g['discord_process_load'].setText(f'CPU {cpu:.1f}% · RAM {ram:.0f} MB' if discord_rows else 'CPU — · RAM —')
        seconds=int(uptime)
        g['discord_process_uptime'].setText(f'Uptime {seconds//3600}:{seconds//60%60:02}:{seconds%60:02}' if discord_rows else 'Uptime —')
        g['discord_process_load'].setToolTip('Measured across detected Discord processes; RAM is resident memory, not unique shared-memory usage.')
        g['discord_status'].setText('● CONNECTED' if linked else '● RUNNING' if self.discord_running else '● CLOSED')
        g['discord_status'].setToolTip('Desktop process detected. This does not report online, idle, DND, or voice-call status.')
        g['set_label_style'](g['discord_status'],g['GREEN'] if self.discord_running else g['MUTED'],9)
        g['discord_user'].setText(str(user.get('global_name') or user.get('username') or 'Connect In Setup'))
        key=(str(user.get('id','')),str(user.get('avatar') or '')) if linked else None
        if key==self.avatar_key:return
        self.avatar_key=key
        if self.avatar_reply:self.avatar_reply.abort();self.avatar_reply=None
        default=QPixmap(g['asset_path']('Discord.png'))
        g['discord_avatar'].setPixmap(default.scaled(28,28,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        if not key or not key[0].isdigit():return
        if key[1] and re.fullmatch(r'(?:a_)?[a-fA-F0-9]{32}',key[1]):
            url=f'https://cdn.discordapp.com/avatars/{key[0]}/{key[1]}.png?size=64'
        elif not key[1]:
            discriminator=str(user.get('discriminator','0'))
            index=int(discriminator)%5 if discriminator.isdigit() and discriminator!='0' else (int(key[0])>>22)%6
            url=f'https://cdn.discordapp.com/embed/avatars/{index}.png'
        else:return
        request=QNetworkRequest(QUrl(url));request.setTransferTimeout(5000)
        reply=self.avatar_manager.get(request);self.avatar_reply=reply
        reply.downloadProgress.connect(lambda received,total:reply.abort() if received>512*1024 or total>512*1024 else None)
        reply.finished.connect(lambda:self.avatar_finished(reply,key))

    def avatar_finished(self,reply,key):
        if self.avatar_reply is reply:self.avatar_reply=None
        if reply.error()==QNetworkReply.NetworkError.NoError and self.avatar_key==key:
            data=bytes(reply.readAll());pixmap=QPixmap()
            if len(data)<=512*1024 and pixmap.loadFromData(data):
                tile=QPixmap(28,28);tile.fill(Qt.GlobalColor.transparent)
                painter=QPainter(tile);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                path=QPainterPath();path.addEllipse(0,0,28,28);painter.setClipPath(path)
                painter.drawPixmap(0,0,pixmap.scaled(28,28,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation));painter.end()
                self.g['discord_avatar'].setPixmap(tile)
        reply.deleteLater()

    def update_dashboard(self):
        self.sync_discord_dashboard()
        bar=self.g['system_overlay']
        width=bar.base_width()
        if width!=self.last_bar_width:
            self.last_bar_width=width
            bar.apply_options(True)
            self.g['position_popouts'](False)
        bar.update()
        for label,key in ((self.g['fps_value'],'fps'),(self.g['fps_low'],'low')):
            label.setText(value_text(self.frame_metrics[key],decimals=0))
        self.g['gamer_fps_readout'].setText('FPS '+value_text(self.frame_metrics['fps'],decimals=0))
        self.g['network_down'].setText(value_text(None if self.network['down'] is None else self.network['down']/1024,' KB/s',0))
        self.g['network_up'].setText(value_text(None if self.network['up'] is None else self.network['up']/1024,' KB/s',0))

    def shutdown(self):
        self.timer.stop();self.ping_timeout.stop()
        self.stop_session()
        if self.avatar_reply:self.avatar_reply.abort()
        self.fps_process.kill();self.ping_process.kill()
        self.save_config()
        self.pool.shutdown(wait=False,cancel_futures=True)
        self.discord_pool.submit(self.discord_worker.update,False,'','')
        self.discord_pool.shutdown(wait=False)
        self.close()


class FramePlot(QWidget):
    def __init__(self,suite):
        super().__init__();self.suite=suite;self.setMinimumHeight(140)
    def paintEvent(self,event):
        from PyQt6.QtGui import QPainter,QPen,QColor,QPainterPath
        from PyQt6.QtCore import QPointF,QRectF
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        values=list(self.suite.frame_history)
        ceiling=max(33.3,max((value for value in values if value is not None),default=0))
        width=max(1,self.width()-45);height=max(1,self.height()-32)
        painter.setPen(QColor('#526572'))
        painter.drawText(4,16,f'{ceiling:.0f}')
        painter.drawText(4,height,'0')
        painter.drawText(40,self.height()-4,'Frame Time (ms) · Last 120 Samples · Lower Is Smoother')
        path=QPainterPath();drawing=False
        for index,value in enumerate(values):
            if value is None:drawing=False;continue
            point=QPointF(38+width*index/max(1,len(values)-1),height-height*value/ceiling+10)
            if drawing:path.lineTo(point)
            else:path.moveTo(point)
            drawing=True
        painter.setPen(QPen(QColor('#00E676'),2));painter.drawPath(path)
