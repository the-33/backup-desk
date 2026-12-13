"""Hierarchical discrepancy editor. The widgets only prepare shared requests."""
from pathlib import PurePosixPath
import time
from PySide6.QtCore import Qt, Signal, QSignalBlocker, QItemSelectionModel, QRect
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (QWidget,QTreeWidget,QTreeWidgetItem,QAbstractItemView,QHeaderView,
    QStyledItemDelegate,QStyleOptionComboBox,QStyle,QStyleOptionViewItem,QApplication,QComboBox,
    QVBoxLayout,QHBoxLayout,QFormLayout,QPlainTextEdit,QLabel,QPushButton,QCheckBox,QFileIconProvider,
    QLineEdit,QStyleOptionButton,QAbstractItemDelegate)
from .policy import Policy
from .actions import allowed
from .ignore_rules import compile_backup
from .presentation import size
from .table_ui import NativeRowDelegate, native_row_selection, blend_color

ACTIONS={'pending':'Pendiente','keep':'Conservar','delete':'Eliminar','replace':'Sobrescribir',
         'keep_both':'Ambas versiones','mixed':'Varias acciones','review':'Revisión necesaria'}
KINDS={'deleted':'Eliminado','modified':'Modificado','move':'Movimiento','unknown':'Sin clasificar'}
STATES={'pending':'Pendiente','automatic':'Automático · pendiente','kept':'Conservado',
        'requested':'Decisión registrada','sending':'Enviando decisión…','queued':'Enviada · esperando escritor','applying':'Ejecutando decisión…','confirming':'Esperando inventario','policy_pending':'Aplicando configuración…','blocked':'Bloqueado','review':'Por comprobar'}
ROLE=Qt.ItemDataRole.UserRole
SORT=ROLE+1
CHOICES=ROLE+2
COL_ACTION=6


def conflict_rows(snapshot):
    """Keep old/missing candidates visible, but never offer destructive actions."""
    rows={r['rel'].casefold():dict(r) for r in snapshot.get('conflict_rows',[]) if isinstance(r,dict) and isinstance(r.get('rel'),str)}
    plan=snapshot.get('reconciliation') or {}
    if plan.get('complete'):
        for g in plan.get('moves',[]):
            detail=g.get('reason') or ('Movimiento pendiente de verificar' if g.get('unique') else 'Coincidencia ambigua: '+', '.join(g.get('new',[])))
            for path in g.get('old',[])+g.get('new',[]):
                rows.setdefault(path.casefold(),{'rel':path,'kind':'move','editable':False,'action':'review','state':'review','error':detail})
        for g in plan.get('unresolved',[]):
            for path in [g['path'],*g.get('old',[])]:
                rows.setdefault(path.casefold(),{'rel':path,'kind':'move','editable':False,'action':'review','state':'review','error':'Posible movimiento sin confirmar por contenido'})
        for path in plan.get('unclassified',[]):
            rows.setdefault(path.casefold(),{'rel':path,'kind':'unknown','editable':False,'action':'review','state':'review','error':'Manifiesto insuficiente para autorizar una operación'})
    return sorted(rows.values(),key=lambda r:r['rel'].casefold())


def row_key(row): return (row.get('rel'),row.get('token'),row.get('revision'))


def compatible(row, action): return bool(row.get('editable') and (action=='pending' or action in allowed(row.get('kind'))))


class ConflictItem(QTreeWidgetItem):
    def __lt__(self,other):
        tree=self.treeWidget(); col=tree.sortColumn() if tree else 0
        a=self.data(col,SORT); b=other.data(col,SORT)
        if a==b: return str(self.data(0,ROLE)).casefold()<str(other.data(0,ROLE)).casefold()
        if a is None:return b is not None
        if b is None:return False
        return a<b


