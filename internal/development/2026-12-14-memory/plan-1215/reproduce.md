# 复测说明 · 2026-12-15

[主方案](../1215创新完善与开发计划.md) · [28 次回放与反例的统计快照](../../../../docs/note/1214创新方向/plan-1215/evidence.json) · [上轮评审](../review-1215/README.md)

## 范围与限制

- 本次使用 hermetic-dmsa 现有工作树、项目虚拟环境、FastAPI 本地路由和临时 SQLite。没有访问生产数据或真实模型。HTTP 测试通过同进程 TestClient 进行，未测网络往返或部署吞吐。
- 基于 `069a204` 及当时未提交的代码。JSON 内有 31 个关键文件的 SHA-256，便于发现漂移。它不是整个仓库的归档。仅检出提交不能重建全部未提交状态。跨平台换行变化也会改变文件摘要。
- 本次保留统计摘要和下列复现步骤。临时目录的完整记录供本机核对，系统可清理临时文件。未把整套原始响应复制进项目。旧评审中的 30 组、543 项及 33 项均属过去的验证，不累计到本次。本次没有跑全仓测试。
- 06 旧裁判存在误判。数值用于定位，禁止直接当作正式成绩。以下脚本只处理已用题库。不要传入交接种子或替换封存数据。

## 1. 回放 28 次

在新的 PowerShell 会话中运行，使用现有项目虚拟环境。若在隔离副本中运行，替换工作路径并指向可用的解释器。先检查 `benchmarks/memory_api/data`。如缺生成题，只在隔离副本的项目目录下用 `.\.venv\Scripts\python.exe -B -m benchmarks.memory_api.corpus` 重建，该命令会写入题库目录。不要在有并行改动的目录覆盖旧题。

```powershell
Set-Location 'F:\Jensen\code\agent-memory\hermetic-dmsa'
$py = (Resolve-Path '.venv/Scripts/python.exe').Path
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$out = Join-Path $env:TEMP ('dmsa-plan-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $out | Out-Null
$env:PLAN_RUN = $out

foreach ($n in 'SCOPE_REVISION','SUPPORT_STATE','RECHECK','EVIDENCE_SETS','SOURCE_SPAN') {
    Set-Item -Path "Env:DMSA_FEATURE_$n" -Value 0
}
function Invoke-DmsaPlanReplay([string]$SuiteName,[string]$ArmName,[string]$SeedName,[string]$FolderName) {
    $env:PYTHONHASHSEED = $SeedName
    $path = Join-Path $out $FolderName
    & $py -B -m benchmarks.memory_api.replay --suite $SuiteName --arm $ArmName --out-dir $path --repeat 1 *> "$path.log"
    if ($LASTEXITCODE -ne 0) {
        Get-Content "$path.log" -Tail 10
        throw "replay failed $FolderName"
    }
    $row = Import-Csv "$path/summary.csv" -Encoding UTF8 | Where-Object metric -eq 'paired_both_correct_rate'
    "$FolderName  $($row.numerator)/$($row.denominator)"
}
foreach ($seed in '0','1','42') {
    foreach ($arm in 'full','core_01_05') {
        Invoke-DmsaPlanReplay dev $arm $seed "$arm-$seed"
    }
}
foreach ($suite in 'dev','confirmation','confirmation-extra') {
    foreach ($arm in 'baseline','only_01','only_05','core_01_05','core_02','core_03','core_04','full') {
        if ($suite -eq 'dev' -and $arm -in 'core_01_05','full') { continue }
        Invoke-DmsaPlanReplay $suite $arm '0' "$suite-$arm"
    }
}
Write-Output $out
```

三套分别有 24、8、2 个问题对，对应 52、18、4 个检索点。开发集核心与全开各多跑两次，所以是 3 × 8 + 2 × 2。先清五个环境开关是为了防止旧的父进程环境影响未显式指定的项目。每组新进程，feature 只测档位 1。不要把三个种子当成独立扩大题量。

## 2. 核对统计

在同一 PowerShell 窗口继续。每次 Search 按原顺序将所有命中的 content 以一个换行连接，保留来源头。字符数为各次连接后 Python 字符串长度之和。对全部检索点字符串的有序列表做 JSON UTF-8 摘要。只测文本变化，ID、分数与时延另查 records.json。修复后出现 inspect 可能是预期改动，应核对具体响应。该检查不替代主方案要求的完整请求清单校验。

