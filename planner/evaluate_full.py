"""P01 independent full-field replication. Each measurement gets a fresh process."""
import ast, dataclasses, gc, hashlib, itertools, json, statistics, subprocess, sys
import platform, time, types, traceback
from pathlib import Path
import numpy as np
from PIL import Image
import psutil

ROOT=Path(__file__).resolve().parent
PINS={'base.py':'ca07d50c0f85639a2dccabc35fac8acb049ad49abb78080924795953ac6cbe37',
      'candidate.py':'f0625228f1e13b99434f5bf35d72f353d4be3f2a60d6f83ad1188719a649ae63',
      'sources.json':'b926af54032899dc8c4fea6a324ee31fc951339f489a70b1cf83e6108c2648d6'}

def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def check(ok,reason,error=ValueError):
    if not ok:
        raise error(reason)

def pinned():
    for path,h in PINS.items():
        check(sha((ROOT/path).read_bytes())==h,'checksum '+path)
    return json.loads((ROOT/'sources.json').read_text(encoding='utf-8-sig'))

def module(name, extra=()):
    path = ROOT / (name+'.py')
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    keep = []
    inside = False
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            libs = [node.module] if isinstance(node, ast.ImportFrom) else [n.name for n in node.names]
            if all(lib and lib.split('.')[0] in sys.stdlib_module_names | {'numpy'} for lib in libs):
                keep.append(node)
        if isinstance(node, ast.ClassDef) and node.name in {'ChunkId','PatchSpec','NativePlan'}:
            keep.append(node)
        if isinstance(node, ast.FunctionDef):
            if node.name == '_validate_zyx_shape':
                inside = True
            if node.name == 'create_importance_map':
                inside = False
            if inside or node.name in extra:
                keep.append(node)
        if isinstance(node, ast.Assign):
            try:
                ast.literal_eval(node.value)
            except (TypeError, ValueError):
                continue
            keep.append(node)
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    exec(compile(ast.Module(keep, type_ignores=[]), str(path), 'exec'), vars(mod))
    return mod.build_native_plan, {f.name for f in tree.body if isinstance(f, ast.FunctionDef)}


def signature(p):
    # Ordered global patches, sorted sets and key-value pairs. Never sort patches.
    h=hashlib.sha256()
    def emit(obj):
        h.update(repr(obj).encode('utf-8')+b'\n')
    def key(c):
        return c.z,c.y,c.x
    fields=dict(volume_path=str,array_shape_zyx=tuple,chunk_shape_zyx=tuple,
                occupied_chunks=frozenset,expanded_chunks=frozenset,target_chunks=frozenset,
                patches=tuple,contribution_counts=dict,patch_size_zyx=tuple,stride_zyx=tuple)
    check(list(fields)==[f.name for f in dataclasses.fields(p)],'schema',AssertionError)
    for name,tp in fields.items():
        v=getattr(p,name)
        check(type(v) is tp,name,AssertionError)
        emit((name,len(v)))
        if name=='patches':
            rows=((c.z0,c.y0,c.x0) for c in v)
        elif tp is frozenset:
            rows=sorted(map(key,v))
        elif tp is dict:
            rows=sorted((*key(k),n) for k,n in v.items())
        else:
            emit(v)
            continue
        for row in rows:
            check(all(type(i) is int for i in row),name,AssertionError)
            emit(row)
    return h.hexdigest()

def controls():
    a,b=[module(n)[0] for n in ('base','candidate')]
    n=2**22
    x=np.array([0,1,n-1,2],dtype='f4')
    k=dict(volume_path='stress',array_shape_zyx=(n,)*3,chunk_shape_zyx=(1,)*3,
           x=x,y=x,z=x,valid=np.array([True,True,True,False]),
           patch_size_zyx=(2,)*3,overlap=.5,chunk_halo=0,write_region='expanded',max_target_chunks=None)
    out={}
    for s in (2**20,2**21,2**22):
        q=dict(k,array_shape_zyx=(s,)*3)
        pa,pb=a(**q),b(**q)
        check(len(pa.occupied_chunks)==(3 if s==n else 2),'overflow baseline')
        check(signature(pa)==signature(pb),'overflow '+str(s),AssertionError)
        out[str(s**3)]=signature(pa)
    # A same-shape but wrong mask must change the plan. Wrong dimensions must fail.
    bad=dict(k,valid=~k['valid'])
    ha,hb=[signature(f(**bad)) for f in (a,b)]
    check(ha!=out[str(n**3)],'insensitive mask')
    check(ha==hb,'changed valid handling',AssertionError)
    out['wrong_mask']=ha
    for name,mask in [('malformed',np.ones(3,bool)),('empty',np.zeros(4,bool))]:
        errors=[]
        for f in (a,b):
            try:
                f(**dict(k,valid=mask))
            except Exception as e:
                errors.append((type(e).__name__,str(e)))
            else:
                errors.append(None)
        check(errors[0] and errors[0]==errors[1],name,AssertionError)
        out[name]=errors[0][0]
    return out

