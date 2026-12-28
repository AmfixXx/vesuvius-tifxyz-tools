"""Verify local multi-tile VC3D renders against fresh, independently decoded arrays.

Use Python 3.12 on Windows with NumPy, Zarr and psutil. Prepare the three
fixtures in a fresh directory first. Set VC_RENDER_EXE to the absolute path
of the pinned Windows renderer, then run python -B verify.py.

The test deliberately truncates or withholds files in its own new output
directory. Keep the evaluation directory local. Logs, receipts and Zarr
metadata contain local paths. Inspect the result in evaluation/result.json.
"""
import hashlib, json, os, re, shutil, subprocess, sys, time, traceback
from pathlib import Path
import numpy as np
import psutil
import zarr

ROOT=Path(__file__).resolve().parent
EXE=Path(os.environ.get("VC_RENDER_EXE",""))
PIN='2ae178874a0a99b7bf92c6d3b8caa741448e53dceb6dfc032f68f431bfb94ce6'
WRAPPER=ROOT/'safe_render.py'
RUN=ROOT/'evaluation'
BEGIN=time.monotonic()

def check(ok,why,error=ValueError):
    if not ok:
        raise error(why)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def files(path):
    return {p.relative_to(path).as_posix():sha(p.read_bytes()) for p in sorted(path.rglob('*')) if p.is_file()}

def guard():
    check(shutil.disk_usage(ROOT).free>=2**30,'need at least 1 GiB free on the test volume')
    remaining=480-(time.monotonic()-BEGIN)
    if remaining<=0:
        raise TimeoutError('STOP 480s')
    return remaining

def chunks(path):
    return {k:v for k,v in files(path/'0').items() if re.fullmatch(r'\d+[./]\d+[./]\d+',k)}

def metadata(path):
    return [json.loads((path/f).read_bytes()) for f in ('.zattrs','0/.zarray')]

def pixels(path):
    return np.asarray(zarr.open_array(str(path/'0'),mode='r')[:])

def zarr_files(path):
    return {k:v for k,v in files(path).items() if k.startswith('0/') or k in {'.zattrs','.zgroup'}}

def snapshot(path):
    return zarr_files(path),{k:(path/'0'/k).stat().st_mtime_ns for k in chunks(path)}

def verify(path,reference,problem=AssertionError):
    arr,meta,support=reference
    actual=pixels(path)
    check(actual.dtype==arr.dtype and actual.shape==arr.shape, 'shape/dtype',problem)
    check(set(chunks(path))==support,'different physical support',problem)
    check(metadata(path)==meta,'changed Zarr metadata',problem)
    check(np.array_equal(arr,actual),'pixel mismatch '+str(np.count_nonzero(arr!=actual)),problem)

def reference(path,step):
    a=pixels(path)
    m=metadata(path)
    mask=set(chunks(path))
    check(a.ndim==3 and a.shape[0]==3 and m[0]['slice_step']==step,'native output format')
    check(mask and np.ptp(a)>0,'blank native output')
    check(a.shape==(3,240,240) and m[1]['chunks']==[3,128,128] and
          mask=={f'0/{r}/{c}' for r in range(2) for c in range(2)},'need all four physical tiles')
    physical(m,step,ValueError)
    return a,m,mask

def corrupt(path,chunk):
    # Always damage a file in our own output tree. No writes to any inputs.
    p=path/'0'/chunk
    check(p.resolve().is_relative_to(RUN.resolve()) and not p.is_symlink() and p.stat().st_nlink==1,
          'unsafe damage path')
    check(p.stat().st_size>8,'short source chunk')
    p.write_bytes(p.read_bytes()[:4])
    return sha(p.read_bytes())

def backed_up(path,previous):
    # Only the wrapper has access to outputs under this comparison directory.
    for marker in path.parent.rglob('.zattrs'):
        directory=marker.parent
        if directory==path or path in directory.parents or directory.is_symlink():
            continue
        if (directory/'0/.zarray').is_file():
            if zarr_files(directory)==previous:
                return directory.relative_to(RUN).as_posix()
    raise AssertionError('original files not preserved')

