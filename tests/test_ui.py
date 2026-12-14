"""Qt smoke tests: run on the Windows build worker or an offscreen Qt installation."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication
from backup_desk import ui
from backup_desk.config import Profile


@pytest.fixture(scope='module')
def app():
    instance=QApplication.instance() or QApplication([])
    instance.setQuitOnLastWindowClosed(False)
    yield instance


def test_native_palette_and_graph(app,monkeypatch):
    monkeypatch.setattr(ui,'windows_accent',lambda:QColor('#d98c2f'))
    for theme in ('Claro','Oscuro'):
        ui.apply_theme(app,theme)
        assert app.palette().color(QPalette.ColorRole.Highlight).name()=='#d98c2f'
        assert app.palette().color(QPalette.ColorRole.Base).name() in ('#ffffff','#232323')
        table=ui.table(['Carpeta','Verificado','Total','Archivos','Progreso'])
        ui.fill(table,[('VIDEO','1 MB','2 MB','1/2',(50.0,))])
        table.setCurrentCell(0,0);table.resize(620,140);table.show();app.processEvents()
        assert not table.viewport().grab().isNull()
        assert table.item(0,4).data(Qt.ItemDataRole.UserRole)==50.0
        table.close()
        graph=ui.SpeedGraph();graph.resize(300,130);graph.sample(12500000);graph.show();app.processEvents()
        assert not graph.grab().isNull();graph.close()


def test_window_layout_and_verification_state(app,tmp_path,monkeypatch):
    monkeypatch.setattr(ui,'DATA',tmp_path)
    monkeypatch.setattr(ui,'autostart_enabled',lambda:False)
    monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    window=ui.MainWindow([])
    try:
        assert window.windowTitle().startswith('Backup Desk')
        assert window.main_split.count()==2 and window.sections.count()==3
        assert window.transfer_split.count()==2
        profile=Profile('id','Prueba','v','src','src',str(tmp_path))
        window.profiles=[profile];window.current_id=profile.id
        d={'phase':'Verificando temporal NAS','nas_online':True,'current':{'phase':'Verificando temporal NAS','file':'video.mov','bytes':100,'total':200,'speed':20},'bytes':200,'verified':0,'files':1,'complete':0}
        window.snapshots[profile.id]=d;window.render(force=True)
        import weakref
        assert isinstance(window.groups._priority_callback,weakref.WeakMethod)
        assert window.groups._priority_callback().__self__ is window
        assert 'todavía no se muestra en su ruta final' in window.current.text()
        assert window.file_bar.value()==500 and window.global_bar.value()==0
        assert window.metrics['speed'].text()=='—'
        assert not window.activity.isHidden()
        window.snapshots[profile.id]={**d,'phase':'Esperando disco','stale':True};window.render(force=True)
        assert 'sin actividad confirmada' in window.current.text()
        assert window.file_bar.value()==0
        window.sections.setSizes([100,110,400]);window.save_layout()
        assert (tmp_path/'layout.ini').exists()
    finally:
        window.timer.stop();window.update_timer.stop();window.accent_timer.stop();window.layout_timer.stop()
        window.closing=True;window.tray.hide();window.close()


@pytest.mark.parametrize('theme', ['Claro','Oscuro'])
@pytest.mark.parametrize('accent', ['#ed0091','#0078d4','#808080'])
def test_activity_palette_is_vivid_but_not_extreme(app,monkeypatch,theme,accent):
    monkeypatch.setattr(ui,'windows_accent',lambda:QColor(accent))
    ui.apply_theme(app,theme)
    palette=app.palette()
    base,stripe=ui.activity_colors(palette)
    assert max(abs(x-y) for x,y in zip(base.getRgb()[:3],QColor(accent).getRgb()[:3]))<=21
    delta=max(abs(x-y) for x,y in zip(base.getRgb()[:3],stripe.getRgb()[:3]))
    assert 30<=delta<=77
    assert base.alpha()==stripe.alpha()==255


def test_status_animation_and_activity_position(app,tmp_path,monkeypatch):
    monkeypatch.setattr(ui,'DATA',tmp_path)
    monkeypatch.setattr(ui,'autostart_enabled',lambda:False)
    monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    window=ui.MainWindow([])
    try:
        window.timer.stop()
        assert [ui.animated_phase('Escaneando',True,t) for t in (0,.5,.9,1.3)]==['Escaneando.','Escaneando..','Escaneando...','Escaneando.']
        assert ui.animated_phase('Al día',False,10)=='Al día'
        profile=Profile('id','Prueba','v','src','src',str(tmp_path));window.profiles=[profile];window.current_id=profile.id
        window.resize(820,600);window.main_split.setSizes([280,500]);window.show();app.processEvents()
        assert not window.phase.wordWrap()
        assert window.activity.sizePolicy().retainSizeWhenHidden()
        for phase in ('Escaneando','Comprobando parcial','Comprobando último checkpoint NAS'):
            window.snapshots[profile.id]={'phase':phase,'nas_online':True,'message':'Comprobación de archivos'}
            window.render(force=True);app.processEvents()
            assert not window.activity.isHidden()
            assert window.activity.geometry().top()>window.message.geometry().bottom()
            assert window.activity.geometry().left()==window.phase.geometry().left()
            assert not window.activity.grab().isNull()
            assert window.phase.toolTip()==phase
            geometry=lambda: tuple(w.geometry().getRect() for w in (window.phase,window.message,window.activity,window.paths))
            previous=geometry()
            for i,elapsed in enumerate((.1,.5,.9)):
                window._phase_animation_start=ui.time.monotonic()-elapsed
                window.render(force=True);app.processEvents()
                assert window.phase.text()==phase+'.'*(i+1)
                assert geometry()==previous
        previous_paths=window.paths.geometry().getRect()
        window.snapshots[profile.id]={'phase':'Al día','nas_online':True,'message':'Comprobación de archivos'};window.render(force=True);app.processEvents()
        assert window.activity.isHidden()
        assert window.paths.geometry().getRect()==previous_paths
        window.snapshots[profile.id]={'phase':'Esperando NAS','nas_online':False,'stale':True};window.render(force=True);assert not window.activity.isHidden()
    finally:
        window.timer.stop();window.update_timer.stop();window.accent_timer.stop();window.layout_timer.stop();window.closing=True;window.tray.hide();window.close()


def test_theme_changes_on_existing_widgets_and_tray(app,tmp_path,monkeypatch):
    monkeypatch.setattr(ui,'DATA',tmp_path)
    monkeypatch.setattr(ui,'autostart_enabled',lambda:False)
    monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    monkeypatch.setattr(ui,'windows_accent',lambda:QColor('#ed0091'))
    ui.apply_theme(app,'Claro')
    window=ui.MainWindow([])
    try:
        window.timer.stop();window.show();app.processEvents()
        for theme,fg in [('Oscuro','#ededed'),('Claro','#202020'),('Oscuro','#ededed'),('Claro','#202020')]:
            ui.apply_theme(app,theme);app.processEvents()
            for label in [window.title,window.phase,window.footer,window.paths,window.current,*window.metrics.values(),window.tray_phase,window.tray_speed]:
                assert not label.styleSheet()
                assert label.palette().color(QPalette.ColorRole.WindowText).name()==fg
            assert window.groups.palette().color(QPalette.ColorRole.Text).name()==fg
            assert window.tray_progress.palette().color(QPalette.ColorRole.Highlight).name()=='#ed0091'
        assert not window.grab().isNull()
    finally:
        window.timer.stop();window.update_timer.stop();window.accent_timer.stop();window.layout_timer.stop();window.closing=True;window.tray.hide();window.close()


def test_tray_menu_and_status_overlay(app,tmp_path,monkeypatch):
    monkeypatch.setattr(ui,'DATA',tmp_path)
    monkeypatch.setattr(ui,'autostart_enabled',lambda:False)
    monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    window=ui.MainWindow([])
    try:
        window.timer.stop()
        a=Profile('a','Idle','v','src','src',str(tmp_path))
        b=Profile('b','Copy & <test>','v','src','src2',str(tmp_path))
        window.profiles=[a,b];window.populate('a')
        window.snapshots[a.id]={'phase':'Al día','nas_online':True,'bytes':100,'verified':100,'files':1,'complete':1}
        d={'phase':'Copiando','nas_online':True,'bytes':200,'verified':100,'files':2,'complete':1,'source':str(tmp_path),'current':{'phase':'Copiando','file':'a & <b>.mov','bytes':20,'total':100,'speed':5}}
        window.snapshots[b.id]=d;window.render(force=True)
        assert window.tray_profile.text()==b.name
        assert window.tray_progress.value()==500
        assert '50.0 %' in window.tray.toolTip()
        assert window.tray_pilot.state=='active'
        assert not window.tray.icon().pixmap(16,16).isNull()
        assert window.tray_dest.isEnabled()
        assert window.tray_source.isEnabled()
        assert len(window.tray_menu.actions())>=10
        called=[];window.tray_command(lambda:called.append(window.current_id))
        assert called==['b']
        assert window.nas_pilot.state=='ready'
        assert '&amp; &lt;b&gt;' in window.current.text()
        window.snapshots[b.id]={**d,'phase':'Esperando NAS','nas_online':False,'stale':True};window.render(force=True)
        assert window.nas_pilot.state=='error' and window.tray_pilot.state=='error'
        assert 'último registro' in window.tray_detail.text()
        assert window.tray_speed.text()=='Velocidad: —'
        assert window.tray_eta.text()=='Restante: —'
    finally:
        window.timer.stop();window.update_timer.stop();window.accent_timer.stop();window.layout_timer.stop();window.closing=True;window.tray.hide();window.close()


def test_tray_badge_visible_at_native_sizes(app):
    from PySide6.QtGui import QImage
    palette=app.palette()
    for px in (16,20,24,32,40,48,64):
        ready=ui.status_icon('ready',palette).pixmap(px,px).toImage().convertToFormat(QImage.Format.Format_ARGB32)
        error=ui.status_icon('error',palette).pixmap(px,px).toImage().convertToFormat(QImage.Format.Format_ARGB32)
        # Sizeable status-coloured core, with contrasting outline.
        pixels=[(x,y) for y in range(px//2,px) for x in range(px//2,px)]
        green=sum(ready.pixelColor(x,y).name()=='#39b85a' for x,y in pixels)
        red=sum(error.pixelColor(x,y).name()=='#e34d4d' for x,y in pixels)
        assert green>=12 and red>=12
        assert any(ready.pixelColor(x,y).name()=='#f6f6f6' for x,y in pixels), px
        assert any(ready.pixelColor(x,y).name()=='#202020' for x,y in pixels), px


def test_update_progress_respects_tray_and_click(app,tmp_path,monkeypatch):
    from PySide6.QtWidgets import QSystemTrayIcon
    monkeypatch.setattr(ui,'DATA',tmp_path)
    monkeypatch.setattr(ui,'autostart_enabled',lambda:False)
    monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    window=ui.MainWindow([])
    try:
        window.hide();window.show_update_progress('Descargando actualización',50,100)
        assert window.update_dialog is None and not window.isVisible()
        assert '40%' in window.tray.toolTip()
        window.tray_activated(QSystemTrayIcon.ActivationReason.Trigger)
        assert window.update_dialog.isVisible() and not window.isVisible()
        assert window.update_bar.value()==40
        window.close_update_progress();window.show()
        window.show_update_progress('Descargando actualización',100,100)
        assert window.update_dialog is None and window.sidebar_update_bar.isVisible() and window.sidebar_update_bar.value()==80
        window.close_update_progress()
    finally:
        window.timer.stop();window.update_timer.stop();window.accent_timer.stop();window.layout_timer.stop()
        window.close_update_progress();window.closing=True;window.tray.hide();window.close()


def test_deep_tree_expansion_preserved(app):
    tree=ui.folder_tree()
    groups=[{'path':path,'verified':1,'bytes':2,'done':1,'files':2,'nas_only':0} for path in ('A','A/B','A/B/C')]
    ui.fill_tree(tree,groups,'profile',{'A','A/B'})
    root=tree.topLevelItem(0);assert root.isExpanded() and root.child(0).isExpanded()
    assert root.child(0).child(0).text(0)=='C'
    ui.fill_tree(tree,[{**g,'verified':2} for g in groups],'profile',{'A','A/B'})
    assert tree.topLevelItem(0).child(0).isExpanded()
    tree.close()


def test_native_row_selection_height_and_outside_click(app,monkeypatch):
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractItemView,QWidget,QVBoxLayout,QPushButton,QStyledItemDelegate
    monkeypatch.setattr(ui,'windows_accent',lambda:QColor('#ed0091'))
    ui.apply_theme(app,'Oscuro')
    parent=QWidget();layout=QVBoxLayout(parent);tree=ui.folder_tree();layout.addWidget(tree)
    button=QPushButton('Outside table');layout.addWidget(button)
    groups=[{'path':path,'verified':1,'bytes':2,'done':1,'files':2,'nas_only':0} for path in ('A','A/B','A/B/C')]
    ui.fill_tree(tree,groups,'profile',{'A','A/B'})
    parent.resize(1000,400);parent.show();app.processEvents()
    assert tree.selectionBehavior()==QAbstractItemView.SelectionBehavior.SelectRows
    assert isinstance(tree.itemDelegate(),QStyledItemDelegate)
    assert isinstance(tree.itemDelegate(),ui.NativeRowDelegate)
    root=tree.topLevelItem(0);child=root.child(0);deep=child.child(0)
    heights=[tree.visualItemRect(item).height() for item in (root,child,deep)]
    assert heights[0]>=28 and heights[1]>=24 and heights[2]>=20
    assert heights[0]>heights[1]>heights[2]
    tree.setCurrentItem(child,2)
    assert len(tree.selectionModel().selectedIndexes())==7
    ui.fill_tree(tree,[{**g,'verified':2} for g in groups],'profile',{'A','A/B'})
    assert tree.currentColumn()==2 and tree.currentItem().data(0,Qt.ItemDataRole.UserRole)=='A/B'
    assert len(tree.selectionModel().selectedIndexes())==7
    QTest.mouseClick(tree.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(100,tree.viewport().height()-4))
    assert not tree.selectionModel().hasSelection()
    ui.fill_tree(tree,groups,'profile',{'A','A/B'})
    assert not tree.selectionModel().hasSelection()
    assert tree.currentItem() is None
    tree.setCurrentItem(tree.topLevelItem(0),0)
    QTest.mouseClick(button,Qt.MouseButton.LeftButton)
    assert not tree.selectionModel().hasSelection()
    tree.setCurrentItem(tree.topLevelItem(0),0)
    QApplication.sendEvent(parent,QEvent(QEvent.Type.WindowDeactivate))
    assert not tree.selectionModel().hasSelection()
    parent.close()


def test_table_row_selection_refresh_and_blank_click(app):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    table=ui.table(['Archivo','Tamaño','Estado','Detalle'])
    table.resize(1000,300);table.show();app.processEvents()
    rows=[('a','1','Pendiente',''),('b','2','Verificado','')]
    ui.fill(table,rows);table.setCurrentCell(1,2)
    ui.fill(table,rows[::-1])
    assert table.currentRow()==0 and table.currentColumn()==2
    assert len(table.selectionModel().selectedIndexes())==4
    QTest.mouseClick(table.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(100,table.viewport().height()-4))
    assert not table.selectionModel().hasSelection() and not table.currentIndex().isValid()
    ui.fill(table,rows)
    assert not table.selectionModel().hasSelection() and not table.currentIndex().isValid()
    table.close()



def test_selection_guard_survives_missing_python_attributes(app):
    from PySide6.QtCore import QEvent
    from shiboken6 import delete
    table=ui.table(['Archivo','Tamaño','Estado','Detalle'])
    guard=table._selection_guard
    try:
        # Qt can still call the Python override during wrapper teardown.
        ref=guard._view_ref
        del guard._view_ref
        try:
            assert guard.eventFilter(table,QEvent(QEvent.Type.User)) is False
            assert guard.eventFilter(table,QEvent(QEvent.Type.ApplicationDeactivate)) is False
            QApplication.sendEvent(table,QEvent(QEvent.Type.ApplicationDeactivate))
        finally:
            guard._view_ref=ref
    finally:
        delete(table)


def test_selection_guard_detaches_and_survives_view_destruction(app,monkeypatch,capfd):
    import gc
    import sys
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget,QVBoxLayout
    from shiboken6 import delete
    exceptions=[]
    monkeypatch.setattr(sys,'excepthook',lambda *args:exceptions.append(args))
    parent=QWidget();layout=QVBoxLayout(parent)
    table=ui.table(['Archivo','Tamaño','Estado','Detalle']);layout.addWidget(table)
    guard=table._selection_guard
    ui.fill(table,[('a','1','Pendiente','')]);table.setCurrentCell(0,0)
    guard.detach()
    assert guard._view_ref is None
    assert guard.eventFilter(table,QEvent(QEvent.Type.ApplicationDeactivate)) is False
    assert table.selectionModel().hasSelection()
    # Also destroy a second view with its filter still installed, exercising
    # the automatic destroyed-signal cleanup rather than just manual detach.
    active=ui.table(['Archivo','Tamaño','Estado','Detalle']);layout.addWidget(active)
    ui.fill(active,[('b','2','Verificado','')]);active.setCurrentCell(0,0)
    active_guard=active._selection_guard
    delete(parent)
    del table,guard,active,active_guard,parent,layout
    gc.collect()
    other=QWidget()
    try:
        QApplication.sendEvent(other,QEvent(QEvent.Type.ApplicationDeactivate))
        app.processEvents()
    finally:
        delete(other)
    assert not exceptions
    assert 'Error calling Python override of QObject::eventFilter()' not in capfd.readouterr().err



def test_selection_guard_interpreter_shutdown(app):
    import subprocess
    import sys
    from pathlib import Path
    script="""
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
from backup_desk import ui
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
window=QWidget()
layout=QVBoxLayout(window)
for i in range(4):
    table=ui.table(['Archivo','Tamaño','Estado','Detalle'])
    layout.addWidget(table)
    ui.fill(table,[('a','1','Pendiente','')])
    table.setCurrentCell(0,0)
