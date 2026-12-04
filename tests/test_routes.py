import datetime as dt
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import run_routes_weekly as r
import run_weekly as legacy

def test_date():
    assert legacy.monday_window(dt.date(2026,11,16))==(dt.date(2026,11,9),dt.date(2026,11,15))
    assert legacy.monday_window(dt.date(2026,12,2))==(dt.date(2026,11,23),dt.date(2026,11,29))
    assert r.iso_date('2026 Nov 14')=='2026-11-14'
    assert r.iso_date('2026-11')==''

def test_dedupe():
    a={'doi':'10.1000/test','pmid':'','title':'Same title','sources':['PubMed'],'routes':['C1'],'modules':['C']}
    b={'doi':'','pmid':'123','title':'Same title','sources':['Europe PMC'],'routes':['C4'],'modules':['C']}
    rows=r.merge([a,b]);assert len(rows)==1 and rows[0]['routes']==['C1','C4']
    a={'doi':'10.1000/early','pmid':'1','title':'Early online','online_date':'2026-11-29',
       'date_sources':{'pubmed_print':'2026-11-29'},'sources':['PubMed'],'routes':['C1'],'modules':['C']}
    b={'doi':'10.1000/early','pmid':'','title':'Early online','online_date':'2026-11-02',
       'date_sources':{'crossref_online':'2026-11-02'},'sources':['Crossref'],'routes':['C4'],'modules':['C']}
    rows=r.merge([a,b]);assert len(rows)==1 and rows[0]['online_date']=='2026-11-02'

def test_routes():
    routes=legacy.load_yaml(ROOT/'config/routes.yml')['routes']
    assert set(routes)=={'A1','A2','B1','B2','B3','C1','C2','C3','C4','D1','D2','D3'}
    for c in routes.values():
        assert set(c['source_queries'])=={'pubmed','crossref','openalex','europepmc'}
        q=c['source_queries']['pubmed'];assert q.count('(')==q.count(')')
    assert not r.formal_publication({'title':'Correction: CEBPD','type':'Published Erratum'})

if __name__=='__main__':
    test_date();test_dedupe();test_routes();print('route tests passed')