def invoke(fixture,out,step,log,resume=False,action=None):
    args=['-v',str(fixture/'volume.zarr'),'-s',str(fixture/'mesh.tifxyz'),'--scale','2',
          '--voxel-size','8.64','--voxel-unit','micrometer',
          '-g','0','--cache-gb','0','-n','3','--slice-step',str(step),'--pyramid','0',
          '--zarr-output',str(out)]
    cmd=([sys.executable,'-B','-X','utf8',str(WRAPPER),str(EXE),'--',*args] if action
         else [str(EXE),*args]+(['--resume'] if resume else []))
    row=dict(command=cmd,expected=action)
    log.append(row)
    guard()
    start=time.monotonic()
    proc=subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          text=True,encoding='utf8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        stdout,stderr=proc.communicate(timeout=guard())
    except BaseException:
        try:
            descendants=psutil.Process(proc.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            descendants=[]
        proc.kill()
        for child in descendants:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        proc.wait()
        raise
    row.update(code=proc.returncode,seconds=time.monotonic()-start,stdout_tail=stdout[-750:],stderr_tail=stderr[-750:])
    if action=='reject':
        check(proc.returncode!=0 and 'missing physical support' in stderr.lower() and not out.exists(),
              'expected refusal on missing CT tile',AssertionError)
        guard()
        return
    check(proc.returncode==0,'render failed '+str(cmd),AssertionError if action else ValueError)
    if action:
        reply=json.loads(stdout.strip().splitlines()[-1])
        row['reply']=reply
        check(action==reply['action'] and Path(reply['output']).resolve()==out.resolve(),'wrapper result',AssertionError)
    guard()

def physical(meta,step,problem=AssertionError):
    attrs=meta[0]
    ome=attrs['multiscales'][0]
    check(attrs['slice_step']==step and attrs['num_slices']==3,'wrong normal step',problem)
    axes=ome['axes']
    check([axis['name'] for axis in axes]==['z','y','x'] and
          all(axis.get('unit')=='micrometer' for axis in axes),'axis units and order',problem)
    level=next(ds for ds in ome['datasets'] if ds['path']=='0')
    transforms=level['coordinateTransformations']
    scale=next(t['scale'] for t in transforms if t['type']=='scale')
    check(np.allclose(scale,[8.64*step,4.32,4.32],rtol=0,atol=1e-10),'wrong physical size',problem)
    return scale

def omit(source,dest,skip):
    # A separate copy lacks one physical file, with its original metadata unchanged.
    check(not dest.exists() and dest.resolve().is_relative_to(RUN.resolve()),'unsafe negative copy')
    inventory=files(source)
    check(skip in inventory,'nonexistent control file')
    for key in inventory:
        if key!=skip:
            target=dest/key
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source/key,target)
    check(files(dest)=={k:v for k,v in inventory.items() if k!=skip},'invalid omission control')

def missing_input(fixture,location,report,log):
    source_tiles=chunks(fixture/'volume.zarr')
    check(len(source_tiles)>0,'blank CT')
    report['source_ct_sha']=source_tiles
    skip='volume.zarr/0/'+sorted(source_tiles)[0]
    partial=location/'partial'
    omit(fixture,partial,skip)
    previous=files(partial)
    out=location/'refusal.zarr'
    invoke(partial,out,2,log,action='reject')
    check(not out.exists() and files(partial)==previous,'missing input was not protected',AssertionError)
    report['rejected_input']=skip

def repair(fixture,out,which,remove,truth,report,log):
    good=truth[2]-{which}
    digests,times=snapshot(out)
    if remove:
        path=out/'0'/which
        hold=out.parent.parent/'withheld-tile'
        check(not hold.exists() and path.resolve().is_relative_to(RUN.resolve()) and
              not path.is_symlink() and path.stat().st_nlink==1,'unsafe missing tile')
        path.rename(hold)
        check(chunks(out).keys()==good,'tile omission failed')
    else:
        corrupt(out,which)
    before=zarr_files(out)
    invoke(fixture,out,2,log,action='repaired')
    check(log[-1]['reply'].get('reused_tiles')==len(good),'wrong number of trusted tiles',AssertionError)
    verify(out,truth)
    now,after=snapshot(out)
    for k in good:
        check(now['0/'+k]==digests['0/'+k] and after[k]==times[k],'healthy tile rewritten '+k,AssertionError)
    saved=backed_up(out,before)
    report['repairs'].append(dict(mode='omitted' if remove else 'truncated',tile=which,backup=saved,
                                  healthy_tiles=sorted(good),retained_mtime_ns={k:times[k] for k in sorted(good)},
                                  scale_um=physical(metadata(out),2),pixel_differences=0))
    return before,saved

