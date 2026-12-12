# -*- coding: utf-8 -*-
"""把 golden set 导入评测平台（幂等：数据集/用例已存在则复用）

用法：
    python scripts/import_golden.py --file eval_datasets/tracerag_golden.json \
        --base http://127.0.0.1:8100
"""
import argparse
import json
import sys

import requests


def ensure_dataset(base: str, name: str, desc: str, version: str) -> dict:
    resp = requests.get(base + "/api/datasets", params={"page_size": 100}, timeout=20)
    resp.raise_for_status()
    for item in resp.json().get("items", []):
        if item["name"] == name and item["version"] == version:
            print("复用已有数据集: %s (%s)" % (item["id"], name))
            return item
    payload = {"name": name, "type": "golden", "description": desc,
               "version": version}
    resp = requests.post(base + "/api/datasets", json=payload, timeout=30)
    if resp.status_code not in (200, 201):
        raise SystemExit("创建数据集失败: %s %s" % (resp.status_code, resp.text[:300]))
    item = resp.json()
    print("已创建数据集: %s (%s)" % (item["id"], name))
    return item


def upload_cases(base: str, dataset_id: str, path: str) -> dict:
    with open(path, "rb") as fh:
        files = {"file": ("tracerag_golden.json", fh, "application/json")}
        resp = requests.post(base + "/api/datasets/upload",
                             params={"dataset_id": dataset_id},
                             files=files, timeout=120)
    if resp.status_code != 200:
        raise SystemExit("上传用例失败: %s %s" % (resp.status_code, resp.text[:500]))
    return resp.json()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="eval_datasets/tracerag_golden.json")
    parser.add_argument("--base", default="http://127.0.0.1:8100")
    parser.add_argument("--name", default="tracerag_golden")
    parser.add_argument("--version", default="v1")
    args = parser.parse_args()

    with open(args.file, encoding="utf-8") as fh:
        payload = json.load(fh)
    cases = payload.get("cases", [])
    desc = payload.get("description", "")

    ds = ensure_dataset(args.base, args.name, desc, args.version)
    print("用例文件中: %d 条" % len(cases))

    result = upload_cases(args.base, ds["id"], args.file)
    print("导入结果: imported=%(imported)s skipped=%(skipped)s "
          "case_count=%(case_count)s" % result)
    print("DATASET_ID=%s" % ds["id"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
