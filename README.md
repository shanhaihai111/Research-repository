# 精神医学与意识科学前沿研究周报

固定栏目：A 抑郁症与临床进展、B 味觉受体及味觉感知与疾病、C 脑屏障/脉络丛/CEBPD/神经炎症、D 人脑意识科学。具体独立查询见 `config/routes.yml`；四来源分别使用 PubMed、Europe PMC、Crossref、OpenAlex，日期及排除数写入每次 `search_audit.json`。正式运行不使用旧版 `run_weekly.py` 命令，后者仅保留 PDF/HTML 渲染函数。

## 手动预览

```bash
pip install reportlab pyyaml fonttools
python tests/test_routes.py
python tests/test_search_clients.py
python tests/test_chinese_content.py
python tests/test_email_delivery.py
# 上一完整自然周；真实来源、真实中文模型调用，不发邮件
python src/run_routes_weekly.py --no-email
# 只做检索诊断，指定目标周周一
python src/run_routes_weekly.py --week-start 2026-11-23 --diagnostic-only
```

模型必须支持 HTTPS Chat Completions JSON mode。Secret `LLM_API_KEY` 与 Variables `LLM_API_BASE`、`LLM_MODEL`、`LLM_INPUT_USD_PER_MILLION`、`LLM_OUTPUT_USD_PER_MILLION`、`LLM_MAX_REPORT_USD` 配置于 GitHub Actions；具体价格以服务商实际报价填写，订阅 ChatGPT 不提供 API 凭据。OpenAlex 可选 `OPENALEX_API_KEY`；NCBI 联系邮箱可用 `NCBI_CONTACT_EMAIL`。缺少模型配置、任何检索来源失败、中文内容校验失败时，正式邮件停止。未授权的指标不编造：`data/journal_metrics.csv` 是具有来源与版本字段的导入模板。

## 自动运行与恢复

`.github/workflows/weekly.yml` 在北京时间周一 08:30 尽力触发，另有北京时间每天 09:15 的 watchdog。GitHub schedule 可能延迟，不能承诺准点。相同报告周按周一日期计算，已记录邮件提交的报告周不重复发送。手动运行默认无邮件；正式生产的计划任务在质量闸门通过后自动投递。Windows `automation/run_weekly.ps1` 仅是可选本地无邮件诊断入口，不是生产调度。旧版命令直接拒绝运行。

每期运行放入 `reports/<week_start>/run_<UTC时间>/`，包括 HTML/PDF、`search_audit.json`、`candidate_examples.json`、`included_records.csv`、排除和待核验队列、`content_qc.json`、`run_summary.md`、`email_delivery.json`。Actions Summary 和 artifact 另有可点击入口。失败也保存诊断，旧报告不会覆盖。

SMTP Secrets 为 `SMTP_HOST`、`SMTP_PORT`、`SMTP_USER`、`SMTP_PASSWORD`、`REPORT_RECIPIENT`，可选 `SMTP_FROM` 必须与已认证账号相同。`REPORT_EXPECTED_RECIPIENT` 默认 `ghl0115@163.com`。服务器状态 `SMTP_ACCEPTED` 不等于最终收件箱投递。不要在代码、日志或聊天中放密钥。手动发送必须显式 `--send-email --confirm-send`；历史报告不得自动重发。

目前没有合法 2025 版中科院分区/JCR IF 数据时标“未核验”。未获得摘要的论文只保留真实元数据，不编造结果。科学内容生成与二次核验的代码位于 `src/chinese_content.py`。历史归档 `data/history.jsonl` 仅在报告正式提交后追加。
