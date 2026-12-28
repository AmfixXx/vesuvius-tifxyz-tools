"""P01: exact native-plan equivalence and paired CPU timing. No model or CT I/O."""
import ast, dataclasses, gc, hashlib, itertools, json, math, platform, statistics
import subprocess, sys, time, traceback, tracemalloc, types
from pathlib import Path
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
BASE = 'ca07d50c0f85639a2dccabc35fac8acb049ad49abb78080924795953ac6cbe37'
SOURCES = 'b926af54032899dc8c4fea6a324ee31fc951339f489a70b1cf83e6108c2648d6'
def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def check(ok, reason, error=ValueError):
    if not ok:
        raise error(reason)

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

def canonical(obj):
    if dataclasses.is_dataclass(obj):
        return (type(obj).__name__,tuple((f.name,canonical(getattr(obj,f.name))) for f in dataclasses.fields(obj)))
    if type(obj) is tuple:
        return ('tuple', tuple(map(canonical,obj)))
    if type(obj) is frozenset:
        return ('frozenset',tuple(sorted(map(canonical,obj))))
    if type(obj) is dict:
        return ('dict',tuple(sorted((canonical(k),canonical(v)) for k,v in obj.items())))
    if type(obj) in (str,int):
        return (type(obj).__name__,obj)
    raise AssertionError('unexpected field type '+str(type(obj)))

def same(a,b):
    ca,cb = canonical(a),canonical(b)
    if ca != cb:
        raise AssertionError('different plan fields '+str([u[0] for u,v in itertools.zip_longest(ca[1],cb[1],fillvalue=('?',)) if u!=v]))
    return sha(repr(ca).encode())

def lock(k):
    for key in ('x','y','z','valid'):
        k[key].flags.writeable=False
    return k

def edge_cases(a,b):
    # Independent exhaustive enumeration of global starts and half-open box hits.
    xyz=np.array([[0,0,0],[6.9,8,2],[6.9,8,2],[12,16,18],[-.1,2,1],
                  [13,17,19],[7.2,0,1],[9,9,13],[np.nan,1,1]],dtype='f4')
    k=lock(dict(volume_path='edge',x=xyz[:,0],y=xyz[:,1],z=xyz[:,2],
                valid=np.array([True]*7+[False,False]),array_shape_zyx=(19,17,13),
                chunk_shape_zyx=(5,6,7),chunk_halo=1,write_region='expanded',
                patch_size_zyx=(8,9,7),overlap=.5,max_target_chunks=None))
    n=0
    for patch,overlap,(halo,region,cap) in itertools.product(
            [(8,9,7),(27,20,17),(5,4,6)], [0,.5,.68],
            [(0,'occupied',None),(1,'expanded',None),(2,'occupied',2),(1,'expanded',3)]):
        p=dict(k,patch_size_zyx=patch,overlap=overlap,chunk_halo=halo,write_region=region,max_target_chunks=cap)
        pa,pb=a(**p),b(**p)
        same(pa,pb)
        dims=k['array_shape_zyx']
        chunks=k['chunk_shape_zyx']
        axes=[]
        for d,l in zip(dims,patch):
            last=max(0,d-l)
            axes.append(sorted(set(range(0,last+1,max(1,round(l*(1-overlap)))))|{last}))
        starts=list(itertools.product(*axes))
        count={}
        needed=set()
        for c in pa.target_chunks:
            lo=tuple(i*j for i,j in zip(dataclasses.astuple(c),chunks))
            hits=[s for s in starts if all(s[i]<min(dims[i],lo[i]+chunks[i]) and s[i]+patch[i]>lo[i] for i in range(3))]
            count[c]=len(hits)
            needed.update(hits)
        check(count==pa.contribution_counts and sorted(needed)==[dataclasses.astuple(x) for x in pa.patches],
              'baseline vs exhaustive enumeration')
        n+=1
    errors=[dict(valid=np.zeros_like(k['valid'])),dict(x=np.full_like(k['x'],99)),
            dict(overlap=1),dict(overlap=-.1),dict(chunk_halo=-1),dict(max_target_chunks=0),
            dict(write_region='bad'),dict(patch_size_zyx=(2,0,2)),dict(array_shape_zyx=(2,3)),
            dict(chunk_shape_zyx=(0,1,1))]
    def outcome(f,kw):
        try:
            f(**kw)
        except Exception as e:
            return type(e).__name__,str(e)
        return 'accepted',''
    for e in errors:
        q=lock(dict(k,**e))
        expected=outcome(a,q)
        check(expected[0]=='ValueError','invalid edge control')
        check(expected==outcome(b,q),'different failure '+str(expected),AssertionError)
    return dict(exhaustive=n,errors=len(errors))

def field(s):
    root=ROOT/'data'/s['field']
    for f,h in s['hashes'].items():
        check(sha((root/f).read_bytes())==h,'source hash '+f)
    xyz=np.stack([np.asarray(Image.open(root/(c+'.tif'))) for c in 'xyz'],axis=-1)
    valid=np.isfinite(xyz).all(-1)&(xyz>=0).all(-1)
    inside=valid & (xyz<np.asarray(s['shape'][::-1])).all(-1)
    # Highest support on a fixed 160-grid including final border, then top-left.
    def offsets(d):
        return sorted(set(range(0,d-159,160))|{d-160})
    check(min(valid.shape)>=160,'small input')
    score,r,c=min((-int(inside[r:r+160,c:c+160].sum()),r,c)
                  for r in offsets(len(valid)) for c in offsets(valid.shape[1]))
    check(-score>=12800,'insufficient support')
    sl=np.s_[r:r+160,c:c+160]
    v=valid[sl].copy()
    x,y,z=(xyz[sl][...,i].copy() for i in range(3))
    return (dict(field=s['field'],mesh=s['mesh'],rc=[r,c],inside=-score,
                 full_oob=int((valid&~inside).sum()),mask_sha=sha(inside[sl].tobytes())),
            lock(dict(volume_path=s['url'],array_shape_zyx=tuple(s['shape']),chunk_shape_zyx=(128,)*3,
                      x=x,y=y,z=z,valid=v,patch_size_zyx=(256,)*3,overlap=.5,chunk_halo=1,
                      write_region='expanded',max_target_chunks=None)))

