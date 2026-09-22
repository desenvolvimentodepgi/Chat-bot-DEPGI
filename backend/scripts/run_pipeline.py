import subprocess
import sys

def run_cmd(cmd):
    print("="*80)
    print(f"RUNNING: {cmd}")
    print("="*80)
    result = subprocess.run(cmd, shell=True, text=True)
    if result.returncode != 0:
        print(f"FAILED with code {result.returncode}")
        sys.exit(result.returncode)

if __name__ == "__main__":
    run_cmd(r".\backend\.venv\Scripts\python backend/app/ingestion/pilot_ingestion_cli.py --file-ids 1x4hEBvsuT2s4KAtnCsxiszVwfVe22DVY --dry-run")
    run_cmd(r".\backend\.venv\Scripts\python backend/app/ingestion/pilot_ingestion_cli.py --file-ids 1x4hEBvsuT2s4KAtnCsxiszVwfVe22DVY --execute")
    run_cmd(r".\backend\.venv\Scripts\python backend/scripts/test_rag.py")
