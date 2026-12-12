"""Uploads this repository to a Hugging Face Space (Docker SDK).

Used by .github/workflows/hf-space.yml; can also run by hand:
    HF_TOKEN=hf_... python deploy/push_to_hf_space.py <user>/<space>
The Space is created if missing (public unless HF_SPACE_PUBLIC=0). Its README is this README with the
Space header (deploy/hf_space_header.md) on top; files removed here are removed from the Space too.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[1]
space = (sys.argv[1] if len(sys.argv) > 1 else os.environ["HF_SPACE"]).strip().rstrip("/")
# accept a pasted URL (https://huggingface.co/spaces/<user>/<space> or a profile URL) or a bare user name
space = space.split("huggingface.co/", 1)[-1].removeprefix("spaces/")
if "/" not in space:
    space += "/apsim-soil-builder"
api = HfApi(token=os.environ["HF_TOKEN"])
api.create_repo(space, repo_type="space", space_sdk="docker", exist_ok=True,
                private=os.environ.get("HF_SPACE_PUBLIC", "1") == "0")

files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
skip = (".github/", "tests/", "deploy/")
with tempfile.TemporaryDirectory() as t:
    for f in filter(None, files):
        if f.startswith(skip):
            continue
        dst = Path(t, f)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, dst)
    readme = Path(t, "README.md")
    readme.write_text((ROOT / "deploy/hf_space_header.md").read_text() + readme.read_text())
    api.upload_folder(folder_path=t, repo_id=space, repo_type="space", delete_patterns="*",
                      commit_message=f"Sync from GitHub {os.environ.get('GITHUB_SHA', 'local')[:7]}")
print(f"https://huggingface.co/spaces/{space}")
