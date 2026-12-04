#!/usr/bin/env python3
"""Fail-closed route runner. GitHub Actions and local entry points use this script."""
from __future__ import annotations
import argparse, csv, datetime as dt, html, json, os, re, sys, traceback
from pathlib import Path
from zoneinfo import ZoneInfo
from xml.etree import ElementTree as ET
import run_weekly as legacy
from search_clients import Client, SearchError

ROOT=Path(__file__).resolve().parents[1]
DATA, REPORTS, LOGS, CONFIG=(ROOT/x for x in ('data','reports','logs','config'))
SOURCES=('pubmed','europepmc','crossref','openalex')

def iso_date(v):
    if isinstance(v,list): v='-'.join(str(x) for x in v[:3])
    s=str(v or '')
    for fmt in ('%Y-%m-%d','%Y/%m/%d','%Y %b %d','%Y %B %d'):
        try:return dt.datetime.strptime(s.strip(),fmt).date().isoformat()
        except ValueError:pass
    return ''

def identity(a):
    return (a.get('doi') or '').lower().replace('https://doi.org/','') or ('pmid:'+a['pmid'] if a.get('pmid') else legacy.norm_title(a.get('title','')))

def merge(rows):
    out=[]; byid={}
    for a in rows:
        keys=[('doi',a['doi'].lower().replace('https://doi.org/',''))] if a.get('doi') else []
        if a.get('pmid'):keys.append(('pmid',a['pmid']))
        if a.get('title'):keys.append(('title',legacy.norm_title(a['title'])))
        old=next((byid[k] for k in keys if k in byid),None)
        if old is None:
            old=a;out.append(old)
        elif old is not a:
            for f in ('sources','routes','modules'):old[f]=sorted(set(old.get(f,[])+a.get(f,[])))
            old['date_sources']={**old.get('date_sources',{}),**a.get('date_sources',{})}
            for f in ('abstract','doi','pmid','online_date'):
                if not old.get(f) and a.get(f):old[f]=a[f]
            online=[iso_date(old['date_sources'].get(k)) for k in
                    ('pubmed_article_electronic','pubmed_epub','crossref_online','europepmc_first')]
            online=[x for x in online if x]
            if online:old['online_date']=min(online)
        for k in keys:byid[k]=old
    return out

def relevant(a,cfg):
    text=(a.get('title','')+' '+a.get('abstract','')).lower()
    return (not cfg.get('include_any') or any(x.lower() in text for x in cfg['include_any'])) and (not cfg.get('require_any') or any(x.lower() in text for x in cfg['require_any'])) and not any(x.lower() in text for x in cfg.get('exclude_any',[]))

def formal_publication(a):
    kind=(a.get('type','')+' '+a.get('title','')).lower()
    return not any(x in kind for x in ('preprint','published erratum','correction:','correction to:','retracted:','retraction:'))

