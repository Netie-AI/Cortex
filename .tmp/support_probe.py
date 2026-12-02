import json, time, urllib.error, urllib.request
start = time.time()
rows = []
def probe(name, url, method="GET", body=None, timeout=15):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, data=body, method=method)
        if body: req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, text = r.status, r.read().decode("utf-8", "replace")[:200]
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode("utf-8", "replace")[:200]
    except Exception as e:
        code, text = "ERR", str(e)[:120]
    rows.append((name, code, round(time.time()-t0,2), text.replace("\n"," ")[:100]))
    return code, text
probe("ov_healthz","http://127.0.0.1:5000/api/healthz")
probe("ov_vault_status","http://127.0.0.1:5000/api/vault/status")
probe("engine_8010","http://127.0.0.1:8010/health")
probe("engine_8011","http://127.0.0.1:8011/health")
dms_code,_=probe("dms_health","http://127.0.0.1:8090/health")
probe("control_healthz","http://127.0.0.1:8040/healthz")
probe("control_health_404","http://127.0.0.1:8040/health")
elapsed=round(time.time()-start,1)
print("TABLE_START")
for r in rows: print("%s|%s|%ss|%s"%r)
print("ELAPSED:%s"%elapsed)