```powershell
@'
import csv, hashlib, json, os
from pathlib import Path
d = Path("internal/development/2026-12-14-memory/plan-1215")
meta = json.loads((d/"evidence.json").read_text(encoding="utf8"))
root = Path(os.environ["PLAN_RUN"])
for name, h in meta["hashes"].items():
    if not Path(name).exists() or hashlib.sha256(Path(name).read_bytes()).hexdigest() != h:
        print("version changed", name)
for run in meta["runs"]:
    folder = root/run["folder"]
    records = json.loads((folder/"records.json").read_text(encoding="utf8"))
    texts = ["\n".join(h["content"] for h in row["hits"])
             for row in records if row["op"] == "search"]
    digest = hashlib.sha256(json.dumps(texts,ensure_ascii=False).encode()).hexdigest()
    with (folder/"summary.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = {x["metric"]: x for x in csv.DictReader(f)}
    actual = [int(rows[m][v]) for m in ("paired_both_correct_rate","side_probe_pass_rate")
              for v in ("numerator","denominator")]
    old = [run[k] for k in ("passed","total","judged_points","probes")]
    ok = (actual == old and len(texts)==run["probes"] and digest == run["texts_sha256"]
          and sum(map(len,texts)) == run["chars"]
          and all(r["status_code"]==200 and not r["error"] for r in records))
    print(run["folder"], "match" if ok else "inspect", actual, sum(map(len,texts)))
'@ | & $py -B -X utf8 -
```

## 3. 复现本轮小反例

以下代码只用临时库。最后一个例子从第一步生成的 full-0 记录里抽出单侧检索。需在项目根目录和同一 PowerShell 会话运行。先记录现行为，再把失败样例迁入各自自动测试。内部函数和模式可能随修复变化，后续按同一行为重写断言。

