"""Plot measured arrays and orthogonal CT planes. No renderer calls or image synthesis."""
from pathlib import Path
import hashlib, json, shutil
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import tifffile, zarr

OUT=Path(__file__).resolve().parent
ROOT=OUT.parent
RUN=ROOT/'evaluation'
PITCH=.00864
INK='#152838'
MUTED='#455b6f'
TEAL='#006c68'
RUST='#a3391d'
PAPER='#fafaf7'
BLANK='#d6e0e7'
S=360
X=[200,600,1000,1400]
def read(p): return json.loads(p.read_bytes())
def sha(b): return hashlib.sha256(b).hexdigest()
def array(path): return np.asarray(zarr.open_array(str(path/'0'),mode='r')[:])
def font(n,bold):
    for name in (('arialbd.ttf','DejaVuSans-Bold.ttf') if bold else ('arial.ttf','DejaVuSans.ttf')):
        try: return ImageFont.truetype(name,n)
        except OSError: pass
    raise OSError('Install Arial or DejaVu Sans')
def label(x,y,t,n=24,color=INK,bold=False,width=1750):
    f=font(n,bold)
    assert d.textlength(t,font=f)<=min(width,1800-x),t
    d.text((x,y),t,fill=color,font=f,anchor='lt')
def page(num,subject,title,subtitle,height):
    global im,d
    im=Image.new('RGB',(1800,height),PAPER)
    d=ImageDraw.Draw(im)
    label(45,34,'PHerc. 9B    /    FIELD '+str(num+1)+' OF 3    /    '+subject,23,TEAL,True)
    label(45,80,title,46,INK,True)
    label(45,149,subtitle,26,MUTED)
    d.line((45,199,1755,199),fill='#b9c9ce',width=2)
def footer(y):
    d.line((45,y,1755,y),fill='#b9c9ce',width=2)
    label(45,y+22,'Vesuvius Challenge  /  ESRF Grenoble     •     PHerc0009B    20250521125136    8.64 µm    116 keV     •     Derived views    CC BY-NC 4.0',21,MUTED)
    label(45,y+54,'scrollprize.org/data_browser/PHerc0009B     •     auto_grown_20250919055754487_inp_hr     •     VC3D c8f4980',21,MUTED)
def save(filename):
    im.save(OUT/filename)
    return sha((OUT/filename).read_bytes())
def raster(x,y,a):
    # All screen enlargements use nearest pixels. No resizing of the measurement arrays.
    im.paste(Image.fromarray(a).resize((S,S),Image.Resampling.NEAREST),(x,y))
