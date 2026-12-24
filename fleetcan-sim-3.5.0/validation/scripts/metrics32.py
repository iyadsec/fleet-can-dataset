"""Stage 2 additions to the frozen measures: co-occurrence, sequence and co-change of CAN identifiers. One bus, 60 s.
Input t [s], ids [int], data [bytes]. Valid for commaCarSegments too: no window is shorter than 20 ms (its frames are stamped in ~10 ms groups)."""
import numpy as np,pandas as pd
def frames(t,ids,data,changed=None):
    t=np.asarray(t,float);t=t-t[0];k=t<60;t,ids=t[k],np.asarray(ids)[k];data=[d for d,q in zip(data,k) if q];U,x,n=np.unique(ids,return_inverse=True,return_counts=True);o={}
    # 1 co-occurrence: pairs of IDs in the same 20 ms window, relative to chance (IDs present in 1 to 50% of windows)
    W=int(t[-1]/.02)+1;M=np.zeros((len(U),W),bool);M[x,(t/.02).astype(int)]=True;p=M.mean(1);s=np.flatnonzero((p>=.01)&(p<=.5))
    if len(s)>=3:
        Q=M[s].astype(np.float32);L=(Q@Q.T/W)/np.outer(p[s],p[s]);l=L[np.triu_indices(len(s),1)];o.update(cooc_pairs=len(l),cooc_bound=(l>2).mean(),cooc_avoid=(l<.5).mean())
    # 2 sequence: uncertainty of the next ID given the present one, relative to the uncertainty of an ID
    T=np.zeros((len(U),len(U)));np.add.at(T,(x[:-1],x[1:]),1);P=T/T.sum();r=P.sum(1);c=P.sum(0);H=lambda z:-(z[z>0]*np.log(z[z>0])).sum();o['next_id_entropy']=(H(P)-H(r))/H(c)
    # 3 co-change: do payload changes of different IDs happen in the same seconds? (IDs changing in 5 to 95% of seconds)
    S=int(t[-1])+1;C=np.zeros((len(U),S),bool);last={}
    core=[];by=[[] for _ in U];[by[i].append(d) for i,d in zip(x,data)]          # bytes changing in >90% of frames (counters, checksums, fast noise) are left out
    for b in by:
        m=min(map(len,b));A=np.frombuffer(b''.join(y[:m] for y in b),np.uint8).reshape(-1,m) if m else np.zeros((len(b),0),np.uint8);core.append([j for j in range(m) if len(b)<3 or (A[1:,j]!=A[:-1,j]).mean()<=.9])
    for i,d,u in zip(x,data,t.astype(int)):
        d=tuple(d[j] for j in core[i])
        if i in last and last[i]!=d:C[i,u]=True
        last[i]=d
    f=C.mean(1);s=np.flatnonzero((f>=.05)&(f<=.95))
    if len(s)>=3:
        R=np.corrcoef(C[s].astype(float));l=R[np.triu_indices(len(s),1)];o.update(cochange_ids=len(s)/len(U),cochange_mean_abs=np.abs(l).mean(),cochange_strong=(np.abs(l)>.3).mean())
    else:o.update(cochange_ids=len(s)/len(U),cochange_mean_abs=np.nan,cochange_strong=np.nan)
    # 4 payload diversity: distinct payloads per frame, and changing bits per changing ID
    o['distinct_per_frame']=np.mean([len(set(b))/len(b) for b in by if len(b)>=3]);fl=[]
    for b in by:
        if len(b)>=3 and len(set(b))>1:
            A=np.unpackbits(np.frombuffer(b''.join(y.ljust(8,b'\0')[:8] for y in b),np.uint8).reshape(-1,8),axis=1);fl.append((A[1:]!=A[:-1]).sum(1).mean())
    o['flips_per_frame']=np.median(fl) if fl else np.nan;return o
if __name__=='__main__':
    r=np.random.default_rng(0);T=60;F=[]
    for i,(p,ph) in enumerate([(.1,.0),(.1,.004),(.1,.05),(.1,.054),(.2,.02)]):
        for k in range(int(T/p)):F.append((k*p+ph+.001,i,bytes([int(k*p)%2 if i<2 else (k%256)])))
    F.sort();o=frames(*zip(*F));assert .1<o['cooc_bound']<.35 and o['cooc_avoid']>.5 and o['next_id_entropy']<.45,o
    t=np.sort(r.uniform(0,60,20000));i=r.integers(0,8,20000);o2=frames(t,i*1,[bytes([0])]*20000);assert o2['next_id_entropy']>.99,o2;print('self-test passed',{k:round(float(v),3) for k,v in o.items()})
