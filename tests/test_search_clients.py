import datetime as dt
import io
import sys
import urllib.error
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import search_clients as s
import run_routes_weekly as r
START,END=dt.date(2026,11,23),dt.date(2026,11,29)

def test_pubmed_post_and_pages():
    c=s.Client(max_records=500)
    calls=[]
    def fake(url,params=None,**kw):
        calls.append((url,params,kw))
        if 'esearch' in url:
            if params['retstart']==0:return {'esearchresult':{'count':'201','idlist':[str(x) for x in range(1,201)]}}
            return {'esearchresult':{'count':'201','idlist':['201']}}
        if 'esummary' in url:return {'result':{v:{'title':'Test','epubdate':'2026 Nov 25','pubdate':'','articleids':[],'pubtype':[]} for v in params['id'].split(',')}}
        return b'<PubmedArticleSet/>'
    with patch.object(c,'request',side_effect=fake):rows,audit=c.pubmed('depression',START,END)
    assert len(rows)==201 and audit['paging_complete']
    assert all(k['method']=='POST' for u,p,k in calls if 'esearch' in u)

def test_crossref_cursor():
    c=s.Client();seq=[]
    def fake(url,params=None,**kw):
        seq.append(params['cursor'])
        if len(seq)==1:return {'message':{'total-results':101,'items':[{}]*100,'next-cursor':'next'}}
        return {'message':{'total-results':101,'items':[{}],'next-cursor':'done'}}
    with patch.object(c,'request',side_effect=fake):rows,audit=c.crossref('x',END)
    assert len(rows)==101 and seq==['*','next']

def test_openalex_page_size():
    c=s.Client();params=[]
    def fake(url,p,**kw):params.append(p);return {'meta':{'count':0},'results':[]}
    with patch.object(c,'request',side_effect=fake):c.openalex('x',END)
    assert params[0]['per_page']==100

def test_failed_source_is_not_zero():
    c=s.Client();
    with patch.object(c,'pubmed',side_effect=s.SearchError('HTTP 429')):
        rows,audit,examples=r.route_records('C2',{'title':'CEBPD','section':'C','source_queries':{'pubmed':'CEBPD'},'include_any':['cebpd']},START,END,c,('pubmed',))
    assert audit['status']=='PARTIAL_FAILURE' and audit['sources']['PubMed']['retrieved'] is None

def test_route_query_union():
    c=s.Client()
    with patch.object(c,'crossref',side_effect=[([{'DOI':'10.1/a','title':['Alpha'],'published-online':{'date-parts':[[2026,11,25]]}}],{'returned':1}),
                                                ([{'DOI':'10.1/b','title':['Beta'],'published-online':{'date-parts':[[2026,11,25]]}}],{'returned':1})]) as search:
        rows,audit,_=r.route_records('B1',{'title':'B1','section':'B','source_queries':{'crossref':['taste receptor','TAS2R']},'include_any':[],'display_limit':8},START,END,c,('crossref',))
    assert search.call_count==2 and len(rows)==2 and audit['sources']['Crossref']['retrieved']==2

def test_europepmc_cursor():
    c=s.Client();calls=[]
    def fake(url,params=None,**kw):
        calls.append(params['cursorMark'])
        if len(calls)==1:return {'hitCount':101,'resultList':{'result':[{}]*100},'nextCursorMark':'next'}
        return {'hitCount':101,'resultList':{'result':[{}]},'nextCursorMark':'end'}
    with patch.object(c,'request',side_effect=fake):rows,audit=c.europepmc('CEBPD',END)
    assert len(rows)==101 and audit['paging_complete'] and calls==['*','next']

def test_http_414_fails_and_429_retries():
    c=s.Client();bad=urllib.error.HTTPError('https://example.org',414,'URI too long',{},io.BytesIO(b''))
    with patch.object(s.urllib.request,'urlopen',side_effect=bad),patch.object(s.time,'sleep') as sleep:
        try:c.request('https://example.org',source='Crossref')
        except s.SearchError:pass
        else:raise AssertionError('414 must fail')
        sleep.assert_not_called()
    rate=urllib.error.HTTPError('https://example.org',429,'rate limited',{'Retry-After':'1'},io.BytesIO(b''))
    class OK:
        status=200
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self):return b'{}'
    with patch.object(s.urllib.request,'urlopen',side_effect=[rate,OK()]),patch.object(s.time,'sleep') as sleep:
        assert c.request('https://example.org',source='Crossref')=={}
        sleep.assert_called_once_with(1)

if __name__=='__main__':
    test_pubmed_post_and_pages();test_crossref_cursor();test_openalex_page_size();test_failed_source_is_not_zero();test_route_query_union();test_europepmc_cursor();test_http_414_fails_and_429_retries();print('search client tests passed')