def _record(x,source):
    if source=='PubMed':
        date=(iso_date(x['date_sources'].get('pubmed_article_electronic')) or
              iso_date(x['date_sources'].get('pubmed_epub')) or
              iso_date(x['date_sources'].get('pubmed_print')))
        x['online_date']=date
        return x
    if source=='Crossref':
        def part(field):return iso_date(((x.get(field) or {}).get('date-parts') or [[]])[0])
        dates={'crossref_online':part('published-online'),'crossref_print':part('published-print'),'crossref_published':part('published')}
        return {'doi':x.get('DOI',''),'pmid':'','title':(x.get('title') or [''])[0].rstrip('.'),'journal':(x.get('container-title') or [''])[0], 'online_date':dates['crossref_online'] or dates['crossref_print'] or dates['crossref_published'], 'date_sources':dates,'abstract':re.sub('<[^>]+>',' ',x.get('abstract') or '').strip(),'type':x.get('type',''), 'publisher_url':x.get('URL',''),'sources':[source]}
    if source=='OpenAlex':
        inv=x.get('abstract_inverted_index') or {};pos={p:w for w,positions in inv.items() for p in positions}
        abstract=' '.join(pos[i] for i in sorted(pos))
        return {'doi':(x.get('doi') or '').replace('https://doi.org/',''),'pmid':'','title':x.get('title','').rstrip('.'),'journal':((x.get('primary_location') or {}).get('source') or {}).get('display_name',''),'online_date':iso_date(x.get('publication_date')),'date_sources':{'openalex_publication':x.get('publication_date','')},'abstract':abstract,'type':x.get('type',''),'publisher_url':x.get('doi') or x.get('id',''),'sources':[source]}
    # Europe PMC core results
    return {'doi':x.get('doi',''),'pmid':x.get('id','') if x.get('source')=='MED' else '', 'title':re.sub('<[^>]+>','',x.get('title','')).rstrip('.'),'journal':(x.get('journalInfo') or {}).get('journal',{}).get('title',''),'online_date':iso_date(x.get('firstPublicationDate')),'date_sources':{'europepmc_first':x.get('firstPublicationDate',''),'europepmc_index':x.get('firstIndexDate','')},'abstract':re.sub('<[^>]+>',' ',x.get('abstractText') or '').strip(),'type':x.get('pubTypeList',{}).get('pubType',[''])[0] if isinstance(x.get('pubTypeList'),dict) else 'journal-article','publisher_url':f'https://europepmc.org/article/{x.get("source", "MED")}/{x.get("id", "")}', 'sources':[source]}

def route_records(code,cfg,start,end,client,sources=SOURCES):
    allrows=[]; audit={'route':code,'title':cfg['title'],'queries':cfg['source_queries'],'sources':{},'errors':[]}
    for source in sources:
        label={'pubmed':'PubMed','europepmc':'Europe PMC','crossref':'Crossref','openalex':'OpenAlex'}[source]
        print(json.dumps({'stage':'source_start','route':code,'source':label,'time_utc':dt.datetime.now(dt.timezone.utc).isoformat()}),flush=True)
        try:
            queries=cfg['source_queries'][source]
            if isinstance(queries,str):queries=[queries]
            if not queries:raise ValueError('empty source queries')
            raw_all=[];metadata=[]
            for query in queries:
                if source=='pubmed':raw,meta=client.pubmed(query,start,end)
                else:raw,meta=getattr(client,source)(query,end)
                raw_all.extend(raw);metadata.append(meta)
            allrows.extend(_record(x,label) for x in raw_all)
            audit['sources'][label]={'status':'SUCCESS','meta':metadata,'retrieved':len(raw_all)}
        except (SearchError,KeyError,ValueError,ET.ParseError) as exc:
            audit['errors'].append({'source':label,'error':f'{type(exc).__name__}: {exc}'})
            audit['sources'][label]={'status':'SOURCE_FAILED','retrieved':None}
        print(json.dumps({'stage':'source_end','route':code,'source':label,'status':audit['sources'][label]['status'],'time_utc':dt.datetime.now(dt.timezone.utc).isoformat()}),flush=True)
    unique=merge(allrows)
    dated=[a for a in unique if legacy.parse_date(a.get('online_date'))]
    weekly=[a for a in dated if start<=legacy.parse_date(a['online_date'])<=end]
    topical=[a for a in weekly if relevant(a,cfg)]
    formal=[a for a in topical if formal_publication(a)]
    for a in formal:a['routes']=[code];a['modules']=[cfg['section']]
    audit.update({'merged_unique':len(unique),'date_resolved':len(dated),'date_pending':len(unique)-len(dated),'target_week':len(weekly),'topic_relevant':len(topical),'formal_candidates':len(formal),'abstract_available':sum(bool(a.get('abstract')) for a in formal),'displayed':min(len(formal),cfg.get('display_limit',8)),'exclusions':{'outside_week':len(dated)-len(weekly),'date_unresolved':len(unique)-len(dated),'topic':len(weekly)-len(topical),'nonformal':len(topical)-len(formal)},'status':'PARTIAL_FAILURE' if audit['errors'] else 'SEARCH_COMPLETE'})
    examples=[]
    for a in unique:
        reason=('date_pending' if not legacy.parse_date(a.get('online_date')) else
                'outside_week' if a not in weekly else 'topic' if a not in topical else
                'nonformal' if a not in formal else 'candidate')
        examples.append({'title':a.get('title'),'doi':a.get('doi'),'date':a.get('online_date'),
                         'reason':reason,'sources':a.get('sources',[])})
    # Select only after cross-source/route deduplication and metrics matching.
    return formal,audit,examples