def main(i,c,q):
    src=ROOT/'fixtures'/str(i)
    files={p.relative_to(src).as_posix():sha(p.read_bytes()) for p in src.rglob('*') if p.is_file()}
    assert files==q['output_sha256']
    assert sha(json.dumps(files,sort_keys=True).encode())==c['input_sha']
    pins=read(ROOT/'source_sha256.json')
    for name,h in q['source_chunk_sha256'].items():
        local=np.array(name.split('/'),int)-np.array(q['offset_zyx'])//128
        assert h==pins['ct/'+name]==files['volume.zarr/0/'+'/'.join(map(str,local))]
    assert (i,c['id'],q['id'])==(i,i,i)
    # Centre of the 240x240 canvas at (119.5,119.5), corresponding to local vertex (3,3).
    mesh=np.stack([tifffile.imread(src/'mesh.tifxyz'/(k+'.tif')) for k in 'zyx'],-1).astype(float)
    assert mesh.shape==(6,6,3) and read(src/'mesh.tifxyz/meta.json')['scale']==[.05,.05]
    p=mesh[3,3]
    grid=np.array(q['grid_start_rc'])+3
    g=p+q['offset_zyx']
    ct=array(src/'volume.zarr')
    assert list(ct.shape)==q['shape_zyx'] and ct.dtype==np.uint8
    rr=RUN/str(i)
    old=array(RUN/c['saved'][0])
    stale=array(rr/'native.zarr')
    new=array(rr/'protected/out.zarr')
    assert old.shape==stale.shape==new.shape==(3,240,240)
    assert old.dtype==stale.dtype==new.dtype==np.uint8
    assert sha(old.tobytes())==c['step1_sha'] and np.array_equal(stale,old)
    assert sha(new.tobytes())==c['step2_sha']
    assert read(rr/'native.zarr/.zattrs')['slice_step']==read(rr/'protected/out.zarr/.zattrs')['slice_step']==2
    ref=array(rr/'native-missing.zarr')
    assert ref.shape==new.shape and ref.dtype==new.dtype
    assert sha(ref.tobytes())==c['step2_sha'] and np.array_equal(new,ref)
    assert np.allclose(c['final_scale_um'],[17.28,4.32,4.32],rtol=0,atol=1e-10)
    delta=np.abs(stale.astype('i2')-ref)
    per=np.count_nonzero(delta,axis=(1,2))
    assert per.tolist()==c['changed_per_slice'] and per.sum()==c['native_step2_mismatch']
    assert not old[:,200:,:].any() and not old[:,:,200:].any()
    assert not new[:,200:,:].any() and not new[:,:,200:].any()
    record=dict(field=i+1,source_node_rc=grid.tolist(),source_zyx=g.tolist(),step1_sha256=c['step1_sha'],
                fresh_step2_sha256=c['step2_sha'],mismatches_by_slice=per.tolist(),views=[])
    page(i,'RENDER INTEGRITY','Native resume kept the old slice spacing',
         f'After a step change from 1 to 2 voxels, {per.sum():,} of 172,800 values differ from a fresh render. Rebuilding restores every value.',1660)
    for j,(head,sub,color) in enumerate([('Original control','Preserved step 1',INK),('Native --resume','Reports step 2',RUST),
                                          ('Verified rebuild','Matches fresh step 2',TEAL),('Absolute error','Native vs. rebuild, ×3',INK)]):
        label(X[j],231,head,31,color,True,380)
        label(X[j],278,sub,24,MUTED)
    for k in range(3):
        y=330+390*k
        for j,a in enumerate((old,stale,new,np.minimum(255,delta*3).astype('u1'))):
            raster(X[j],y,a[k])
        label(34,y+112,'Slice '+str(k),28,INK,True,160)
        label(34,y+162,f'{per[k]:,}',36,RUST if k!=1 else TEAL,True)
        label(34,y+213,'mismatches',21,MUTED)
    label(45,1508,'Full 240 × 240 frames, raw 8-bit levels. Black right and lower margins lie outside the mesh. Difference display clips at 255.',23)
    label(45,1541,'Rows show negative, central and positive offsets. The rebuild matches the SHA-256 recorded for the fresh render before damage.',22)
    footer(1571)
    record['render_png_sha256']=save(f'field-{i+1}-render.png')
    page(i,'SURFACE AND CT','One mesh vertex across four scales',
         f'Source mesh row {grid[0]}, column {grid[1]}     •     CT (X, Y, Z) = ({g[2]:.3f}, {g[1]:.3f}, {g[0]:.3f})     •     Zero-based coordinates',2160)
    for j,name in enumerate(['Surface, slice 1','XY section','XZ section','YZ section']):
        label(X[j],227,name,31,TEAL if j==0 else INK,True)
    planes=[new[1,:200,:200]]
    anchors=[(119.5,119.5)]
    for axis in (0,1,2):
        r=int(np.floor(p[axis]))
        t=p[axis]-r
        planes.append(np.rint(ct.take(r,axis)*(1-t)+ct.take(r+1,axis)*t).astype('u1'))
        anchors.append(np.delete(p,axis))
    for k,n in enumerate([16,40,80,120]):
        y=290+k*434
        label(34,y+102,'CT window',24,MUTED)
        label(34,y+148,f'{n} × {n}',29,INK,True,160)
        label(34,y+194,'samples',23,MUTED)
        for j,(a,b) in enumerate(zip(planes,anchors)):
            side=n if j else 2*n
            # Use coordinates at pixel centres. Clip without moving the chosen centre.
            lo=np.floor(np.array(b)+1.0).astype(int)-side//2
            hi=lo+side
            l=np.maximum(0,lo)
            h=np.minimum(a.shape,hi)
            rows,cols=h-l
            canvas=Image.new('RGB',(side,side),BLANK)
            tile=a[l[0]:h[0],l[1]:h[1]]
            canvas.paste(Image.fromarray(tile),tuple((l-lo)[::-1]))
            x=X[j]
            im.paste(canvas.resize((S,S),Image.Resampling.NEAREST),(x,y))
            cy,cx=np.rint((b-lo+.5)*S/side).astype(int)
            for x1 in (x-9,x+S):
                d.rectangle((x1,y+cy-2,x1+8,y+cy+2),fill=RUST)
            for y1 in (y-9,y+S):
                d.rectangle((x+cx-2,y1,x+cx+2,y1+8),fill=RUST)
            if j:
                wmm,hmm=cols*PITCH,rows*PITCH
            else:
                def distance(points,start,end):
                    step=np.linalg.norm(np.diff(points,axis=0),axis=-1)*PITCH
                    return float(np.diff(np.interp([start,end],np.arange(6)*40,np.r_[0,np.cumsum(step)]))[0])
                wmm=distance(mesh[3],l[1],h[1])
                hmm=distance(mesh[:,3],l[0],h[0])
            desc=f'{cols}×{rows}    {wmm:.3f} × {hmm:.3f} mm'
            label(x,y+376,desc,22,INK,False,373)
            record['views'].append(dict(requested_side=side,plane=['surface','XY','XZ','YZ'][j],
                bounds_rc_half_open=[l.tolist(),h.tolist()],size_mm_wh=[wmm,hmm],
                clipped_top_left_bottom_right=np.r_[l-lo,hi-h].tolist()))
    label(45,2021,'Edge marks locate the vertex. Blue-grey shows clipped areas. CT planes interpolate only between the two adjacent slices.',23)
    label(45,2054,'Captions give visible width × height. Surface spans follow mesh chords through the vertex. CT spans use the native 8.64 µm pitch.',22)
    footer(2081)
    record['section_png_sha256']=save(f'field-{i+1}-sections.png')
    details(i,record,stale,new)
    return record

