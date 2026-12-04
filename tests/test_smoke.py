"""The retired CLI cannot silently publish an English-only report."""
import subprocess,sys
import tempfile,datetime as dt
from pathlib import Path
root=Path(__file__).resolve().parents[1]
p=subprocess.run([sys.executable,'src/run_weekly.py','--no-email'],cwd=root,text=True,capture_output=True)
assert p.returncode!=0 and '旧版单库命令已停用' in p.stderr
sys.path.insert(0,str(root/'src'))
import run_weekly as legacy
record={'title':'Depression treatment trial','title_cn':'抑郁症治疗试验',
        'summary_cn':'本研究比较抑郁症治疗方案，记录患者的症状变化，结果仍需要结合对照组解释。',
        'detail_cn':'研究背景：评估治疗效果。研究设计：随机对照。主要方法：症状量表。主要结果：报告治疗后变化。结论与局限：摘要信息有限。科研启发：需要主动对照。',
        'weekly_takeaway_cn':'本期研究报告了抑郁症治疗后的症状变化，后续研究应区分组内变化与组间治疗效应。',
        'journal':'Example Journal','online_date':'2026-11-25','type':'Trial','modules':['A'],'doi':'10.0000/example','pmid':'123'}
topics={'A':{'title':'A 抑郁症与临床进展','color':'#22577A'}}
with tempfile.TemporaryDirectory(dir=root) as tmp:
    html=legacy.make_html([record],topics,dt.date(2026,11,23),dt.date(2026,11,29),'2026-11-30',{})
    pdf=Path(tmp)/'report.pdf'
    legacy.make_pdf([record],topics,dt.date(2026,11,23),dt.date(2026,11,29),'2026-11-30',pdf)
    assert '抑郁症治疗试验' in html and pdf.read_bytes().startswith(b'%PDF-')
print('legacy entry point blocked; synthetic HTML/PDF render passed')
