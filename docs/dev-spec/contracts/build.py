"""Generate the v1 request schema and command registry using the standard library."""
import json
from pathlib import Path
out=Path(__file__).parent
def obj(fields):
    props={}; req=[]
    for pair in fields.split():
        key,_,kind=pair.partition(':')
        if not key.endswith('?'): req.append(key)
        props[key.rstrip('?')]=types[kind or 's']
    return dict(type='object',properties=props,required=req,additionalProperties=False)
def arr(item):return dict(type='array',items=item,maxItems=500,uniqueItems=True)
s=dict(type='string',minLength=1,maxLength=4000)
types={'s':s,'list':arr(s),'n':dict(type='integer',minimum=1),'b':dict(type='boolean'),'sha':dict(type='string',pattern='^[0-9a-f]{40}([0-9a-f]{24})?$'),'cid':dict(type='string',pattern='^I[0-9a-fA-F]{40}$'),'obj':dict(type='object'),'title':dict(type='string',minLength=1,maxLength=120)}
for key,vals in dict(mode='read work',end='submitted handoff research canceled failed',kind='code research',priority='P0 P1 P2 P3',verdict='pass fail',result='pass fail skipped',choice='approve reject',relation='required reference remove',idea='link park restore unlink',transition='pause resume cancel reopen',knowledge='rule decision interface note',op='publish retire',rule='normal mandatory').items():
    types[key]={'enum':vals.split()}
types.update(scope=obj('files:list modules:list interfaces:list behaviors:list exclusive:list'),criteria=arr(obj('key expected method')))
types['count']=dict(type='integer',minimum=0)
types['stats']=arr(obj('path added:count removed:count'))
types['spec']=obj('title:title goal excluded priority:priority criteria:criteria')
cmds={};variants=[]
def add(name,access,mode,fields,returns):
    body=obj(fields)
    cas=mode not in ('r','w')
    cmds[name]=dict(access=access,mutates=mode!='r',cas=mode if cas else None,payload=body,returns=returns.split())
    env=obj('action payload:obj'+(' expected_version:n' if cas else ''))
    env['properties'].update(action={'const':name},payload=body)
    variants.append(env)
for row in '''project.get read r||project bindings grants sync
project.configure configure project|bindings:obj rules?:obj enabled:b|project
member.set configure project|user_id grants:list|permission_epoch
device.issue human w|label expires_at actions:list|device_id token
device.revoke human w|device_id|revoked_at
list read r|resource filter?:obj cursor? limit?:n|items next_cursor
get read r|resource id|item
search read r|query binding_id? cursor?|items next_cursor
inbox.read human w|event_id|read_at
idea.create execute w|title:title body?|idea_id state
idea.decide owner idea|idea_id operation:idea req_id? reason|state
req.draft execute w|title:title req_id? draft_version?:n base_rev?:count goal? excluded? priority?:priority criteria?:criteria|req_id draft
req.publish owner req|req_id base_rev:count spec:spec task_ids:list|rev status
req.transition owner req|req_id operation:transition reason task_ids?:list|status cycle
task.propose execute w|req_id binding_id kind:kind title:title deliverable required:b item_keys:list dependencies:list|task_id
task.claim execute task|task_id|assignee_id epoch
task.transfer human task|task_id user_id reason|assignee_id epoch
task.rework execute task|task_id reason|state
task.confirm owner task|task_id reason|state
run.start execute w|binding_id session intent_key intent mode:mode client task_id? resume_from?|run_id candidates active sync
run.bind execute run|run_id task_id|task_id epoch
run.get read r|run_id|run lease summary
run.heartbeat execute w|run_id generation:count|expires_at
run.end execute run|run_id outcome:end done remaining risks next commits:list|state released
context.get read r|run_id scope:scope cursor?|snapshot_id rev rule_version rules conflicts dependencies candidates sync required_complete next_cursor
scope.check execute w|run_id snapshot_id scope:scope base_sha:sha head_sha:sha dirty:list generation?:n decision_id?|decision decision_id reasons warnings lease links
scope.get execute r|run_id generation:n path?|valid expires_at scope
scope.decide human decision|decision_id choice:choice note|status expires_at
scope.exception human decision|decision_id reason scope:scope expires_at|status
progress.report execute w|run_id generation:n seq:n files:stats done remaining risks|seq outside_scope
commit.record execute w|run_id generation:n sha:sha change_id:cid files:list supersedes?|commit_id match
evidence.add execute w|run_id task_id check_id sha:sha clean:b result:result method summary|evidence_id applicable
change.get read r|change_pk|change patches links
change.link owner task|change_pk task_id relation:relation reason|links blockers
diff.get read r|change_pk ps:n base_ps?:n path|kind lines truncated
sync.request execute w|binding_id change_id?:cid since?|job_id health
knowledge.get read r|id rev?:n|item
knowledge.propose execute w|kind:knowledge title:title body source scope:scope binding_id? key? value?:obj level?:rule|id state
knowledge.decide configure knowledge|id operation:op reason|state rule_version
accept.get read r|req_id|snapshot items blockers
accept.vote owner snapshot|snapshot_id item_key outcome:verdict notes evidence_ids:list task_ids:list|outcome rework_ids
accept.close owner req|req_id snapshot_id|status closed_at'''.splitlines():
    head,fields,ret=row.split('|')
    add(*head.split(),fields,ret)
def write(name,data): (out/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
write('commands.json',cmds)
write('request.schema.json',{'$schema':'https://json-schema.org/draft/2020-12/schema','title':'Collaboration command v1','oneOf':variants})
