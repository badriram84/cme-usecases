"""core_llm_smoke: one tiny call to a serving endpoint, log usage to Delta."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
sys.path.insert(0, str(_here.parents[2]))

from core import llm  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--endpoint", required=True)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()

    try:
        res = llm.call_endpoint(a.endpoint, [{"role": "user", "content": "Reply with the word OK"}],
                                max_tokens=20, temperature=0,
                                extra_body={"reasoning_effort": "low"})  # gpt-oss reasons first; keep it short
    except Exception as e:  # print exact error, then show what is available
        print(f"ENDPOINT CALL FAILED for '{a.endpoint}': {type(e).__name__}: {e}")
        try:
            from databricks.sdk import WorkspaceClient
            names = sorted(ep.name for ep in WorkspaceClient().serving_endpoints.list())
            print("Available serving endpoints:")
            for n in names:
                print("  -", n)
        except Exception as e2:
            print(f"Could not list endpoints: {type(e2).__name__}: {e2}")
        raise SystemExit(1)

    print(f"reply: {res.text!r}")
    print(f"tokens_in={res.tokens_in} tokens_out={res.tokens_out}")
    table = f"{a.catalog}.{a.schema}.llm_usage"
    llm.log_usage(spark, [llm.usage_row("core_llm_smoke", a.endpoint, res)], table)
    print(f"logged to {table}: {spark.table(table).count()} rows total")


if __name__ == "__main__":
    main()
