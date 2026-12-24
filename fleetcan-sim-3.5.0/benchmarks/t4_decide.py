"""the transfer protocol: shares, paired differences, intervals and decisions. usage: t4_decide.py [SCORES_DIR OUT_DIR]"""
import sys,os,json,glob;from paths import WORK,RESULTS
import numpy as np,pandas as pd;from stats7 import q,share;from sklearn.metrics import roc_auc_score
W=WORK+'transfer/';OUT=RESULTS;N=1000
def draw(cars,seed=0):
    """units x resamples. Three or more cars: cars, then units inside each drawn car. Fewer: units."""
    r=np.random.default_rng(seed);cars=np.asarray(cars);u=np.unique(cars);M=np.zeros((len(cars),N));ix={c:np.flatnonzero(cars==c) for c in u}
    for b in range(N):
        for c in(r.choice(u,len(u)) if len(u)>=3 else [None]):
            k=ix[c] if c is not None else np.arange(len(cars));np.add.at(M[:,b],r.choice(k,len(k)),1)
    return M
def tab(D,col,lim,units):
    """per unit: seconds and alarms"""
    a=(D[col]>D[lim]).to_numpy();g=pd.DataFrame({'u':D.unit.to_numpy(),'n':1,'a':a}).groupby('u').sum().reindex(units,fill_value=0);return g.a.to_numpy(float),g.n.to_numpy(float)
def verdict(dlo,dhi,flo,fhi,ok):
    if not ok:return 'descriptive'
    if dhi<-.10 or flo>2:return 'worse'
    return 'no worse' if dlo>-.10 and fhi<=2 else 'inconclusive'
def run(tg,lv,tag,normal=None,note='',W=W):
    X=pd.read_parquet(W+f'scores_{tg}_{lv}_{tag}.parquet').reset_index(drop=True);R=[];U=X.drop_duplicates('unit').set_index('unit').car;units=U.index.to_numpy();M=draw(U.to_numpy());dets=sorted({c for c in X.columns if c.count('|')==1})
    nm=X[(~X.attack)&(X.suitable if normal is None else normal(X))]
    adj=X.attack.to_numpy();same=X.key.to_numpy();near=np.r_[False,adj[:-1]&(same[1:]==same[:-1])]|np.r_[adj[1:]&(same[1:]==same[:-1]),False];far=nm[~near[nm.index]]
    ops=[('OP1','R limit'),('OP2','R limit'),('OP3','R limit')]+([('C OP1','target limit'),('C OP2','target limit'),('C OP3','target limit')] if any('|C OP1' in c for c in X.columns) else [])
    fams=[f for f in('flooding','fuzzing','injection','replay','replaced') if (X.family.eq(f)&X.attack).any()]
    for op,lk in ops:
        T={d:tab(nm,d,f'{d}|{op}',units) for d in dets};base={}
        for f in fams+['none']:
            Z=X[X.family.eq(f)&X.attack] if f!='none' else X.iloc[:0];P={d:tab(Z,d,f'{d}|{op}',units) for d in dets}
            for d in dets:
                fa,fn=T[d];F,flo,fhi=[1000*v for v in share(fa,fn,M)];ha,hn=P[d];src,det=d.split('|');rec=dict(target=tg,level='C' if op[0]=='C' else lv,features=tag,operating=op[-3:],family=f,source=src,detector=det,note=note,false_per_1000=F,f_low=flo,f_high=fhi,normal_units=int((fn>0).sum()),normal_seconds=int(fn.sum()),cars=int(U.nunique()))
                if op in('OP1','C OP1'):rec['f_without_neighbours']=1000*(far[d]>far[f'{d}|{op}']).mean()
                if f!='none':
                    r=share(ha,hn,M);z=np.r_[Z[d].to_numpy(),nm[d].to_numpy()];y=np.r_[np.ones(len(Z)),np.zeros(len(nm))];rec.update(recall=r[0],r_low=r[1],r_high=r[2],attack_units=int((hn>0).sum()),attacked_seconds=int(hn.sum()),units_found=int((ha>0).sum()),precision=ha.sum()/max(ha.sum()+fa.sum(),1),AUROC=roc_auc_score(y,z) if op.endswith('OP1') and len(nm) else np.nan)
                    enough=rec['attack_units']>=5 and rec['normal_units']>=5 and tg in('ctt',)
                    for name,b in(('rule','fleet_d|timing and new-ID rule' if tag=='all' else 'fleet_d|known-ID list alone'),('real',f'real_other|{det}')):
                        if d==b or b not in P:continue
                        with np.errstate(all='ignore'):v=(ha@M-P[b][0]@M)/(hn@M)
                        lo,hi=q(v);rec.update({f'd_{name}':(ha.sum()-P[b][0].sum())/hn.sum(),f'd_{name}_low':lo,f'd_{name}_high':hi,f'against_{name}':verdict(lo,hi,flo,fhi,enough)})
                R.append(rec)
    return pd.DataFrame(R)
if __name__=='__main__':
    if len(sys.argv)>1:W,OUT=sys.argv[1:3]
    A=[]
    for f in sorted(glob.glob(W+'scores_*_[RZ]_*.parquet')):
        b=os.path.basename(f)[7:-8];tg,lv,tag=b.split('_',2);A.append(run(tg,lv,tag,W=W))
        if tg=='mirgu':A.append(run(tg,lv,tag,lambda X:X.family.ne('normal'),'normal seconds inside attack files (exploratory)',W=W))
    A=pd.concat(A);A.to_csv(OUT+'t_transfer.csv',index=False)
    P=A[(A.level=='R')&(A.operating=='OP1')&(A.features=='all')&(A.target=='ctt')&(A.source=='fleet_d')&(A.detector=='random forest')&A.family.isin(['flooding','fuzzing','injection'])];P.to_csv(OUT+'t_primary.csv',index=False);pd.set_option('display.width',240,'display.max_columns',40);print(P[['family','attack_units','normal_units','recall','r_low','r_high','false_per_1000','f_low','f_high','d_rule','d_rule_low','d_rule_high','against_rule','d_real','d_real_low','d_real_high','against_real']].round(3).T.to_string())
