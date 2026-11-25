"""Save a public original at a discovered URL, with an immutable receipt."""
import argparse
from datetime import datetime,timezone
import requests
from source_inventory import HERE,write,sha

def main():
    ap=argparse.ArgumentParser();ap.add_argument('name');ap.add_argument('url');args=ap.parse_args()
    dest=HERE/'downloads'/args.name;dest.mkdir(parents=True,exist_ok=False)
    receipt={'url':args.url,'at':datetime.now(timezone.utc).isoformat()}
    try:
        r=requests.get(args.url,headers={'User-Agent':'FintechAgentResearch/1.0 https://github.com/Schurfroggy/fintech-agent'},timeout=60)
        receipt['http_status']=r.status_code;r.raise_for_status()
        (dest/'document').write_bytes(r.content)
        receipt.update(status='downloaded',sha256=sha(dest/'document'),bytes=len(r.content))
    except Exception as e:receipt.update(status='unavailable',error=str(e))
    write(dest/'receipt.json',receipt);print(receipt)

if __name__=='__main__':main()
