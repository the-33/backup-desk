"""Shared native table selection and last-current-cell styling."""
import weakref
from shiboken6 import isValid
from PySide6.QtCore import Qt, QObject, QEvent
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication,QWidget,QAbstractItemView,QTreeWidget,QStyledItemDelegate,QStyleOptionViewItem,QStyleOptionFocusRect,QStyle

def blend_color(a,b,weight):
    """Blend RGB colours without transparency, so contrast is predictable."""
    return QColor(*(round(x+(y-x)*weight) for x,y in zip(a.getRgb()[:3],b.getRgb()[:3])))


def contrast_text(color):
    def linear(x):
        x=x/255;return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4
    lum=sum(a*linear(b) for a,b in zip((.2126,.7152,.0722),(color.red(),color.green(),color.blue())))
    return QColor('#000000' if (lum+.05)/.05>=1.05/(lum+.05) else '#ffffff')


# Native Fusion selection and a global outside-click guard. Clear the active
# row selection, retaining the current index as a visual reference.
def belongs_to_view(widget,view):
    # A combo popup can be a separate Qt window while retaining its widget parent.
    while isinstance(widget,QWidget) and isValid(widget):
        if widget==view:return True
        widget=widget.parentWidget()
    return False


class TableSelectionGuard(QObject):
    def __init__(self,view):
        super().__init__(view)
        # Do not keep the view alive through its child event filter. Qt can
        # dispatch application events while Python wrappers are being torn down.
        self._view_ref=weakref.ref(view)
        view.destroyed.connect(self.detach)
        QApplication.instance().installEventFilter(self)

    def repaint(self,*_):
        ref=getattr(self,'_view_ref',None);view=ref() if ref else None
        if view is not None and isValid(view):
            viewport=view.viewport()
            if viewport is not None and isValid(viewport):viewport.update()

    def detach(self):
        self._view_ref=None
        app=QApplication.instance()
        if app is not None and isValid(app) and isValid(self):
            app.removeEventFilter(self)

    def eventFilter(self,watched,event):
        kind=event.type()
        if kind not in (QEvent.Type.MouseButtonPress,QEvent.Type.NonClientAreaMouseButtonPress,
                        QEvent.Type.ApplicationDeactivate,QEvent.Type.ApplicationStateChange,
                        QEvent.Type.WindowDeactivate):
            return False
        ref=getattr(self,'_view_ref',None)
        view=ref() if ref is not None else None
        if view is None or not isValid(self) or not isValid(view):
            return False
        viewport=view.viewport()
        if viewport is None or not isValid(viewport) or view.selectionModel() is None:return False
        if kind in (QEvent.Type.MouseButtonPress,QEvent.Type.NonClientAreaMouseButtonPress):
            # Native QWindow delivery precedes the QWidget delivery on Windows.
            # Clearing here would erase the header selection before its click.
            if kind==QEvent.Type.MouseButtonPress and not isinstance(watched,QWidget):return False
            inside=(kind==QEvent.Type.MouseButtonPress and watched == view.viewport() and view.indexAt(event.position().toPoint()).isValid())
            # Blank space clears both active selection and the last-current marker.
            if watched == viewport and not inside:
                view.selectionModel().clear();viewport.update();return True
            # Editors, headers and scrollbars belong to the same table.
            if watched != viewport and belongs_to_view(watched,view):
                inside=True
            if not inside:
                view.clearSelection();viewport.update()
        elif kind==QEvent.Type.ApplicationDeactivate or (kind==QEvent.Type.ApplicationStateChange and QApplication.applicationState()!=Qt.ApplicationState.ApplicationActive) or (kind==QEvent.Type.WindowDeactivate and watched == view.window()):
            if not belongs_to_view(QApplication.activePopupWidget(),view):
                view.clearSelection();view.viewport().update()
        return False


def native_row_selection(view, multiple=False):
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multiple else QAbstractItemView.SelectionMode.SingleSelection)
    view._selection_guard=TableSelectionGuard(view)
    view.selectionModel().currentChanged.connect(view._selection_guard.repaint)


class NativeRowDelegate(QStyledItemDelegate):
    """Native Fusion rendering with separate row, current and inactive accents."""
    def cell_option(self,option,index):
        cell=QStyleOptionViewItem(option);self.initStyleOption(cell,index)
        view=self.parent();selected=bool(cell.state & QStyle.StateFlag.State_Selected)
        current=view.currentIndex()==index if isinstance(view,QAbstractItemView) else False
        if selected:
            pal=QPalette(cell.palette)
            base=pal.color(QPalette.ColorRole.AlternateBase if cell.features & QStyleOptionViewItem.ViewItemFeature.Alternate else QPalette.ColorRole.Base)
            accent=pal.color(QPalette.ColorRole.Highlight)
            color=blend_color(base,accent,1.0 if current else .60)
            for group in (QPalette.ColorGroup.Active,QPalette.ColorGroup.Inactive,QPalette.ColorGroup.Disabled):
                pal.setColor(group,QPalette.ColorRole.Highlight,color)
                pal.setColor(group,QPalette.ColorRole.HighlightedText,contrast_text(color))
            cell.palette=pal;cell.state |= QStyle.StateFlag.State_Selected
            cell.state &= ~QStyle.StateFlag.State_HasFocus
        elif current:
            cell.state &= ~QStyle.StateFlag.State_HasFocus
        return cell
    def paint_reference(self,painter,option,index):
        view=self.parent()
        if isinstance(view,QAbstractItemView) and view.currentIndex()==index and not (option.state & QStyle.StateFlag.State_Selected):
            # Let the active Qt style paint its focus treatment (Fusion uses
            # its own translucent accent/gradient); no hand-drawn flat frame.
            focus=QStyleOptionFocusRect();focus.rect=option.rect.adjusted(0,0,-1,-1)
            focus.palette=option.palette;focus.state=option.state | QStyle.StateFlag.State_KeyboardFocusChange | QStyle.StateFlag.State_HasFocus | QStyle.StateFlag.State_Item
            focus.backgroundColor=option.palette.color(QPalette.ColorRole.Base)
            style=option.widget.style() if option.widget else QApplication.style()
            style.drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect,focus,painter,option.widget)
    def paint(self,painter,option,index):
        cell=self.cell_option(option,index)
        style=option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem,cell,painter,option.widget)
        self.paint_reference(painter,option,index)
    def sizeHint(self,option,index):
        hint=super().sizeHint(option,index)
        if isinstance(self.parent(),QTreeWidget):
            parent=index.parent()
            height=28 if not parent.isValid() else 24 if not parent.parent().isValid() else 20
            hint.setHeight(max(hint.height(),height))
        return hint
