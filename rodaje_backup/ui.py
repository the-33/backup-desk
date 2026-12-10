"""Desktop application: profiles, monitoring, tray, and automatic backup."""
from __future__ import annotations
import json, logging, os, sys, threading, time
from dataclasses import asdict, replace
from pathlib import Path
from logging.handlers import RotatingFileHandler
from PySide6.QtCore import Qt, QObject, Signal, QTimer, QLockFile
from PySide6.QtGui import QIcon, QCloseEvent, QAction, QPixmap, QPainter, QColor, QPen
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QListWidget,QListWidgetItem,QDialog,QDialogButtonBox,QFormLayout,QLineEdit,QComboBox,QSpinBox,QFileDialog,QMessageBox,QProgressBar,QTableWidget,QTableWidgetItem,QHeaderView,QTabWidget,QSystemTrayIcon,QMenu,QCheckBox,QPlainTextEdit,QAbstractItemView,QGroupBox)
from .config import APP, DATA, Profile, load_settings, save_settings, set_autostart, autostart_enabled, atomic_json
from . import platform_io as io
from .engine import Engine, DONE


def size(n):
    n=float(n or 0)
    for unit in ('B','KB','MB','GB','TB','PB'):
        if abs(n)<1000 or unit=='PB': return f'{n:,.1f} {unit}'.replace(',','_').replace('.',',').replace('_','.')
        n/=1000

def duration(s):
    if s is None or s<0 or s>86400*365:return '—'
    s=int(s); h,r=divmod(s,3600); m,ss=divmod(r,60)
    return (f'{h} h ' if h else '')+(f'{m} min ' if m or h else '')+f'{ss} s'

def dt(t): return time.strftime('%d/%m/%Y %H:%M:%S',time.localtime(t)) if t else '—'

def icon():
    p=QPixmap(64,64); p.fill(Qt.GlobalColor.transparent)
    q=QPainter(p); q.setRenderHint(QPainter.RenderHint.Antialiasing); q.setPen(Qt.PenStyle.NoPen); q.setBrush(QColor('#1b687b')); q.drawRoundedRect(3,3,58,58,13,13)
    q.setBrush(QColor('#e8f4f4')); q.drawRoundedRect(12,16,40,28,5,5); q.setBrush(QColor('#1b687b')); q.drawRect(17,21,30,7); q.drawEllipse(19,34,4,4); q.drawEllipse(26,34,4,4)
    q.setPen(QPen(QColor('#9be3bc'),5,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin)); q.drawLine(31,47,38,53); q.drawLine(38,53,52,39); q.end(); return QIcon(p)

