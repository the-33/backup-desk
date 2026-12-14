"""Desktop application: profiles, monitoring, tray, and automatic backup."""
from __future__ import annotations
import json, logging, os, sys, threading, time, weakref
from html import escape
from dataclasses import replace, asdict
from pathlib import Path
from logging.handlers import RotatingFileHandler
from shiboken6 import isValid
from PySide6.QtCore import Qt, QObject, Signal, QTimer, QLockFile, QFileInfo, QSettings, QRect, QSize, QItemSelectionModel, QEvent
from PySide6.QtGui import QIcon, QCloseEvent, QAction, QPixmap, QPainter, QColor, QPen, QPalette, QImage
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QListWidget,QListWidgetItem,QDialog,QDialogButtonBox,QFormLayout,QLineEdit,QComboBox,QSpinBox,QFileDialog,QMessageBox,QProgressBar,QTableWidget,QTableWidgetItem,QHeaderView,QTabWidget,QSystemTrayIcon,QMenu,QCheckBox,QPlainTextEdit,QAbstractItemView,QGroupBox,QInputDialog,QStyle,QSplitter,QScrollArea,QFileIconProvider,QStyledItemDelegate,QStyleOptionProgressBar,QSizePolicy,QStyleOptionViewItem,QWidgetAction,QFrame,QTreeWidget,QTreeWidgetItem)
from .config import APP, DATA, LEGACY_DATA, Profile, load_settings, save_settings, set_autostart, autostart_enabled, atomic_json, read_json, local_client_id
from . import platform_io as io
from .engine import Engine, DONE
from .presentation import display_snapshot, size, duration, nas_status, profile_status, tray_summary, tray_badge_pixels, rate_text, total_eta_text, folder_rows
from .metrics import clean_metrics, inventory_only, current_eta
from .priorities import folder_counts, effective_priority
from .notifications import CompletionNotifications, profile_key
from . import __version__, updater
from .migration import migrate_local
from .policy import Policy
from . import requests as project_requests
from .conflict_ui import ConflictTree, PolicyEditor, conflict_rows
from .table_ui import TableSelectionGuard, NativeRowDelegate, native_row_selection, blend_color, contrast_text
from .telemetry import PollSlot, read_budget


def dt(t): return time.strftime('%d/%m/%Y %H:%M:%S',time.localtime(t)) if t else '—'

_app_icon=None
def icon():
    global _app_icon
    if _app_icon is not None:return _app_icon
    # The Windows executable supplies the very same icon Explorer uses.
    if io.WINDOWS and getattr(sys,'frozen',False):
        candidate=QFileIconProvider().icon(QFileInfo(sys.executable))
        if not candidate.isNull():
            _app_icon=candidate;return _app_icon
    # In source mode use the built executable's icon when available; never draw a second brand.
    if io.WINDOWS:
        built=Path(__file__).resolve().parent.parent/'dist'/'BackupDesk'/'BackupDesk.exe'
        if built.is_file():
            candidate=QFileIconProvider().icon(QFileInfo(str(built)))
            if not candidate.isNull():
                _app_icon=candidate;return _app_icon
    _app_icon=QApplication.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
    return _app_icon

class ProfileDialog(QDialog):
    def __init__(self,parent=None,old=None,policy_info=None):
        super().__init__(parent); self.old=old; self.profile=None; self.setWindowTitle('Configurar respaldo'); self.resize(760,550)
        self.policy_info=policy_info; self.policy=policy_info[0] if policy_info else Policy()
        layout=QVBoxLayout(self); intro=QLabel('Selecciona el disco y la carpeta de origen. El respaldo conservará su estructura en una carpeta con el sufijo _BACKUP.'); intro.setWordWrap(True); layout.addWidget(intro)
        tabs=QTabWidget(); layout.addWidget(tabs,1); general=QWidget(); general_layout=QVBoxLayout(general); tabs.addTab(general,'General')
        form=QFormLayout(); general_layout.addLayout(form)
        self.name=QLineEdit(old.name if old else ''); self.drive=QComboBox(); self.refresh_btn=QPushButton('Actualizar'); self.refresh_btn.clicked.connect(self.refresh)
        r=QHBoxLayout(); r.addWidget(self.drive,1); r.addWidget(self.refresh_btn); form.addRow('Disco de origen',r)
        self.src=QLineEdit(); self.src.setPlaceholderText('Selecciona una carpeta del disco'); self.src.setReadOnly(True)
        b=QPushButton('Elegir…'); b.clicked.connect(self.pick_source); r=QHBoxLayout(); r.addWidget(self.src,1);r.addWidget(b);form.addRow('Carpeta de origen',r)
        self.dest=QLineEdit(old.destination_base if old else ''); self.dest.setPlaceholderText(r'D:\Copias  o  \\servidor\recurso'); b=QPushButton('Elegir…'); b.clicked.connect(self.pick_dest); r=QHBoxLayout();r.addWidget(self.dest,1);r.addWidget(b);form.addRow('Carpeta base de destino',r)
        form.addRow('Nombre del perfil',self.name)
        self.stability=QSpinBox(); self.stability.setRange(5,3600); self.stability.setSuffix(' s');self.stability.setValue(old.stability_seconds if old else 30);form.addRow('Espera de estabilidad',self.stability)
        self.block_size=QComboBox()
        for label,value in [('Automático (4 MiB)',0),('1 MiB',1),('4 MiB',4),('8 MiB',8),('16 MiB',16)]:self.block_size.addItem(label,value)
        self.block_size.setCurrentIndex(self.block_size.findData(old.transfer_block_mib if old else 0));self.block_size.setToolTip('Tamaño de cada lectura/escritura. Los checkpoints siguen siendo de 64 MiB para poder cambiar de ordenador.');form.addRow('Bloque de transferencia',self.block_size)
        self.preview=QLabel();self.preview.setWordWrap(True);form.addRow('Destino final',self.preview)
        note=QLabel('El destino puede ser un disco local, extraíble o una carpeta de red. Windows gestiona las conexiones y credenciales. Para monitorizar desde otro equipo, abre el mismo respaldo físico, no una copia independiente. El origen nunca se modifica.');note.setWordWrap(True);general_layout.addWidget(note);general_layout.addStretch(1)
        self.policy_editor=PolicyEditor(self.policy,available=old is None or policy_info is not None);tabs.addTab(self.policy_editor,'Comportamiento y exclusiones')
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.finish);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.refresh(); self.drive.currentIndexChanged.connect(self.drive_changed); self.dest.textChanged.connect(self.update_preview);self.src.textChanged.connect(self.update_preview)
        if old:
            try:
                p=old.resolve()
                if p:
                    idx=self.drive.findData(p.anchor if io.WINDOWS else old.local_root)
                    if idx>=0:self.drive.setCurrentIndex(idx)
                    self.src.setText(str(p))
            except (OSError,ValueError):pass
        self.update_preview()
    def refresh(self):
        prev=self.drive.currentData();self.drive.blockSignals(True);self.drive.clear()
        for d in io.drives():self.drive.addItem(f"{d['root']}  ·  {d['label']}  ·  {d['fs']}  ·  {d['id']}",d['root'])
        idx=self.drive.findData(prev)
        if idx>=0:self.drive.setCurrentIndex(idx)
        self.drive.blockSignals(False)
        if prev and self.drive.currentData()!=prev:self.src.clear()
    def drive_changed(self):self.src.clear()
    def pick_source(self):
        root=self.drive.currentData()
        if not root:return
        p=QFileDialog.getExistingDirectory(self,'Carpeta de origen',self.src.text() or root)
        if not p:return
        try:
            path=Path(p).absolute();path.relative_to(Path(root))
            if io.WINDOWS and path.anchor.casefold()!=root.casefold():raise ValueError()
            self.src.setText(str(path))
            if not self.name.text(): self.name.setText(path.name or 'Disco')
        except ValueError: QMessageBox.warning(self,APP,'La carpeta debe estar dentro del disco seleccionado.')
    def pick_dest(self):
        p=QFileDialog.getExistingDirectory(self,'Carpeta base de destino',self.dest.text())
        if p:self.dest.setText(p)
    def update_preview(self):
        p=self.src.text(); folder=(Path(p).name if p else (self.old.folder_name if self.old else ''))
        self.preview.setText(str(Path(self.dest.text())/(folder+'_BACKUP')) if folder else '—')
    def finish(self):
        try:
            if self.old and not self.src.text():
                # Permit updating name/settings/destination even with original disk unplugged.
                self.profile=replace(self.old.with_destination(self.dest.text().strip()),name=self.name.text().strip() or self.old.name,stability_seconds=self.stability.value()).validate()
            else:
                if not self.src.text():raise ValueError('Selecciona la carpeta de origen')
                self.profile=Profile.create(self.src.text(),self.dest.text().strip(),self.name.text().strip(),self.stability.value())
                if self.old:
                    if self.old.destination_volume_id and self.profile.destination_base.casefold()==self.old.destination_base.casefold() and self.profile.destination_volume_id!=self.old.destination_volume_id:
                        raise ValueError('El volumen de destino no coincide con el perfil registrado.')
                    if self.old.hardware_id and self.profile.hardware_id!=self.old.hardware_id: raise ValueError('El disco seleccionado no coincide con la identidad física del perfil.')
                    self.profile=replace(self.profile,id=self.old.id,automatic=self.old.automatic,folder_priorities=self.old.folder_priorities if self.profile.identity==self.old.identity else {})
            self.profile=replace(self.profile,transfer_block_mib=self.block_size.currentData()).validate()
            if self.policy_editor.isEnabled():
                desired=self.policy_editor.value()
                if desired!=self.policy and (desired.deleted=='delete' and self.policy.deleted!='delete' or desired.modified=='replace' and self.policy.modified!='replace'):
                    if QMessageBox.warning(self,APP,'Esta política puede eliminar o sustituir archivos ya respaldados, incluidos conflictos anteriores. El origen nunca se modifica. ¿Confirmar?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
                self.policy=desired
            self.accept()
        except (OSError,ValueError) as e: QMessageBox.warning(self,APP,str(e))

class Bridge(QObject):
    update=Signal(str,object)
    release=Signal(object,object)
    update_progress=Signal(str,object,object)
    project_command=Signal(object,object)

class Worker:
    def __init__(self,p,bridge):
        self.stop=threading.Event(); self.paused=threading.Event();self.audit=threading.Event()
        if not p.automatic:self.paused.set()
        try: client_id=local_client_id()
        except (OSError,ValueError,TypeError):
            logging.exception('Identidad local no disponible; se utilizará el nombre del equipo');client_id=''
        # Store only advisory local measurements, never an observer's remote rates.
        stats_path=DATA/('statistics-'+profile_key(p)+'.json'); last_saved=0.; previous={}
        try: previous=read_json(stats_path,{}) or {}
        except (OSError,ValueError,TypeError): logging.warning('No se pudieron leer estadísticas locales',exc_info=True)
        if not isinstance(previous,dict): previous={}
        def report(d):
            nonlocal last_saved,previous
            bridge.update.emit(p.id,d)
            if d.get('shared') or d.get('stale') or d.get('nas_online') is not True: return
            rates=clean_metrics(d.get('rates'))
            if not rates: return
            value={'rates':rates,'estimated_seconds':d.get('estimated_seconds'),'estimated_missing':d.get('estimated_missing',[])}
            now=time.monotonic()
            if value!=previous and (now-last_saved>=5 or d.get('phase') in ('Al día','Conflictos pendientes','Interrumpido','Pausado')):
                last_saved=now
                try: atomic_json(stats_path,value); previous=value
                except OSError: logging.warning('No se pudieron guardar estadísticas locales',exc_info=True)
        self.engine=Engine(p,report,self.stop,self.paused,self.audit,client_id=client_id,initial_metrics=previous.get('rates'))
        eta=previous.get('estimated_seconds')
        if type(eta) in (float,int) and 0<=eta<365*86400:
            self.engine.last_estimate=eta
            missing=previous.get('estimated_missing')
            self.engine.last_estimate_missing=[k for k in ('write','read') if isinstance(missing,list) and k in missing]
        self.thread=threading.Thread(target=self.engine.run,name=f'backup-{p.id[:8]}',daemon=True); self.thread.start()


class ProgressDelegate(NativeRowDelegate):
    def paint(self,painter,option,index):
        value=index.data(Qt.ItemDataRole.UserRole)
        if value is None:
            super().paint(painter,option,index);return
        # Paint the native cell background (including selection/hover) before its progress.
        cell=self.cell_option(option,index);cell.text=''
        style=option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem,cell,painter,option.widget)
        bar=QStyleOptionProgressBar();bar.rect=option.rect.adjusted(4,3,-4,-3)
        bar.palette=option.palette;bar.state=QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Horizontal;bar.minimum=0;bar.maximum=1000
        bar.progress=max(0,min(1000,int(value*10)));bar.text=f'{value:.1f} %';bar.textVisible=True
        bar.textAlignment=Qt.AlignmentFlag.AlignCenter
        style.drawControl(QStyle.ControlElement.CE_ProgressBar,bar,painter,option.widget)
        self.paint_reference(painter,option,index)


