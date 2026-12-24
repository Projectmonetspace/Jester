import json, multiprocessing as mp, os, subprocess, sys, tempfile, time
from pathlib import Path
def burn():
    while True: pass
def main():
    os.environ["JESTER_HOME"]=tempfile.mkdtemp()
    Path("shots").mkdir(exist_ok=True)
    from jester_core.config import load
    from jester_core.loop import Agent, NullInteraction
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_desktop import launcher, a11y
    from jester_desktop.device import DesktopDevice
    from jester_desktop.a11y import uia
    t=time.monotonic(); apps=launcher.installed_apps(); print(len(apps),"apps",round(time.monotonic()-t,2)); print([a.name for a in apps if "hrome" in a.name or "dge" in a.name])
    def go(task,tag):
        T=time.monotonic(); at=lambda: f"{time.monotonic()-T:6.2f}"
        cfg=load(None,{"roles":{"planner":["fake:m"]},"planner":{"stream":False,"chooser":False}})
        dev=DesktopDevice(cfg.desktop)
        def model(req):
            print(at(),"MODEL ASKED; elements in prompt:",req.messages[-1].text.count("\n["))
            return json.dumps({"actions":[{"action":"done","summary":"by the model","success":True}]})
        o,p,s=dev.observe,dev.perform,dev.a11y.snapshot
        def snap(*a,**k):
            t=time.monotonic(); r=s(*a,**k); print(at(),f"  tree {time.monotonic()-t:.2f}s nodes",None if r is None else len(r.nodes), r and (r.app,r.title)); 
            return r
        dev.a11y.snapshot=snap
        def obs():
            t=time.monotonic(); r=o(); print(at(),f"look {time.monotonic()-t:.2f}s grab {dev.timings['grab_ms']:.0f}ms elements {len(r.elements)}",[ (e.role,e.label()) for e in r.elements if e.editable][:4]); return r
        def per(a,pts):
            t=time.monotonic(); r=p(a,pts); print(at(),f"DID {a.get('action')} {a.get('name') or a.get('text') or ''} {time.monotonic()-t:.2f}s ok={r.ok} {r.error or ''}"); return r
        dev.observe,dev.perform=obs,per
        a=Agent(cfg,dev,NullInteraction(),Router(cfg,providers={"fake":FakeProvider("fake",responder=model)}))
        dev.begin_task()
        try: r=a.run(task)
        finally: dev.end_task()
        print(at(),"RESULT",tag,r.status,r.success,r.summary)
        o().image.save(f"shots/{tag}.png")
    kill=lambda: (subprocess.run("taskkill /F /IM chrome.exe",shell=True,capture_output=True),time.sleep(1.5))
    for tag,n in (("normal",0),("loaded",3*os.cpu_count())):
        ps=[mp.Process(target=burn,daemon=True) for _ in range(n)]
        for x in ps: x.start()
        time.sleep(3 if n else 0); print("=====",tag,"cores",os.cpu_count())
        kill(); go("open chrome and search about transformer in llm",tag+"-cold")
        go("open chrome and search about transformer in llm",tag+"-again")
        b=uia.UiaBackend(); 
        for i in range(2):
            t=time.monotonic(); r=b.snapshot(budget_s=30); print("full tree",round(time.monotonic()-t,2),r and len(r.nodes), [ (k,x.name) for k,x in enumerate(r.nodes) if x.editable][:4])
        kill(); exe=[a for a in apps if a.name=="Google Chrome"][0]; print(vars(exe) if hasattr(exe,'__dict__') else exe)
        for arg in ("? transformer in llm",):
            t=time.monotonic(); subprocess.Popen([r"C:\Program Files\Google\Chrome\Application\chrome.exe",arg])
            while time.monotonic()-t<15:
                f=launcher.in_front()
                if f and "transformer" in f.title.lower(): break
                time.sleep(.05)
            print("ARG",arg,round(time.monotonic()-t,2),f and f.title)
        DesktopDevice(load(None).desktop).observe().image.save(f"shots/{tag}-arg.png")
        t=time.monotonic(); c=subprocess.run([sys.executable,"diag_settings.py"],capture_output=True,text=True); print("SETTINGS",c.stdout[-1500:],c.stderr[-800:])
        for x in ps: x.kill()
if __name__=="__main__": main()