class ProfileDialog(QDialog):
    def __init__(self,parent=None,old=None):
        super().__init__(parent); self.old=old; self.profile=None; self.setWindowTitle('Configurar respaldo'); self.resize(690,350)
        layout=QVBoxLayout(self); intro=QLabel('Selecciona el disco y la carpeta de origen. El respaldo conservará su estructura en una carpeta con el sufijo _BACKUP.'); intro.setWordWrap(True); layout.addWidget(intro)
        form=QFormLayout(); layout.addLayout(form)
        self.name=QLineEdit(old.name if old else ''); self.drive=QComboBox(); self.refresh_btn=QPushButton('Actualizar'); self.refresh_btn.clicked.connect(self.refresh)
        r=QHBoxLayout(); r.addWidget(self.drive,1); r.addWidget(self.refresh_btn); form.addRow('Disco de origen',r)
        self.src=QLineEdit(); self.src.setPlaceholderText('Selecciona una carpeta del disco'); self.src.setReadOnly(True)
        b=QPushButton('Elegir…'); b.clicked.connect(self.pick_source); r=QHBoxLayout(); r.addWidget(self.src,1);r.addWidget(b);form.addRow('Carpeta de origen',r)
        self.dest=QLineEdit(old.destination_base if old else 'Z:\\'); self.dest.setPlaceholderText(r'Z:\  o  \\servidor\recurso'); b=QPushButton('Elegir…'); b.clicked.connect(self.pick_dest); r=QHBoxLayout();r.addWidget(self.dest,1);r.addWidget(b);form.addRow('Carpeta base NAS',r)
        form.addRow('Nombre del perfil',self.name)
        self.stability=QSpinBox(); self.stability.setRange(5,3600); self.stability.setSuffix(' s');self.stability.setValue(old.stability_seconds if old else 30);form.addRow('Espera de estabilidad',self.stability)
        self.preview=QLabel();self.preview.setWordWrap(True);form.addRow('Destino final',self.preview)
        note=QLabel('Las credenciales de la NAS las gestiona Windows. El origen nunca se modifica. Selecciona la misma carpeta en ambos ordenadores o exporta/importa este perfil.');note.setWordWrap(True);layout.addWidget(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.finish);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.refresh(); self.drive.currentIndexChanged.connect(self.drive_changed); self.dest.textChanged.connect(self.update_preview);self.src.textChanged.connect(self.update_preview)
        if old:
            try:
                p=old.resolve()
                if p:
                    idx=self.drive.findData(p.anchor if io.WINDOWS else old.local_root)
                    if idx>=0:self.drive.setCurrentIndex(idx)
                    self.src.setText(str(p))
            except OSError:pass
        self.update_preview()
    def refresh(self):
        prev=self.drive.currentData();self.drive.blockSignals(True);self.drive.clear()
        for d in io.drives():self.drive.addItem(f"{d['root']}  ·  {d['label']}  ·  {d['fs']}",d['root'])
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
        p=QFileDialog.getExistingDirectory(self,'Carpeta base de la NAS',self.dest.text())
        if p:self.dest.setText(p)
    def update_preview(self):
        p=self.src.text(); folder=(Path(p).name if p else (self.old.folder_name if self.old else ''))
        self.preview.setText(str(Path(self.dest.text())/(folder+'_BACKUP')) if folder else '—')
    def finish(self):
        try:
            if self.old and not self.src.text():
                # Permit updating name/settings/destination even with original disk unplugged.
                self.profile=replace(self.old,name=self.name.text().strip() or self.old.name,destination_base=io.unc_path(self.dest.text().strip()),stability_seconds=self.stability.value()).validate()
            else:
                if not self.src.text():raise ValueError('Selecciona la carpeta de origen')
                self.profile=Profile.create(self.src.text(),self.dest.text().strip(),self.name.text().strip(),self.stability.value())
                if self.old:self.profile=replace(self.profile,id=self.old.id,automatic=self.old.automatic)
            self.accept()
        except (OSError,ValueError) as e: QMessageBox.warning(self,APP,str(e))

class Bridge(QObject):
    update=Signal(str,object)

class Worker:
    def __init__(self,p,bridge):
        self.stop=threading.Event(); self.paused=threading.Event();self.audit=threading.Event()
        if not p.automatic:self.paused.set()
        self.engine=Engine(p,lambda d:bridge.update.emit(p.id,d),self.stop,self.paused,self.audit)
        self.thread=threading.Thread(target=self.engine.run,name=f'backup-{p.id[:8]}',daemon=True); self.thread.start()


def table(headers):
    w=QTableWidget(0,len(headers));w.setHorizontalHeaderLabels(headers);w.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);w.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);w.setAlternatingRowColors(True);w.verticalHeader().hide();w.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);w.horizontalHeader().setStretchLastSection(True);return w

def fill(w,rows):
    w.setUpdatesEnabled(False)
    try:
        w.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,value in enumerate(row):
                item=QTableWidgetItem(str(value));item.setToolTip(str(value));w.setItem(i,j,item)
    finally:w.setUpdatesEnabled(True)

