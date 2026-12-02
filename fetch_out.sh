#!/bin/bash
# usage: fetch_out.sh <job suffix>  -> prints logs of the last run's first task
JID=$(databricks jobs list --profile cme-free -o json | python -c "import sys,json;print([j['job_id'] for j in json.load(sys.stdin) if j['settings']['name'].endswith('$1')][0])")
RID=$(databricks jobs list-runs --job-id $JID --limit 1 --profile cme-free -o json | python -c "import sys,json;print(json.load(sys.stdin)[0]['run_id'])")
TID=$(databricks jobs get-run $RID --profile cme-free -o json | python -c "import sys,json;print(json.load(sys.stdin)['tasks'][0]['run_id'])")
databricks jobs get-run-output $TID --profile cme-free -o json > out_$1.json
python -c "import json;r=json.load(open('out_$1.json',encoding='utf-8'));print(r.get('logs') or r.get('notebook_output') or r.get('error'))"