class ActionDelegate(NativeRowDelegate):
    """Paint a native combo for every action, allocate an editor only on demand."""
    def paint(self,painter,option,index):
        cell=self.cell_option(option,index);cell.text=''
        style=option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem,cell,painter,option.widget)
        opt=QStyleOptionComboBox(); opt.rect=option.rect.adjusted(3,2,-3,-2); opt.palette=option.palette
        opt.state=QStyle.StateFlag.State_Enabled if index.data(CHOICES) else QStyle.StateFlag.State_None
        if not index.data(CHOICES):
            group=QPalette.ColorGroup.Disabled; roles=QPalette.ColorRole
            opt.palette.setColor(group,roles.Button,blend_color(opt.palette.color(roles.Button),opt.palette.color(roles.Base),.55))
            opt.palette.setCurrentColorGroup(group)
        opt.currentText=index.data(Qt.ItemDataRole.DisplayRole) or ''; opt.editable=False
        style.drawComplexControl(QStyle.ComplexControl.CC_ComboBox,opt,painter,option.widget)
        style.drawControl(QStyle.ControlElement.CE_ComboBoxLabel,opt,painter,option.widget)
        self.paint_reference(painter,option,index)
    def sizeHint(self,option,index):
        hint=super().sizeHint(option,index); hint.setHeight(max(26,hint.height())); return hint
    def createEditor(self,parent,option,index):
        choices=index.data(CHOICES) or []
        if not choices:return None
        editor=QComboBox(parent)
        for action in choices:editor.addItem(ACTIONS[action],action)
        # Signals belong to the editor; do not capture the main window.
        editor.activated.connect(self.commit_editor)
        return editor
    def commit_editor(self,_index):
        editor=self.sender(); self.commitData.emit(editor); self.closeEditor.emit(editor)
    def setEditorData(self,editor,index):
        value=index.data(Qt.ItemDataRole.DisplayRole); i=editor.findText(value)
        if i<0:
            editor.insertItem(0,value,'mixed');i=0
        editor.setCurrentIndex(i)
    def setModelData(self,editor,model,index):
        if editor.currentData()!='mixed': self.parent().choose(index.siblingAtColumn(0).data(ROLE),editor.currentData())