def details(i,record,stale,new):
    page(i,'OFFSET SURFACES','Changes at both sides of the central surface',
         'Native resume at step 2 retains the old values. The rebuild matches the fresh render. Marks show the same surface coordinates.',2055)
    for j,title in enumerate(['Native   −1 voxel','Rebuilt   −2 voxels','Native   +1 voxel','Rebuilt   +2 voxels']):
        label(X[j],233,title,30,TEAL if j%2 else RUST,True,390)
    for k,n in enumerate([32,80,160,240]):
        y=300+k*398
        label(34,y+111,'Window',23,MUTED)
        label(34,y+155,f'{n} × {n}',28,INK,True,160)
        label(34,y+206,'pixels',22,MUTED)
        a,b=120-n//2,min(120+n//2,200)
        for j,(img,layer) in enumerate([(stale,0),(new,0),(stale,2),(new,2)]):
            x=X[j]
            canvas=Image.new('RGB',(n,n),BLANK)
            canvas.paste(Image.fromarray(img[layer,a:b,a:b]))
            im.paste(canvas.resize((S,S),Image.Resampling.NEAREST),(x,y))
            d.rectangle((x+S//2-2,y-9,x+S//2+2,y-1),fill=RUST)
            d.rectangle((x-9,y+S//2-2,x-1,y+S//2+2),fill=RUST)
    label(45,1894,'Raw 8-bit levels. Blue-grey marks the 40-pixel margins outside the mesh. The CT voxel pitch is 8.64 µm.',23)
    label(45,1926,'Nominal in-plane sampling is 4.32 µm. See the accompanying CT sections for physical spans measured on the mesh.',22)
    footer(1964)
    record['offset_png_sha256']=save(f'field-{i+1}-offsets.png')

def summary(records):
    total=sum(sum(r['mismatches_by_slice']) for r in records)
    page(0,'RENDER INTEGRITY','Changing the slice step can preserve stale pixels',
         f'Across three fields, native resume differs from fresh renders at {total:,} of 518,400 positions. The protected outputs match at every position.',1680)
    d.rectangle((35,19,1740,66),fill=PAPER)
    label(45,34,'PHerc. 9B    /    THREE REGIONS OF ONE SCAN    /    VC_RENDER_TIFXYZ',23,TEAL,True)
    for j,(head,sub,color) in enumerate([('Native --resume','Step changed from 1 to 2',RUST),
                       ('Verified output','Rebuilt and repaired',TEAL),
                       ('Step-2 control','Native tile recovery',INK),
                       ('Absolute error','Native vs. control, ×3',INK)]):
        label(X[j],231,head,31,color,True,380)
        label(X[j],278,sub,24,MUTED)
    for k,r in enumerate(records):
        folder=RUN/str(k)
        a,b,c=[array(folder/v)[2] for v in ['native.zarr','protected/out.zarr','native-missing.zarr']]
        delta=np.abs(a.astype('i2')-c)
        y=330+390*k
        for j,img in enumerate([a,b,c,np.minimum(255,delta*3).astype('u1')]):
            raster(X[j],y,img)
        assert np.count_nonzero(delta)==r['mismatches_by_slice'][2]
        label(34,y+112,'Field '+str(k+1),28,INK,True,160)
        label(34,y+162,f'{np.count_nonzero(delta):,}',35,RUST,True)
        label(34,y+213,'mismatches',21,MUTED)
    label(45,1506,'Each row shows the positive slice. Native resume retains +8.64 µm while reporting +17.28 µm. Counts at left cover this slice only.',22)
    label(45,1540,'With unchanged settings, native resume correctly fills a missing tile. This control is byte-identical to the fresh step-2 render.',22)
    footer(1579)
    save('comparison.png')

if __name__=='__main__':
    if not __debug__: raise RuntimeError('Assertions must be enabled')
    assert shutil.disk_usage(OUT).free>10*2**30+64*2**20
    f=read(ROOT/'fixtures/manifest.json')
    assert f['input_sha256']==read(ROOT/'source_sha256.json')
    r=read(RUN/'result.json')
    assert f['spacing_um']==8.64 and r['verdict']=='KEEP' and len(f['cases'])==len(r['cases'])==3
    records=[main(i,c,q) for i,(c,q) in enumerate(zip(r['cases'],f['cases']))]
    summary(records)
    (OUT/'measurements.json').write_text(json.dumps(records,indent=2)+'\n',encoding='utf8')
    print('All checks passed for',len(records),'fields.')