def case(i,report):
    fixture=ROOT/'fixtures'/str(i)
    location=RUN/str(i)
    location.mkdir()
    original=files(fixture)
    check(chunks(fixture/'volume.zarr'),'no physical CT')
    check((fixture/'volume.zarr/0').is_dir() and (fixture/'mesh.tifxyz').is_dir(),'fixture layout')
    report['input_sha']=sha(json.dumps(original,sort_keys=True).encode())
    log=report['calls']=[]
    stock=location/'native.zarr'
    fresh=location/'fresh.zarr'
    safe=location/'protected'/'out.zarr'
    safe.parent.mkdir()
    invoke(fixture,stock,1,log)
    one=reference(stock,1)
    invoke(fixture,stock,1,log,resume=True)
    verify(stock,one,ValueError)
    invoke(fixture,fresh,2,log)
    two=reference(fresh,2)
    a,b=one[0],two[0]
    check(a.dtype==b.dtype and a.shape==b.shape,'incomparable images')
    changed=np.count_nonzero(a!=b,axis=(1,2))
    check(changed[0]>0 and changed[1]==0 and changed[2]>0,'inactive slice-step control')
    check(one[2]==two[2],'unequal tile support')
    report.update(shape=list(a.shape),dtype=str(a.dtype),pixels=int(a.size),step1_sha=sha(a.tobytes()),
                  step2_sha=sha(b.tobytes()),tiles=sorted(two[2]),changed_per_slice=changed.tolist())
    invoke(fixture,stock,2,log,resume=True)
    st=pixels(stock)
    check(st.shape==b.shape and st.dtype==b.dtype,'invalid native resume')
    mismatch=int(np.count_nonzero(st!=b))
    report.update(native_step2_mismatch=mismatch,native_step2_old_delta=int(np.count_nonzero(st!=a)),
                  native_step2_attrs=metadata(stock)[0]['slice_step'])
    check(mismatch>0 and np.array_equal(st,a) and report['native_step2_attrs']==2,'stale resume not demonstrated')
    report['native_scale_um']=[physical(one[1],1,ValueError),physical(two[1],2,ValueError)]
    chunk=sorted(two[2])[0]
    omitted=sorted(two[2])[-1]
    native_missing=location/'native-missing.zarr'
    omit(fresh,native_missing,'0/'+omitted)
    invoke(fixture,native_missing,2,log,resume=True)
    verify(native_missing,two,ValueError)
    report['native_missing_recovered']=omitted
    digest=corrupt(fresh,chunk)
    invoke(fixture,fresh,2,log,resume=True)
    check(chunks(fresh).get(chunk)==digest,'damaged chunk was repaired by native resume')
    try:
        broken=pixels(fresh)
    except Exception as e:
        report['native_damage_decode_error']=type(e).__name__+': '+str(e)[:250]
    else:
        report['native_damage_mismatch']=int(np.count_nonzero(broken!=b))
        check(report['native_damage_mismatch']>0,'no visible effect of damage')
    report['damaged_tile']=chunk
    try:
        invoke(fixture,safe,1,log,action='rendered')
        verify(safe,one)
        before=snapshot(safe)
        invoke(fixture,safe,1,log,action='reused')
        verify(safe,one)
        check(snapshot(safe)==before,'clean reuse changed files',AssertionError)
        invoke(fixture,safe,2,log,action='rebuilt')
        check(log[-1]['reply'].get('reused_tiles',0)==0,'carried over old-step tiles',AssertionError)
        verify(safe,two)
        saved_one=backed_up(safe,before[0])
        report['repairs']=[]
        damaged,saved_two=repair(fixture,safe,chunk,False,two,report,log)
        missing,saved_three=repair(fixture,safe,omitted,True,two,report,log)
        saved=[saved_one,saved_two,saved_three]
        check(len(set(saved))==3 and saved==[backed_up(safe,s) for s in (before[0],damaged,missing)],
              'backup lost',AssertionError)
        final_snapshot=snapshot(safe)
        invoke(fixture,safe,2,log,action='reused')
        verify(safe,two)
        check(snapshot(safe)==final_snapshot,'final reuse changed files',AssertionError)
        check(saved==[backed_up(safe,s) for s in (before[0],damaged,missing)],'backup lost on reuse',AssertionError)
        report.update(saved=saved,wrapper_mismatch=[0]*6,final_scale_um=physical(metadata(safe),2))
        missing_input(fixture,location,report,log)
    except (TimeoutError,subprocess.TimeoutExpired):
        raise
    except Exception as e:
        raise AssertionError('wrapper verification '+str(e)) from e
    check(original==files(fixture),'input mutation',AssertionError)
    guard()

def evaluate(result):
    guard()
    check(sha(EXE.read_bytes())==PIN,'unexpected VC3D executable')
    result.update(exe_sha=PIN,wrapper_sha=sha(WRAPPER.read_bytes()),evaluator_sha=sha(Path(__file__).read_bytes()))
    result['cases']=[]
    for i in range(3):
        case_report=dict(id=i)
        result['cases'].append(case_report)
        case(i,case_report)
        print(i,case_report['changed_per_slice'],case_report['native_step2_mismatch'],flush=True)
    check(len({c['step1_sha'] for c in result['cases']})==3,'duplicate render')
    check(sha(WRAPPER.read_bytes())==result['wrapper_sha'] and sha(EXE.read_bytes())==PIN,'code mutation')
    guard()
    result['verdict']='KEEP'

if __name__=='__main__':
    if os.name!='nt':
        raise SystemExit('This verification uses the pinned Windows executable.')
    if not EXE.is_absolute() or not EXE.is_file():
        raise SystemExit('Set VC_RENDER_EXE to the absolute path of vc_render_tifxyz.exe.')
    RUN.mkdir(exist_ok=False)
    result=dict(verdict='ABSTAIN',numpy=np.__version__,zarr=zarr.__version__,python=sys.version)
    try:
        evaluate(result)
    except (TimeoutError,subprocess.TimeoutExpired):
        result['failure']='STOP 480s'
    except Exception as exc:
        result['failure']=traceback.format_exc()
        if isinstance(exc,AssertionError):
            result['verdict']='REVERT'
    result['wall_seconds']=time.monotonic()-BEGIN
    with (RUN/'result.json').open('x',encoding='utf8') as fp:
        json.dump(result,fp,indent=2)
    print(result['verdict'],RUN/'result.json')
    sys.exit({'KEEP':0,'REVERT':1,'ABSTAIN':2}[result['verdict']])