class ConflictHeader(QHeaderView):
    toggle_all=Signal(bool)
    def __init__(self,parent=None):
        super().__init__(Qt.Orientation.Horizontal,parent);self.check_state=Qt.CheckState.Unchecked;self._check_pressed=False;self._check_target=False
        self.setSectionsClickable(True);self.setAccessibleName('Cabecera de conflictos; seleccionar todos junto a Nombre')
    def check_rect(self,rect):
        width=self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth,None,self)
        height=self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorHeight,None,self)
        return QRect(rect.x()+4,rect.y()+(rect.height()-height)//2,width,height)
    def paintSection(self,painter,rect,logical):
        super().paintSection(painter,rect,logical)
        if logical==0:
            opt=QStyleOptionButton();opt.initFrom(self);opt.rect=self.check_rect(rect)
            opt.state|={Qt.CheckState.Unchecked:QStyle.StateFlag.State_Off,Qt.CheckState.PartiallyChecked:QStyle.StateFlag.State_NoChange,Qt.CheckState.Checked:QStyle.StateFlag.State_On}[self.check_state]
            self.style().drawControl(QStyle.ControlElement.CE_CheckBox,opt,painter,self)
    def hit(self,event):
        return not self.isSectionHidden(0) and self.check_rect(QRect(self.sectionViewportPosition(0),0,self.sectionSize(0),self.height())).contains(event.position().toPoint())
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.hit(event):
            self._check_pressed=True;self._check_target=self.check_state!=Qt.CheckState.Checked;event.accept();return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if self._check_pressed:
            self._check_pressed=False
            if self.hit(event):self.toggle_all.emit(self._check_target)
            event.accept();return
        super().mouseReleaseEvent(event)


class ConflictTree(QTreeWidget):
    changed=Signal()
    def __init__(self,parent=None):
        super().__init__(parent); self.setColumnCount(7)
        self.setHeader(ConflictHeader(self));self.setHeaderLabels(['      Nombre','Modificación','Tipo','Tamaño','Conflicto','Estado','Acción'])
        self.setAlternatingRowColors(True);self.setUniformRowHeights(True)
        native_row_selection(self,multiple=True);self.setItemDelegate(NativeRowDelegate(self))
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setItemDelegateForColumn(COL_ACTION,ActionDelegate(self)); self.setSortingEnabled(True)
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive);self.header().setSectionsMovable(True)
        self.header().setStretchLastSection(False);self.sortItems(0,Qt.SortOrder.AscendingOrder)
        for i,w in enumerate((255,145,75,90,110,155,165)):self.setColumnWidth(i,w)
        self.rows={}; self.items={}; self.children_by_folder={}; self.staged={}; self.profile=None;self.cache=None;self.locked=False;self._press=None;self.saved_views={}
        self.itemSelectionChanged.connect(self.sync_checks);self.itemChanged.connect(self.check_changed);self.header().toggle_all.connect(self.toggle_all)
    def mousePressEvent(self,event):
        item=self.itemAt(event.position().toPoint()); col=self.columnAt(int(event.position().x()))
        self._press=None
        if item is not None and event.button()==Qt.MouseButton.LeftButton:
            if col==COL_ACTION:
                self._press=('action',item.data(0,ROLE));event.accept();return
            if col==0:
                index=self.indexFromItem(item,0);opt=QStyleOptionViewItem();opt.initFrom(self);opt.rect=self.visualRect(index);opt.widget=self
                opt.features|=QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator;opt.checkState=item.checkState(0)
                rect=self.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator,opt,self)
                if rect.contains(event.position().toPoint()):
                    self._press=('check',item.data(0,ROLE));event.accept();return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        pressed=self._press;self._press=None
        if pressed:
            what,key=pressed;item=self.items.get(key)
            if item is not None and self.itemAt(event.position().toPoint())==item:
                if what=='check':
                    item.setSelected(not item.isSelected());self.setCurrentItem(item,0,QItemSelectionModel.SelectionFlag.NoUpdate);self.sync_checks()
                elif item.data(COL_ACTION,CHOICES):
                    if not item.isSelected():self.clearSelection();item.setSelected(True)
                    self.setCurrentItem(item,COL_ACTION,QItemSelectionModel.SelectionFlag.NoUpdate)
                    self.editItem(item,COL_ACTION)
                    editor=self.indexWidget(self.indexFromItem(item,COL_ACTION))
                    if isinstance(editor,QComboBox):editor.showPopup()
            event.accept();return
        super().mouseReleaseEvent(event)
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_F2,Qt.Key.Key_Return,Qt.Key.Key_Enter):
            item=self.currentItem()
            if item and item.data(COL_ACTION,CHOICES):self.editItem(item,COL_ACTION);return
        super().keyPressEvent(event)
    def toggle_all(self, checked=None):
        if checked is None:checked=not (bool(self.items) and all(i.isSelected() for i in self.items.values()))
        with QSignalBlocker(self):
            for item in self.items.values():item.setSelected(checked)
        self.sync_checks()
    def set_locked(self,locked):
        if self.locked==locked:return
        self.locked=locked;self.cache=None;self.refresh_actions()
        if locked and self.currentItem() is not None:
            editor=self.indexWidget(self.indexFromItem(self.currentItem(),COL_ACTION))
            if isinstance(editor,QComboBox):
                editor.setEnabled(False);editor.hidePopup();self.closeEditor(editor,QAbstractItemDelegate.EndEditHint.RevertModelCache)
    def sync_checks(self):
        with QSignalBlocker(self):
            for item in self.items.values():
                wanted=Qt.CheckState.Checked if item.isSelected() else Qt.CheckState.Unchecked
                if item.checkState(0)!=wanted:item.setCheckState(0,wanted)
        n=sum(i.isSelected() for i in self.items.values());header=self.header()
        header.check_state=Qt.CheckState.Checked if n and n==len(self.items) else Qt.CheckState.PartiallyChecked if n else Qt.CheckState.Unchecked
        header.viewport().update()
    def check_changed(self,item,col):
        if col==0:item.setSelected(item.checkState(0)==Qt.CheckState.Checked)
    def set_rows(self,profile,rows,locked=False):
        key=(profile,rows,locked)
        if key==self.cache:return
        if self.cache is not None and key[:2]==self.cache[:2]:
            self.set_locked(locked);self.cache=key;return
        if self.state()==QAbstractItemView.State.EditingState and profile==self.profile:return
        same=profile==self.profile
        def capture():
            return ({k for k,i in self.items.items() if k.startswith('D:') and i.isExpanded()},
                    {k for k,i in self.items.items() if i.isSelected()},
                    self.currentItem().data(0,ROLE) if self.currentItem() else None,
                    (self.verticalScrollBar().value(),self.horizontalScrollBar().value()),dict(self.staged))
        if same:
            expanded,selected,current,scroll,staged=capture();known_view=True
        else:
            if self.profile is not None:self.saved_views[self.profile]=capture()
            known_view=profile in self.saved_views
            expanded,selected,current,scroll,staged=self.saved_views.get(profile,(set(),set(),None,(0,0),{}))
        self.profile=profile;self.cache=key;self.locked=locked
        self.rows={'F:'+r['rel']:r for r in rows}
        valid={row_key(r) for r in rows if r.get('editable')}
        self.staged={k:v for k,v in staged.items() if k in valid}
        with QSignalBlocker(self):
            self.setUpdatesEnabled(False);self.setSortingEnabled(False)
            try:
                self.items={};self.children_by_folder={};self.clear()
                provider=QFileIconProvider(); folder_icon=provider.icon(QFileIconProvider.IconType.Folder);file_icon=provider.icon(QFileIconProvider.IconType.File)
                for key,r in self.rows.items():
                    parts=PurePosixPath(r['rel']).parts; parent=None
                    for j in range(1,len(parts)):
                        path='D:'+'/'.join(parts[:j]);self.children_by_folder.setdefault(path,[]).append(key)
                        if path not in self.items:
                            item=ConflictItem(parent if parent is not None else self);self.items[path]=item;item.setData(0,ROLE,path);item.setText(0,parts[j-1]);item.setIcon(0,folder_icon);item.setText(2,'Carpeta');item.setData(0,SORT,parts[j-1].casefold());item.setData(2,SORT,'carpeta');item.setCheckState(0,Qt.CheckState.Unchecked)
                        parent=self.items[path]
                    item=ConflictItem(parent if parent is not None else self);self.items[key]=item;item.setData(0,ROLE,key);item.setIcon(0,file_icon);item.setCheckState(0,Qt.CheckState.Unchecked)
                    modified=r.get('mtime');timestamp=modified/1e9 if type(modified) in (int,float) else 0
                    try:date=time.strftime('%d/%m/%Y %H:%M:%S',time.localtime(timestamp)) if timestamp else '—'
                    except (OSError,ValueError,OverflowError):date='—'
                    typ=PurePosixPath(r['rel']).suffix.lstrip('.').upper() or '—';amount=r.get('size');kind=KINDS.get(r.get('kind'),'Conflicto');state=STATES.get(r.get('state'),r.get('state',''))
                    for c,(label,val) in enumerate(((parts[-1],parts[-1].casefold()),(date,timestamp),(typ,typ.casefold()),(size(amount) if amount is not None else '—',amount or 0),(kind,kind.casefold()),(state,state.casefold()))):item.setText(c,label);item.setData(c,SORT,val)
                    item.setToolTip(0,r['rel']);item.setToolTip(5,str(r.get('error') or state))
                for key,children in self.children_by_folder.items():
                    item=self.items[key];items=[self.rows[x] for x in children];total=sum(r.get('size') or 0 for r in items);item.setText(3,size(total));item.setData(3,SORT,total);item.setText(4,f'{len(items)} archivos');item.setData(4,SORT,str(len(items)));item.setExpanded(key in expanded or not known_view and key.count('/')==0)
                self.refresh_actions()
                for k in selected:
                    if k in self.items:self.items[k].setSelected(True)
                if current in self.items:self.setCurrentItem(self.items[current],0,QItemSelectionModel.SelectionFlag.NoUpdate)
                self.sync_checks()
            finally:self.setSortingEnabled(True);self.setUpdatesEnabled(True)
        self.verticalScrollBar().setValue(scroll[0]);self.horizontalScrollBar().setValue(scroll[1]);self.changed.emit()
    def descendants(self,key):return [key] if key in self.rows else self.children_by_folder.get(key,[])
    def refresh_actions(self):
        with QSignalBlocker(self):
            for key,item in self.items.items():
                rows=[self.rows[x] for x in self.descendants(key)];editable=[r for r in rows if r.get('editable')]
                vals={r.get('action','pending') if r.get('_request_overlay') else self.staged.get(row_key(r),r.get('action','pending')) for r in rows}
                action=next(iter(vals)) if len(vals)==1 else 'mixed'
                choices=[]
                if editable and not self.locked:
                    choices=['pending']+[a for a in ('keep','delete','replace','keep_both') if all(compatible(r,a) for r in editable)]
                item.setText(COL_ACTION,ACTIONS.get(action,action));item.setData(COL_ACTION,SORT,ACTIONS.get(action,action));item.setData(COL_ACTION,CHOICES,choices)
                flags=item.flags()
                item.setFlags(flags|Qt.ItemFlag.ItemIsEditable if choices else flags&~Qt.ItemFlag.ItemIsEditable)
    def choose(self,key,action):
        if self.locked or key not in self.items:return
        selected=[k for k,i in self.items.items() if i.isSelected()]
        if key not in selected:selected=[key]
        for leaf in {x for k in selected for x in self.descendants(k)}:
            row=self.rows[leaf]
            if not compatible(row,action):continue
            k=row_key(row)
            if action=='pending' or action==row.get('action'):self.staged.pop(k,None)
            else:self.staged[k]=action
        self.refresh_actions();self.changed.emit()
    def decisions(self):return [{**r,'action':self.staged[row_key(r)]} for r in self.rows.values() if row_key(r) in self.staged]
    def reset_decisions(self):self.staged.clear();self.refresh_actions();self.changed.emit()
    def submitted(self,rows,profile=None):
        if profile is not None and profile!=self.profile:
            if profile in self.saved_views:
                *view,staged=self.saved_views[profile]
                for r in rows:
                    k=row_key(r)
                    if staged.get(k)==r.get('action'):staged.pop(k,None)
            return
        for r in rows:
            k=row_key(r)
            if self.staged.get(k)==r.get('action'):self.staged.pop(k,None)
        self.refresh_actions();self.changed.emit()


