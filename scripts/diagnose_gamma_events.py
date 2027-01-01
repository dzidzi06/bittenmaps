#!/usr/bin/env python3
"""Read-only TaoSwap Gamma event API diagnostic for BittenMaps TEST."""
import json
import requests

BASE = "https://api.taoswap.org"
S = requests.Session()
S.headers.update({"Accept":"application/json","User-Agent":"BittenMaps-Gamma-Diagnostic/1.0"})

def get(path, params):
    r=S.get(BASE+path,params=params,timeout=45)
    print("GET",r.url,"STATUS",r.status_code,flush=True)
    r.raise_for_status()
    return r.json()

for method in ("GammaMinted","GammaEmissionMinted"):
    payload=get("/events/",{"method":method,"section":"SubtensorModule","page":1,"page_size":5})
    print("METHOD",method,"PAGINATION",json.dumps(payload.get("pagination"),sort_keys=True),flush=True)
    for row in payload.get("results",[]):
        raw=row.get("data")
        try:
            decoded=json.loads(raw) if isinstance(raw,str) else raw
        except Exception as exc:
            decoded={"decode_error":str(exc),"raw":raw}
        print("SAMPLE",json.dumps({
            "block":row.get("block"),"idx":row.get("idx"),"section":row.get("section"),
            "method":row.get("method"),"phase":row.get("phase"),"data":decoded,
            "error_name":row.get("error_name")
        },ensure_ascii=False),flush=True)

blocks=get("/blocks/",{"page":1,"page_size":1})
items=blocks.get("results") or {}
print("LATEST_BLOCKS",json.dumps(items,ensure_ascii=False),flush=True)

for block in (9851248, 9600000):
    try:
        detail=get(f"/blocks/{block}/",{})
        print("BLOCK_DETAIL",block,json.dumps(detail,ensure_ascii=False),flush=True)
    except Exception as exc:
        print("BLOCK_DETAIL_ERROR",block,str(exc),flush=True)
