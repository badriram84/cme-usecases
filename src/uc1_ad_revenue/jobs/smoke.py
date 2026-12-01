"""UC1 smoke job: proves Delta table writes and Volume file writes work on serverless."""
import argparse
from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.sql import types as T


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--volume", required=True)
    args = p.parse_args()

    spark = SparkSession.builder.getOrCreate()
    table = f"{args.catalog}.{args.schema}.smoke_check"
    csv_dir = f"/Volumes/{args.catalog}/{args.schema}/{args.volume}/smoke"
    csv_path = f"{csv_dir}/smoke.csv"

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    schema = T.StructType([
        T.StructField("id", T.IntegerType(), False),
        T.StructField("created_at", T.TimestampType(), False),
        T.StructField("note", T.StringType(), True),
    ])
    rows = [(i, now, f"smoke row {i}") for i in range(1, 11)]
    df = spark.createDataFrame(rows, schema)

    df.write.format("delta").mode("overwrite").saveAsTable(table)
    print(f"Delta table {table}: {spark.table(table).count()} rows")

    # Single CSV file at an exact path: write via pandas (Volumes are FUSE-mounted).
    import os
    os.makedirs(csv_dir, exist_ok=True)
    df.toPandas().to_csv(csv_path, index=False)
    csv_count = spark.read.option("header", True).csv(csv_path).count()
    print(f"CSV {csv_path}: {csv_count} rows")


if __name__ == "__main__":
    main()
