# -*- coding: utf-8 -*-
"""下载 bge-large-zh-v1.5 到 D:\\ai-models\\bge-large-zh-v1.5（走 hf-mirror）"""
import os
import sys

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from huggingface_hub import snapshot_download

TARGET = r"D:\ai-models\bge-large-zh-v1.5"


def main() -> int:
    os.makedirs(TARGET, exist_ok=True)
    print("[start] target =", TARGET, flush=True)
    path = snapshot_download(
        repo_id="BAAI/bge-large-zh-v1.5",
        local_dir=TARGET,
        local_dir_use_symlinks=False,
        resume_download=True,
        max_workers=4,
        ignore_patterns=["*.h5", "*.ot", "*.msgpack", "onnx/*", "*.onnx"],
    )
    print("[done] path =", path, flush=True)
    for name in sorted(os.listdir(TARGET)):
        full = os.path.join(TARGET, name)
        if os.path.isfile(full):
            print("  %-40s %8.2f MB" % (name, os.path.getsize(full) / 1024 / 1024), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
