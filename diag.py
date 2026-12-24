import subprocess, sys, time, os
def main():
    import tempfile; os.environ["JESTER_HOME"]=tempfile.mkdtemp()
    from pathlib import Path; Path("shots").mkdir(exist_ok=True)
    for a in ([],[],["p"]):
        c=subprocess.run([sys.executable,"diag_settings.py",*a],capture_output=True,text=True); print("SETTINGS",c.stdout,c.stderr[-500:],flush=True)
    from jester_core.config import load
    from jester_desktop import launcher
    from jester_desktop.device import DesktopDevice
    from jester_desktop.a11y.uia import UiaBackend
    C=r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    front=lambda: launcher.in_front()
    def close():
        subprocess.run("taskkill /IM chrome.exe",shell=True,capture_output=True); time.sleep(2)
        subprocess.run("taskkill /F /IM chrome.exe",shell=True,capture_output=True); time.sleep(.5)
    subprocess.Popen([C,"--no-first-run","--no-default-browser-check","about:blank"]); time.sleep(8); close()
    launcher.installed_apps(); b=UiaBackend(); b.snapshot()
    dev=DesktopDevice(load(None).desktop)
    def bar(tag,T,limit=8):
        n=0
        while time.monotonic()-T<limit:
            t=time.monotonic(); s=b.snapshot(budget_s=5); d=time.monotonic()-t; n+=1
            e=[x for x in (s.nodes if s else []) if x.editable and "ddress" in x.name]
            if n<3 or e: print(tag,round(time.monotonic()-T,2),"front",s and (s.app,s.title),"nodes",s and len(s.nodes),"tree",round(d,2),"bar",[(x.name,x.focused) for x in e],flush=True)
            if e: return
            time.sleep(.05)
        print(tag,"NO BAR",round(time.monotonic()-T,2),[(x.role,x.name[:30]) for x in s.nodes][:12],flush=True)
    for i in range(2):
        T=time.monotonic(); print("open_app",launcher.open_app("chrome"),round(time.monotonic()-T,2)); bar("cold",T); dev.observe().image.save(f"shots/cold{i}.png")
        T=time.monotonic(); print("open_app again",launcher.open_app("chrome"),round(time.monotonic()-T,2)); bar("warm",T)
        T=time.monotonic(); subprocess.Popen([C,"? transformer in llm"])
        while time.monotonic()-T<10 and "transformer" not in ((front() or T_).title.lower()): time.sleep(.03)
        print("ARG while open",round(time.monotonic()-T,2),front().title,flush=True); time.sleep(1); dev.observe().image.save(f"shots/arg{i}.png")
        close()
        T=time.monotonic(); subprocess.Popen([C,"? transformer in llm"])
        while time.monotonic()-T<10 and "transformer" not in ((front() or T_).title.lower()): time.sleep(.03)
        print("ARG cold",round(time.monotonic()-T,2),front().title,flush=True); close()
if __name__=="__main__": main()