class MainWindow(QMainWindow):
    def __init__(self,profiles,tray_start=False):
        super().__init__();self.profiles=profiles;self.workers={};self.snapshots={};self.bridge=Bridge();self.bridge.update.connect(self.receive);self.closing=False;self.last_render=0;self.last_table=0;self.last_done={};self.current_id=None
        self.setWindowTitle(APP);self.setWindowIcon(icon());self.resize(1220,820);self.setMinimumSize(820,600)
        root=QWidget();self.setCentralWidget(root);base=QHBoxLayout(root);base.setContentsMargins(18,18,18,18);base.setSpacing(18)
        sidebar=QVBoxLayout();base.addLayout(sidebar,0);brand=QLabel('RODAJE\nBACKUP');brand.setStyleSheet('font-size:25px;font-weight:700;letter-spacing:1px;color:#1b687b;');sidebar.addWidget(brand)
        subtitle=QLabel('Copias verificadas · NAS');subtitle.setStyleSheet('color:gray;');sidebar.addWidget(subtitle)
        self.list=QListWidget();self.list.setMinimumWidth(210);self.list.setMaximumWidth(260);self.list.currentItemChanged.connect(self.select);sidebar.addWidget(self.list,1)
        for title,fn in [('Nuevo respaldo',self.add),('Abrir respaldo NAS',self.attach_backup),('Editar perfil',self.edit),('Importar perfil',self.import_profile),('Exportar perfil',self.export_profile),('Quitar perfil',self.remove)]:
            b=QPushButton(title);b.clicked.connect(fn);sidebar.addWidget(b)
        self.startup=QCheckBox('Iniciar con Windows');self.startup.setChecked(autostart_enabled());self.startup.toggled.connect(self.toggle_startup);sidebar.addWidget(self.startup)
        side=QLabel('Sin borrado ni sobrescritura\nautomáticos del material.');side.setWordWrap(True);side.setStyleSheet('color:gray;font-size:12px');sidebar.addWidget(side)
        body=QVBoxLayout();base.addLayout(body,1)
        top=QHBoxLayout();body.addLayout(top);self.title=QLabel('Tus respaldos');self.title.setStyleSheet('font-size:24px;font-weight:700;');top.addWidget(self.title,1)
        self.pause=QPushButton('Pausar');self.pause.clicked.connect(self.toggle_pause);top.addWidget(self.pause);self.audit=QPushButton('Verificar todo');self.audit.clicked.connect(self.request_audit);top.addWidget(self.audit);self.open_dest=QPushButton('Abrir destino');self.open_dest.clicked.connect(self.open_folder);top.addWidget(self.open_dest)
        self.phase=QLabel('Crea un perfil para empezar');self.phase.setStyleSheet('font-size:16px;font-weight:600;color:#1b687b');self.phase.setWordWrap(True);body.addWidget(self.phase)
        self.message=QLabel('');self.message.setWordWrap(True);body.addWidget(self.message)
        self.paths=QLabel('');self.paths.setWordWrap(True);self.paths.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse);body.addWidget(self.paths)
        cards=QGridLayout();body.addLayout(cards);self.metrics={}
        for i,(k,t) in enumerate([('bytes','Material verificado'),('files','Archivos verificados'),('speed','Velocidad actual'),('eta','Restante archivo')]):
            group=QGroupBox(t);v=QVBoxLayout(group);label=QLabel('—');label.setStyleSheet('font-size:20px;font-weight:600;');label.setWordWrap(True);v.addWidget(label);cards.addWidget(group,i//2,i%2);self.metrics[k]=label
        self.global_bar=QProgressBar();self.global_bar.setRange(0,1000);self.global_bar.setFormat('Sin datos');body.addWidget(self.global_bar)
        self.current=QLabel('Sin transferencia activa');self.current.setWordWrap(True);body.addWidget(self.current);self.file_bar=QProgressBar();self.file_bar.setRange(0,1000);self.file_bar.setFormat('—');body.addWidget(self.file_bar)
        self.tabs=QTabWidget();body.addWidget(self.tabs,1)
        overview=QWidget();ov=QVBoxLayout(overview);self.groups=table(['Carpeta / roll','Verificado','Total','Archivos','Progreso']);ov.addWidget(self.groups);self.states=QLabel('');self.states.setWordWrap(True);ov.addWidget(self.states);self.tabs.addTab(overview,'Carpetas y rolls')
        files=QWidget();fl=QVBoxLayout(files);filters=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText('Buscar ruta o nombre…');self.search.textChanged.connect(self.render_files);filters.addWidget(self.search,1);self.filter=QComboBox();self.filter.addItems(['Todos','Pendientes','Verificados','Conflictos','Errores']);self.filter.currentTextChanged.connect(self.render_files);filters.addWidget(self.filter);fl.addLayout(filters);self.files=table(['Archivo','Tamaño','Estado','Detalle']);self.files.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);fl.addWidget(self.files);self.file_note=QLabel('');fl.addWidget(self.file_note);self.tabs.addTab(files,'Archivos')
        history=QWidget();hl=QVBoxLayout(history);self.history_search=QLineEdit();self.history_search.setPlaceholderText('Buscar en los archivos respaldados…');self.history_search.textChanged.connect(self.render_history);hl.addWidget(self.history_search);self.history=table(['Archivo original','Tamaño','Verificado el','Equipo','Destino / SHA-256']);self.history.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);hl.addWidget(self.history);self.history_note=QLabel('');self.history_note.setWordWrap(True);hl.addWidget(self.history_note);self.tabs.addTab(history,'Inventario NAS')
        self.errors=QPlainTextEdit();self.errors.setReadOnly(True);self.tabs.addTab(self.errors,'Avisos y errores')
        self.logview=QPlainTextEdit();self.logview.setReadOnly(True);self.tabs.addTab(self.logview,'Registro local');self.tabs.currentChanged.connect(self.refresh_tab)
        self.footer=QLabel('');self.footer.setWordWrap(True);self.footer.setStyleSheet('color:gray;font-size:12px;');body.addWidget(self.footer)
        self.tray=QSystemTrayIcon(icon(),self);self.tray.setToolTip(APP);menu=QMenu(self);a=menu.addAction('Mostrar aplicación');a.triggered.connect(self.show_window);a=menu.addAction('Salir (detener respaldos)');a.triggered.connect(self.quit);self.tray.setContextMenu(menu);self.tray.activated.connect(lambda reason:self.show_window() if reason==QSystemTrayIcon.ActivationReason.Trigger else None);self.tray.show()
        self.timer=QTimer(self);self.timer.timeout.connect(self.render);self.timer.start(900)
        self.populate()
        for p in self.profiles:self.workers[p.id]=Worker(p,self.bridge)
        if not tray_start or not self.tray.isVisible():self.show()
        else:self.tray.showMessage(APP,'Respaldos automáticos en segundo plano.',QSystemTrayIcon.MessageIcon.Information,2500)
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
        self.current_id=item.data(Qt.ItemDataRole.UserRole) if item else None;self.last_table=0;self.render(force=True)
    def unique(self,p,ignore=None):
        for old in self.profiles:
            if old.id!=ignore and str(old.destination).casefold()==str(p.destination).casefold():raise ValueError('Ya existe un perfil local con ese destino.')
        return p
    def add(self):
        d=ProfileDialog(self)
        if d.exec():
            try:p=self.unique(d.profile)
            except ValueError as e:QMessageBox.warning(self,APP,str(e));return
            self.profiles.append(p);self.persist();self.workers[p.id]=Worker(p,self.bridge);self.populate(p.id)
    def attach_backup(self):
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
        p=self.selected()
        if not p:return
        d=ProfileDialog(self,p)
        if not d.exec():return
        try:new=self.unique(d.profile,p.id)
        except ValueError as e:QMessageBox.warning(self,APP,str(e));return
        if not self.stop_worker(p):return
        self.profiles[self.profiles.index(p)]=new;self.snapshots.pop(p.id,None);self.persist();self.workers[new.id]=Worker(new,self.bridge);self.populate(new.id)
    def remove(self):
        p=self.selected()
        if not p:return
        if QMessageBox.question(self,APP,'¿Quitar este perfil de este ordenador? No se eliminará ningún archivo de la NAS ni del origen.')!=QMessageBox.StandardButton.Yes:return
        if not self.stop_worker(p):return
        self.profiles.remove(p);self.snapshots.pop(p.id,None);self.persist();self.populate()
    def import_profile(self):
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
            try:atomic_json(Path(f),asdict(p))
            except OSError as e:QMessageBox.warning(self,APP,str(e))
    def toggle_pause(self):
        p=self.selected();w=self.workers.get(p.id) if p else None
        if not w:return
        if w.stop.is_set():
            if w.thread.is_alive():return
            self.workers[p.id]=Worker(replace(p,automatic=True),self.bridge);paused=False
        else:
            paused=not w.paused.is_set();w.paused.set() if paused else w.paused.clear()
        self.profiles[self.profiles.index(p)]=replace(p,automatic=not paused);self.persist();self.render(force=True)
    def request_audit(self):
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
        try:
            if io.WINDOWS:os.startfile(str(p.destination))
            else:
                import subprocess;subprocess.Popen(['xdg-open',str(p.destination)])
        except OSError as e:QMessageBox.warning(self,APP,str(e))
    def receive(self,pid,d):
        if pid not in self.workers:return
        self.snapshots[pid]=d
        done=d.get('phase')=='Al día' and not d.get('stale') and not d.get('shared') and d.get('files',0)>0
        before=self.last_done.get(pid)
        if done and before is False:self.tray.showMessage(APP,f"{d.get('project')}: {d.get('complete')} archivos respaldados.",QSystemTrayIcon.MessageIcon.Information,3500)
        self.last_done[pid]=done
    def render(self,force=False):
        p=self.selected();d=self.snapshots.get(self.current_id,{})
        for b in (self.pause,self.audit,self.open_dest):b.setEnabled(p is not None)
        self.title.setText(p.name if p else 'Tus respaldos');self.phase.setText(d.get('phase','Esperando detección…' if p else 'Crea un perfil para empezar'));self.message.setText(d.get('message','Selecciona un disco, una carpeta y el destino NAS.'))
        self.paths.setText(f"Origen en este equipo: {d.get('source') or 'Disco no detectado'}\nDestino: {p.destination if p else '—'}")
        w=self.workers.get(p.id) if p else None;self.pause.setText('Reanudar' if w and (w.paused.is_set() or w.stop.is_set()) else 'Pausar')
        total=d.get('bytes',0);verified=d.get('verified',0);files=d.get('files',0);complete=d.get('complete',0);current=d.get('current') or {};speed=current.get('speed',0);n=current.get('bytes',0);ct=current.get('total',0)
        self.metrics['bytes'].setText(f'{size(verified)} / {size(total)}' if d else '—');self.metrics['files'].setText(f'{complete:,} / {files:,}' if d else '—');self.metrics['speed'].setText(size(speed)+'/s' if speed and not d.get('stale') else '—');self.metrics['eta'].setText(duration((ct-n)/speed) if speed and not d.get('stale') else '—')
        frac=verified/total if total else (1 if files and files==complete else 0);self.global_bar.setValue(int(min(1,frac)*1000));self.global_bar.setFormat(f'{frac*100:.1f} % · verificado' if d else 'Sin datos')
        self.current.setText((f"{current.get('phase','')} · {current.get('file','')} · {size(n)} / {size(ct)}"+(' (último estado registrado)' if d.get('stale') else '')) if current else 'Sin transferencia activa registrada');self.file_bar.setValue(int(min(1,n/ct)*1000) if ct else 0);self.file_bar.setFormat(f'{100*n/ct:.1f} %' if ct else '—')
        self.states.setText('  ·  '.join(f'{k}: {v}' for k,v in sorted(d.get('states',{}).items())));self.footer.setText(f"{'NAS · actividad reciente de otro equipo' if d.get('remote_active') else 'NAS · último estado registrado' if d.get('shared') and d.get('nas_online') else 'Sin actualización actual' if d.get('stale') else 'Estado local'} · Equipo: {d.get('host','—')} · Último escaneo: {dt(d.get('scan_time'))} · Actualizado: {dt(d.get('time'))} · Conflictos: {d.get('conflicts',0)}")
        if force or time.monotonic()-self.last_table>2.5:
            self.last_table=time.monotonic();fill(self.groups,[(g['path'],size(g['verified']),size(g['bytes']),f"{g['done']}/{g['files']}",f"{100*g['verified']/g['bytes']:.1f}%" if g['bytes'] else '—') for g in d.get('groups',[])])
            self.render_files();self.render_history();err=d.get('errors',[])+[f"{r['rel']}: {r['detail']}" for r in d.get('rows',[]) if r.get('state') in ('Error','Conflicto respaldado')];self.errors.setPlainText('\n'.join(err) or 'Sin avisos en el último escaneo.')
    def render_files(self,*_):
        d=self.snapshots.get(self.current_id,{}) ; rows=d.get('rows',[]);q=self.search.text().casefold();f=self.filter.currentText()
        def match(r):
            s=r['state'];return q in r['rel'].casefold() and (f=='Todos' or f=='Pendientes' and s not in DONE or f=='Verificados' and s in DONE or f=='Conflictos' and 'Conflicto' in s or f=='Errores' and s=='Error')
        rr=[r for r in rows if match(r)];fill(self.files,[(r['rel'],size(r['size']),r['state'],r.get('detail','')) for r in rr[:1000]]);self.file_note.setText(f'{min(1000,len(rr))} de {len(rr)} coincidencias visibles'+(' · inventario mostrado limitado a 10.000 archivos' if d.get('rows_truncated') else ''))
    def render_history(self,*_):
        d=self.snapshots.get(self.current_id,{})
        rows=d.get('backups',[]);q=self.history_search.text().casefold()
        selected=[r for r in rows if q in r.get('rel','').casefold()]
        selected.sort(key=lambda r:r.get('rel','').casefold())
        fill(self.history,[(r.get('rel',''),size((r.get('source') or [0])[0]),dt(r.get('verified_at')),r.get('computer','—'),r.get('target','')+'  |  '+r.get('sha256','')) for r in selected[:1000]])
        self.history_note.setText(f'{min(1000,len(selected))} de {len(selected)} coincidencias · {len(rows)} rutas con registro de verificación. Incluye las que ya no están en el origen. Los registros reflejan la última verificación, no una auditoría instantánea.')
    def refresh_tab(self,idx):
        if idx==4:
            try:self.logview.setPlainText((DATA/'backup.log').read_text(encoding='utf-8',errors='replace')[-100000:])
            except OSError:self.logview.setPlainText('No hay registro todavía.')
    def show_window(self):self.showNormal();self.raise_();self.activateWindow()
    def closeEvent(self,event:QCloseEvent):
        if self.closing:event.accept()
        elif not self.tray.isVisible():
            self.quit(); event.accept() if self.closing else event.ignore()
        else:self.hide();event.ignore()
    def quit(self):
        if self.closing:return
        if any(w.thread.is_alive() and not w.paused.is_set() for w in self.workers.values()):
            if QMessageBox.question(self,APP,'¿Salir? Los respaldos se detendrán y se reanudarán la próxima vez que abras la aplicación.')!=QMessageBox.StandardButton.Yes:return
        self.closing=True
        for w in self.workers.values():w.stop.set()
        self.tray.hide();QApplication.instance().quit()

