import os,sys,time,tempfile,traceback
os.environ["JESTER_HOME"]=tempfile.mkdtemp()
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtCore import QObject,QEvent
t0=time.monotonic()
app=QApplication([])
seen={}
class F(QObject):
    def eventFilter(s,o,e):
        if e.type()==QEvent.Type.Show and isinstance(o,QWidget) and o.isWindow():
            st=[f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in traceback.extract_stack() if 'jester_desktop' in f.filename][-3:]
            seen.setdefault((type(o).__name__,tuple(st)),[]).append(round(time.monotonic()-T,2))
        return False
f=F();app.installEventFilter(f)
from jester_core import config
import jester_desktop.setup_window as sw, inspect

T=time.monotonic()
W=sw.SetupWindow
print(inspect.signature(W.__init__))
w=W()
print("built",round(time.monotonic()-T,2)); w.show(); app.processEvents(); print("shown",round(time.monotonic()-T,2))
u=time.monotonic()+3
while time.monotonic()<u: app.processEvents(); time.sleep(.005)
for i in range(w.stack.count() if hasattr(w,'stack') else 0): pass
print("flashed",sum(map(len,seen.values())))