def table(headers):
    w=QTableWidget(0,len(headers));w.setHorizontalHeaderLabels(headers);w.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    native_row_selection(w);w.setItemDelegate(NativeRowDelegate(w));w.setAlternatingRowColors(True);w.verticalHeader().hide();w.verticalHeader().setDefaultSectionSize(24)
    h=w.horizontalHeader();h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive);h.setSectionsMovable(True);h.setMinimumSectionSize(45);h.setStretchLastSection(False)
    widths=[240,110,110,100,170] if len(headers)==5 else [320,110,165,300]
    for i in range(len(headers)):w.setColumnWidth(i,widths[i])
    if headers[-1]=='Progreso':w.setItemDelegateForColumn(len(headers)-1,ProgressDelegate(w))
    return w

def fill(w,rows):
    # Avoid recreating cell widgets, resetting selection or changing column widths on every refresh.
    if getattr(w,'_rows',None)==rows:return
    w._rows=rows
    v=w.verticalScrollBar().value();h=w.horizontalScrollBar().value()
    active=w.selectionModel().hasSelection();selected=w.currentItem();key=w.item(selected.row(),0).text() if selected and w.item(selected.row(),0) else None;column=selected.column() if selected else 0
    w.setUpdatesEnabled(False)
    try:
        w.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,value in enumerate(row):
                item=w.item(i,j)
                if item is None:item=QTableWidgetItem();w.setItem(i,j,item)
                if isinstance(value,tuple):
                    pct=value[0];item.setText(f'{pct:.1f} %');item.setData(Qt.ItemDataRole.UserRole,pct);item.setToolTip(item.text())
                else:
                    item.setData(Qt.ItemDataRole.UserRole,None);item.setText(str(value));item.setToolTip(str(value))
        if key is not None:
            match=next((i for i,row in enumerate(rows) if str(row[0])==key),None)
            if match is not None:w.setCurrentCell(match,column,(QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows) if active else QItemSelectionModel.SelectionFlag.NoUpdate)
            else:w.selectionModel().clear()
        else:w.clearSelection()
        w.verticalScrollBar().setValue(v);w.horizontalScrollBar().setValue(h)
    finally:w.setUpdatesEnabled(True)


SORT_ROLE=Qt.ItemDataRole.UserRole+1

class FolderItem(QTreeWidgetItem):
    def __lt__(self,other):
        tree=self.treeWidget()
        col=tree.sortColumn() if tree is not None else 0
        a=self.data(col,SORT_ROLE);b=other.data(col,SORT_ROLE)
        if a==b:return str(self.data(0,Qt.ItemDataRole.UserRole) or '').casefold()<str(other.data(0,Qt.ItemDataRole.UserRole) or '').casefold()
        return a<b if a is not None and b is not None else a is None and b is not None


def folder_tree():
    tree=QTreeWidget();tree.setColumnCount(7)
    tree.setHeaderLabels(['Carpeta','Verificado','Total','Archivos','Solo NAS','Progreso','Prioridad'])
    tree.setAlternatingRowColors(True);tree.setUniformRowHeights(False)
    native_row_selection(tree);tree.setItemDelegate(NativeRowDelegate(tree))
    tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    tree.header().setSectionsMovable(True);tree.header().setMinimumSectionSize(45)
    tree.header().setStretchLastSection(False)
    for i,w in enumerate((255,110,110,90,80,150,90)):tree.setColumnWidth(i,w)
    tree.setItemDelegateForColumn(5,ProgressDelegate(tree))
    tree.header().setSortIndicator(0,Qt.SortOrder.AscendingOrder);tree.setSortingEnabled(True)
    return tree


def fill_tree(tree,groups,profile,expanded,priorities=None,on_priority=None,source_paths=None):
    priorities=priorities or {};groups=sorted(groups,key=lambda g:(g['path'].count('/'),g['path'].casefold()))
    paths={g['path'] for g in groups};source_paths=paths if source_paths is None else set(source_paths)
    counts=folder_counts(source_paths)
    key=(profile,groups,dict(priorities),source_paths,bool(on_priority))
    if getattr(tree,'_rows',None)==key:return
    # Do not destroy/rebuild an open priority popup while snapshots arrive.
    old_items=getattr(tree,'_folder_items',{})
    if any((combo:=tree.itemWidget(item,6)) is not None and combo.view().isVisible() for item in old_items.values() if isValid(item)):return
    tree._rows=key
    # A bound MainWindow method would keep its owner alive through the child
    # tree. Break that Python/Qt ownership cycle before interpreter shutdown.
    # Plain functions (including standalone callbacks) retain their usual lifetime.
    tree._priority_callback=(weakref.WeakMethod(on_priority)
                             if getattr(on_priority,'__self__',None) is not None
                             and hasattr(on_priority,'__func__') else on_priority)
    v=tree.verticalScrollBar().value();h=tree.horizontalScrollBar().value()
    same_profile=getattr(tree,'_profile',None)==profile
    active=tree.selectionModel().hasSelection();selected=tree.currentItem()
    selection=selected.data(0,Qt.ItemDataRole.UserRole) if same_profile and selected else None;column=max(0,tree.currentColumn())
    rebuild=not same_profile or set(old_items)!=paths or any(not isValid(x) for x in old_items.values())
    tree._profile=profile;tree.setUpdatesEnabled(False);tree.blockSignals(True)
    sorting=tree.isSortingEnabled();tree.setSortingEnabled(False)
    try:
        if rebuild:tree.clear();old_items={}
        items=old_items
        for g in groups:
            path=g['path'];parent=path.rpartition('/')[0]
            pct=100*g['verified']/g['bytes'] if g['bytes'] else None
            n=counts.get(path.casefold(),0);rank=effective_priority(path,priorities,counts) if n else 0
            item=items.get(path)
            if item is None:
                item=FolderItem(items[parent] if parent in items else tree);items[path]=item
                item.setData(0,Qt.ItemDataRole.UserRole,path);item.setToolTip(0,path)
            texts=[path.rsplit('/',1)[-1],size(g['verified']),size(g['bytes']),f"{g['done']}/{g['files']}",str(g['nas_only']),f'{pct:.1f} %' if pct is not None else '—','']
            values=[texts[0].casefold(),g['verified'],g['bytes'],g['done'],g['nas_only'],pct if pct is not None else -1,rank if n else -1]
            for i,(label,value) in enumerate(zip(texts,values)):
                item.setText(i,label);item.setData(i,SORT_ROLE,value)
            item.setData(5,Qt.ItemDataRole.UserRole,pct)
            combo=tree.itemWidget(item,6)
            if combo is None:
                combo=QComboBox();combo.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
                combo.setFixedHeight(24 if not parent else 21 if '/' not in parent else 18)
                tree.setItemWidget(item,6,combo)
                ref=weakref.ref(tree)
                def changed(value,path=path,profile=profile,ref=ref):
                    owner=ref()
                    callback=getattr(owner,'_priority_callback',None) if owner is not None and isValid(owner) else None
                    if isinstance(callback,weakref.WeakMethod):callback=callback()
                    if callback and value>=0:
                        receiver=getattr(callback,'__self__',None)
                        if not isinstance(receiver,QObject) or isValid(receiver):callback(profile,path,value)
                combo.currentIndexChanged.connect(changed)
            combo.blockSignals(True)
            if combo.count()!=max(1,n) or (n==0 and combo.itemText(0)!='—') or (n and combo.itemText(0)!='0'):
                combo.clear();combo.addItems([str(i) for i in range(n)] if n else ['—'])
            combo.setCurrentIndex(rank);combo.setEnabled(bool(on_priority and n>1))
            combo.setToolTip('0 = máxima prioridad · respecto a carpetas hermanas' if n>1 else 'Sin carpetas hermanas' if n==1 else 'Sin prioridad de carpeta de origen')
            combo.blockSignals(False)
            if rebuild:item.setExpanded(path in expanded if expanded is not None else '/' not in path)
        tree._folder_items=items
        if rebuild:
            if selection in items:tree.setCurrentItem(items[selection],column,(QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows) if active else QItemSelectionModel.SelectionFlag.NoUpdate)
            else:tree.selectionModel().clear()
        if same_profile:tree.verticalScrollBar().setValue(v);tree.horizontalScrollBar().setValue(h)
    finally:
        tree.setSortingEnabled(sorting);tree.blockSignals(False);tree.setUpdatesEnabled(True)

def activity_colors(palette):
    accent=palette.color(QPalette.ColorRole.Highlight)
    neutral=palette.color(QPalette.ColorRole.Button)
    base=blend_color(neutral,accent,.92)
    stripe=blend_color(base,contrast_text(base),.30)
    return base,stripe


