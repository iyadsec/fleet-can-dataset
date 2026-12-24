"""Exact point values and session-resampling intervals (1,000 resamples of whole sessions, seed 0). AUROC and average precision are resampled exactly, by keeping counts per pair of sessions."""
import numpy as np
from sklearn.metrics import roc_auc_score,average_precision_score
B=1000
def weights(n,seed=0):
    r=np.random.default_rng(seed).integers(0,n,(B,n));return np.stack([np.bincount(x,minlength=n) for x in r],1).astype(float)      # sessions x resamples
def q(v):v=v[np.isfinite(v)];return tuple(np.quantile(v,[.025,.975])) if len(v) else (np.nan,np.nan)
def share(num,den,W):
    """num, den per session. Returns value, low, high. At exactly 0 or 1 resampling shows no spread: Clopper-Pearson bound for that many sessions (as in Stage 4)."""
    n,d=num.sum(),den.sum()
    if d==0:return np.nan,np.nan,np.nan
    p=n/d;k=(den>0).sum()
    if p in(0.,1.):b=1-.025**(1/k);return (p,0.,b) if p==0 else (p,1-b,1.)
    with np.errstate(all='ignore'):return (p,*q((num@W)/(den@W)))
class Ranks:
    """All positives of one detector and test group against all normal seconds; subsets of positives are then cheap."""
    def __init__(s,zp,sp,zn,sn,S):
        s.zp,s.sp,s.S,s.nn=zp,sp,S,np.bincount(sn,minlength=S).astype(float);s.below=np.empty((len(zp),S),'float32');s.ge=np.empty((len(zp),S),'float32')
        for j in range(S):
            v=np.sort(zn[sn==j]);l=np.searchsorted(v,zp,'left');r=np.searchsorted(v,zp,'right');s.below[:,j]=(l+r)/2;s.ge[:,j]=len(v)-l
    def auroc(s,k,W):
        U=np.zeros((s.S,s.S));np.add.at(U,s.sp[k],s.below[k]);P=np.bincount(s.sp[k],minlength=s.S).astype(float)
        with np.errstate(all='ignore'):return (U.sum()/(P.sum()*s.nn.sum()),*q((W*(U@W)).sum(0)/((P@W)*(s.nn@W))))
    def ap(s,k,W):
        ix=np.flatnonzero(k);ix=ix[np.argsort(-s.zp[ix],kind='stable')];z=s.zp[ix];last=np.searchsorted(-z,-z,'right')-1;g=s.ge[ix];sp=s.sp[ix]
        def f(w):
            wp=w[sp];tp=np.cumsum(wp,0)[last];fp=g@w.astype('float32')
            with np.errstate(all='ignore'):return np.nansum(wp*tp/(tp+fp),0)/wp.sum(0)
        p=f(np.ones((s.S,1)))[0];return (p,*q(np.concatenate([f(W[:,i:i+50]) for i in range(0,W.shape[1],50)])))
if __name__=='__main__':                                                       # self-test against scikit-learn and against plain resampling
    r=np.random.default_rng(1);n=6000;S=12;s=r.integers(0,S,n);y=r.random(n)<.05;z=np.round(r.normal(size=n)+1.2*y+.3*(s%3),1);R=Ranks(z[y],s[y],z[~y],s[~y],S);W=weights(S);a=R.auroc(np.ones(y.sum(),bool),W);b=R.ap(np.ones(y.sum(),bool),W);print('AUROC',a[0]-roc_auc_score(y,z),'AP',b[0]-average_precision_score(y,z))
    A,P=[],[]
    for j in range(200):
        k=np.concatenate([np.flatnonzero(s==i) for i in range(S) for _ in range(int(W[i,j]))]);A.append(roc_auc_score(y[k],z[k]));P.append(average_precision_score(y[k],z[k]))
    w=W[:,:200];print('largest difference of interval ends, plain against exact:',np.abs(np.subtract(q(np.array(A)),R.auroc(np.ones(y.sum(),bool),w)[1:])).max(),np.abs(np.subtract(q(np.array(P)),R.ap(np.ones(y.sum(),bool),w)[1:])).max())