def write_json(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')

def main(argv=None):
    ap=argparse.ArgumentParser();ap.add_argument('--date',help='Run date in Asia/Shanghai');ap.add_argument('--week-start',help='Explicit Monday of report week');ap.add_argument('--no-email',action='store_true');ap.add_argument('--send-email',action='store_true');ap.add_argument('--confirm-send',action='store_true');ap.add_argument('--diagnostic-only',action='store_true');ap.add_argument('--routes',default='');ap.add_argument('--sources',default=','.join(SOURCES));ap.add_argument('--max-records',type=int,default=30000)
    args=ap.parse_args(argv)
    run_date=dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(ZoneInfo('Asia/Shanghai')).date()
    start=dt.date.fromisoformat(args.week_start) if args.week_start else legacy.monday_window(run_date)[0]
    if start.weekday():ap.error('--week-start must be a Monday')
    end=start+dt.timedelta(days=6)
    report_date=start+dt.timedelta(days=7)
    now=dt.datetime.now(dt.timezone.utc)
    out=REPORTS/start.isoformat()/('run_'+now.strftime('%Y%m%dT%H%M%SZ'))
    out.mkdir(parents=True,exist_ok=False)
    routes=legacy.load_yaml(CONFIG/'routes.yml')['routes']
    if args.routes:routes={k:v for k,v in routes.items() if k in args.routes.split(',')}
    sources=tuple(x for x in args.sources.split(',') if x in SOURCES)
    planned=dt.datetime.combine(report_date,dt.time(0,30),dt.timezone.utc)
    audit={'week_start':start.isoformat(),'week_end':end.isoformat(),'run_date':run_date.isoformat(),
           'planned_at_utc':planned.isoformat(),'trigger':os.getenv('GITHUB_EVENT_NAME','manual'),
           'started_at_utc':now.isoformat(),'delay_seconds':round((now-planned).total_seconds()),
           'routes':[],'source_errors':[],'status':'RUNNING'}
    client=Client(max_records=args.max_records)
    final=[];examples={}
    try:
        from email_delivery import previously_attempted
        prior=LOGS/f'route_run_{report_date.isoformat()}.json'
        if args.send_email and not args.no_email and previously_attempted(prior):
            audit['status']='ALREADY_SUBMITTED'
            audit['email_status']='PREVIEW_ONLY'
            return 0
        rows=[]
        for code,cfg in routes.items():
            print(json.dumps({'stage':'search','route':code,'time_utc':dt.datetime.now(dt.timezone.utc).isoformat()}),flush=True)
            candidates,ra,sample=route_records(code,cfg,start,end,client,sources)
            rows.extend(candidates);audit['routes'].append(ra);examples[code]=sample;audit['source_errors'].extend([{'route':code,**e} for e in ra['errors']])
            write_json(out/'search_audit.json',audit)
        if audit['source_errors']:
            raise SearchError(f'{len(audit["source_errors"])} search source failures; report withheld')
        unique=merge(rows)
        # A preview of the same report week must be reproducible; earlier weeks
        # stay excluded. Sending still has a separate per-week duplicate guard.
        seen={identity(x) for x in legacy.load_history() if x.get('report_week')!=report_date.isoformat()}
        eligible=[a for a in unique if identity(a) not in seen]
        for a in eligible:legacy.metrics_lookup([a])
        # A shared article occupies one primary section and one unique count.
        # Each route retains its own independently audited display limit.
        chosen=set()
        for code,cfg in routes.items():
            pool=[a for a in eligible if code in a.get('routes',[])]
            pool.sort(key=lambda a: (a.get('cas_2025_major')=='1区',bool(a.get('abstract')),a.get('online_date','')),reverse=True)
            selected=pool[:cfg.get('display_limit',8)]
            audit['routes'][list(routes).index(code)]['displayed']=len(selected)
            for a in selected:chosen.add(id(a))
        final=[a for a in eligible if id(a) in chosen]
        audit['unique_before_history']=len(unique);audit['history_duplicates']=len(unique)-len(eligible)
        audit['eligible_unique']=len(eligible);audit['final_unique']=len(final)
        audit['section_counts']={s:sum(a.get('modules',[''])[0]==s for a in final) for s in 'ABCD'}
        audit['route_display_counts']={code:sum(code in a['routes'] for a in final) for code in routes}
        for a in final:
            a['route_label']='；'.join(routes[r]['title'] for r in a['routes'])
            a['modules']=[a['modules'][0]]
        with (out/'included_records.csv').open('w',newline='',encoding='utf-8-sig') as f:
            fields=['routes','title','doi','pmid','journal','online_date','sources','type'];w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader()
            for a in final:w.writerow({**a,'routes':';'.join(a['routes']),'sources':';'.join(a['sources'])})
        if args.diagnostic_only:
            audit['status']='DIAGNOSTIC_ONLY';return 0
        from chinese_content import enrich, config_from_env, ContentError
        config_from_env() # Missing authorization never falls back to English.
        _,content_audit=enrich(final,DATA/'chinese_cache')
        audit['chinese_content']=content_audit
        write_json(out/'content_qc.json',{'status':'PASSED','validated_records':len(final),'generation':content_audit})
        topics={s:{'title':s+'　'+name,'color':color} for s,name,color in [('A','抑郁症与临床进展','#22577A'),('B','味觉受体、味觉感知与疾病','#8C5A1E'),('C','脑屏障、脉络丛、CEBPD与神经炎症','#7A3E65'),('D','人脑意识科学','#3D5A80')]}
        datekey=report_date.strftime('%Y%m%d')
        (out/f'Weekly_Research_Report_{datekey}.html').write_text(legacy.make_html(final,topics,start,end,report_date.isoformat(),audit),encoding='utf-8')
        legacy.make_pdf(final,topics,start,end,report_date.isoformat(),out/f'Weekly_Research_Report_{datekey}.pdf')
        from email_delivery import validate_attachments,previously_attempted
        validate_attachments(out,datekey)
        audit['status']='READY_TO_PUBLISH'
        if args.send_email and not args.no_email:
            if not args.confirm_send:raise RuntimeError('explicit send flag required')
            if previously_attempted(LOGS/f'route_run_{report_date.isoformat()}.json'):raise RuntimeError('duplicate send blocked')
            # A crash after SMTP acceptance must not resend the same issue.
            LOGS.mkdir(parents=True,exist_ok=True)
            write_json(LOGS/f'route_run_{report_date.isoformat()}.json',
                       {'email_status':'FAILED','smtp_submission':'in_progress',
                        'week_start':start.isoformat(),'status':'SUBMISSION_STARTED'})
            status=legacy.email_preview(out,datekey,final,start,end,True,True)
            audit['email_status']=status
            write_json(LOGS/f'route_run_{report_date.isoformat()}.json',
                       {'email_status':status,'smtp_submission':'attempted',
                        'week_start':start.isoformat(),'status':'PUBLISHED' if status=='SMTP_ACCEPTED' else 'FAILED'})
            if status!='SMTP_ACCEPTED':raise RuntimeError(f'SMTP status {status}; report not published')
        else:audit['email_status']='PREVIEW_ONLY'
        if audit['email_status']=='PREVIEW_ONLY':
            write_json(out/'email_delivery.json',{'status':'PREVIEW_ONLY','smtp_submission':'not_attempted',
                                                  'final_delivery_confirmed':False})
        audit['status']='PUBLISHED' if audit['email_status']=='SMTP_ACCEPTED' else 'PREVIEW_READY'
        # Preserve history only on the actual publication path, never on an unfinished preview.
        if audit['status']=='PUBLISHED' and final:
            with (DATA/'history.jsonl').open('a',encoding='utf-8') as f:
                for a in final:f.write(json.dumps({**a,'first_found':run_date.isoformat(),'report_week':report_date.isoformat()},ensure_ascii=False)+'\n')
        if audit['email_status']=='SMTP_ACCEPTED':
            write_json(LOGS/f'route_run_{report_date.isoformat()}.json',
                       {'email_status':'SMTP_ACCEPTED','smtp_submission':'attempted',
                        'week_start':start.isoformat(),'status':audit['status']})
        return 0
    except Exception as exc:
        audit['status']='SOURCE_FAILED' if isinstance(exc,SearchError) else 'CONTENT_QC_FAILED' if 'ContentError' in type(exc).__name__ else 'FAILED'
        audit['failure']=f'{type(exc).__name__}: {exc}'
        if audit['status']=='CONTENT_QC_FAILED':
            write_json(out/'pending_translation.json',{'reason':audit['failure'],'status':'BLOCKED'})
        return 1
    except KeyboardInterrupt:
        audit['status']='INTERRUPTED'
        audit['failure']='Operation interrupted before the search completed'
        return 130
    finally:
        audit['finished_at_utc']=dt.datetime.now(dt.timezone.utc).isoformat();audit['requests']=client.requests
        write_json(out/'search_audit.json',audit)
        write_json(out/'candidate_examples.json',examples)
        with (out/'excluded_candidates.csv').open('w',newline='',encoding='utf-8-sig') as f:
            w=csv.DictWriter(f,fieldnames=['route','title','doi','date','reason','sources']);w.writeheader()
            for code,items in examples.items():
                for item in items:
                    if item['reason']!='candidate':w.writerow({'route':code,**item,'sources':';'.join(item['sources'])})
        write_json(out/'pending_date_verification.json',[
            {'route':code,**item} for code,items in examples.items() for item in items
            if item['reason']=='date_pending'])
        for name in ('candidate_examples.json','pending_translation.json','pending_date_verification.json','content_qc.json','email_delivery.json'):
            path=out/name
            if not path.exists():write_json(path,{'status':'NOT_APPLICABLE' if audit['status'] in ('PREVIEW_READY','PUBLISHED') else 'NOT_COMPLETED'})
        counts=audit.get('section_counts',{})
        summary=f'# 周报执行摘要\n\n目标周：{start} 至 {end}\n\n状态：{audit["status"]}\n\nA/B/C/D：{counts.get("A","—")}/{counts.get("B","—")}/{counts.get("C","—")}/{counts.get("D","—")}\n\n唯一论文：{audit.get("final_unique","未完成")}\n\n来源错误：{len(audit["source_errors"])}\n\n邮件：{audit.get("email_status","未提交")}（SMTP接受不等于最终送达）\n\n模型及费用：{audit.get("chinese_content","未调用或未完成")}\n\n失败原因：{audit.get("failure","无")}\n\n文件目录：{out}\n'
        if os.getenv('GITHUB_RUN_ID'):
            summary+=f'\n[查看本次 Actions 与附件](https://github.com/{os.getenv("GITHUB_REPOSITORY","shanhaihai111/Research-repository")}/actions/runs/{os.environ["GITHUB_RUN_ID"]})\n'
        (out/'run_summary.md').write_text(summary,encoding='utf-8')
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf-8') as f:f.write(summary)
        print(json.dumps({'status':audit['status'],'week_start':start.isoformat(),'report_dir':str(out),'errors':len(audit['source_errors']),'email':audit.get('email_status','not_attempted')},ensure_ascii=False),flush=True)

if __name__=='__main__':sys.exit(main())
