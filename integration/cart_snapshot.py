"""Sanitized, user-initiated Amazon.es cart snapshots. No network requests."""
import json, math, os, re, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

MAX_BYTES=262144
MAX_LINES=200
MAX_AGE=900
PATH=Path("/credentials/amazon-cart-snapshot.json")

def bounded_int(value,limit=10000):
    return value is None or type(value) is int and 0<=value<=limit

def money(value):
    if value is None:return None
    if not isinstance(value,dict) or set(value)!={"amount","currency"} or value["currency"]!="EUR":raise ValueError("invalid_money")
    n=value["amount"]
    if type(n) not in (int,float) or not math.isfinite(n) or not 0<=n<=1000000 or abs(n-round(n,2))>1e-8:raise ValueError("invalid_money")
    return {"amount":round(n,2),"currency":"EUR"}

def validate(data):
    keys={"version","captured_at","marketplace","signed_in","items","reported_subtotal_quantity","subtotal","explicit_empty","skipped","more_visible"}
    if not isinstance(data,dict) or set(data)!=keys or type(data["version"]) is not int or data["version"]!=1 or data["marketplace"]!="ES" or data["signed_in"] is not True:raise ValueError("invalid_snapshot")
    stamp=data["captured_at"]
    if not isinstance(stamp,str) or len(stamp)>40:raise ValueError("invalid_timestamp")
    dt=datetime.fromisoformat(stamp.replace("Z","+00:00"))
    if dt.tzinfo is None or (dt-datetime.now(timezone.utc)).total_seconds()>120:raise ValueError("invalid_timestamp")
    if type(data["explicit_empty"]) is not bool or type(data["more_visible"]) is not bool or not bounded_int(data["reported_subtotal_quantity"]) or not bounded_int(data["skipped"],MAX_LINES) or data["skipped"] is None:raise ValueError("invalid_counts")
    if not isinstance(data["items"],list) or len(data["items"])>MAX_LINES:raise ValueError("invalid_lines")
    rows=[]
    for row in data["items"]:
        if not isinstance(row,dict) or set(row)!={"asin","title","quantity","selected","unit_price","availability","prime_eligible"}:raise ValueError("invalid_line")
        asin=row["asin"];title=row["title"];q=row["quantity"]
        if asin is not None and (not isinstance(asin,str) or not re.fullmatch(r"[A-Z0-9]{10}",asin)):raise ValueError("invalid_asin")
        if not isinstance(title,str) or not 1<=len(title)<=400 or any(ord(c)<32 for c in title):raise ValueError("invalid_title")
        if not bounded_int(q,999) or q==0:raise ValueError("invalid_quantity")
        if any(row[k] is not None and type(row[k]) is not bool for k in ("selected","prime_eligible")):raise ValueError("invalid_flags")
        if row["availability"] not in (None,"in_stock","out_of_stock"):raise ValueError("invalid_availability")
        rows.append({**row,"unit_price":money(row["unit_price"])})
    if data["explicit_empty"] and rows:raise ValueError("conflicting_empty")
    if not rows and not data["explicit_empty"]:raise ValueError("no_verified_rows")
    return {**data,"captured_at":dt.astimezone(timezone.utc).isoformat(),"items":rows,"subtotal":money(data["subtotal"])}

def decode(raw):
    if len(raw)>MAX_BYTES:raise ValueError("snapshot_too_large")
    return validate(json.loads(raw))

def read_snapshot(path=PATH,now=None):
    try:
        with Path(path).open("rb") as f:d=decode(f.read(MAX_BYTES+1))
    except FileNotFoundError:return {"status":"browser_snapshot_required","complete":False,"source":"browser_snapshot","live":False,"reason":"capture_cart_in_browser"}
    except (OSError,ValueError,TypeError,OverflowError):return {"status":"invalid_browser_snapshot","complete":False,"source":"browser_snapshot","live":False}
    now=now or datetime.now(timezone.utc)
    age=max(0,int((now-datetime.fromisoformat(d["captured_at"])).total_seconds()))
    items=[{**x,"cart_id":None,"line_number":i+1,"url":"https://www.amazon.es/dp/"+x["asin"] if x["asin"] else None} for i,x in enumerate(d["items"])]
    known=sum(x["quantity"] for x in items if x["quantity"] is not None)
    all_known=all(x["quantity"] is not None and x["selected"] is not None for x in items)
    selected=sum(x["quantity"] for x in items if x["quantity"] is not None and x["selected"] is True)
    complete=not d["more_visible"] and d["skipped"]==0 and (d["explicit_empty"] and not items or bool(items) and all_known and all(x["selected"] is True and x["asin"] is not None for x in items) and d["reported_subtotal_quantity"]==known)
    stale=age>MAX_AGE
    return {"status":"stale_snapshot" if stale else "ok" if complete else "partial","complete":complete and not stale,"snapshot_complete":complete,"source":"browser_snapshot","live":False,"scope":"active_cart_rendered_rows","captured_at":d["captured_at"],"age_seconds":age,"max_age_seconds":MAX_AGE,"browser_session_observed":True,"returned_lines":len(items),"known_quantity_sum":known,"reported_subtotal_quantity":d["reported_subtotal_quantity"],"selected_quantity":selected if all_known else None,"subtotal":d["subtotal"],"items":items,"reason":"capture_expired" if stale else None if complete else "full_cart_count_not_verified","warning":"User-captured browser snapshot, not a live Amazon query. Refresh manually for current values. Saved-for-later items excluded; subtotal may apply only to selected units."}

def atomic_write(data,path=PATH,owner=None):
    validated=validate(data)
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix=".amazon-cart-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            os.fchmod(f.fileno(),0o600)
            if owner:os.fchown(f.fileno(),*owner)
            json.dump(validated,f,ensure_ascii=False,allow_nan=False)
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return len(validated["items"])

if __name__=="__main__":
    if sys.argv[1:]!=["--install"] or os.getuid()!=0:sys.exit(2)
    try:
        n=atomic_write(decode(sys.stdin.buffer.read(MAX_BYTES+1)),owner=(65534,65534))
        print("Snapshot saved:",n,"lines")
    except (OSError,ValueError,TypeError,OverflowError):
        print("Snapshot rejected",file=sys.stderr);sys.exit(1)
