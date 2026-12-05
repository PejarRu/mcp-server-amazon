"""Local native bridge handler, installed alongside credential_host.py.
The only destination is a privately configured SSH host and fixed snapshot installer.
No Amazon HTTP request and no cookie access."""
import json, subprocess, shlex
from pathlib import Path
from cart_snapshot import validate, atomic_write

def handle_amazon_cart_snapshot(message):
    try:
        data=validate(message.get("snapshot"))
        local=Path.home()/".mcp-credentials"/"amazon-cart-snapshot.json"
        lines=atomic_write(data,local)
        config=json.loads((Path(__file__).parent/"amazon-cart-sync.json").read_text())
        host=config["ssh_host"]; image=config["docker_image"]; volume=config["volume"]
        # Never pass values from the page as command arguments.
        remote=shlex.join(["docker","run","--rm","-i","--network","none","--user","0:0","--cap-drop","ALL","--cap-add","CHOWN","--security-opt","no-new-privileges:true","--read-only","-v",volume+":/credentials:rw","--entrypoint","python",image,"/app/cart_snapshot.py","--install"])
        r=subprocess.run(["ssh","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=10",host,remote],input=json.dumps(data,ensure_ascii=False,allow_nan=False).encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=45,check=False)
        if r.returncode!=0:return {"success":False,"error":"Captura guardada localmente, pero no se pudo sincronizar con Oracle."}
        return {"success":True,"lines":lines}
    except (OSError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired):
        return {"success":False,"error":"Captura no válida o sincronización no disponible."}
