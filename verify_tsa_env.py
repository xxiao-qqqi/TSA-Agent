"""TSA-Agent 环境自检脚本：验证核心依赖、CUDA 与轻量开发环境。

用法：
  python verify_tsa_env.py          # 完整环境（Windows + GPU，含 embedding / 向量库）
  python verify_tsa_env.py --lite   # 轻量开发环境（macOS / 仅做系统与接口开发）
"""
import argparse
import importlib.metadata as md
import sys

parser = argparse.ArgumentParser(description="TSA-Agent 环境自检")
parser.add_argument("--lite", action="store_true", help="只检查轻量开发依赖（不要求 torch / chromadb 等）")
args = parser.parse_args()

print("=" * 60)
print("Python:", sys.version.split()[0], "|", sys.executable)
print("Mode:", "lite (macOS / system dev)" if args.lite else "full (GPU / experiments)")
print("=" * 60)

CORE_FULL = [
    "torch", "torchvision", "transformers", "sentence-transformers",
    "langchain", "langchain-core", "langgraph", "crewai",
    "chromadb", "rank-bm25", "ragas", "fastapi", "pdfplumber",
    "pymupdf", "tushare", "akshare", "pandas", "numpy",
]
CORE_LITE = [
    "langchain", "langchain-core", "langgraph", "fastapi", "uvicorn",
    "pydantic", "pdfplumber", "pymupdf", "pandas", "numpy",
    "sqlalchemy", "pymysql", "rank-bm25", "streamlit", "python-dotenv",
]
core = CORE_LITE if args.lite else CORE_FULL
missing = []
for pkg in core:
    try:
        print(f"  {pkg:24s} {md.version(pkg)}")
    except md.PackageNotFoundError:
        print(f"  {pkg:24s} MISSING")
        missing.append(pkg)

print("-" * 60)
if not args.lite:
    try:
        import torch
        print("CUDA available:", torch.cuda.is_available())
        if torch.cuda.is_available():
            print("GPU:", torch.cuda.get_device_name(0))
            print("CUDA version:", torch.version.cuda)
            print("VRAM (GB):", round(torch.cuda.get_device_properties(0).total_memory / 1024**3, 2))
    except Exception as e:
        print("torch check failed:", e)
    print("-" * 60)

try:
    import langgraph.graph
    import pdfplumber
    import fitz
    import sqlalchemy
    import pymysql
    if not args.lite:
        import chromadb
    print("Imports: OK" + ("" if args.lite else " (with chromadb)"))
except Exception as e:
    print("Import failed:", type(e).__name__, e)

print("=" * 60)
if missing:
    print("MISSING PACKAGES:", ", ".join(missing))
    sys.exit(1)
print("ALL CHECKS PASSED")
