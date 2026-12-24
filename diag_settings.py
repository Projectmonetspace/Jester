import os,sys,time,tempfile,cProfile,pstats
os.environ["JESTER_HOME"]=tempfile.mkdtemp()
t0=time.monotonic()
from PySide6.QtWidgets import QApplication
app=QApplication([])
import jester_desktop.setup_window as sw
import jester_desktop.models_page, jester_desktop.providers_page, jester_desktop.voice_page, jester_desktop.settings_page
print("import",round(time.monotonic()-t0,2))
p=cProfile.Profile() if len(sys.argv)>1 else None
T=time.monotonic()
if p: p.enable()
w=sw.SetupWindow()
print("built",round(time.monotonic()-T,2)); w.show(); app.processEvents(); print("shown",round(time.monotonic()-T,2))
if p: p.disable(); pstats.Stats(p).sort_stats("tottime").print_stats(14); pstats.Stats(p).sort_stats("cumtime").print_stats(30)
