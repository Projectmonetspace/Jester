import subprocess, sys, time, os, ctypes, winreg
def main():
    import tempfile; os.environ["JESTER_HOME"]=tempfile.mkdtemp()
    from pathlib import Path; Path("shots").mkdir(exist_ok=True)
    from jester_core.config import load
    from jester_desktop import launcher, native
    from jester_desktop.device import DesktopDevice
    from jester_desktop.a11y.uia import UiaBackend
    dev=DesktopDevice(load(None).desktop); b=UiaBackend()
    print([ (a.name) for a in launcher.installed_apps() if any(x in a.name.lower() for x in ("chrome","edge","firefox"))])
    def path(exe):
        for h in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
            try: return winreg.QueryValue(h,r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"+"\\"+exe).strip('"')
            except OSError as e: pass
    def kill(e): subprocess.run(f"taskkill /F /IM {e}",shell=True,capture_output=True); time.sleep(1.5)
    def titles(): return [(h,a,t,native._win()[0].GetWindow(h,4),native._rect(h)) for h,a,t in native.windows()]
    for exe,first,args in (("chrome.exe",["--no-first-run","--no-default-browser-check"],["? transformer in llm"]),("msedge.exe",["--no-first-run"],["? transformer in llm"])):
        p=path(exe); print("=====",exe,p,flush=True)
        if not p: continue
        if exe!="firefox.exe":
            for _ in range(3): subprocess.Popen([p,*first,"about:blank"]); time.sleep(4); subprocess.run(f"taskkill /IM {exe}",shell=True,capture_output=True); time.sleep(1); kill(exe)
            if exe=="msedge.exe": subprocess.run(r'reg add HKLM\SOFTWARE\Policies\Microsoft\Edge /v HideFirstRunExperience /t REG_DWORD /d 1 /f',shell=True)
        for tag in ("closed","open"):
            T=time.monotonic(); subprocess.Popen([p,*args]); ok=None
            while time.monotonic()-T<8:
                if any("transformer" in t.lower() for _,_,t,_,_ in titles()): ok=round(time.monotonic()-T,2); break
                time.sleep(.04)
            print(tag,"results after",ok,[x for x in titles() if x[1].lower()+".exe"==exe],"front",ctypes.windll.user32.GetForegroundWindow(),flush=True)
            time.sleep(1.5); dev.observe().image.save(f"shots/{exe}-{tag}.png")
            s=b.snapshot(budget_s=3); print("tree",s.title,len(s.nodes),[(n.name,n.value[:40]) for n in s.nodes if n.editable][:4],flush=True)
        kill(exe)
if __name__=="__main__": main()
