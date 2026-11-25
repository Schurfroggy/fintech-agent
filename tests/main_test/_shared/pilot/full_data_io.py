"""Download public experiment assets with resumable local receipts and safe archive extraction."""
import hashlib
import json
import shutil
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'full-datasets'


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name+'.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')
    tmp.replace(path)


def fetch(url, path, expected_sha=None, reuse=None, timeout=1800):
    path = Path(path)
    receipt = path.with_name(path.name+'.source.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if not receipt.exists():
            raise RuntimeError('Unreceipted existing file: '+str(path))
        old = json.loads(receipt.read_text())
        actual = digest(path)
        if old['url'] != url or old['sha256'] != actual or (expected_sha and actual != expected_sha):
            raise ValueError('Existing file or origin differs: '+str(path))
        return old
    part = path.with_name(path.name+'.part')
    if reuse:
        shutil.copyfile(reuse, part)
    else:
        subprocess.run(['curl','-q','--fail','--location','--silent','--show-error',
                        '--retry','3','--retry-all-errors','--retry-delay','2','--connect-timeout','20',
                        '--max-time',str(timeout),url,'--output',str(part)], check=True)
    sha = digest(part)
    if expected_sha and sha != expected_sha:
        raise ValueError('SHA-256 mismatch: '+str(path))
    with part.open('rb') as f:
        if f.read(128).startswith(b'version https://git-lfs.github.com/spec/v1'):
            raise ValueError('Git LFS pointer instead of data: '+str(path))
    part.replace(path)
    obj = {'url':url,'sha256':sha,'bytes':path.stat().st_size,
           'retrieved_at':datetime.now(timezone.utc).isoformat(),'reused_from':str(reuse) if reuse else None}
    save(receipt,obj)
    print(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path.name, path.stat().st_size, flush=True)
    return obj


def github(repo, dest, revision=None):
    dest = Path(dest)
    meta = dest/'metadata/commit.json'
    fetch(f'https://api.github.com/repos/{repo}/commits/{revision or "HEAD"}', meta)
    commit = json.loads(meta.read_text())['sha']
    archive = dest/f'{commit}.tar.gz'
    fetch(f'https://codeload.github.com/{repo}/tar.gz/{commit}',archive)
    target = dest/commit
    if not target.exists():
        staging = dest/(commit+'.extracting')
        if staging.exists():
            raise RuntimeError('Incomplete extraction requires inspection: '+str(staging))
        staging.mkdir()
        with tarfile.open(archive,'r:gz') as tar:
            members = tar.getmembers()
            prefixes = {Path(m.name).parts[0] for m in members}
            if len(prefixes) != 1:
                raise ValueError('Unexpected archive roots')
            for m in members:
                rel = Path(*Path(m.name).parts[1:])
                if m.issym() or m.islnk() or rel.is_absolute() or '..' in rel.parts:
                    raise ValueError('Unsafe archive member')
                p=staging/rel
                if m.isdir():
                    p.mkdir(parents=True,exist_ok=True)
                elif m.isfile():
                    p.parent.mkdir(parents=True,exist_ok=True)
                    with tar.extractfile(m) as src,p.open('wb') as out:
                        shutil.copyfileobj(src,out)
        staging.rename(target)
    inventory = [{'path':str(p.relative_to(target)),'bytes':p.stat().st_size,'sha256':digest(p)}
                 for p in sorted(target.rglob('*')) if p.is_file()]
    save(dest/'inventory.json',{'repository':repo,'revision':commit,'files':inventory})
    return commit,target
