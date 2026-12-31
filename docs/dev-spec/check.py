"""Validate the design artifacts, not a running implementation."""
from pathlib import Path
import json,re,subprocess,sys,tempfile,shutil
from jsonschema import Draft202012Validator
root=Path(__file__).resolve().parent
c=root/'contracts'
def load(n):return json.loads((c/n).read_text())
cmd=load('commands.json')
schema=load('request.schema.json')
cases=load('journey.json')
Draft202012Validator.check_schema(schema)
v=Draft202012Validator(schema)
assert {i['properties']['action']['const'] for i in schema['oneOf']}==set(cmd)
for row in cases:v.validate(row['request'])
for bad in [dict(action='unknown',payload={}),dict(action='project.get',payload={'user_id':'other'}),dict(action='accept.close',payload={'req_id':'Q','snapshot_id':'V'}),dict(action='scope.get',payload={'run_id':'R','generation':0}),dict(action='commit.record',payload={'run_id':'R','generation':1,'sha':'bad','change_id':'bad','files':[]})]:
    assert not v.is_valid(bad)
with tempfile.TemporaryDirectory() as tmp:
    for name in ['build.py','scenarios.py']:
        script=shutil.copy(c/name,tmp)
        subprocess.run([sys.executable,script],check=True)
    for f in c.glob('*.json'):assert f.read_bytes()==(Path(tmp)/f.name).read_bytes()
prd=next(root.parent.glob('企业级*PRD.md'))
docs=[prd,*sorted(root.glob('*.md'))]
assert len(docs)==11
for p in docs:
    s=p.read_text()
    for link in re.findall(r'\]\(([^)]+)\)',s):
        if not link.startswith('https://'):assert (p.parent/link).is_file(),link
    for block in re.findall(r'~~~json\n(.*?)\n~~~',s,re.S):json.loads(block)
assert re.findall(r'^\| (A\d+) ',prd.read_text(),re.M)==['A%02d'%i for i in range(1,16)]
assert len(re.findall(r'^\| D0\d ',(root/'10-delivery.md').read_text(),re.M))==7
for n in ('requirement-flow','ai-collaboration'):
    path=root.parent/'docs-assets'/n
    assert path.with_suffix('.png').read_bytes().startswith(b'\x89PNG')
    els=json.loads(path.with_suffix('.excalidraw').read_text())['elements']
    assert {'我（用户）','我的 AI','平台','Gerrit','代码评审人'}<={e.get('text') for e in els}
print(f'{len(cmd)} commands, {len(cases)} valid requests, 5 invalid requests rejected, 15 acceptance cases, 7 milestones, links and sources OK')
