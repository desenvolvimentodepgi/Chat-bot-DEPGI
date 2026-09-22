import json
import os

with open("reports/drive_inventory.json", "r", encoding="utf-8") as f:
    inv = json.load(f)

files = {f.get("file_id") or f.get("id"): f for f in inv.get("files", [])}

pids = [
    "1F3RpXyBqpG0K0JotzEPvJ-V7zqDJM4HF",  # DOCX
    "1bOPHDzfNvsUvhTkWnKOqSVBdDzNQq4TU",  # PDF nativo
    "1x4hEBvsuT2s4KAtnCsxiszVwfVe22DVY",  # XLSX
    "1PNsW3W-GWVuKVh_mMtBIoE4R-yOJlz4N",  # PPTX nativo
    "103cpnZq0GlOfkE7nnv8bJ3cWi9QnQowQ"   # PPTX com OCR
]

print("="*100)
for pid in pids:
    if pid in files:
        meta = files[pid]
        print(f"ID: {pid[:8]}... | MIME: {meta.get('mime_type')} | Tamanho: {meta.get('size_bytes')} bytes | Modificado: {meta.get('modified_time')}")
        print(f"   Nome: {meta.get('name')}")
        print(f"   Link: {meta.get('web_view_link')}")
    else:
        print(f"ID: {pid[:8]}... | NÃO ENCONTRADO NO INVENTÁRIO")
print("="*100)