```powershell
@'
import json,re,sqlite3,os
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient
from dmsa.memory import CodingMemory
from dmsa.memory.coding.models import SearchPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup
from dmsa.memory.kernel.recheck_types import RecheckTarget,RecheckBudget,RecheckDecision
from dmsa.memory.kernel.recheck import lookup_once
from dmsa.memory.kernel.support_sets import query_specs
from dmsa.memory.kernel.evidence_text import facet_hits
from dmsa.memory.kernel.support_locate import _anchor
from dmsa.memory.kernel.support_recheck import merge_fact_hits,SearchHit,CORRECTION
from dmsa.memory.kernel.support_verify import verify_index
from dmsa.memory.kernel.support_store import ensure_support_tables
from tests import test_support_proposal as sp
from benchmarks.memory_api.judge import judge_probe
from benchmarks.memory_api.cli_run import _probe_gold
from benchmarks.memory_api.verdicts import CaseVerdict
from benchmarks.memory_api.metrics import compute_metrics
from benchmarks.memory_api.compare import verdicts_from_records
from benchmarks.memory_api.spec import load_cases,load_gold
out={}
for name,msgs,q in [
 ('entity',['Ann lives in Paris.','Anna lives in Berlin.'],'Where does Ann live?'),
 ('reversion',['工作日我喝咖啡。','工作日改喝牛奶。','工作日改喝咖啡。'],'工作日我喝什么？'),
 ('confirm',['华东地区出差住宿标准为450元。','华东地区出差住宿标准可能改为480元。','华东地区出差住宿标准改为480元。'],'华东地区出差住宿标准是多少？'),
 ('lookup',['alpha reference note.','beta reference note.'],'alpha beta')]:
 with TemporaryDirectory() as tmp:
  mem=CodingMemory(Path(tmp)/'db',policy=SearchPolicy(scope_revision=1,support_state=1,source_span=1,recheck=1,evidence_sets=1))
  with TestClient(create_app(mem,'local'),headers={'X-Api-Key':'local'}) as c:
   for i,t in enumerate(msgs):
    assert c.post('/add',json=dict(user_id='u',session_id='s',request_id=str(i),messages=[dict(role='user',content=t)])).status_code==200
   ans=c.post('/search',json=dict(user_id='u',query=q,top_k=5))
   assert ans.status_code==200
   out[name]=dict(messages=msgs,query=q,body=[re.sub(r'^([\[][^\]]*\]\s*)+','',h['content']) for h in ans.json()['data']],claim_rows=[list(r) for r in mem.store.db.execute('select revision,subject,value,modality from scope_claims order by revision')])
   if name=='lookup':
    dec=RecheckDecision('lookup','reference',targets=tuple(RecheckTarget('reference',v,(v,)) for v in ('alpha','beta')),limit=1,budget=RecheckBudget(max_candidates=1))
    r=lookup_once(SqliteRecheckLookup(mem.store,'u'),dec)
    out['lookup_module']={'budget':1,'rows':len(r.rows),'error':r.error}
  mem.close()
out['merge_module']=dict(limit=100,length=sum(len(x.content) for x in merge_fact_hits([SearchHit('a','a'*95,1)],[(CORRECTION,SearchHit('b','b'*45,1))],2,100)))
out['facets']={s:sorted(facet_hits(s,query_specs('住宿上限是多少'))) for s in ('上限待定。','650元','Our traffic is unlimited.','A commonly preferred room.')}
out['anchor']=_anchor('2025年4月北京住宿上限为500元。2026年4月北京住宿上限为650元。','2026年4月北京住宿上限是多少')
with TemporaryDirectory() as tmp:
 m=sp.world(Path(tmp)/'d')
 a=sp.fixed(sp.VALID,0)
 sp.register_proposal_provider(a,model=sp.MODEL,prompt_version=sp.PROMPT)
 task=sp.task_for(m)
 m.delete_scope('u')
 v=sp.replay(m.store,task)
 out['clear']=dict(reason=v['reason'],calls=len(a.calls),records=len(sp.shadow_records(m.store.db,'u')))
 sp.clear_proposal_provider()
 m.close()
with TemporaryDirectory() as tmp:
 m=CodingMemory(Path(tmp)/'d')
 db=m.store.db
 ensure_support_tables(db)
 db.execute("insert into support_current values('u','ghost','supported','[]','supported',1)")
 out['ghost']=verify_index(db,'u')
 m.close()
g=_probe_gold({'gold':{'required':[['500'],['650']], 'view':'current'}})
for name,msg in [('empty',None),('error','HTTP error')]:
 x=judge_probe('t','left','x',[],g,error=msg)
 scores=compute_metrics([CaseVerdict('t','invariance',False,(),(x,))],[])
 out[name]=dict(verdict=x.verdict,coverage=[str(r.numerator)+'/'+str(r.denominator) for r in scores if r.name=='required_evidence_coverage'])
root=Path('benchmarks/memory_api/data')
cases=[c for c in load_cases(root/'cases.jsonl') if c.case_id=='cf-gap-then-support']
gold=load_gold(root/'gold.jsonl')
records=json.loads((Path(os.environ['PLAN_RUN'])/'full-0/records.json').read_text(encoding='utf8'))
rows=[r for r in records if r['case_id']==cases[0].case_id and r['side']=='right' and r['op']=='search']
out['missing_side']=dict(records=len(rows),passed=verdicts_from_records(cases,gold,rows)[0].passed)
print(json.dumps(out,ensure_ascii=False))
'@ | & $py -B -X utf8 -
```

## 4. 输出怎么读

| JSON 字段 | 证据层级 | 哪些结论可以得出 |
|---|---|---|
| entity、reversion、confirm | 本地双接口，附表内诊断 | 对象混淆、恢复时的错误排序、正式确认未写入对应状态。confirm 的正文已有正式句，错误在状态记录 |
| lookup、lookup_module、merge_module | 双接口建立数据，模块直接测预算 | 多目标合计候选和合并字符可能越界。需再补端到端预算断言 |
| facets、anchor | 模块 | 词命中或定位错误。不能单凭这个证明最终列表每次都会错 |
| clear、ghost | 模拟适配器与隔离库注入 | 默认关闭时没有真实发送。本次专测显式注册后旧任务和运维验证器 |
| empty、error、missing_side | 评分与离线重算 | 空和错误虽有不同 verdict，却都得满覆盖。只留右侧一条记录也被判通过 |

A1/A2、B1、C1、D1、E1/E2、F1/F2 都有本轮验证。主计划 C2 的三位置例沿用[上次详细复现](../review-1215/README.md)，单独保留来源。若计分规则、数据或产品有变化，生成新版本的报告并对照，保留这份历史快照。