def benchmark(a,b,s,j):
    info,k=field(s)
    pa,pb=a(**k),b(**k)
    digest=same(pa,pb)
    info.update(plan_sha=digest,occupied=len(pa.occupied_chunks),targets=len(pa.target_chunks),
                patches=len(pa.patches),contributions=sum(pa.contribution_counts.values()))
    rng=np.random.default_rng(20261228+j)
    idx=rng.permutation(k['x'].size)
    def shuffled(x):
        return x.ravel()[idx].reshape(x.shape)
    perm={key:shuffled(k[key]) for key in ('x','y','z','valid')}
    sparse=k['valid'].copy()
    sparse[1:,:]=False
    sparse[:,1:]=False
    sparse.flat[np.flatnonzero(k['valid'])[0]]=True
    controls={}
    for name,change in [('shift',dict(x=k['x']+256)),('shuffle_x',dict(x=perm['x'])),
                        ('degrade_mask',dict(valid=sparse)),('joint_permutation',perm)]:
        q=lock(dict(k,**change))
        qa,qb=a(**q),b(**q)
        h=same(qa,qb)
        check((h==digest)==(name=='joint_permutation'),'control uninformative '+name)
        controls[name]=h
    info['controls']=controls
    # Mutations must affect the comparison, including patch order and counts.
    bad=dict(pa.contribution_counts)
    bad[next(iter(bad))]+=1
    for changes in [dict(patches=pa.patches[::-1]),dict(contribution_counts=bad),dict(target_chunks=frozenset())]:
        check(canonical(pa)!=canonical(dataclasses.replace(pa,**changes)),'insensitive comparison')
    times=[[],[]]
    for rep in range(3):
        for i in ((0,1) if (rep+j)%2==0 else (1,0)):
            gc.collect()
            f=(a,b)[i]
            t=time.perf_counter_ns()
            out=f(**k)
            times[i].append((time.perf_counter_ns()-t)/1e6)
            same(pa,out)
            del out
    peaks=[]
    for f in (a,b):
        gc.collect()
        tracemalloc.start()
        out=f(**k)
        peaks.append(tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
        same(pa,out)
        del out
    info.update(base_ms=times[0],candidate_ms=times[1],tracemalloc_peak_bytes=peaks,
                speedup=statistics.median(times[0])/statistics.median(times[1]))
    return info

def hashes():
    return {f:sha((ROOT/f).read_bytes()) for f in ('base.py','candidate.py','sources.json','evaluate.py')}

def experiment(report):
    h=report['hashes']=hashes()
    check(h['base.py']==BASE and h['sources.json']==SOURCES,'pinned hash mismatch')
    sources=json.loads((ROOT/'sources.json').read_text(encoding='utf-8-sig'))
    check(len(sources)==3 and all(s['chunk']==[128]*3 for s in sources),'unexpected source list')
    a,old=module('base')
    names={f.name for f in ast.parse((ROOT/'candidate.py').read_text(encoding='utf-8-sig')).body if isinstance(f,ast.FunctionDef)}
    b,_=module('candidate',names-old)
    report['edge']=edge_cases(a,b)
    cases=report['fields']=[]
    for j,s in enumerate(sources):
        cases.append(benchmark(a,b,s,j))
    check(hashes()==h,'code changed')
    ratios=[c['speedup'] for c in cases]
    report['geomean_speedup']=statistics.geometric_mean(ratios)
    fast=min(ratios)>=1.10 and report['geomean_speedup']>=1.50
    memory=all(y<=max(1.50*x,x+1024*1024) for x,y in (c['tracemalloc_peak_bytes'] for c in cases))
    report.update(speed_gate=fast,memory_gate=memory,verdict='KEEP' if fast and memory else 'REVERT')

if __name__=='__main__':
    if sys.argv[1:]==['--worker']:
        result=dict(verdict='ABSTAIN',python=sys.version,numpy=np.__version__,platform=platform.platform())
        try:
            experiment(result)
        except Exception as exc:
            result['failure']=traceback.format_exc()
            if isinstance(exc,AssertionError):
                result['verdict']='REVERT'
        print(json.dumps(result,ensure_ascii=True))
    else:
        started=time.monotonic()
        result=dict(verdict='ABSTAIN')
        try:
            worker=subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),'--worker'],
                                  cwd=ROOT,timeout=600,capture_output=True,encoding='utf8')
            check(worker.returncode==0,worker.stderr[-2000:])
            result=json.loads(worker.stdout)
            result['stderr']=worker.stderr[-2000:]
        except subprocess.TimeoutExpired:
            result['failure']='STOP 600s'
        except Exception:
            result['failure']=traceback.format_exc()
        result['wall_seconds']=time.monotonic()-started
        with (ROOT/'result.json').open('x',encoding='utf8') as fp:
            json.dump(result,fp,indent=2)
        print(result['verdict'],ROOT/'result.json')
        sys.exit({'KEEP':0,'REVERT':1,'ABSTAIN':2}[result['verdict']])

