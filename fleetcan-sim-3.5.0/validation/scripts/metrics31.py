"""Measures missing from metrics.py (Amendment 1): jitter, burstiness, normal novelty. Definitions follow section 5 of the frozen protocol.
Input: t [s], ids [int], 60 s or longer, HIGH-RESOLUTION timestamps only (never commaCarSegments)."""
import numpy as np,pandas as pd
CLASS=[(0,12.5,'<=12.5 ms'),(12.5,30,'15-30'),(30,60,'30-60'),(60,130,'60-130'),(130,350,'130-350'),(350,1500,'350-1500')]
def cls(p): return next((c for a,b,c in CLASS if a<p<=b),'slower')
def per_id(t,ids):
    """cyclic: >=90% of gaps within 20% of the median. Jitter = robust SD of the deviation from a local grid (period fitted over 50-frame
    blocks), in ms. gap_sd = robust SD of consecutive gaps. memory = lag-1 correlation of gaps (-0.5: independent errors around a fixed
    grid; 0: errors accumulate)."""
    R=[];T=t[-1]-t[0]
    for c in np.unique(ids):
        x=t[ids==c];n=len(x)
        if n<30: R.append(dict(id=int(c),n=n,cyclic=False)); continue
        g=np.diff(x);m=np.median(g);near=np.mean(np.abs(g-m)<=.2*m) if m>0 else 0;r=dict(id=int(c),n=n,period_ms=m*1e3,cyclic=near>=.9,long_gap=np.mean(g>1.5*m))
        if near>=.9:
            k=np.r_[0,np.cumsum(np.maximum(1,np.rint(g/m)))];e=[]
            for i in range(0,n-19,50):
                kk,xx=k[i:i+50],x[i:i+50]
                if len(kk)>=20: s,b=np.polyfit(kk-kk[0],xx-xx[0],1); e.append(xx-xx[0]-s*(kk-kk[0])-b)
            e=np.concatenate(e)*1e3;q=lambda z:(np.quantile(z,.75)-np.quantile(z,.25))/1.349
            gg=g[np.abs(g-m)<=.2*m];z=g-np.median(g);ok=np.abs(g-m)<=.2*m;pr=ok[1:]&ok[:-1]
            P=(x[-1]-x[0])/k[-1]*1e3;r.update(jitter_ms=q(e),jitter_p99=np.quantile(np.abs(e),.99),gap_sd_ms=q(gg*1e3),period_mean=P,memory=np.corrcoef(z[1:][pr],z[:-1][pr])[0,1] if pr.sum()>20 and z[pr.nonzero()[0]].std()>0 else np.nan)
        R.append(r)
    return pd.DataFrame(R)
def burst(t,ids,D=None):
    """index of dispersion-like measures: CV of message counts over 1 s and 10 ms windows; share of frames from non-cyclic IDs"""
    o={}
    for w,n in((1.,'cv_1s'),(.01,'cv_10ms')): b=np.bincount(((t-t[0])/w).astype(int))[:-1]; o[n]=b.std()/b.mean()
    D=per_id(t,ids) if D is None else D;o['noncyclic_frames']=D.n[~D.cyclic.astype(bool)].sum()/D.n.sum();return o
def novelty(t,ids,at=30.):
    """60 s stream: IDs first seen after 30 s; IDs with fewer than 3 frames"""
    t=t-t[0];k=t<60;f=pd.Series(t[k]).groupby(ids[k]).agg(['min','size']);return dict(late_ids=int((f['min']>at).sum()),rare_ids=int((f['size']<3).sum()),ids=len(f))
if __name__=='__main__':
    r=np.random.default_rng(1);T=120;out=[]
    for p,j in((10,.2),(100,.2),(1000,.4)): n=int(T*1e3/p);out.append((np.arange(n)*p/1e3+r.normal(0,j/1e3,n)+.1,p))
    acc=np.cumsum(.02+r.normal(0,.0002,6000));out.append((acc,21));late=np.array([45.,46.]);out.append((late,9))
    t=np.concatenate([x for x,_ in out]);i=np.concatenate([np.full(len(x),c) for x,c in out]);o=np.argsort(t);t,i=t[o],i[o];D=per_id(t,i).set_index('id')
    assert abs(D.jitter_ms[10]-.2)<.02 and abs(D.jitter_ms[100]-.2)<.03 and abs(D.jitter_ms[1000]-.4)<.12,D
    assert abs(D.memory[10]+.5)<.05 and abs(D.memory[21])<.05,D; assert novelty(t,i)=={'late_ids':1,'rare_ids':1,'ids':5}; print('self-test passed');print(D.round(3).to_string())
