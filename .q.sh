#!/bin/bash
# usage: q.sh "<sql>"
python - "$1" <<'PY'
import json, subprocess, sys
body = json.dumps({"warehouse_id": "8cae1375ed5b12a8", "statement": sys.argv[1], "wait_timeout": "50s"})
r = subprocess.run(["databricks", "api", "post", "/api/2.0/sql/statements", "--profile", "cme-free", "--json", body], capture_output=True, text=True)
d = json.loads(r.stdout)
if d["status"]["state"] != "SUCCEEDED": print(d["status"]); sys.exit()
cols = [c["name"] for c in d["manifest"]["schema"]["columns"]]
print(" | ".join(cols))
for row in d["result"].get("data_array", []): print(" | ".join(str(x) for x in row))
PY