class ActivityBar(QWidget):
    """Vivid accent-tinted stripes with moderate contrast."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setFixedSize(108,11)
        policy=self.sizePolicy();policy.setRetainSizeWhenHidden(True);self.setSizePolicy(policy)
        self.setAccessibleName('Indicador de actividad');self.setToolTip('Operación o espera en curso; no representa un porcentaje.')
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.update)
    def showEvent(self,event):
        super().showEvent(event);self.timer.start()
    def hideEvent(self,event):
        self.timer.stop();super().hideEvent(event)
    def paintEvent(self,event):
        p=QPainter(self);pal=self.palette();base,stripe=activity_colors(pal)
        p.fillRect(self.rect(),pal.color(QPalette.ColorRole.Mid));inside=self.rect().adjusted(1,1,-1,-1)
        p.fillRect(inside,base);p.setClipRect(inside)
        p.setPen(QPen(stripe,4));shift=int(time.monotonic()*24)%12
        for x in range(-self.height()-12,self.width()+self.height()+12,12):
            p.drawLine(x+shift,self.height(),x+shift+self.height(),0)
        p.end()


def animated_phase(phase,active,elapsed):
    return phase.rstrip('.…')+'.'*(1+int(max(0,elapsed)/.4)%3) if active else phase


def set_pixel_font(widget,pixels=None,bold=False):
    font=widget.font()
    if pixels is not None:font.setPixelSize(pixels)
    if bold:font.setBold(True)
    widget.setFont(font)


def emphasize(widget,pixels=None):
    set_pixel_font(widget,pixels,True)
    return widget


def plain_label(text=''):
    label=QLabel(text);label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def separator():
    line=QFrame();line.setFrameShape(QFrame.Shape.HLine);line.setFrameShadow(QFrame.Shadow.Sunken)
    return line


PILOT_COLORS={'ready':'#39b85a','active':None,'waiting':'#e5a528','error':'#e34d4d','paused':'#929292','unknown':'#929292'}


def pilot_color(state,palette):
    value=PILOT_COLORS.get(state)
    return QColor(value) if value else palette.color(QPalette.ColorRole.Highlight)


class Pilot(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.state='unknown';self.setFixedSize(14,14)
    def set_state(self,state,description):
        if self.state!=state:self.state=state;self.update()
        self.setToolTip(description);self.setAccessibleName(description)
    def paintEvent(self,event):
        q=QPainter(self);q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid),1));q.setBrush(pilot_color(self.state,self.palette()))
        q.drawEllipse(self.rect().adjusted(2,2,-2,-2));q.end()


def status_icon(state,palette):
    result=QIcon()
    # Rasterize each native size independently; antialiasing thin rings can
    # blend every light pixel into the adjacent dark edge and coloured core.
    colors={'dark':QColor('#202020'),'light':QColor('#f6f6f6'),
            'core':pilot_color(state,palette)}
    for px in (16,20,24,32,40,48,64):
        pix=icon().pixmap(QSize(px,px));canvas=QPixmap(px,px);canvas.fill(Qt.GlobalColor.transparent)
        q=QPainter(canvas);q.drawPixmap(QRect(0,0,px,px),pix);q.end()
        image=canvas.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        for x,y,role in tray_badge_pixels(px):
            image.setPixelColor(x,y,colors[role])
        result.addPixmap(QPixmap.fromImage(image))
    return result


class MainWindow(QMainWindow):
    def __init__(self,profiles,tray_start=False):
        super().__init__();self.profiles=profiles;self.workers={};self.snapshots={};self.bridge=Bridge();self.bridge.update.connect(self.receive);self.closing=False;self.last_render=0;self.last_table=0;self.completion_notifications=CompletionNotifications(DATA/'notifications.json');self.current_id=None
        self.command_context=None;self.command_thread=None;self.pending_requests={};self.request_payloads={};self.shared_requests={};self.request_slots={};self.request_health={};self.request_notes={};self.bridge.project_command.connect(self.project_command_done)
        self.restore_request_tracking()
        self.setWindowTitle(APP+" · "+__version__);self.setWindowIcon(icon());self.resize(1220,820);self.setMinimumSize(820,600)
        root=QWidget();self.setCentralWidget(root);base=QHBoxLayout(root);base.setContentsMargins(6,6,6,6);base.setSpacing(4)
        self.main_split=QSplitter(Qt.Orientation.Horizontal);self.main_split.setHandleWidth(7);base.addWidget(self.main_split)
        sidewidget=QWidget();sidebar=QVBoxLayout(sidewidget);sidebar.setContentsMargins(5,5,5,5);sidebar.setSpacing(5);self.main_split.addWidget(sidewidget)
        brand=QHBoxLayout();logo=QLabel();logo.setPixmap(icon().pixmap(32,32));brand.addWidget(logo);brandname=QLabel(APP);emphasize(brandname,18);brand.addWidget(brandname,1);sidebar.addLayout(brand)
        sidebar.addWidget(QLabel('Perfiles de respaldo'))
        self.list=QListWidget();self.list.setMinimumWidth(140);self.list.currentItemChanged.connect(self.select);sidebar.addWidget(self.list,1)
        for title,fn in [('Nuevo respaldo…',self.add),('Abrir respaldo existente…',self.attach_backup),('Editar perfil…',self.edit),('Importar perfil…',self.import_profile),('Exportar perfil…',self.export_profile),('Quitar perfil',self.remove)]:
            b=QPushButton(title);b.clicked.connect(fn);sidebar.addWidget(b)
            if fn==self.edit:self.edit_button=b
        self.startup=QCheckBox('Iniciar con Windows');self.startup.setChecked(autostart_enabled());self.startup.toggled.connect(self.toggle_startup);sidebar.addWidget(self.startup)
        side=QLabel('El origen nunca se modifica. El destino sigue las políticas del perfil.');side.setWordWrap(True);sidebar.addWidget(side)
        right=QWidget();body=QVBoxLayout(right);body.setContentsMargins(4,5,4,5);body.setSpacing(5);self.main_split.addWidget(right);self.main_split.setStretchFactor(1,1);self.main_split.setSizes([210,1000]);self.main_split.setChildrenCollapsible(False)
        top=QHBoxLayout();body.addLayout(top);self.title=plain_label('Tus respaldos');emphasize(self.title,18);top.addWidget(self.title,1)
        self.pause=QPushButton('Pausar');self.pause.clicked.connect(self.toggle_pause);top.addWidget(self.pause);self.audit=QPushButton('Verificar todo');self.audit.clicked.connect(self.request_audit);top.addWidget(self.audit);self.open_dest=QPushButton('Abrir destino');self.open_dest.clicked.connect(self.open_folder);top.addWidget(self.open_dest)
        self.audit.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload));self.open_dest.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self.sections=QSplitter(Qt.Orientation.Vertical);self.sections.setHandleWidth(7);body.addWidget(self.sections,1)
        summary=QWidget();summary_layout=QVBoxLayout(summary);summary_layout.setContentsMargins(2,2,2,2);summary_layout.setSpacing(4)
        # A full-width single line, independent of the animated text's size hint.
        # Ignored horizontal size policy prevents the dots from resizing the panel.
        self.phase=QLabel('Crea un perfil para empezar');emphasize(self.phase)
        self.phase.setTextFormat(Qt.TextFormat.PlainText);self.phase.setWordWrap(False)
        self.phase.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.phase.setMinimumWidth(0);summary_layout.addWidget(self.phase)
        self._phase_animation_key=None;self._phase_animation_start=time.monotonic()
        self.message=plain_label();self.message.setWordWrap(True);summary_layout.addWidget(self.message)
        self.project_status=plain_label();self.project_status.setWordWrap(True);status_policy=self.project_status.sizePolicy();status_policy.setRetainSizeWhenHidden(True);self.project_status.setSizePolicy(status_policy);self.project_status.hide();summary_layout.addWidget(self.project_status)
        # Reserve the indicator's row even when idle, without showing a fake progress bar.
        self.activity=ActivityBar();self.activity.hide();summary_layout.addWidget(self.activity,0,Qt.AlignmentFlag.AlignLeft)
        summary_layout.addWidget(separator());self.paths=QLabel('');self.paths.setTextFormat(Qt.TextFormat.RichText);self.paths.setWordWrap(True);self.paths.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse);summary_layout.addWidget(self.paths)
        metrics=QGroupBox('Estadísticas');cards=QGridLayout(metrics);cards.setContentsMargins(8,8,8,6);cards.setHorizontalSpacing(12);cards.setVerticalSpacing(4);self.metrics={}
        for i,(k,t) in enumerate([('bytes','Material verificado'),('files','Archivos verificados'),('speed','Velocidad de copia'),('verify_speed','Velocidad de verificación'),('eta','Restante fase actual'),('global_eta','Restante total estimado'),('nas','Estado destino'),('nas_only','Solo destino (registros)')]):
            name=plain_label(t);label=plain_label('—');emphasize(label,15);label.setWordWrap(True);cards.addWidget(name,(i//3)*2,i%3)
            if k=='nas':
                row=QHBoxLayout();row.setContentsMargins(0,0,0,0);row.setSpacing(5);self.nas_pilot=Pilot();row.addWidget(self.nas_pilot);row.addWidget(label,1);cards.addLayout(row,(i//3)*2+1,i%3)
            else:cards.addWidget(label,(i//3)*2+1,i%3)
            cards.setColumnStretch(i%3,1);self.metrics[k]=label
        summary_layout.addWidget(metrics);summary_layout.addStretch(1)
        self.summary_scroll=QScrollArea();self.summary_scroll.setWidgetResizable(True);self.summary_scroll.setWidget(summary);self.summary_scroll.setFrameShape(QScrollArea.Shape.NoFrame);self.summary_scroll.setMinimumHeight(0);self.sections.addWidget(self.summary_scroll)
        self.transfer_split=QSplitter(Qt.Orientation.Horizontal);self.transfer_split.setHandleWidth(7);self.sections.addWidget(self.transfer_split)
        transfer=QWidget();tl=QVBoxLayout(transfer);tl.setContentsMargins(3,3,3,3);tl.setSpacing(5)
        tl.addWidget(emphasize(QLabel('Progreso total verificado')));self.global_bar=QProgressBar();self.global_bar.setRange(0,1000);self.global_bar.setFormat('Sin datos');tl.addWidget(self.global_bar)
        tl.addWidget(separator());self.current=QLabel('Sin transferencia activa');self.current.setTextFormat(Qt.TextFormat.RichText);self.current.setWordWrap(True);tl.addWidget(self.current);self.file_bar=QProgressBar();self.file_bar.setRange(0,1000);self.file_bar.setFormat('—');tl.addWidget(self.file_bar);tl.addStretch(1)
        self.transfer_split.addWidget(transfer);self.speed_graph=SpeedGraph();self.transfer_split.addWidget(self.speed_graph);self.transfer_split.setSizes([570,340]);self.transfer_split.setStretchFactor(0,2);self.transfer_split.setStretchFactor(1,1)
        self.tabs=QTabWidget();self.sections.addWidget(self.tabs);self.sections.setSizes([205,180,405]);self.sections.setStretchFactor(0,0);self.sections.setStretchFactor(1,0);self.sections.setStretchFactor(2,1)
        overview=QWidget();ov=QVBoxLayout(overview);ov.setContentsMargins(3,3,3,3);self.groups=folder_tree();group_tools=QHBoxLayout();group_tools.addStretch(1);group_expand=QPushButton('Expandir todo');group_collapse=QPushButton('Contraer todo');group_tools.addWidget(group_expand);group_tools.addWidget(group_collapse);group_expand.clicked.connect(self.groups.expandAll);group_collapse.clicked.connect(self.groups.collapseAll);ov.addLayout(group_tools);ov.addWidget(self.groups);self.states=QLabel('');self.states.setWordWrap(True);ov.addWidget(self.states);self.tabs.addTab(overview,'Carpetas')
        files=QWidget();fl=QVBoxLayout(files);fl.setContentsMargins(3,3,3,3);filters=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText('Buscar ruta o nombre…');self.search.textChanged.connect(self.render_files);filters.addWidget(self.search,1);self.filter=QComboBox();self.filter.addItems(['Todos','Pendientes','Verificados','Conflictos','Solo NAS','Errores']);self.filter.currentTextChanged.connect(self.render_files);filters.addWidget(self.filter);fl.addLayout(filters);self.files=table(['Archivo','Tamaño','Estado','Detalle']);fl.addWidget(self.files);self.file_note=QLabel('');fl.addWidget(self.file_note);self.tabs.addTab(files,'Archivos')
        history=QWidget();hl=QVBoxLayout(history);hl.setContentsMargins(3,3,3,3);self.history_search=QLineEdit();self.history_search.setPlaceholderText('Buscar en los archivos respaldados…');self.history_search.textChanged.connect(self.render_history);hl.addWidget(self.history_search);self.history=table(['Archivo original','Tamaño','Verificado el','Equipo','Destino / SHA-256']);self.history.setColumnWidth(2,150);self.history.setColumnWidth(4,350);hl.addWidget(self.history);self.history_note=QLabel('');self.history_note.setWordWrap(True);hl.addWidget(self.history_note);self.tabs.addTab(history,'Inventario destino')
        issues=QWidget();il=QVBoxLayout(issues);il.setContentsMargins(3,3,3,3);self.issue_tabs=QTabWidget();il.addWidget(self.issue_tabs)
        conflicts=QWidget();cl=QVBoxLayout(conflicts);cl.setContentsMargins(3,3,3,3)
        toolbar=QHBoxLayout();self.conflict_count=plain_label('Conflictos');toolbar.addWidget(self.conflict_count,1)
        expand=QPushButton('Expandir todo');collapse=QPushButton('Contraer todo');toolbar.addWidget(expand);toolbar.addWidget(collapse);cl.addLayout(toolbar)
        self.conflict_tree=ConflictTree();cl.addWidget(self.conflict_tree,1);expand.clicked.connect(self.conflict_tree.expandAll);collapse.clicked.connect(self.conflict_tree.collapseAll)
        actions=QHBoxLayout();self.conflict_note=plain_label();self.conflict_note.setWordWrap(True);actions.addWidget(self.conflict_note,1)
        self.reset_conflicts=QPushButton('Restablecer');self.reset_conflicts.clicked.connect(self.conflict_tree.reset_decisions);actions.addWidget(self.reset_conflicts)
        self.apply_conflicts=QPushButton('Aplicar decisiones');self.apply_conflicts.clicked.connect(self.submit_conflicts);actions.addWidget(self.apply_conflicts);cl.addLayout(actions)
        self.conflict_tree.changed.connect(self.refresh_conflict_controls);self.issue_tabs.addTab(conflicts,'Conflictos')
        self.errors=QPlainTextEdit();self.errors.setReadOnly(True);self.issue_tabs.addTab(self.errors,'Avisos técnicos');self.tabs.addTab(issues,'Avisos y errores')
        self.logview=QPlainTextEdit();self.logview.setReadOnly(True);self.tabs.addTab(self.logview,'Registro local');self.tabs.currentChanged.connect(self.refresh_tab)
        self.footer=plain_label();self.footer.setWordWrap(True);set_pixel_font(self.footer,11);body.addWidget(self.footer)
        self.layout_settings=QSettings(str(DATA/'layout.ini'),QSettings.Format.IniFormat)
        self.layout_objects={'sidebar':self.main_split,'sections':self.sections,'transfer':self.transfer_split,'groups_tree_v2':self.groups.header(),'files':self.files.horizontalHeader(),'history':self.history.horizontalHeader(),'conflicts_tree':self.conflict_tree.header()}
        for name,obj in self.layout_objects.items():
            saved=self.layout_settings.value(name)
            if saved is not None:obj.restoreState(saved)
        self.layout_timer=QTimer(self);self.layout_timer.setSingleShot(True);self.layout_timer.timeout.connect(self.save_layout)
        for sp in (self.main_split,self.sections,self.transfer_split):sp.splitterMoved.connect(self.schedule_layout)
        for header in (self.groups.header(),self.files.horizontalHeader(),self.history.horizontalHeader(),self.conflict_tree.header()):header.sectionResized.connect(self.schedule_layout);header.sectionMoved.connect(self.schedule_layout);header.sortIndicatorChanged.connect(self.schedule_layout)
        for widget,render in ((self.files,self.render_files),(self.history,self.render_history)):
            header=widget.horizontalHeader();header.setSectionsClickable(True);header.setSortIndicatorShown(True)
            if self.layout_settings.value('files' if widget is self.files else 'history') is None:header.setSortIndicator(0,Qt.SortOrder.AscendingOrder)
            header.sortIndicatorChanged.connect(render)
        self.groups.itemExpanded.connect(self.save_tree_expansion);self.groups.itemCollapsed.connect(self.save_tree_expansion)
        geom=self.layout_settings.value('geometry')
        if geom is not None:self.restoreGeometry(geom)
        self.create_tray()
        self.timer=QTimer(self);self.timer.timeout.connect(self.render);self.timer.start(100)
        self.request_timer=QTimer(self);self.request_timer.timeout.connect(self.poll_requests);self.request_timer.start(1000)
        self.theme=QComboBox();self.theme.addItems(['Automático','Claro','Oscuro']);self.theme.setCurrentText(load_theme());self.theme.currentTextChanged.connect(self.change_theme);sidebar.addWidget(QLabel('Apariencia'));sidebar.addWidget(self.theme)
        b=QPushButton('Buscar actualizaciones');b.clicked.connect(self.manual_check);sidebar.addWidget(b)
        options=QPushButton('Opciones de actualización…');options.clicked.connect(self.update_settings);sidebar.addWidget(options)
        self.update_note=QLabel('v'+__version__);self.update_note.setWordWrap(True);sidebar.addWidget(self.update_note)
        self.sidebar_update_bar=QProgressBar();self.sidebar_update_bar.setRange(0,100);self.sidebar_update_bar.hide();sidebar.addWidget(self.sidebar_update_bar)
        self.update_busy=False;self.pending_update=None;self.update_draining=False;self.update_manual=False;self.update_backoff=0.;self.update_dialog=None;self.update_status=None;self.update_helper=None;self.update_handoff_deadline=0.;self.bridge.release.connect(self.update_result);self.bridge.update_progress.connect(self.show_update_progress)
        self.update_timer=QTimer(self);self.update_timer.timeout.connect(self.check_update);self.update_timer.start(updater.POLL_MS);QTimer.singleShot(3000,self.check_update)
        self.drain_timer=QTimer(self);self.drain_timer.timeout.connect(self.drain_update)
        self.accent_timer=QTimer(self);self.accent_timer.timeout.connect(self.refresh_theme);self.accent_timer.start(2000)
        self.populate()
        for p in self.profiles:self.workers[p.id]=Worker(p,self.bridge)
        if not tray_start or not self.tray.isVisible():self.show()
    def create_tray(self):
        self.tray=QSystemTrayIcon(icon(),self);self.tray.setToolTip(APP);self._tray_icon_key=None;self._tray_tooltip=None
        self.tray_menu=QMenu(self);self.tray_menu.setToolTipsVisible(True)
        panel=QWidget();panel.setMinimumWidth(270);panel.setMaximumWidth(360);layout=QVBoxLayout(panel);layout.setContentsMargins(10,8,10,8);layout.setSpacing(4)
        row=QHBoxLayout();self.tray_pilot=Pilot();row.addWidget(self.tray_pilot);self.tray_profile=emphasize(plain_label(APP));self.tray_profile.setWordWrap(True);row.addWidget(self.tray_profile,1);layout.addLayout(row)
        self.tray_phase=plain_label('Sin perfiles');self.tray_phase.setWordWrap(True);layout.addWidget(self.tray_phase)
        self.tray_progress=QProgressBar();self.tray_progress.setRange(0,1000);self.tray_progress.setFormat('Sin datos');layout.addWidget(self.tray_progress)
        self.tray_detail=plain_label('');self.tray_detail.setWordWrap(True);layout.addWidget(self.tray_detail);self.tray_speed=plain_label('Velocidad: —');layout.addWidget(self.tray_speed);self.tray_eta=plain_label('Restante: —');layout.addWidget(self.tray_eta);self.tray_extra=plain_label('');self.tray_extra.setWordWrap(True);layout.addWidget(self.tray_extra)
        action=QWidgetAction(self.tray_menu);action.setDefaultWidget(panel);self.tray_menu.addAction(action);self.tray_menu.addSeparator()
        def add(text,fn):
            action=self.tray_menu.addAction(text);action.triggered.connect(fn);return action
        add('Mostrar aplicación',self.show_window)
        self.tray_pause=add('Pausar perfil mostrado',lambda:self.tray_command(self.toggle_pause))
        self.tray_dest=add('Abrir destino',lambda:self.tray_command(self.open_folder))
        self.tray_source=add('Abrir carpeta de origen',lambda:self.tray_command(self.open_source))
        self.tray_audit=add('Verificar respaldo mostrado…',lambda:self.tray_command(self.request_audit,show=True))
        self.tray_errors=add('Ver avisos y errores',lambda:self.tray_command(lambda:self.tabs.setCurrentIndex(3),show=True))
        self.tray_menu.addSeparator();add('Buscar actualizaciones',self.manual_check);add('Opciones de actualización…',lambda:(self.show_window(),self.update_settings()))
        self.tray_menu.addSeparator();add('Salir (detener respaldos)',self.quit)
        self.tray.setContextMenu(self.tray_menu);self.tray_menu.aboutToShow.connect(self.prepare_tray_menu)
        self.tray.activated.connect(self.tray_activated);self.tray.show()
    def tray_profile_choice(self):
        # Do not let a selected idle profile hide a transfer/error in another profile.
        ranks={'error':4,'active':3,'waiting':2,'paused':1,'ready':0,'unknown':-1}
        def key(p):return (ranks[profile_status(display_snapshot(self.snapshots.get(p.id,{}),time.monotonic()),not p.automatic)],p.id==self.current_id)
        return max(self.profiles,key=key,default=None)
    def prepare_tray_menu(self):
        self._tray_display_id=None;self.render_tray()
    def render_tray(self):
        p=self.tray_profile_choice()
        if self.tray_menu.isVisible() and getattr(self,'_tray_display_id',None):
            p=next((x for x in self.profiles if x.id==self._tray_display_id),p)
        self._tray_display_id=p.id if p else None
        d=display_snapshot(self.snapshots.get(p.id,{}),time.monotonic()) if p else {};state=profile_status(d,not p.automatic) if p else 'unknown';data=tray_summary(d)
        phase=('Pausado' if not d and not p.automatic else data['state']) if p else 'Sin perfiles';name=p.name if p else APP
        # Native tooltip limits vary; put the most useful information first.
        tooltip=f'{name[:26]}\n{phase[:39]}\n{data["progress"]}\n{data["speed"]} · {data["eta"]}' if p else APP+' · Sin perfiles'
        if getattr(self,'update_status',None):
            phase,pct=self.update_status;state='active';name=APP;tooltip=f'Actualizando Backup Desk · {pct}%\n{phase}';data={**data,'frac':pct/100,'known':True,'progress':phase,'speed':'','eta':''}
        if tooltip!=self._tray_tooltip:self.tray.setToolTip(tooltip[:127]);self._tray_tooltip=tooltip
        pal=self.palette();key=(state,pilot_color(state,pal).name())
        if key!=self._tray_icon_key:self.tray.setIcon(status_icon(state,pal));self._tray_icon_key=key
        self.tray_pilot.set_state(state,phase);self.tray_profile.setText(name);self.tray_phase.setText(phase)
        self.tray_progress.setValue(round(data['frac']*1000));self.tray_progress.setFormat(f'{data["frac"]*100:.0f} % · actualización' if getattr(self,'update_status',None) else f'{data["frac"]*100:.1f} % verificado' if data['known'] else 'Sin datos')
        self.tray_detail.setText(data['progress']);self.tray_speed.setText(data['speed']);self.tray_eta.setText(data['eta'])
        active_count=sum(profile_status(display_snapshot(self.snapshots.get(x.id,{}),time.monotonic()),not x.automatic)=='active' for x in self.profiles)
        errors_count=sum(profile_status(display_snapshot(self.snapshots.get(x.id,{}),time.monotonic()),not x.automatic)=='error' for x in self.profiles)
        extra=f'{len(self.profiles)} perfiles · {active_count} activos · {errors_count} con avisos. Acciones sobre el perfil mostrado.' if len(self.profiles)>1 else ''
        if d.get('conflicts') or d.get('errors') or d.get('states',{}).get('Error',0):extra=('Hay avisos o conflictos en este respaldo. '+extra).strip()
        if d.get('remote_active') or d.get('remote_reported'):extra=('Equipo remoto: '+str(d.get('host','—'))+(' · Pausa solo local. ' if d.get('remote_active') else ' · Última actividad anunciada. ')+extra).strip()
        self.tray_extra.setText(extra);self.tray_extra.setVisible(bool(extra))
        if p:
            w=self.workers.get(p.id);paused=not p.automatic or bool(w and (w.paused.is_set() or w.stop.is_set()))
            self.tray_pause.setText('Reanudar perfil mostrado' if paused else 'Pausar perfil mostrado')
        for a in (self.tray_dest,self.tray_errors):a.setEnabled(bool(p))
        for a in (self.tray_pause,self.tray_audit):a.setEnabled(bool(p and self.workers.get(p.id) and not self.update_draining))
        self.tray_source.setEnabled(bool(p and d.get('source')))
    def tray_command(self,fn,show=False):
        # Resolve the profile displayed when the menu opened, not whichever
        # profile becomes most active while the user is moving the pointer.
        p=next((p for p in self.profiles if p.id==getattr(self,'_tray_display_id',None)),None)
        if not p:return
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole)==p.id:self.list.setCurrentRow(i);break
        if show:self.show_window()
        fn()
    def open_source(self):
        path=self.snapshots.get(self.current_id,{}).get('source')
        if not path:return
        self.open_path(path)
    def open_path(self,path):
        try:
            if io.WINDOWS:os.startfile(str(path))
            else:
                import subprocess;subprocess.Popen(['xdg-open',str(path)])
        except OSError as e:QMessageBox.warning(self,APP,str(e))

    def schedule_layout(self,*_):self.layout_timer.start(350)
    def save_layout(self):
        for name,obj in self.layout_objects.items():self.layout_settings.setValue(name,obj.saveState())
        self.layout_settings.setValue('geometry',self.saveGeometry());self.layout_settings.sync()
    def save_tree_expansion(self,*_):
        profile=getattr(self.groups,'_profile',None)
        if not profile:return
        stack=[self.groups.topLevelItem(i) for i in range(self.groups.topLevelItemCount())];paths=[]
        while stack:
            item=stack.pop()
            if item.isExpanded():paths.append(item.data(0,Qt.ItemDataRole.UserRole))
            stack.extend(item.child(i) for i in range(item.childCount()))
        self.layout_settings.setValue('tree/'+profile,json.dumps(paths,ensure_ascii=False));self.schedule_layout()
    def nas_only_records(self,d):
        cache=getattr(self,'_nas_only_cache',None)
        if cache is None or cache[0] is not d:
            cache=(d,inventory_only(d));self._nas_only_cache=cache
        return cache[1]
    def render_groups(self,d):
        profile=self.current_id;expanded=None
        if profile:
            raw=self.layout_settings.value('tree/'+profile)
            if raw is not None:
                try:expanded=set(json.loads(raw))
                except (ValueError,TypeError):pass
        p=self.selected();groups=folder_rows(d)
        source_paths={g['path'] for g in d.get('groups',[]) if g.get('path')}
        fill_tree(self.groups,groups,profile,expanded,p.folder_priorities if p else {},self.change_priority if p and not self.update_draining else None,source_paths)
    def change_priority(self,profile,path,value):
        p=self.selected()
        if not p or p.id!=profile or self.update_draining:return
        counts=folder_counts(g['path'] for g in self.snapshots.get(profile,{}).get('groups',[]) if g.get('path'))
        n=counts.get(path.casefold(),0)
        if n<2 or not 0<=value<n:
            self.groups._rows=None;return
        priorities=dict(p.folder_priorities)
        if value:priorities[path.casefold()]=value
        else:priorities.pop(path.casefold(),None)
        new=replace(p,folder_priorities=priorities).validate();profiles=[new if x.id==p.id else x for x in self.profiles]
        try:save_settings(profiles)
        except OSError as ex:
            self.groups._rows=None;QMessageBox.warning(self,APP,str(ex));return
        self.profiles=profiles
        w=self.workers.get(p.id)
        if w:w.engine.profile=new;w.engine.wake_discovery.set()
        item=self.groups._folder_items.get(path)
        if item is not None:item.setData(6,SORT_ROLE,value)
        self.groups._rows=None
    def refresh_theme(self):apply_theme(QApplication.instance(),self.theme.currentText())
    def change_theme(self,theme):
        atomic_json(DATA/'theme.json',{'theme':theme});apply_theme(QApplication.instance(),theme)
    def update_settings(self):
        if self.update_busy or self.update_draining:return
        try: d=updater.settings()
        except (OSError,ValueError): d=updater.defaults()
        dialog=QDialog(self);dialog.setWindowTitle('Opciones de actualización');layout=QVBoxLayout(dialog)
        enabled=QCheckBox('Buscar e instalar actualizaciones automáticamente');enabled.setChecked(bool(d['enabled']));layout.addWidget(enabled)
        repo=QLineEdit(d['repo']);repo.setReadOnly(updater.official_build())
        if not updater.official_build():
            advanced=QGroupBox('Repositorio personalizado (desarrollo)');advanced.setCheckable(True);advanced.setChecked(False);advanced_layout=QVBoxLayout(advanced);advanced_layout.addWidget(repo);repo.setVisible(False);advanced.toggled.connect(repo.setVisible);layout.addWidget(advanced)
        else:layout.addWidget(plain_label('Canal estable oficial de Backup Desk'))
        note=plain_label('Comprobación en segundo plano cada 3 minutos. Las versiones oficiales solo utilizan el repositorio oficial.');note.setWordWrap(True);layout.addWidget(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        try: updater.configure(repo.text().strip(),enabled.isChecked())
        except (OSError,ValueError) as ex:QMessageBox.warning(self,APP,str(ex));return
        self.check_update()
    def manual_check(self):
        self.check_update(manual=True)
    def check_update(self,manual=False):
        if self.update_busy or self.pending_update or self.closing:return
        if time.monotonic()<self.update_backoff:
            if manual:self.update_note.setText('GitHub limitó las consultas. Reintenta más tarde.')
            return
        try: d=updater.settings()
        except (OSError,ValueError) as ex:self.update_note.setText(str(ex));return
        if not d['repo'] or not (d['enabled'] or manual):return
        if not updater.installed():self.update_note.setText('Instala en App para actualizar automáticamente');return
        self.update_busy=True;self.update_manual=manual;self.update_note.setText('Buscando actualización…')
        def run():
            try:
                r=updater.latest(d['repo']); self.bridge.release.emit((r,updater.download(r,self.bridge.update_progress.emit),d['repo']) if r else None,None)
            except Exception as ex:self.bridge.release.emit(None,ex)
        threading.Thread(target=run,daemon=True).start()
    def tray_activated(self,reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.update_status and (not self.isVisible() or self.isMinimized()):
                self.open_update_progress()
            else:self.show_window()
    def open_update_progress(self):
        if not self.update_status:return
        if self.update_dialog is None:
            # Unparented: clicking the tray opens only the progress dialog.
            dialog=QDialog();dialog.setWindowIcon(icon());dialog.setWindowTitle('Actualizando Backup Desk');dialog.resize(420,110)
            layout=QVBoxLayout(dialog);self.update_label=plain_label();self.update_label.setWordWrap(True);layout.addWidget(self.update_label)
            self.update_bar=QProgressBar();self.update_bar.setRange(0,100);layout.addWidget(self.update_bar);self.update_dialog=dialog
        self.refresh_update_progress();self.update_dialog.show();self.update_dialog.raise_();self.update_dialog.activateWindow()
    def refresh_update_progress(self):
        if self.update_dialog is not None and self.update_status:
            phase,pct=self.update_status;self.update_label.setText(phase+' · progreso por etapas');self.update_bar.setValue(pct)
    def show_update_progress(self,phase,done,total):
        if self.closing:return
        pct=updater.progress_percent(phase,done,total)
        self.update_status=(phase,pct);self.update_note.setText(f'{phase} · {pct}%')
        self.sidebar_update_bar.setValue(pct);self.sidebar_update_bar.show()
        self.refresh_update_progress();self.render_tray()
    def close_update_progress(self):
        self.update_status=None
        self.sidebar_update_bar.hide()
        if self.update_dialog is not None:
            self.update_dialog.close();self.update_dialog.deleteLater();self.update_dialog=None
        self.render_tray()
    def update_result(self,result,error):
        self.update_busy=False
        if error:
            self.close_update_progress();self.update_note.setText('Actualización: '+str(error))
            if isinstance(error,updater.UpdateThrottled):self.update_backoff=time.monotonic()+error.seconds
            logging.warning('Actualización: %s',error)
            return
        if not result:
            self.close_update_progress();self.update_note.setText('v'+__version__+' · Al día');return
        try:
            configured=updater.settings()
            if (not configured['enabled'] and not self.update_manual) or configured['repo']!=result[2]:
                self.close_update_progress();self.update_note.setText('Configuración de actualización cambiada');return
        except (OSError,ValueError):self.close_update_progress();return
        if self.command_context is not None:
            self.close_update_progress();self.update_note.setText('Actualización disponible · solicitud de almacenamiento en curso');return
        self.pending_update=result;self.update_draining=True
        self.show_update_progress('Actualización '+result[0]['tag']+' · esperando que termine el archivo en curso',0,0)
        for w in self.workers.values():w.engine.finish_file.set()
        self.drain_timer.start(500)
    def drain_update(self):
        if self.command_context is not None or any(w.thread.is_alive() for w in self.workers.values()):return
        work=self.pending_update[1]
        if self.update_helper is None:
            self.save_layout()
            try:
                self.update_helper=updater.launch_update(work,show_window=self.isVisible() and not self.isMinimized(),show_progress=bool(self.update_dialog and self.update_dialog.isVisible()))
                self.update_handoff_deadline=time.monotonic()+15
            except Exception as ex:self.abort_update_handoff(ex)
            return
        # Keep the original icon alive until the replacement helper has created
        # its tray icon. The helper does not touch App until this process exits.
        if (work/'handoff.ready').is_file() and self.update_helper.poll() is None:
            self.drain_timer.stop();self.closing=True;self.close_update_progress();self.tray.hide();QApplication.instance().quit();return
        if self.update_helper.poll() is not None or time.monotonic()>self.update_handoff_deadline:
            if self.update_helper.poll() is None:self.update_helper.terminate()
            self.abort_update_handoff('No se pudo iniciar el asistente de actualización; se conserva esta versión.')
    def abort_update_handoff(self,error):
        self.drain_timer.stop();self.update_helper=None;self.close_update_progress();self.update_note.setText(str(error));self.pending_update=None;self.update_draining=False;self.setEnabled(True)
        self.workers={p.id:Worker(p,self.bridge) for p in self.profiles}
    def persist(self):
        try:save_settings(self.profiles)
        except OSError as e:QMessageBox.critical(self,APP,f'No se guardó la configuración: {e}')
    def populate(self,select_id=None):
        self.list.blockSignals(True);self.list.clear()
        for p in self.profiles:
            item=QListWidgetItem(p.name);item.setData(Qt.ItemDataRole.UserRole,p.id);item.setToolTip(str(p.destination));self.list.addItem(item)
        idx=next((i for i,p in enumerate(self.profiles) if p.id==select_id),0)
        if self.profiles:self.list.setCurrentRow(idx)
        self.list.blockSignals(False);self.select(self.list.currentItem(),None)
    def selected(self):return next((p for p in self.profiles if p.id==self.current_id),None)
    def select(self,item,_=None):
        pid=item.data(Qt.ItemDataRole.UserRole) if item else None
        if pid!=self.current_id:
            for table_widget in (self.files,self.history):
                table_widget.selectionModel().clear();table_widget._rows=None
        self.current_id=pid;self.last_table=0;self.speed_graph.reset();self.render(force=True);self.render_errors()
    def unique(self,p,ignore=None):
        for old in self.profiles:
            if old.id!=ignore and str(old.destination).casefold()==str(p.destination).casefold():raise ValueError('Ya existe un perfil local con ese destino.')
        return p
    def add(self):
        if self.update_draining or self.command_context is not None:return
        d=ProfileDialog(self)
        if d.exec():
            try:p=self.unique(d.profile)
            except ValueError as e:QMessageBox.warning(self,APP,str(e));return
            if d.policy!=Policy():
                desired=d.policy
                self.start_project_command('create',p,lambda:project_requests.initialize_policy(p,desired));return
            self.finish_add(p)
    def finish_add(self,p):
        self.profiles.append(p);self.persist();self.workers[p.id]=Worker(p,self.bridge);self.populate(p.id)
    def attach_backup(self):
        if self.update_draining or self.command_context is not None:return
        folder=QFileDialog.getExistingDirectory(self,'Abrir carpeta de respaldo existente','Z:\\')
        if not folder:return
        try:p=self.unique(Profile.from_backup(folder))
        except (OSError,ValueError,TypeError,KeyError) as e:QMessageBox.warning(self,APP,str(e));return
        self.profiles.append(p);self.persist();self.workers[p.id]=Worker(p,self.bridge);self.populate(p.id)
    def stop_worker(self,p):
        w=self.workers.get(p.id)
        if not w:return True
        w.stop.set();w.thread.join(timeout=0.3)
        if w.thread.is_alive():
            QMessageBox.information(self,APP,'El motor está cerrando una operación de disco/red. Repite esta acción cuando se haya detenido.');return False
        self.workers.pop(p.id,None);return True
    def edit(self):
        if self.update_draining or self.command_context is not None:return
        p=self.selected()
        if not p:return
        if self.project_busy(p.id):
            self.show_pending_policy(p);return
        self.start_project_command('read_policy',p,lambda:project_requests.current_policy(p))
    def edit_loaded(self,p,info):
        if self.update_draining or p not in self.profiles:return
        if self.project_busy(p.id):self.show_pending_policy(p);return
        d=ProfileDialog(self,p,info)
        if not d.exec():return
        try:new=self.unique(d.profile,p.id)
        except ValueError as e:QMessageBox.warning(self,APP,str(e));return
        changed=info is not None and d.policy!=info[0]
        if changed and (new.identity!=p.identity or new.destination!=p.destination):
            QMessageBox.warning(self,APP,'Guarda primero el cambio de destino/origen y vuelve a editar su política compartida.');return
        if (changed or new!=p) and self.project_busy(p.id):
            QMessageBox.warning(self,APP,'Hay una solicitud compartida pendiente de confirmar.');return
        if new!=p and not self.stop_worker(p):return
        if changed:
            desired=d.policy
            def submit():
                if info[2]:return project_requests.enqueue(new,'policy',asdict(desired),info[1])
                project_requests.initialize_policy(new,desired);return None
            self.start_project_command('save_policy',p,submit,(new,asdict(desired),info[1]));return
        if new!=p:self.finish_edit(p,new)
    def finish_edit(self,p,new):
        self.profiles[self.profiles.index(p)]=new;self.snapshots.pop(p.id,None);self.persist();self.workers[new.id]=Worker(new,self.bridge);self.populate(new.id)
    def restore_request_tracking(self):
        try: stored=read_json(DATA/'project-requests.json',{})
        except (OSError,ValueError,TypeError):return
        if not isinstance(stored,dict):return
        valid_ids={p.id for p in self.profiles}
        for pid,row in stored.items():
            if pid not in valid_ids or not isinstance(row,list) or len(row) not in (2,3):continue
            ident,label=row[:2]
            if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident) or label not in ('Política','Decisiones'):continue
            self.pending_requests[pid]=(ident,label)
            if len(row)==3 and isinstance(row[2],dict) and row[2].get('id')==ident:self.request_payloads[pid]=row[2]
            self.request_notes[pid]=label+' pendiente de confirmación en el destino.'
    def save_request_tracking(self):
        try: DATA.mkdir(parents=True,exist_ok=True);atomic_json(DATA/'project-requests.json',{pid:[*entry,self.request_payloads.get(pid,{})] for pid,entry in self.pending_requests.items()})
        except OSError:logging.warning('No se pudo guardar seguimiento local de solicitudes',exc_info=True)
    def start_project_command(self,kind,p,fn,extra=None):
        if self.command_context is not None:return False
        self.command_context=(kind,p,extra);bridge=self.bridge
        def run():
            try:value=fn();error=None
            except Exception as ex: value=None;error=str(ex) or type(ex).__name__;logging.warning('Solicitud de respaldo: %s',error,exc_info=True)
            bridge.project_command.emit(value,error)
        self.command_thread=threading.Thread(target=run,daemon=True,name='backup-project-command');self.command_thread.start()
        self.render_errors();return True
    def project_command_done(self,value,error):
        if self.command_context is None:return
        kind,p,extra=self.command_context;self.command_context=None;self.command_thread=None
        if kind=='read_policy':
            if error:QMessageBox.warning(self,APP,'No se pudo leer la política compartida. Solo se podrán editar los ajustes locales.\n'+error)
            self.edit_loaded(p,None if error else value)
        elif kind=='create':
            if error:QMessageBox.warning(self,APP,error)
            else:self.finish_add(p)
        elif kind=='save_policy':
            if error:
                self.request_notes[p.id]='No se pudo confirmar el cambio de configuración: '+error
                if p.id not in self.workers:self.workers[p.id]=Worker(p,self.bridge)
                QMessageBox.warning(self,APP,error)
            else:
                new,desired,revision=extra
                if new!=p:self.finish_edit(p,new)
                if value:
                    self.pending_requests[p.id]=(value,'Política');self.request_payloads[p.id]={'id':value,'kind':'policy','payload':desired,'revision':revision,'stage':'queued'}
                    self.request_notes[p.id]='Política enviada; esperando reconciliación.'
                else:self.request_notes[p.id]='Política inicial guardada.'
        elif kind=='decisions':
            if error:self.request_notes[p.id]='No se pudo confirmar el envío: '+error;QMessageBox.warning(self,APP,error)
            else:
                self.pending_requests[p.id]=(value,'Decisiones');self.request_payloads[p.id]={'id':value,'kind':'decisions','payload':extra,'revision':extra[0]['revision'],'stage':'queued'}
                self.conflict_tree.submitted(extra,p.id);self.request_notes[p.id]='Decisiones enviadas; esperando reconciliación.'
        if kind in ('save_policy','decisions') and not error:
            w=self.workers.get(p.id)
            if w:w.engine.wake_reconciliation.set()
            self.save_request_tracking()
        self.poll_requests();self.render_errors()
    def project_busy(self,pid):
        return bool(pid in self.pending_requests or self.shared_requests.get(pid))
    def active_project_requests(self,pid):
        shared=dict(self.shared_requests.get(pid,{}))
        local=self.request_payloads.get(pid)
        if local:shared.setdefault(local['id'],local)
        return list(shared.values())
    def show_pending_policy(self,p):
        requests=self.active_project_requests(p.id)
        desired=next((x.get('payload') for x in requests if x.get('kind')=='policy'),None)
        raw=desired or self.snapshots.get(p.id,{}).get('policy')
        if not isinstance(raw,dict):
            QMessageBox.information(self,APP,'Hay una solicitud compartida pendiente; espera al inventario confirmado.');return
        try:policy=Policy(**raw).validate()
        except (ValueError,TypeError):return
        dialog=QDialog(self);dialog.setWindowTitle('Configuración pendiente de reconciliación');dialog.resize(720,460)
        layout=QVBoxLayout(dialog);note=plain_label('Configuración solicitada (todavía no confirmada).' if desired else 'Configuración de solo lectura durante la ejecución de decisiones.');note.setWordWrap(True);layout.addWidget(note)
        editor=PolicyEditor(policy);editor.setEnabled(False);layout.addWidget(editor)
        b=QPushButton('Cerrar');b.clicked.connect(dialog.accept);layout.addWidget(b)
        timer=QTimer(dialog)
        def refresh_note():
            if not self.project_busy(p.id):note.setText('Solicitud terminada. Cierra y vuelve a abrir para editar los valores confirmados.');timer.stop()
            elif self.request_health.get(p.id) is False:note.setText('Solicitud pendiente; no se puede confirmar la comunicación con el destino. Los cambios siguen bloqueados.')
        timer.timeout.connect(refresh_note);timer.start(500);dialog.exec();timer.stop()
    def poll_requests(self):
        if self.update_draining:return
        changed=False
        for p in self.profiles:
            pid=p.id;known=self.shared_requests.get(pid,{})
            ids=set(known)
            if pid in self.pending_requests:ids.add(self.pending_requests[pid][0])
            ids=tuple(sorted(ids));budget=read_budget(p.destination)
            slot=self.request_slots.get(pid)
            if slot is None or slot.budget is not budget:
                slot=self.request_slots[pid]=PollSlot(budget)
            obs=slot.poll((str(p.destination),p.identity,ids),lambda p=p,ids=ids:project_requests.monitor(p,ids),2 if ids else 5,15)
            if not isinstance(obs.value,dict) or obs.error:
                if obs.error:
                    changed|=self.request_health.get(pid) is not False;self.request_health[pid]=False
                if obs.error and self.project_busy(pid):
                    note='Solicitud pendiente; no se ha podido confirmar el estado compartido. Se reintentará.'
                    changed|=self.request_notes.get(pid)!=note;self.request_notes[pid]=note
                continue
            changed|=self.request_health.get(pid) is not True;self.request_health[pid]=True
            active={v['id']:v for v in obs.value['active']};receipts=obs.value['receipts'];updated={**known,**active}
            local=self.request_payloads.get(pid)
            if local and local['id'] not in updated:updated[local['id']]=local
            snap=self.snapshots.get(pid,{})
            for ident in set(updated)|set(ids):
                if ident in active:continue
                receipt=receipts.get(ident)
                legacy=bool(receipt and 'stage' not in receipt and snap.get('source_inventory_complete') and not snap.get('inventory_reconciling') and snap.get('inventory_time',0)>=receipt.get('time',0) and (not snap.get('shared') or snap.get('inventory_read_ok')))
                if not legacy and not project_requests.confirmed_in_inventory(snap,receipt,updated.get(ident),obs.value.get('revision')):
                    continue
                updated.pop(ident,None)
                if self.pending_requests.get(pid,(None,))[0]==ident:
                    self.pending_requests.pop(pid,None);self.request_payloads.pop(pid,None);self.save_request_tracking()
                self.request_notes[pid]=('Acuse de versión anterior; consulta el inventario reconciliado.' if legacy else receipt['message']);changed=True
            if known!=updated:changed=True;self.shared_requests[pid]=updated
        if changed:self.render_errors()
        else:self.refresh_conflict_controls()
    def submit_conflicts(self):
        p=self.selected();rows=self.conflict_tree.decisions()
        if not p or not rows or self.conflict_tree.locked or self.update_draining or self.command_context is not None or self.project_busy(p.id) or self.request_health.get(p.id) is False:return
        if QMessageBox.question(self,APP,f'¿Enviar {len(rows)} decisiones? Se revalidarán con el origen y la política actual antes de modificar el destino.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        revisions={r.get('revision') for r in rows}
        if len(revisions)!=1:QMessageBox.warning(self,APP,'Revisiones incompatibles; actualiza el inventario.');return
        if self.project_busy(p.id) or self.conflict_tree.locked:return
        revision=revisions.pop();self.start_project_command('decisions',p,lambda:project_requests.enqueue(p,'decisions',rows,revision),rows)
    def refresh_conflict_controls(self):
        tree=self.conflict_tree;pending=len(tree.decisions());rows=list(tree.rows.values());manual=sum(bool(r.get('editable')) for r in rows)
        self.conflict_count.setText(f'{len(rows)} conflictos · {manual} manuales · {len(rows)-manual} automáticos / revisión')
        busy=self.command_context is not None or self.project_busy(self.current_id) or self.update_draining
        self.apply_conflicts.setEnabled(bool(pending and not busy and not tree.locked and self.request_health.get(self.current_id) is not False));self.reset_conflicts.setEnabled(bool(pending and not busy and not tree.locked))
        note=self.request_notes.get(self.current_id,'')
        active=self.active_project_requests(self.current_id)
        if active:
            policy=any(x.get('kind')=='policy' for x in active)
            registered=any(x.get('stage') in ('registered','reconciled') for x in active)
            if all(x.get('stage')=='reconciled' for x in active):note='Reconciliación registrada · sincronizando inventario'
            elif registered:
                d=self.snapshots.get(self.current_id,{})
                confirmed=d.get('request_confirmations',{})
                note=('Decisiones procesadas · sincronizando confirmación' if not policy and all(x.get('id') in confirmed for x in active) else ('Aplicando configuración compartida' if policy else 'Ejecutando decisiones'))
            else:
                note='Configuración enviada' if policy else 'Decisiones enviadas'
                d=self.snapshots.get(self.current_id,{})
                if d.get('current'):note+=' · esperando el final del archivo en curso'
                elif not d.get('source') and not d.get('remote_active'):note+=' · esperando un escritor con el origen conectado'
            note+=' · esperando inventario confirmado.'
            if self.request_health.get(self.current_id) is False:note+=' · comunicación con destino pendiente; reintentando.'
        elif self.project_busy(self.current_id):note='Solicitud pendiente de confirmación; acciones bloqueadas.'
        if self.command_context is not None and self.command_context[1].id==self.current_id:
            note={'read_policy':'Consultando configuración…','save_policy':'Enviando configuración…','decisions':'Enviando decisiones…','create':'Creando respaldo…'}.get(self.command_context[0],note)
        elif self.request_health.get(self.current_id) is False:note='Bandeja compartida sin confirmar; se reintentará. Puedes preparar decisiones, pero no enviarlas todavía.'
        elif tree.locked and not note:note='Inventario en reconciliación o sin confirmar; decisiones temporalmente deshabilitadas.'
        elif self.snapshots.get(self.current_id,{}).get('shared') and not note:
            d=self.snapshots[self.current_id]
            note=('Inventario compartido atrasado; las decisiones se comprobarán antes de enviarse y ejecutarse.' if not d.get('inventory_read_ok') or d.get('inventory_lagging') else 'Inventario compartido leído · las decisiones se revalidarán en el escritor.')
        self.conflict_note.setText((note if busy and note else f'{pending} decisiones preparadas'+(' · '+note if note else '')))
        self.project_status.setText(('● '+note) if busy and note else '')
        self.project_status.setVisible(bool(busy and note))
        self.edit_button.setEnabled(self.current_id is not None and self.command_context is None and not self.update_draining)
        self.edit_button.setText('Ver configuración pendiente…' if self.project_busy(self.current_id) else 'Editar perfil…')
    def remove(self):
        if self.update_draining or self.command_context is not None:return
        p=self.selected()
        if not p:return
        if self.project_busy(p.id):
            QMessageBox.warning(self,APP,'Hay una solicitud compartida pendiente; quitar el perfil no la cancelaría.');return
        if QMessageBox.question(self,APP,'¿Quitar este perfil de este ordenador? No se eliminará ningún archivo de la NAS ni del origen.')!=QMessageBox.StandardButton.Yes:return
        if not self.stop_worker(p):return
        self.profiles.remove(p);self.snapshots.pop(p.id,None);self.persist();self.populate()
    def import_profile(self):
        if self.update_draining or self.command_context is not None:return
        f,_=QFileDialog.getOpenFileName(self,'Importar perfil','','Perfiles JSON (*.json)')
        if not f:return
        try:
            import uuid
            d=json.loads(Path(f).read_text(encoding='utf-8'));p=self.unique(replace(Profile.from_dict(d),id=uuid.uuid4().hex))
            self.profiles.append(p);self.persist();self.workers[p.id]=Worker(p,self.bridge);self.populate(p.id)
        except (OSError,ValueError,TypeError) as e:QMessageBox.warning(self,APP,str(e))
    def export_profile(self):
        p=self.selected()
        if not p:return
        f,_=QFileDialog.getSaveFileName(self,'Exportar perfil',p.folder_name+'.json','Perfiles JSON (*.json)')
        if f:
            try:atomic_json(Path(f),p.to_dict())
            except OSError as e:QMessageBox.warning(self,APP,str(e))
    def toggle_pause(self):
        if self.update_draining:return
        p=self.selected();w=self.workers.get(p.id) if p else None
        if not w:return
        if w.stop.is_set():
            if w.thread.is_alive():return
            self.workers[p.id]=Worker(replace(p,automatic=True),self.bridge);paused=False
        else:
            paused=not w.paused.is_set();w.paused.set() if paused else w.paused.clear()
        self.profiles[self.profiles.index(p)]=replace(p,automatic=not paused);self.persist();self.render(force=True)
    def request_audit(self):
        if self.update_draining:return
        p=self.selected();w=self.workers.get(p.id) if p else None
        if not w:return
        if QMessageBox.question(self,APP,'Verificar todo volverá a leer el material original y las copias de la NAS. Puede tardar bastante. ¿Continuar?')==QMessageBox.StandardButton.Yes:w.audit.set();self.message.setText('Verificación completa solicitada. Se ejecutará cuando el disco y la NAS estén disponibles y el perfil no esté pausado.')
    def toggle_startup(self,v):
        try:set_autostart(v)
        except OSError as e:
            self.startup.blockSignals(True);self.startup.setChecked(autostart_enabled());self.startup.blockSignals(False);QMessageBox.warning(self,APP,str(e))
    def open_folder(self):
        p=self.selected()
        if not p:return
        self.open_path(p.destination)
    def nativeEvent(self,eventType,message):
        if sys.platform=='win32':
            try:
                from ctypes.wintypes import MSG
                if bytes(eventType)==b'windows_generic_MSG' and MSG.from_address(int(message)).message==0x0219: # WM_DEVICECHANGE
                    for w in getattr(self,'workers',{}).values(): w.engine.wake_discovery.set()
            except (TypeError,ValueError,AttributeError): pass
        return super().nativeEvent(eventType,message)
    def receive(self,pid,d):
        if pid not in self.workers:return
        self.snapshots[pid]={**d,'_received_at':time.monotonic()}
        p=next((p for p in self.profiles if p.id==pid),None)
        if p and self.completion_notifications.observe(profile_key(p),d):
            self.tray.showMessage(APP,f"{p.name}: {d.get('complete')} archivos respaldados.",QSystemTrayIcon.MessageIcon.Information,3500)
    def render(self,force=False):
        p=self.selected();d=display_snapshot(self.snapshots.get(self.current_id,{}),time.monotonic())
        for b in (self.pause,self.audit,self.open_dest):b.setEnabled(p is not None)
        self.title.setText(p.name if p else 'Tus respaldos');self.message.setText(d.get('message','Selecciona un disco, una carpeta y el destino de almacenamiento.'))
        w=self.workers.get(p.id) if p else None
        local=str(d.get('source') or 'Disco no detectado')
        probe=w.engine.local_probe if w else None
        if probe and time.monotonic()-probe[0]<15:
            if probe[1] is None: local='Disco no detectado' if not probe[2] else 'Identidad local sin confirmar'
            elif str(probe[1])!=d.get('source') or d.get('nas_online') is not True: local=f'{probe[1]} (detectado localmente; NAS por confirmar)'
            else: local=str(probe[1])
        self.paths.setText(f"<b>Origen en este equipo:</b> {escape(local)}<br><b>Destino:</b> {escape(str(p.destination if p else '—'))}")
        self.pause.setText('Reanudar' if w and (w.paused.is_set() or w.stop.is_set()) else 'Pausar')
        phase=d.get('phase','Conectando' if p else 'Crea un perfil para empezar')
        if phase=='Esperando bloqueo de la NAS' and d.get('local_phase')=='Esperando disco':phase='Esperando disco · destino ocupado'
        active=bool(p and not d.get('stale') and (phase.startswith(('Conectando','Esperando NAS','Esperando bloqueo','Escaneando','Preparado','Esperando estabilidad','Actividad remota','Leyendo','Verificando','Comprobando','Copiando','Guardando','Publicando','Registrando','Abriendo','Reparando','Pendientes / esperando'))))
        # NAS waits can legitimately be marked stale; distinguish the local
        # retry operation from any old remote transfer.
        if p and phase.startswith(('Esperando NAS','Esperando bloqueo','Esperando E/S')):active=True
        now=time.monotonic();animation_key=(self.current_id,phase,active)
        if animation_key!=self._phase_animation_key:
            self._phase_animation_key=animation_key;self._phase_animation_start=now
            self.phase.setToolTip(phase)
        self.phase.setText(animated_phase(phase,active,now-self._phase_animation_start));self.activity.setVisible(active)
        total=d.get('bytes',0);verified=d.get('verified',0);files=d.get('files',0);complete=d.get('complete',0);current=d.get('current') or {};speed=current.get('speed',0);n=current.get('bytes',0);ct=current.get('total',0)
        copying=current.get('phase')=='Copiando' and not d.get('stale');writing=(copying or current.get('phase')=='Reparando bloques' and not d.get('stale'))
        self.metrics['bytes'].setText(f'{size(verified)} / {size(total)}' if d else '—');self.metrics['files'].setText(f'{complete:,} / {files:,}' if d else '—');self.metrics['speed'].setText(rate_text(d,'write'));self.metrics['verify_speed'].setText(rate_text(d,'read'));self.metrics['eta'].setText(duration(current_eta(d)))
        self.metrics['eta'].setToolTip('Restante de la fase actual mediante la media móvil correspondiente, o velocidad observada si todavía no hay muestras.');self.metrics['global_eta'].setText(total_eta_text(d));self.metrics['global_eta'].setToolTip('Estimación mediante medias móviles de escritura y relectura SHA-256. Parcial = falta una medición de alguna fase; se muestra el trabajo que ya se puede estimar. No incluye esperas, reintentos, nuevos archivos ni lecturas auxiliares. Última = histórica, no cuenta atrás.')
        self.metrics['nas_only'].setText(str(len(self.nas_only_records(d))) if d.get('source_inventory_complete') else 'Sin comprobar')
        for k,kind in (('speed','write'),('verify_speed','read')):
            rate=clean_metrics(d.get('rates')).get(kind)
            self.metrics[k].setToolTip('Última medición: '+dt(rate['time'])+' · Media móvil: '+size(rate['rate'])+'/s' if rate else 'Sin mediciones históricas')
        online=d.get('nas_online')
        nas_state,nas_text=nas_status(d or {'phase':phase});self.metrics['nas'].setText(nas_text);self.nas_pilot.set_state(nas_state,nas_text);self.metrics['nas'].setToolTip(nas_text)
        self.speed_graph.sample(speed if writing else 0,speed if not d.get('stale') and current.get('phase') in ('Verificando temporal NAS','Verificando copia existente','Verificando NAS') else 0)
        if p and p.hardware_id: self.paths.setToolTip('Identidad del volumen: '+p.volume_id+' · identidad física registrada')
        elif p: self.paths.setToolTip('Identidad del volumen: '+p.volume_id+' · sin número de serie físico registrado')
        frac=verified/total if total else (1 if files and files==complete else 0);self.global_bar.setValue(int(min(1,frac)*1000));self.global_bar.setFormat((f'{frac*100:.1f} % · '+('último inventario' if d.get('stale') or d.get('inventory_lagging') else 'verificado')) if d else 'Sin datos')
        stage=current.get('phase','')
        notes={'Abriendo origen':'Comprobando el disco y que el archivo no esté en uso.', 'Leyendo origen':'Calculando SHA-256 del original para comparar con una copia existente.', 'Comprobando parcial':'Comparando por red el tramo sin checkpoint o que necesita recuperarse.', 'Comprobando checkpoints':'Leyendo y calculando hashes del origen local para aprovechar los tramos registrados en NAS.', 'Comprobando último checkpoint NAS':'Leyendo únicamente el último tramo registrado de la NAS antes de continuar.', 'Reparando bloques':'Reescribiendo únicamente los tramos dañados del temporal. Después se verificará otra vez el archivo completo.', 'Copiando':'Escribiendo el archivo temporal en la NAS.', 'Guardando temporal':'Vaciando los datos pendientes al almacenamiento de red.', 'Verificando temporal NAS':'El temporal ya está escrito en la NAS; todavía no se muestra en su ruta final.', 'Verificando copia existente':'Comparando una copia que ya existe en la NAS.', 'Verificando NAS':'Releyendo los datos de la NAS antes de validar.', 'Publicando copia':'Colocando la copia verificada en su ruta definitiva.', 'Registrando verificación':'Guardando el manifiesto SHA-256 en la NAS.'}
        if current and not d.get('stale'):
            self.current.setText(f"<b>{escape(stage)}</b><br>{escape(str(current.get('file','')))}<br><b>{size(n)} / {size(ct)}</b>"+(f' · {size(speed)}/s' if speed and not writing else '')+(('<br>'+escape(notes[stage])) if stage in notes else ''));self.file_bar.setValue(int(min(1,n/ct)*1000) if ct else 0);self.file_bar.setFormat(f'{100*n/ct:.1f} % · fase actual' if ct else '—')
        else:
            self.current.setText('<b>Último archivo registrado:</b> '+escape(str(current.get('file','')))+' (sin actividad confirmada)' if current else 'Sin transferencia activa');self.file_bar.setValue(0);self.file_bar.setFormat('—')
        self.render_tray()
        self.refresh_conflict_controls()
        self.states.setText('  ·  '.join(f'{k}: {v}' for k,v in sorted(d.get('states',{}).items())));self.footer.setText(f"{'NAS · actividad anunciada reciente de otro equipo' if d.get('remote_active') else 'NAS · actividad anunciada sin confirmar' if d.get('remote_reported') else 'NAS · último estado registrado' if d.get('shared') and d.get('nas_online') else 'Sin actualización actual' if d.get('stale') else 'Estado local'} · Equipo: {d.get('host','—')} · Último escaneo: {dt(d.get('scan_time'))} · Inventario: {dt(d.get('inventory_time',d.get('time')))} · Heartbeat: {dt(d.get('heartbeat_time'))} · Conflictos: {d.get('conflicts',0)}")
        diagnostics=[]
        for channel,info in d.get('monitor_reads',{}).items():
            age=info.get('age'); ok_age=info.get('last_ok_age'); elapsed=info.get('duration',0)
            diagnostics.append(f"{channel}: {'pendiente' if info.get('pending') else 'OK' if info.get('ok') else 'sin confirmar'} · última consulta {f'{age:.1f} s atrás' if age is not None else '—'} · último éxito {f'{ok_age:.1f} s atrás' if ok_age is not None else '—'} · duración {elapsed:.2f} s")
        self.footer.setToolTip(f"Bloqueo de escritura (solo intento real): {d.get('lock_observation')} · Inventario leído: {d.get('inventory_read_ok')} · Retraso: {bool(d.get('inventory_lagging'))} · {d.get('monitor_error','')}"+('\n'+'\n'.join(diagnostics) if diagnostics else ''))
        if force or time.monotonic()-self.last_table>1:
            self.last_table=time.monotonic();self.render_groups(d)
            if self.tabs.currentIndex()==1:self.render_files()
            elif self.tabs.currentIndex()==2:self.render_history()
            if self.tabs.currentIndex()==3 or self.project_busy(self.current_id):self.render_errors()
    def render_files(self,*_):
        d=self.snapshots.get(self.current_id,{}) ; rows=list(d.get('rows',[]));q=self.search.text().casefold();f=self.filter.currentText()
        rows.extend({'rel':r['rel'],'size':(r.get('source') or [0])[0],'state':'Solo NAS','detail':'No presente en el último escaneo completo del origen · registro de verificación previo: '+str(r.get('target',''))} for r in self.nas_only_records(d))
        def match(r):
            s=r['state'];return q in r['rel'].casefold() and (f=='Todos' or f=='Pendientes' and s not in DONE and s!='Solo NAS' or f=='Verificados' and s in DONE or f=='Conflictos' and 'Conflicto' in s or f=='Solo NAS' and s=='Solo NAS' or f=='Errores' and s=='Error')
        rr=[r for r in rows if match(r)];header=self.files.horizontalHeader();col=header.sortIndicatorSection();keys=(lambda r:r['rel'].casefold(),lambda r:r['size'],lambda r:r['state'].casefold(),lambda r:r.get('detail','').casefold());rr.sort(key=keys[col if 0<=col<len(keys) else 0],reverse=header.sortIndicatorOrder()==Qt.SortOrder.DescendingOrder);fill(self.files,[(r['rel'],size(r['size']),r['state'],r.get('detail','')) for r in rr[:1000]])
        for i,r in enumerate(rr[:1000]):
            item=self.files.item(i,2)
            if item is not None:
                color=QColor('#d98c2f') if 'Conflicto' in r['state'] else self.palette().color(QPalette.ColorRole.PlaceholderText) if r['state']=='Solo NAS' else self.palette().color(QPalette.ColorRole.Text)
                item.setForeground(color)
        self.file_note.setText(f'{min(1000,len(rr))} de {len(rr)} coincidencias visibles'+(' · inventario mostrado limitado a 10.000 archivos' if d.get('rows_truncated') else ''))
    def render_history(self,*_):
        d=self.snapshots.get(self.current_id,{})
        rows=d.get('backups',[]);q=self.history_search.text().casefold()
        selected=[r for r in rows if q in r.get('rel','').casefold()]
        header=self.history.horizontalHeader();col=header.sortIndicatorSection();keys=(lambda r:r.get('rel','').casefold(),lambda r:(r.get('source') or [0])[0],lambda r:r.get('verified_at') or 0,lambda r:r.get('computer','').casefold(),lambda r:r.get('target','').casefold());selected.sort(key=keys[col if 0<=col<len(keys) else 0],reverse=header.sortIndicatorOrder()==Qt.SortOrder.DescendingOrder)
        fill(self.history,[(r.get('rel',''),size((r.get('source') or [0])[0]),dt(r.get('verified_at')),r.get('computer','—'),r.get('target','')+'  |  '+r.get('sha256','')) for r in selected[:1000]])
        self.history_note.setText(f'{len(self.nas_only_records(d))} registros solo NAS (último escaneo completo) · {min(1000,len(selected))} de {len(selected)} coincidencias · {len(rows)} rutas con registro de verificación. Incluye las que ya no están en el origen. Los registros reflejan la última verificación, no una auditoría instantánea.')
    def render_errors(self):
        d=self.snapshots.get(self.current_id,{})
        historical=(not bool(d.get('source_inventory_complete')) or bool(d.get('inventory_reconciling')) or
                    bool(d.get('shared') and (not d.get('inventory_read_ok') or d.get('inventory_lagging'))) or
                    bool(d.get('stale') and not d.get('shared')) or d.get('nas_online') is False)
        rows=conflict_rows(d)
        if historical and not d.get('identity_mismatch') and self.conflict_tree.profile==self.current_id and not rows:
            rows=list(self.conflict_tree.rows.values())
        active=self.active_project_requests(self.current_id)
        if self.command_context and self.command_context[1].id==self.current_id and self.command_context[0]=='decisions':
            active=[*active,{'kind':'decisions','payload':self.command_context[2],'stage':'sending'}]
        if self.command_context and self.command_context[1].id==self.current_id and self.command_context[0]=='save_policy':
            active=[*active,{'kind':'policy','payload':self.command_context[2][1],'stage':'sending'}]
        rows=project_requests.overlay_conflicts(rows,active)
        # Preparing an intent is not permission to write. A complete, matching
        # historical remote snapshot can still be edited locally. The submit
        # path re-reads current tokens and policy under the submission lock;
        # the writer independently revalidates actual content and ownership.
        p=self.selected()
        historical_remote=bool(p and d.get('shared') and d.get('identity')==p.identity and d.get('source_inventory_complete') and not d.get('inventory_reconciling') and not d.get('identity_mismatch') and d.get('nas_online') is not False)
        locked=(historical and not historical_remote) or bool(d.get('identity_mismatch')) or self.project_busy(self.current_id) or self.command_context is not None or self.update_draining
        self.conflict_tree.set_rows(self.current_id,rows,locked=locked)
        self.conflict_tree.set_locked(locked)
        self.refresh_conflict_controls()
        err=d.get('errors',[])+[f"{r['rel']}: {r['detail']}" for r in d.get('rows',[]) if r.get('state') in ('Error','Conflicto respaldado')]
        content='\n'.join(err) or ('No se ha podido confirmar el último inventario; los avisos pueden estar atrasados.' if historical else 'Sin avisos en el último escaneo.')
        if self.errors.toPlainText()!=content:self.errors.setPlainText(content)
    def refresh_tab(self,idx):
        if idx==1:self.render_files()
        elif idx==2:self.render_history()
        elif idx==3:self.render_errors()
        elif idx==4:
            try:self.logview.setPlainText((DATA/'backup.log').read_text(encoding='utf-8',errors='replace')[-100000:])
            except OSError:self.logview.setPlainText('No hay registro todavía.')
    def show_window(self):self.showNormal();self.raise_();self.activateWindow()
    def closeEvent(self,event:QCloseEvent):
        self.save_layout()
        if self.closing:self.request_timer.stop();event.accept()
        elif not self.tray.isVisible():
            self.quit(); event.accept() if self.closing else event.ignore()
        else:
            if self.update_dialog is not None:self.update_dialog.hide()
            self.hide();event.ignore()
    def quit(self):
        if self.closing or self.update_draining:return
        if self.command_context is not None:
            QMessageBox.information(self,APP,'Hay una solicitud de almacenamiento en curso. Espera a que termine antes de salir.');return
        if any(w.thread.is_alive() and not w.paused.is_set() for w in self.workers.values()):
            if QMessageBox.question(self,APP,'¿Salir? Los respaldos se detendrán y se reanudarán la próxima vez que abras la aplicación.')!=QMessageBox.StandardButton.Yes:return
        self.save_layout();self.closing=True
        for w in self.workers.values():w.stop.set()
        self.tray.hide();QApplication.instance().quit()

class SpeedGraph(QWidget):
    def __init__(self):
        super().__init__();self.values=[];self.last=0;self.setMinimumSize(180,100)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    def sizeHint(self):return QSize(340,132)
    def reset(self):self.values=[];self.last=0;self.update()
    def sample(self,speed,read_speed=0):
        now=time.monotonic()
        if now-self.last<1:return
        self.last=now;self.values=[(t,v,r) for t,v,r in self.values if now-t<=60]+[(now,max(0,speed)/1e6,max(0,read_speed)/1e6)];self.update()
    def paintEvent(self,event):
        import math
        q=QPainter(self);q.setRenderHint(QPainter.RenderHint.Antialiasing);pal=self.palette();q.fillRect(self.rect(),pal.color(QPalette.ColorRole.Base))
        fg=pal.color(QPalette.ColorRole.Text);grid=pal.color(QPalette.ColorRole.Mid);accent=pal.color(QPalette.ColorRole.Highlight)
        q.setPen(fg);q.drawText(7,15,'MB/s · Copia / Verificación')
        if self.values:q.drawText(self.rect().adjusted(0,0,-8,0),Qt.AlignmentFlag.AlignTop|Qt.AlignmentFlag.AlignRight,f'{self.values[-1][1]:.1f} / {self.values[-1][2]:.1f}'.replace('.',','))
        peak=max((max(v,r) for _,v,r in self.values),default=0);raw=max(1,peak)/3;power=10**math.floor(math.log10(raw));step=next(x*power for x in (1,2,2.5,5,10) if x*power>=raw);m=step*3
        fmt=lambda v:f'{v:g}'.replace('.',',')
        left=max(34,q.fontMetrics().horizontalAdvance(fmt(m))+9);right=self.width()-10;top=25;bottom=self.height()-22
        if right-left<20 or bottom-top<20:q.end();return
        for i in range(4):
            y=round(bottom-i*(bottom-top)/3);q.setPen(grid);q.drawLine(left,y,right,y);q.setPen(fg);q.drawText(2,y+4,fmt(i*step))
        for i in range(4):
            x=round(left+i*(right-left)/3);q.setPen(grid);q.drawLine(x,top,x,bottom);q.setPen(fg);label=['−60','−40','−20','0 s'][i];q.drawText(max(1,min(self.width()-q.fontMetrics().horizontalAdvance(label)-1,x-q.fontMetrics().horizontalAdvance(label)//2)),bottom+15,label)
        now=self.last
        for index,color,style in ((1,accent,Qt.PenStyle.SolidLine),(2,QColor('#39b85a'),Qt.PenStyle.DashLine)):
            q.setPen(QPen(color,2,style));points=[(round(right-(now-row[0])*(right-left)/60),round(bottom-row[index]/m*(bottom-top))) for row in self.values]
            for i in range(1,len(points)):q.drawLine(*points[i-1],*points[i])
            if points:q.drawPoint(*points[-1])
        q.end()

def load_theme():
    try:return json.loads((DATA/'theme.json').read_text(encoding='utf-8')).get('theme','Automático')
    except (OSError,ValueError):return 'Automático'

def windows_accent():
    if io.WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\DWM') as key:
                value=int(winreg.QueryValueEx(key,'AccentColor')[0])
            # DWM registry stores AABBGGRR, unlike QColor's RGB.
            return QColor(value&255,(value>>8)&255,(value>>16)&255)
        except (OSError,ValueError,TypeError):pass
    return QColor('#0078d4')

def apply_theme(app,theme):
    dark=theme=='Oscuro'
    if theme=='Automático':
        try:dark=app.styleHints().colorScheme()==Qt.ColorScheme.Dark
        except AttributeError:dark=False
    accent=windows_accent();signature=(dark,accent.name())
    if getattr(app,'_backup_theme',None)==signature:return
    app._backup_theme=signature
    if app.style().objectName().casefold()!='fusion':app.setStyle('Fusion')
    if app.styleSheet():app.setStyleSheet('')
    bg,surface,alt,fg,muted,edge,button=('#303030','#232323','#292929','#ededed','#a0a0a0','#555555','#3c3c3c') if dark else ('#eeeeee','#ffffff','#f5f5f5','#202020','#686868','#aaaaaa','#e6e6e6')
    pal=QPalette();roles=QPalette.ColorRole
    for role,color in [(roles.Window,bg),(roles.Base,surface),(roles.AlternateBase,alt),(roles.WindowText,fg),(roles.Text,fg),(roles.Button,button),(roles.ButtonText,fg),(roles.Highlight,accent),(roles.HighlightedText,contrast_text(accent)),(roles.PlaceholderText,muted),(roles.Mid,edge),(roles.Dark,'#202020' if dark else '#888888'),(roles.Light,'#555555' if dark else '#ffffff'),(roles.ToolTipBase,surface),(roles.ToolTipText,fg)]:pal.setColor(role,QColor(color))
    if hasattr(roles,'Accent'):pal.setColor(roles.Accent,accent)
    for role in (roles.WindowText,roles.Text,roles.ButtonText):pal.setColor(QPalette.ColorGroup.Disabled,role,QColor(muted))
    app.setPalette(pal)
    # A fresh palette on existing widgets removes any retained explicit colour
    # roles. Fonts carry the hierarchy, not per-widget style sheets.
    for widget in app.allWidgets():
        widget.setPalette(QPalette());widget.update()
    for widget in app.topLevelWidgets():widget.update()

def main():
    DATA.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv);app.setApplicationName(APP);app.setApplicationVersion(__version__);app.setWindowIcon(icon());app.setQuitOnLastWindowClosed(False)
    lock=QLockFile(str(DATA/'app.lock'));lock.setStaleLockTime(0)
    if not lock.tryLock(0):QMessageBox.information(None,APP,'La aplicación ya está abierta. Búscala en la bandeja del sistema.');return 0
    legacy_lock=None
    try:
        if LEGACY_DATA.is_dir():
            legacy_lock=QLockFile(str(LEGACY_DATA/'app.lock'));legacy_lock.setStaleLockTime(0)
            if not legacy_lock.tryLock(0):raise ValueError('Cierra la versión anterior de Backup Desk antes de continuar.')
            migrate_local(LEGACY_DATA,DATA)
        log=RotatingFileHandler(DATA/'backup.log',maxBytes=2_000_000,backupCount=3,encoding='utf-8');logging.basicConfig(level=logging.INFO,handlers=[log],format='%(asctime)s %(levelname)s %(message)s')
        profiles,_=load_settings()
    except (OSError,ValueError,TypeError) as e:QMessageBox.critical(None,APP,f'No se pudo leer o migrar la configuración. No se modificarán los perfiles.\n{e}');return 1
    apply_theme(app,load_theme())
    try: app.styleHints().colorSchemeChanged.connect(lambda _:apply_theme(app,'Automático') if load_theme()=='Automático' else None)
    except AttributeError: pass
    window=MainWindow(profiles,'--tray' in sys.argv)
    if '--updated' in sys.argv:
        window.update_note.setText('Actualizado correctamente a '+__version__)
        if '--tray' not in sys.argv:QTimer.singleShot(500,lambda:window.tray.showMessage(APP,'Actualizado correctamente a '+__version__,QSystemTrayIcon.MessageIcon.Information,5000))
    code=app.exec();
    window.save_layout()
    for w in window.workers.values():w.stop.set()
    for w in window.workers.values():w.thread.join(timeout=0.5)
    if legacy_lock:legacy_lock.unlock()
    lock.unlock();return code
