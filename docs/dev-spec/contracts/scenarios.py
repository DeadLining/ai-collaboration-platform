"""Rebuild example requests. Values are fixture aliases, not credentials."""
import json
from pathlib import Path
rows=[]
def step(action,expect,version=None,**payload):
    req={'action':action,'payload':payload}
    if version:req['expected_version']=version
    rows.append(dict(request=req,expect=expect))
sha='1'*40
base='0'*40
cid='I'+'a'*40
scope=dict(files=['web/export.ts'],modules=['export'],interfaces=['reports/export'],behaviors=['export-retry'],exclusive=[])
spec=dict(title='导出进度',goal='显示进度且可重试',excluded='不改服务端',priority='P2',criteria=[dict(key='C1',expected='重试不重复创建任务',method='断网后重试')])
step('run.start','run_id=R',binding_id='B',session='s1',intent_key='i1',intent='支持导出进度',mode='work',client='cli')
step('context.get','展示相关工作',run_id='R',scope=scope)
step('req.draft','req_id=Q',**spec)
step('task.propose','task_id=T',req_id='Q',binding_id='B',kind='code',title='前端重试',deliverable='重试按钮',required=True,item_keys=['C1'],dependencies=[])
step('req.publish','网页确认 rev=1',1,req_id='Q',base_rev=0,spec=spec,task_ids=['T'])
step('task.claim','领取成功',1,task_id='T')
step('run.bind','绑定成功',1,run_id='R',task_id='T')
step('context.get','snapshot_id=S',run_id='R',scope=scope)
step('scope.check','ALLOW generation=1',run_id='R',snapshot_id='S',scope=scope,base_sha=base,head_sha=base,dirty=[])
step('scope.get','valid=true',run_id='R',generation=1,path='web/export.ts')
step('progress.report','outside_scope=[]',run_id='R',generation=1,seq=1,files=[dict(path='web/export.ts',added=8,removed=1)],done='实现',remaining='送审',risks='无')
step('context.get','snapshot_id=S2',run_id='R',scope=scope)
step('scope.check','ALLOW generation=2',run_id='R',snapshot_id='S2',scope=scope,base_sha=base,head_sha=base,dirty=[],generation=1)
step('commit.record','commit_id=K',run_id='R',generation=2,sha=sha,change_id=cid,files=scope['files'])
step('evidence.add','evidence_id=E',run_id='R',task_id='T',check_id='retry',sha=sha,clean=True,result='pass',method='test_retry',summary='通过')
step('sync.request','模拟 Gerrit NEW，用户已授权送审',binding_id='B',change_id=cid)
step('run.end','释放租约，保持 REVIEW',2,run_id='R',outcome='submitted',done='送审',remaining='等待评审',risks='无',next='验收',commits=['K'])
step('accept.get','批准未合入时有 blockers',req_id='Q')
step('sync.request','模拟 Gerrit MERGED，等待同步完成',binding_id='B',change_id=cid)
step('accept.get','snapshot_id=V',req_id='Q')
step('accept.vote','网页确认 C1',1,snapshot_id='V',item_key='C1',outcome='pass',notes='断网重试验证通过',evidence_ids=['E'],task_ids=['T'])
step('accept.close','DONE',5,req_id='Q',snapshot_id='V')
Path(__file__).with_name('journey.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
