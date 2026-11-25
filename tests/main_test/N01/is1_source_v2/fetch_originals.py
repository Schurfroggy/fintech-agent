"""Download exact filing indexes and inline originals, retaining failures.

Only public SEC filings are fetched; no API keys, companyfacts refresh, or models.
One sequential request at a time, >= 1 second between requests; no auto retry.
"""
import argparse
import time
from datetime import datetime,timezone
from urllib.parse import urljoin
import requests
from lxml import html
from source_inventory import HERE,read,write,sha

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--ticker');args=parser.parse_args()
    session=requests.Session()
    session.headers.update({'User-Agent':'FintechAgentResearch/1.0 https://github.com/Schurfroggy/fintech-agent','Accept-Encoding':'gzip, deflate'})
    for row in read(HERE/'inventory.json'):
        if row['status']!='candidate' or (args.ticker and row['ticker']!=args.ticker):continue
        dest=HERE/'originals'/row['ticker'];dest.mkdir(parents=True,exist_ok=True)
        if (dest/'receipt.json').exists():continue
        events=[]
        def get(url,name):
            time.sleep(1)
            response=session.get(url,timeout=45)
            events.append(dict(url=url,status=response.status_code,at=datetime.now(timezone.utc).isoformat()))
            response.raise_for_status()
            with (dest/name).open('xb') as f:f.write(response.content)
            events[-1].update(path=str((dest/name).relative_to(HERE)),sha256=sha(dest/name))
            return response.content
        try:
            index=get(row['index_url'],'index.html')
            tree=html.fromstring(index)
            matches=[]
            for tr in tree.xpath('//tr'):
                cols=tr.xpath('./td')
                if len(cols)>=4 and cols[3].text_content().strip()=='10-K':
                    links=cols[2].xpath('.//a/@href')
                    for link in links:
                        if 'ixviewer/doc/action' in link or '/ix?doc=' in link:link=link.split('doc=',1)[1]
                        matches.append(urljoin(row['index_url'],link))
            urls=list(dict.fromkeys(matches))
            if len(urls)!=1:raise ValueError(f'Expected unique 10-K primary document; found {len(urls)}')
            get(urls[0],'filing.html')
            receipt=dict(status='downloaded',filing_url=urls[0],events=events)
        except Exception as exc:
            receipt=dict(status='unavailable',error_type=type(exc).__name__,error=str(exc),events=events)
        write(dest/'receipt.json',receipt)
        print(row['ticker'],receipt['status'],flush=True)

if __name__=='__main__':main()