class PolicyEditor(QWidget):
    def __init__(self,policy,parent=None,available=True):
        super().__init__(parent);self.original=policy;layout=QVBoxLayout(self);form=QFormLayout();layout.addLayout(form)
        self.modified=QComboBox();self.deleted=QComboBox()
        for text,val in [('Conservar original y respaldar nueva versión','keep_both'),('Sobrescribir tras verificar la nueva versión','replace'),('Preguntar qué hacer','ask')]:self.modified.addItem(text,val)
        for text,val in [('Preguntar qué hacer','ask'),('Conservar siempre en el respaldo','keep'),('Eliminar automáticamente','delete')]:self.deleted.addItem(text,val)
        self.modified.setCurrentIndex(self.modified.findData(policy.modified));self.deleted.setCurrentIndex(self.deleted.findData(policy.deleted))
        form.addRow('Archivos modificados',self.modified);form.addRow('Archivos eliminados',self.deleted)
        self.moves=QCheckBox('Detectar movimientos y renombrados automáticamente');self.moves.setChecked(policy.detect_moves);layout.addWidget(self.moves)
        self.git=QCheckBox('Respetar .gitignore de carpetas y subcarpetas');self.git.setChecked(policy.respect_gitignore);layout.addWidget(self.git)
        note=QLabel('.bckignore (compartido por todos los equipos). Las reglas de inclusión ! prevalecen sobre .gitignore. Los archivos excluidos no se eliminan del respaldo.');note.setWordWrap(True);layout.addWidget(note)
        self.rules=QPlainTextEdit(policy.bckignore);self.rules.setPlaceholderText('# Ejemplo\n*.tmp\n**/Cache/\n!/VIDEO/metadata.xml');layout.addWidget(self.rules,1)
        r=QHBoxLayout();self.preview_path=QLineEdit();self.preview_path.setPlaceholderText('Ruta relativa de prueba…');r.addWidget(self.preview_path,1);b=QPushButton('Validar / probar regla');b.clicked.connect(self.preview);r.addWidget(b);layout.addLayout(r)
        self.note=QLabel('Las políticas se aplican también a discrepancias existentes.');self.note.setWordWrap(True);layout.addWidget(self.note)
        if not available:self.setEnabled(False);self.note.setText('No se pudo leer la política compartida. No se modificarán las reglas.')
    def value(self):return Policy(self.modified.currentData(),self.deleted.currentData(),self.moves.isChecked(),self.git.isChecked(),self.rules.toPlainText()).validate()
    def preview(self):
        try:
            spec=compile_backup(self.rules.toPlainText());p=self.preview_path.text().strip().replace('\\','/')
            if not p:self.note.setText('Sintaxis válida.');return
            answer=spec.check_file(p).include
            self.note.setText('Excluido por .bckignore' if answer is True else 'Incluido explícitamente por .bckignore' if answer is False else 'Sin regla .bckignore aplicable; se evaluará .gitignore en el escaneo si está habilitado.')
        except (ValueError,TypeError) as ex:self.note.setText(str(ex))
