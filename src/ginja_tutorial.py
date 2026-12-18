"""Illustrated, read-only MIDI routing walkthrough; examples never send MIDI."""
from PyQt6.QtCore import Qt,QSize
from PyQt6.QtGui import QPixmap,QPainter
from PyQt6.QtWidgets import QDialog,QVBoxLayout,QLabel,QScrollArea,QWidget,QPushButton,QSizePolicy


class TutorialImage(QWidget):
    def __init__(self,path):
        super().__init__()
        self.image=QPixmap(path)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.setAccessibleName('MIDI routing example diagram')
        self.setToolTip('Click To View At Full Size')
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and not self.image.isNull():
            viewer=QDialog(self,Qt.WindowType.Window)
            viewer.setWindowTitle('Ginja · Tutorial Screenshot · Full Size')
            viewer.resize(1000,700)
            layout=QVBoxLayout(viewer)
            scroll=QScrollArea()
            image=QLabel();image.setPixmap(self.image)
            scroll.setWidget(image);layout.addWidget(scroll)
            close=QPushButton('Close Screenshot');close.clicked.connect(viewer.close);layout.addWidget(close)
            viewer.show();self.viewer=viewer

    def sizeHint(self):
        return QSize(660,280)

    def resizeEvent(self,event):
        if not self.image.isNull():
            self.setFixedHeight(round(self.width()*self.image.height()/self.image.width()))
        super().resizeEvent(event)

    def paintEvent(self,event):
        if not self.image.isNull():
            painter=QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(self.rect(),self.image)


class RoutingTutorial(QDialog):
    def __init__(self,parent,asset_path):
        super().__init__(parent,Qt.WindowType.Window)
        self.setWindowTitle('Ginja · Illustrated MIDI Routing Tutorial')
        self.resize(760,650)
        self.setMinimumSize(360,320)
        self.setStyleSheet('QDialog,QWidget { background:#080B10; color:#DFEAF2; } QLabel { background:transparent; } QPushButton { background:#122230; border:1px solid #00AEF0; padding:8px; color:white; } QScrollArea { border:none; }')
        layout=QVBoxLayout(self)
        heading=QLabel('One Press. Several Actions.')
        heading.setStyleSheet('font-size:20px; font-weight:700; color:#00B8F3;')
        layout.addWidget(heading)
        subtitle=QLabel('These are screenshots of Ginja with example values. Click any screenshot for full size. The tutorial never sends commands.')
        subtitle.setWordWrap(True);layout.addWidget(subtitle)
        self.scroll=QScrollArea()
        self.scroll.setWidgetResizable(True)
        body=QWidget();steps=QVBoxLayout(body);steps.setSpacing(18)
        self.images=[]
        chapters=[
            ('1 · Choose Your Trigger','A rule listens for a specific Control Change (CC). Here the pedal sends channel 1, CC 20, value 127. Use the dashboard MIDI monitor to learn the actual values your controller sends.','01-trigger'),
            ('2 · Create The Rule','Click New Rule, enter Stage Change, check Rule Enabled, and set Input, Channel, CC and Trigger Value as pictured. Replace MC6 Pro with your actual input. Value Changes prevents repeated identical values from triggering repeatedly. A release followed by a press can trigger again.','02-rule'),
            ('3 · Build The Sequence','Click Add Action for each row. Select PROGRAM, channel 1, program 5, and your actual synth output. Add CC 7/value 100 with a 100 ms delay. An optional OBS SCENE action uses the exact scene name and requires a working OBS connection. Actions run top to bottom; Delay waits before its action.','03-actions'),
            ('4 · Save And Test','Save Rule stores the rule. Press the pedal to match the trigger and run the sequence. Test Sequence bypasses the trigger and immediately sends the actions to your real devices. Check the routing log for results. Choose connected outputs before testing.','04-test'),
            ('5 · Pair Notes And Avoid Loops','If you send a Note On, add a matching Note Off on the same output, channel and note number. This example plays MIDI note 60 (C4) for about 300 ms. Keep input/output paths clear so commands cannot feed back into the same trigger. Program numbers in Ginja are zero-based (0–127); a device may display program 5 as preset 6.','05-notes')]
        for title,description,filename in chapters:
            label=QLabel(title);label.setStyleSheet('font-size:16px;font-weight:700;color:#00B8F3;');steps.addWidget(label)
            copy=QLabel(description);copy.setWordWrap(True);copy.setStyleSheet('font-size:13px;');steps.addWidget(copy)
            picture=TutorialImage(asset_path('tutorial/'+filename+'.png'));steps.addWidget(picture);self.images.append(picture)
        steps.addStretch();self.scroll.setWidget(body);layout.addWidget(self.scroll,1)
        close=QPushButton('Close Tutorial');close.clicked.connect(self.close);layout.addWidget(close)
