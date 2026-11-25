"""Freeze N00 source-only identity and balance-sheet anchors before prediction.

The references are AI-assisted source inspections, not human-adjudicated labels.
This module does not import the Reader, audit engine, or any prediction artifacts.
"""
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / 'annual-reports-10'
OUT = ROOT / 'local-experiments/manifests/n00-full-v1/reference'
CN = [
    ('002714', '牧原食品股份有限公司', '002714-MUYUAN-2025.pdf', 110, [111,112,112]),
    ('300750', '宁德时代新能源科技股份有限公司', '300750-CATL-2025.pdf', 111, [112,113,113]),
    ('600104', '上海汽车集团股份有限公司', '600104-SAIC-2025.pdf', 65, [66,66,67]),
    ('600660', '福耀玻璃工业集团股份有限公司', '600660-FUYAO-GLASS-2025.pdf', 80, [81,81,82]),
    ('600690', '海尔智家股份有限公司', '600690-HAIER-SMART-HOME-2025.pdf', 118, [119,119,120]),
    ('600887', '内蒙古伊利实业集团股份有限公司', '600887-YILI-2025.pdf', 82, [82,83,83]),
    ('600900', '中国长江电力股份有限公司', '600900-CHINA-YANGTZE-POWER-2025.pdf', 80, [81,81,82]),
]
FIELDS = [('total_assets','Assets'), ('total_liabilities','Liabilities'), ('total_equity','StockholdersEquity')]
AMOUNT = re.compile(r'-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+\.\d+')
NS = {'h':'http://www.w3.org/1999/xhtml','ix':'http://www.xbrl.org/2013/inlineXBRL'}


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def compact(text):
    return re.sub(r'\s+', '', text)


def text(node):
    return ' '.join(''.join(node.itertext()).split())


def json_text(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)


def preserve(path, body):
    if path.exists():
        if path.read_text() != body:
            raise ValueError('Frozen reference differs; preserve and create a new version: '+str(path))
        return
    with path.open('x') as handle:
        handle.write(body)


def source(path, role):
    return {'path':str(path.relative_to(ROOT)), 'sha256':digest(path), 'role':role,
            'bytes':path.stat().st_size}


def inspect_cn(spec):
    symbol, issuer, filename, heading_page, target_pages = spec
    path = PACK/'reports'/filename
    pages = subprocess.check_output(['pdftotext','-layout',str(path),'-']).decode().split('\f')
    cid = f'{symbol}-FY2025'
    cover = pages[0]
    head = pages[heading_page-1]
    unit = '千元' if '单位：千元' in compact(head) else '元'
    scale = 1000 if unit == '千元' else 1
    checks = {
        'issuer_on_cover':compact(issuer) in compact(cover),
        'fiscal_year_on_cover':'2025年年度报告' in compact(cover),
        'stock_code_in_front_matter':symbol in ''.join(pages[:20]),
        'consolidated_statement_title':'合并资产负债表' in compact(head),
        'current_period_header':'2025年12月31日' in compact(head),
        'unit_declared':f'单位：{unit}' in compact(head),
    }
    if not all(checks.values()):
        raise ValueError(f'Unresolved source identity: {cid} {checks}')
    ident = {'case_id':cid, 'issuer_id':symbol, 'market':'CN', 'legal_issuer':issuer,
             'fiscal_year':2025, 'period_end':'2025-12-31', 'currency':'CNY',
             'document_type':'annual_report', 'accession':None, 'sources':[source(path,'pdf')],
             'identity_checks':checks, 'identity_passed':True,
             'identity_evidence':{'cover_physical_pdf_page':1, 'cover_text':cover.strip(),
                                  'statement_heading_page':heading_page, 'statement_heading_text':head.strip()},
             'inspection_method':'AI-assisted source inspection; not human-adjudicated'}
    rows=[]
    for (canonical,_), page in zip(FIELDS,target_pages):
        lines=pages[page-1].splitlines()
        candidates=[]
        for i,line in enumerate(lines):
            c=compact(line)
            start = (c.startswith('资产总计') if canonical=='total_assets' else
                     c.startswith('负债合计') if canonical=='total_liabilities' else
                     c.startswith('所有者权益') or c.startswith('股东权益合计'))
            if not start:
                continue
            combined=line
            end=i
            while end<min(i+2,len(lines)-1) and (not AMOUNT.search(combined) or
                    (canonical=='total_equity' and '合计' not in compact(combined))):
                end += 1
                combined += '\n'+lines[end]
            values=AMOUNT.findall(combined)
            if len(values)>=2 and (canonical!='total_equity' or '合计' in compact(combined)):
                candidates.append((i,end,combined,values))
        if len(candidates)!=1:
            raise ValueError(f'Nonunique original row {cid}/{canonical}: {candidates}')
        i,end,row,amounts=candidates[0]
        value=Decimal(amounts[0].replace(',',''))*scale
        rows.append({'case_id':cid,'target_id':cid+':'+canonical,'statement':'balance_sheet',
            'canonical_name':canonical,'period_start':None,'period_end':'2025-12-31',
            'period_type':'instant','fiscal_year':2025,'currency':'CNY','unit':'currency',
            'printed_unit':unit,'scale':scale,'printed_value':amounts[0],
            'base_value':str(value),'scope':'consolidated',
            'source_path':str(path.relative_to(ROOT)),'source_sha256':digest(path),
            'reference_status':'source_verified_ai_assisted','human_review_status':'not_performed',
            'evidence':{'kind':'pdf','physical_pdf_page':page,'heading_page':heading_page,
                        'line_start_pdftotext':i+1,'line_end_pdftotext':end+1,'text':row,
                        'period_column':'first numeric amount; current closing balance',
                        'note':'pdftotext line numbers are diagnostic, not required to equal native PDF line indexes.'},
            'accepted_equivalent_evidence':[]})
    return ident,rows