def main():
    DATA.mkdir(parents=True,exist_ok=True)
    log=RotatingFileHandler(DATA/'backup.log',maxBytes=2_000_000,backupCount=3,encoding='utf-8');logging.basicConfig(level=logging.INFO,handlers=[log],format='%(asctime)s %(levelname)s %(message)s')
    app=QApplication(sys.argv);app.setApplicationName(APP);app.setWindowIcon(icon());app.setQuitOnLastWindowClosed(False)
    lock=QLockFile(str(DATA/'app.lock'));lock.setStaleLockTime(0)
    if not lock.tryLock(0):QMessageBox.information(None,APP,'La aplicación ya está abierta. Búscala en la bandeja del sistema.');return 0
    try:profiles,_=load_settings()
    except (OSError,ValueError,TypeError) as e:QMessageBox.critical(None,APP,f'No se pudo leer la configuración. No se modificarán los perfiles.\n{e}');return 1
    app.setStyle('Fusion');app.setStyleSheet('QPushButton {padding: 7px 12px;} QLineEdit,QComboBox,QSpinBox {padding: 6px;} QGroupBox {font-weight:600;margin-top:8px;padding:8px;} QGroupBox::title {subcontrol-origin:margin;left:8px;} QProgressBar {min-height:20px;text-align:center;border:1px solid palette(mid);border-radius:5px;} QProgressBar::chunk {background:#28887f;border-radius:4px;} QListWidget::item {padding:10px;}')
    window=MainWindow(profiles,'--tray' in sys.argv);code=app.exec();
    for w in window.workers.values():w.stop.set()
    for w in window.workers.values():w.thread.join(timeout=0.5)
    lock.unlock();return code
