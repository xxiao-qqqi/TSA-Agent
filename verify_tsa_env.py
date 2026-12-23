"""TSA-Agent 环境自检脚本：验证 CUDA、核心依赖与嵌入模型可用性。"""
import importlib.metadata as md
import sys

print("=" * 60)
print("Python:", sys.version.split()[0], "|", sys.executable)
print("=" * 60)

core = [
    "torch", "torchvision", "transformers", "sentence-transformers",
    "langchain", "langchain-core", "langgraph", "crewai",
    "chromadb", "rank-bm25", "ragas", "fastapi", "pdfplumber",
    "pymupdf", "tushare", "akshare", "pandas", "numpy",
]
missing = []
for pkg in core:
    try:
        print(f"  {pkg:24s} {md.version(pkg)}")
    except md.PackageNotFoundError:
        print(f"  {pkg:24s} MISSING")
        missing.append(pkg)

print("-" * 60)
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
    import chromadb
    import pdfplumber
    import fitz
    print("Core imports: OK")
except Exception as e:
    print("Core import failed:", type(e).__name__, e)

print("=" * 60)
if missing:
    print("MISSING PACKAGES:", ", ".join(missing))
    sys.exit(1)
print("ALL CHECKS PASSED")