window.show()
app.processEvents()
window.close()
app.processEvents()
# Leave widgets alive for normal interpreter shutdown, as in pytest.
"""
    result=subprocess.run([sys.executable,'-c',script],cwd=Path(ui.__file__).resolve().parent.parent,
                          capture_output=True,text=True,timeout=30)
    assert result.returncode==0, result.stderr
    assert 'Error calling Python override of QObject::eventFilter()' not in result.stderr, result.stderr
    assert 'Traceback (most recent call last)' not in result.stderr, result.stderr


def test_folder_priority_dropdown_sort_and_refresh(app):
    tree=ui.folder_tree();changes=[]
    groups=[dict(path=path,verified=0,bytes=n,done=0,files=1,nas_only=0) for path,n in [('A',10),('A/Only',5),('B',2),('C',100)]]
    callback=lambda *args:changes.append(args)
    ui.fill_tree(tree,groups,'p',{'A'},{'a':2},callback)
    a=tree._folder_items['A'];only=tree._folder_items['A/Only'];combo=tree.itemWidget(a,6)
    assert combo.count()==3 and combo.currentIndex()==2 and combo.isEnabled()
    assert tree.itemWidget(only,6).count()==1 and not tree.itemWidget(only,6).isEnabled()
    assert not changes
    combo.setCurrentIndex(1);assert changes==[('p','A',1)]
    tree.sortItems(2,Qt.SortOrder.DescendingOrder)
    assert [tree.topLevelItem(i).text(0) for i in range(3)]==['C','A','B']
    assert a.child(0) is only
    ui.fill_tree(tree,[{**g,'verified':1} for g in groups],'p',{'A'},{'a':1},callback)
    assert tree.itemWidget(a,6) is combo and a.isExpanded()
    assert changes==[('p','A',1)]
    tree.close()


def test_progress_delegate_horizontal_state(app):
    from PySide6.QtWidgets import QProxyStyle,QStyle,QStyleOptionViewItem
    from PySide6.QtGui import QImage,QPainter
    from PySide6.QtCore import QRect
    class CaptureStyle(QProxyStyle):
        def __init__(self):super().__init__('Fusion');self.states=[]
        def drawControl(self,element,option,painter,widget=None):
            if element==QStyle.ControlElement.CE_ProgressBar:self.states.append(option.state)
            super().drawControl(element,option,painter,widget)
    tree=ui.folder_tree();style=CaptureStyle();tree.setStyle(style)
    ui.fill_tree(tree,[dict(path='A',verified=1,bytes=4,done=0,files=1,nas_only=0)],'p',None)
    option=QStyleOptionViewItem();option.widget=tree;option.rect=QRect(0,0,200,30)
    image=QImage(200,30,QImage.Format.Format_ARGB32);painter=QPainter(image)
    try:tree.itemDelegateForColumn(5).paint(painter,option,tree.indexFromItem(tree.topLevelItem(0),5))
    finally:painter.end()
    assert style.states and style.states[-1] & QStyle.StateFlag.State_Horizontal
    tree.setStyle(app.style());tree.close()


def test_folder_priority_callback_does_not_retain_receiver(app):
    import gc
    import weakref
    from shiboken6 import delete
    changes=[]
    class Receiver:
        def change_priority(self,*args):changes.append(args)
    receiver=Receiver();ref=weakref.ref(receiver)
    tree=ui.folder_tree()
    try:
        groups=[dict(path=path,verified=0,bytes=1,done=0,files=1,nas_only=0) for path in ('A','B')]
        ui.fill_tree(tree,groups,'p',None,{},receiver.change_priority)
        combo=tree.itemWidget(tree._folder_items['A'],6)
        combo.setCurrentIndex(1)
        assert changes==[('p','A',1)]
        del receiver
        gc.collect()
        assert ref() is None
        combo.setCurrentIndex(0)
        assert changes==[('p','A',1)]
    finally:
        delete(tree)

# Phase D: actual Qt tree, native selection and shared policy editor.
def discrepancy(rel,kind='deleted',editable=True,revision='legacy',token='a'*64,amount=10):
    return {'rel':rel,'kind':kind,'editable':editable,'revision':revision,'token':token,'size':amount,'mtime':1700000000000000000,'state':'pending' if editable else 'kept','action':'pending' if editable else 'keep'}


def test_conflicts_tree_multiselection_recursive_and_readonly(app):
    from backup_desk.conflict_ui import ConflictTree, COL_ACTION, CHOICES
    tree=ConflictTree()
    try:
        rows=[discrepancy('MAKING_OF/DIA_1/a.xml'),discrepancy('MAKING_OF/DIA_2/b.xml'),discrepancy('VIDEO/c.mov','modified'),discrepancy('MAKING_OF/DIA_1/readonly.xml',editable=False)]
        tree.set_rows('project',rows)
        assert tree.topLevelItemCount()==2
        assert tree.items['D:MAKING_OF/DIA_1'].childCount()==2
        a=tree.items['F:MAKING_OF/DIA_1/a.xml'];b=tree.items['F:MAKING_OF/DIA_2/b.xml'];c=tree.items['F:VIDEO/c.mov'];automatic=tree.items['F:MAKING_OF/DIA_1/readonly.xml']
        for i in (a,b,c,automatic):i.setSelected(True)
        tree.choose('F:MAKING_OF/DIA_1/a.xml','delete')
        assert {r['rel'] for r in tree.decisions()}=={'MAKING_OF/DIA_1/a.xml','MAKING_OF/DIA_2/b.xml'}
        assert not automatic.data(COL_ACTION,CHOICES)
        tree.clearSelection();tree.items['D:MAKING_OF'].setSelected(True)
        tree.choose('D:MAKING_OF','keep')
        assert all(r['action']=='keep' for r in tree.decisions()) and len(tree.decisions())==2
        tree.set_rows('project',[{**r,'revision':'b'*32} for r in rows])
        assert not tree.decisions()
    finally:tree.close();tree.deleteLater();app.processEvents()


def test_conflicts_tree_preserves_selection_expansion_staging_and_sort(app):
    from backup_desk.conflict_ui import ConflictTree,COL_ACTION,CHOICES
    tree=ConflictTree()
    try:
        rows=[discrepancy('A/deep/a.xml',amount=1000),discrepancy('A/deep/b.xml',amount=9)]
        tree.set_rows('p',rows);folder=tree.items['D:A/deep'];folder.setExpanded(True)
        tree.items['F:A/deep/b.xml'].setSelected(True);tree.choose('F:A/deep/b.xml','delete')
        tree.sortItems(3,Qt.SortOrder.AscendingOrder);assert folder.child(0).text(0)=='b.xml'
        tree.set_rows('p',[{**r,'state':'requested'} for r in rows]);assert tree.items['D:A/deep'].isExpanded()
        assert tree.items['F:A/deep/b.xml'].isSelected() and len(tree.decisions())==1
        tree.set_rows('other',[]);tree.set_rows('p',rows)
        assert tree.items['D:A/deep'].isExpanded() and len(tree.decisions())==1
        tree.set_rows('p',rows,locked=True)
        assert not tree.items['F:A/deep/b.xml'].data(COL_ACTION,CHOICES) and len(tree.decisions())==1
    finally:tree.close();tree.deleteLater();app.processEvents()


def test_policy_editor_loads_and_validates_shared_rules(app):
    from backup_desk.conflict_ui import PolicyEditor
    from backup_desk.policy import Policy
    initial=Policy(modified='ask',deleted='keep',respect_gitignore=True,bckignore='*.xml\n!/a.xml')
    editor=PolicyEditor(initial)
    try:
        assert editor.value()==initial
        editor.preview_path.setText('a.xml');editor.preview();assert 'Incluido explícitamente' in editor.note.text()
        editor.preview_path.setText('b.xml');editor.preview();assert 'Excluido' in editor.note.text()
        editor.deleted.setCurrentIndex(editor.deleted.findData('delete'));assert editor.value().deleted=='delete'
    finally:editor.close();editor.deleteLater();app.processEvents()


def test_conflicts_panel_reuses_existing_tab_and_keeps_historical_rows(app,tmp_path,monkeypatch):
    monkeypatch.setattr(ui,'DATA',tmp_path);monkeypatch.setattr(ui,'autostart_enabled',lambda:False);monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    window=ui.MainWindow([])
    try:
        assert window.tabs.count()==5 and window.tabs.tabText(3)=='Avisos y errores'
        assert window.issue_tabs.count()==2
        window.current_id='p';row=discrepancy('A/old.xml');window.snapshots['p']={'source_inventory_complete':True,'conflict_rows':[row]};window.render_errors()
        assert len(window.conflict_tree.rows)==1 and not window.conflict_tree.locked
        window.snapshots['p']={'source_inventory_complete':False,'conflict_rows':[]};window.render_errors()
        assert len(window.conflict_tree.rows)==1 and window.conflict_tree.locked
        window.snapshots['p']={'source_inventory_complete':True,'conflict_rows':[]};window.render_errors()
        assert not window.conflict_tree.rows
    finally:
        for timer in (window.timer,window.update_timer,window.accent_timer,window.layout_timer,window.request_timer):timer.stop()
        window.closing=True;window.tray.hide();window.close()



def test_conflicts_header_select_all_including_collapsed_rows(app):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from backup_desk.conflict_ui import ConflictTree,CHOICES,COL_ACTION
    tree=ConflictTree();tree.resize(1000,300);tree.show();app.processEvents()
    try:
        tree.set_rows('p',[discrepancy('A/deep/a.xml'),discrepancy('B/b.xml')]);tree.collapseAll()
        header=tree.header();pos=QPoint(header.sectionViewportPosition(0)+8,header.height()//2)
        QTest.mouseClick(header.viewport(),Qt.MouseButton.LeftButton,pos=pos)
        assert all(i.isSelected() for i in tree.items.values())
        assert header.check_state==Qt.CheckState.Checked
        # Windows can deliver the press to QWindow before QWidget. The
        # global guard must not clear the selection on that first delivery.
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        event=QMouseEvent(QEvent.Type.MouseButtonPress,QPointF(pos),QPointF(pos),Qt.MouseButton.LeftButton,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
        tree._selection_guard.eventFilter(tree.windowHandle(),event)
        assert header.check_state==Qt.CheckState.Checked
        QTest.mousePress(header.viewport(),Qt.MouseButton.LeftButton,pos=pos)
        assert header.check_state==Qt.CheckState.Checked
        QTest.mouseRelease(header.viewport(),Qt.MouseButton.LeftButton,pos=pos)
        assert not tree.selectionModel().hasSelection()
        assert header.check_state==Qt.CheckState.Unchecked
        tree.expandAll();tree.setCurrentItem(tree.items['F:A/deep/a.xml'],0)
        QTest.mouseClick(tree.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(100,tree.viewport().height()-4))
        assert not tree.currentIndex().isValid() and not tree.selectionModel().hasSelection()
        tree.set_rows('p',[discrepancy('A/deep/a.xml')]);tree.set_locked(True)
        assert not tree.items['F:A/deep/a.xml'].data(COL_ACTION,CHOICES)
    finally:tree.close();tree.deleteLater();app.processEvents()


def test_conflict_pending_overlay_keeps_action_and_disables_editing(app,tmp_path,monkeypatch):
    from backup_desk.conflict_ui import COL_ACTION,CHOICES
    monkeypatch.setattr(ui,'DATA',tmp_path);monkeypatch.setattr(ui,'autostart_enabled',lambda:False);monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    window=ui.MainWindow([])
    try:
        window.current_id='p';row=discrepancy('A/old.xml');window.snapshots['p']={'source_inventory_complete':True,'conflict_rows':[row]};window.render_errors()
        window.conflict_tree.choose('F:A/old.xml','delete')
        assert window.apply_conflicts.isEnabled()
        window.shared_requests['p']={'a'*32:{'id':'a'*32,'kind':'decisions','stage':'registered','payload':[{**row,'action':'delete'}]}}
        window.render_errors();item=window.conflict_tree.items['F:A/old.xml']
        assert item.text(COL_ACTION)=='Eliminar' and not item.data(COL_ACTION,CHOICES)
        assert not window.apply_conflicts.isEnabled() and not window.reset_conflicts.isEnabled()
        assert 'Ejecutando' in window.conflict_note.text()
        assert 'Ver configuración pendiente' in window.edit_button.text()
    finally:
        for timer in (window.timer,window.update_timer,window.accent_timer,window.layout_timer,window.request_timer):timer.stop()
        window.closing=True;window.tray.hide();window.close()


def test_stale_matching_remote_inventory_allows_staging_not_unconfirmed_send(app,tmp_path,monkeypatch):
    from backup_desk.config import Profile
    monkeypatch.setattr(ui,'DATA',tmp_path);monkeypatch.setattr(ui,'autostart_enabled',lambda:False);monkeypatch.setattr(ui.MainWindow,'check_update',lambda self:None)
    window=ui.MainWindow([])
    try:
        p=Profile('p','test','volume','src','src',str(tmp_path))
        window.profiles=[p];window.current_id=p.id
        row=discrepancy('A/old.xml')
        snap={'shared':True,'identity':p.identity,'source_inventory_complete':True,'inventory_read_ok':False,'inventory_lagging':True,'conflict_rows':[row]}
        window.snapshots[p.id]=snap;window.request_health[p.id]=False;window.render_errors()
        assert not window.conflict_tree.locked
        window.conflict_tree.choose('F:A/old.xml','keep')
        assert window.conflict_tree.decisions() and not window.apply_conflicts.isEnabled() and window.reset_conflicts.isEnabled()
        window.request_health[p.id]=True;window.refresh_conflict_controls();assert window.apply_conflicts.isEnabled()
        window.snapshots[p.id]={**snap,'identity_mismatch':True};window.render_errors()
        assert window.conflict_tree.locked and not window.apply_conflicts.isEnabled()
    finally:
        for timer in (window.timer,window.update_timer,window.accent_timer,window.layout_timer,window.request_timer):timer.stop()
        window.closing=True;window.tray.hide();window.close()