def measure(s,version):
    f=module(version)[0]
    root=ROOT/'data'/s['field']
    for path,h in s['hashes'].items():
        check(sha((root/path).read_bytes())==h,'input '+path)
    xyz=np.stack([np.asarray(Image.open(root/f'{a}.tif'),dtype='f4') for a in 'xyz'],axis=-1)
    # vc_reader/include/vc_reader/tifxyz.hpp vertexValid, mask=False, L0.
    valid=np.isfinite(xyz).all(-1)&(xyz>=0).all(-1)
    inside=valid&(xyz<np.asarray(s['shape'][::-1])).all(-1)
    oob=int(valid.sum()-inside.sum())
    check(oob==(682 if '1667' in s['field'] else 0),'unexpected out of volume count')
    report=dict(shape=list(xyz.shape[:2]),valid=int(valid.sum()),inside=int(inside.sum()),oob=oob,
                support_sha=sha(inside.tobytes()),valid_sha=sha(valid.tobytes()))
    xyz[~valid]=-1
    xyz.flags.writeable=valid.flags.writeable=False
    kwargs=dict(volume_path=s['url'],array_shape_zyx=tuple(s['shape']),chunk_shape_zyx=tuple(s['chunk']),
                x=xyz[...,0],y=xyz[...,1],z=xyz[...,2],valid=valid,
                patch_size_zyx=(256,)*3,overlap=.5,chunk_halo=1,write_region='expanded',max_target_chunks=None)
    process=psutil.Process()
    gc.collect()
    before=process.memory_info()
    t=time.perf_counter_ns()
    p=f(**kwargs)
    seconds=(time.perf_counter_ns()-t)/1e9
    peak=process.memory_info().peak_wset
    edge=sum(c.z==(s['shape'][0]-1)//s['chunk'][0] for c in p.occupied_chunks)
    non8=sum(n!=8 for n in p.contribution_counts.values())
    if '1667' in s['field']:
        check(edge>0 and non8>0,'1667 boundary not covered')
    check(p.expanded_chunks==p.target_chunks==p.contribution_counts.keys(),'coverage',AssertionError)
    report.update(plan_sha=signature(p),occupied=len(p.occupied_chunks),expanded=len(p.expanded_chunks),
                  targets=len(p.target_chunks),patches=len(p.patches),last_z_occupied=edge,
                  contributions=sum(p.contribution_counts.values()),counts_other_than_eight=non8)
    return dict(version=version,seconds=seconds,pre_rss=before.rss,pre_peak=before.peak_wset,
                peak_wset=peak,exact=report)

def experiment(result,start):
    sources=pinned()
    result['controls']=controls()
    result['fields']=[]
    speeds=[]
    memory=[]
    for j,s in enumerate(sources):
        trials=[]
        row=dict(field=s['field'],mesh=s['mesh'],volume=s['url'],shape=s['shape'],chunks=s['chunk'],trials=trials)
        result['fields'].append(row)
        for rep in range(2):
            order=['base','candidate']
            if (j+rep)%2:
                order.reverse()
            for v in order:
                remaining=600-(time.monotonic()-start)
                check(remaining>0,'STOP 600s')
                proc=subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),str(j),v],
                     cwd=ROOT,timeout=remaining,capture_output=True,encoding='utf8')
                check(proc.returncode==0,proc.stderr[-2000:],AssertionError if proc.returncode==8 else ValueError)
                trial=json.loads(proc.stdout)
                trials.append(trial)
                check(trial['exact']==trials[0]['exact'],'different inputs or plans '+s['field'],AssertionError)
                print(s['field'],v,trial['seconds'],flush=True)
        def aggregate(key,func):
            return [func(t[key] for t in trials if t['version']==name) for name in ('base','candidate')]
        base,candidate=aggregate('seconds',statistics.median)
        x,y=aggregate('peak_wset',max)
        row.update(speedup=base/candidate,peak_ratio=y/x)
        speeds.append(base/candidate)
        memory.append(y<=max(x*1.50,x+1024**2))
    pinned()
    check(time.monotonic()-start<=600,'STOP 600s')
    gm=statistics.geometric_mean(speeds)
    passed=min(speeds)>=1.10 and gm>=1.50
    result.update(geomean_speedup=gm,speed_gate=passed,memory_gate=all(memory),
                  verdict='KEEP' if passed and all(memory) else 'REVERT')

if __name__=='__main__':
    if len(sys.argv)==3:
        try:
            print(json.dumps(measure(pinned()[int(sys.argv[1])],sys.argv[2])))
        except AssertionError:
            traceback.print_exc()
            sys.exit(8)
    else:
        start=time.monotonic()
        result=dict(verdict='ABSTAIN',python=sys.version,platform=platform.platform(),numpy=np.__version__,
                    hashes={**PINS,'evaluate_full.py':sha(Path(__file__).read_bytes())})
        with (ROOT/'result_full.json').open('x',encoding='utf8') as fp:
            try:
                experiment(result,start)
            except subprocess.TimeoutExpired:
                result['failure']='STOP 600s'
            except Exception as e:
                if isinstance(e,AssertionError):
                    result['verdict']='REVERT'
                result['failure']=traceback.format_exc()
            result['wall_seconds']=time.monotonic()-start
            json.dump(result,fp,indent=2)
        print(result['verdict'],ROOT/'result_full.json')
        sys.exit({'KEEP':0,'REVERT':1,'ABSTAIN':2}[result['verdict']])