def parse(path):
    return etree.parse(str(path),etree.XMLParser(no_network=True,resolve_entities=False,load_dtd=False))


def inspect_us(symbol, meta):
    xp=PACK/'xbrl'/meta['file']; hp=PACK/'reports'/meta['html_file']
    xml,html=parse(xp),parse(hp)
    def dei(tree,name,inline=False):
        nodes=tree.xpath('//*[@name=$name]',name='dei:'+name) if inline else tree.xpath('//*[local-name()=$name]',name=name)
        return sorted({text(n) for n in nodes})
    year=int(dei(xml,'DocumentFiscalYearFocus')[0]); cid=f'{symbol}-FY{year}'
    period=meta['period']; issuer=dei(xml,'EntityRegistrantName')[0]
    checks={
      'xml_sha_matches_manifest':digest(xp)==meta['sha256'],
      'html_sha_matches_manifest':digest(hp)==meta['html_sha256'],
      'issuer_xml_html_equal':dei(xml,'EntityRegistrantName')==dei(html,'EntityRegistrantName',True),
      'cik_xml_html_equal':dei(xml,'EntityCentralIndexKey')==dei(html,'EntityCentralIndexKey',True)==[meta['cik']],
      'form_xml_html_10k':dei(xml,'DocumentType')==dei(html,'DocumentType',True)==['10-K'],
      'fiscal_year_xml_html_equal':dei(xml,'DocumentFiscalYearFocus')==dei(html,'DocumentFiscalYearFocus',True),
      'period_xml_matches_manifest':dei(xml,'DocumentPeriodEndDate')==[period],
      'period_html_matches_manifest':[datetime.strptime(x,'%B %d, %Y').date().isoformat() for x in dei(html,'DocumentPeriodEndDate',True)]==[period],
      'accession_in_manifest_url':'/'+meta['accession'].replace('-','')+'/' in meta['url'],
      'symbol_in_xml_and_html':symbol in dei(xml,'TradingSymbol') and symbol in dei(html,'TradingSymbol',True),
    }
    if not all(checks.values()):raise ValueError(f'Identity mismatch: {cid} {checks}')
    ident={'case_id':cid,'issuer_id':symbol,'market':'US','legal_issuer':issuer,'fiscal_year':year,
           'period_end':period,'currency':'USD','document_type':'10-K','accession':meta['accession'],
           'cik':meta['cik'],'sources':[source(xp,'xbrl'),source(hp,'html')],
           'identity_checks':checks,'identity_passed':True,
           'identity_evidence':{'manifest_url':meta['url'],'xml_html_dei_checked':True},
           'inspection_method':'AI-assisted source inspection; not human-adjudicated'}
    tables=html.xpath('//h:table',namespaces=NS); rows=[]
    for canonical,concept in FIELDS:
        candidates=[]
        for node in xml.xpath('//*[local-name()=$name]',name=concept):
            context=xml.xpath('//*[@id=$id]',id=node.get('contextRef'))[0]
            if context.xpath('.//*[local-name()="segment" or local-name()="scenario"]'):continue
            if context.xpath('.//*[local-name()="instant"]/text()')!=[period]:continue
            if context.xpath('.//*[local-name()="identifier"]/text()')!=[meta['cik']]:continue
            units=xml.xpath('//*[@id=$id]/*[local-name()="measure"]/text()',id=node.get('unitRef'))
            if units!=['iso4217:USD']:continue
            matches=html.xpath('//*[@id=$id]',id=node.get('id'))
            if len(matches)!=1:continue
            inline=matches[0]
            if inline.get('name')!='us-gaap:'+concept:continue
            ancestors=inline.xpath('ancestor::h:tr',namespaces=NS)
            if not ancestors:continue
            row=ancestors[-1]; table=row.xpath('ancestor::h:table',namespaces=NS)[-1]
            boxes=row.xpath('./h:td|./h:th',namespaces=NS)
            box=inline.xpath('ancestor::h:td|ancestor::h:th',namespaces=NS)[-1]
            raw=text(inline); sign=-1 if inline.get('sign')=='-' else 1
            printed=Decimal(raw.replace(',','').replace('$','').replace('(','').replace(')',''))*sign
            scale=10**int(inline.get('scale','0'))
            value=Decimal(node.text)
            if printed*scale!=value:raise ValueError('XML/HTML values differ')
            evidence={'kind':'html','inline_anchor':node.get('id'),'html_anchor':node.get('id'),
                'context_ref':node.get('contextRef'),'concept':'us-gaap:'+concept,
                'table_index_1based':tables.index(table)+1,'row_index_1based':table.xpath('.//h:tr',namespaces=NS).index(row)+1,
                'column_index_1based':boxes.index(box)+1,'dom_xpath':html.getpath(inline),
                'row_dom_xpath':html.getpath(row),'text':' '.join(text(b) for b in boxes),
                'row_label':text(boxes[0]),'column_period':period,
                'url':meta['url'].replace('_htm.xml','.htm')+'#'+node.get('id')}
            candidates.append((value,printed,scale,evidence))
        if not candidates or len({x[0] for x in candidates})!=1:raise ValueError(f'No unique source value: {cid}/{concept}')
        # First qualifying inline fact follows the primary consolidated balance sheet;
        # later equal-valued stockholders-equity-statement occurrences are equivalents.
        candidates.sort(key=lambda x:(x[3]['table_index_1based'],x[3]['row_index_1based'],x[3]['column_index_1based']))
        value,printed,scale,evidence=candidates[0]
        rows.append({'case_id':cid,'target_id':cid+':'+canonical,'statement':'balance_sheet',
            'canonical_name':canonical,'period_start':None,'period_end':period,'period_type':'instant',
            'fiscal_year':year,'currency':'USD','unit':'currency','printed_unit':'USD millions' if scale==1000000 else 'USD',
            'scale':scale,'printed_value':str(printed),'base_value':str(value),'scope':'consolidated',
            'source_path':str(hp.relative_to(ROOT)),'source_sha256':digest(hp),
            'xml_source_path':str(xp.relative_to(ROOT)),'xml_source_sha256':digest(xp),
            'reference_status':'source_verified_ai_assisted','human_review_status':'not_performed',
            'evidence':evidence,'accepted_equivalent_evidence':[x[3] for x in candidates[1:]]})
    return ident,rows


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    identities=[];targets=[]
    for spec in CN:
        ident,rows=inspect_cn(spec);identities.append(ident);targets.extend(rows)
    manifest=json.loads((PACK/'sec-filings.json').read_text())
    for symbol in sorted(manifest):
        ident,rows=inspect_us(symbol,manifest[symbol]);identities.append(ident);targets.extend(rows)
    assert len(identities)==10 and len(targets)==30
    for ident in identities:
        amounts={t['canonical_name']:Decimal(t['base_value']) for t in targets if t['case_id']==ident['case_id']}
        assert amounts['total_assets']==amounts['total_liabilities']+amounts['total_equity'], ident['case_id']
    preserve(OUT/'identities.jsonl',''.join(json_text(r)+'\n' for r in identities))
    preserve(OUT/'targets.jsonl',''.join(json_text(r)+'\n' for r in targets))
    freeze={'reference_version':'n00-full-source-reference/1.0','source_only':True,
      'prediction_files_read':False,'selection':'Three predefined closing consolidated balance-sheet totals per disclosure: assets, liabilities, equity.',
      'identity_count':10,'target_count':30,'human_review_status':'not_performed',
      'review_method':'AI-assisted source inspection and deterministic XML/HTML cross-verification; not independent human adjudication.',
      'prohibited_interpretation':'These source values do not label entire original filings as error-free and do not provide complete true-positive/false-positive audit ground truth.',
      'location_scoring':{'pdf':'Exact requires same source SHA, physical PDF page, row label and current period column; pdftotext line numbers may differ from native PDF indexes.',
        'html':'Exact primary inline anchor or same DOM row and period-specific cell. Use stored DOM XPath/table/row/column to resolve parent block anchors; text-only matches require unambiguous row+period. Listed alternative anchors are equivalent, not primary exact matches.'},
      'files':[{'path':p.name,'sha256':digest(p)} for p in [OUT/'identities.jsonl',OUT/'targets.jsonl']],
      'generator':{'path':str(Path(__file__).resolve().relative_to(ROOT)),'sha256':digest(Path(__file__))},
      'sec_manifest_sha256':digest(PACK/'sec-filings.json'),'model_api_calls':0}
    preserve(OUT/'freeze.json',json.dumps(freeze,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'identity_count':len(identities),'target_count':len(targets),'all_identity_checks_passed':True,'output':str(OUT)},ensure_ascii=False))


if __name__=='__main__':main()
