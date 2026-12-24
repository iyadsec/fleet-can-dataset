"""E1, E3, E7, E8: every table of single-vehicle detection. usage: a1_detection.py CARD PACKAGE OUT WORKERS NAME=SCORES_PREFIX:PACKAGE ...   NAME is standard, hard_attack or full."""
import sys,json,itertools;import numpy as np,pandas as pd;from concurrent.futures import ProcessPoolExecutor;from stats7 import *;from strata import strata,ORDER
METHODS=['timing and new-ID rule','known-ID list alone','timing alone','isolation forest','logistic regression','random forest','gradient boosting','XGBoost','signal check'];PRIMARY=['timing and new-ID rule','random forest']
MODES={"flooding":["zero","unused","own_target","own_highest"],"fuzzy":["id","payload","both"],"malfunction":["inject","replace"],"replay":["all_messages","some_messages"]}
def groups(name,R):
    T=R.split.isin(['T1','T2','T3','T4']);g={'T1 to T4':T}
    if name!='hard_attack' or True:g.update({t:R.split==t for t in('T1','T2','T3','T4')});g['T2 new models']=(R.split=='T2')&R.new_model
    return g
def one(a):
    f,m,lim,name,fl,g,expo=a;R=pd.read_parquet(f,columns=list(dict.fromkeys(['session','vehicle','split','new_model','attack','attack_id','family','mode',m])));R=R[groups(name,R)[g].to_numpy()];R=R[R[m].notna()]
    if not len(R):return []
    out=[]
    for v in('all','without exposed recipes'):
        Z=R
        if v!='all':
            if g in('T4',) or name=='x':continue
            Z=R[~R.attack_id.isin(expo)]
            if len(Z)==len(R):continue
        S,s=np.unique(Z.session,return_inverse=True);n=len(S);W=weights(n);y=Z.attack.to_numpy();z=Z[m].to_numpy(float);N=~y;nn=np.bincount(s[N],minlength=n).astype(float);fa={k:np.bincount(s[N],z[N]>l,minlength=n) for k,l in lim.items()};K=Ranks(z[y],s[y],z[N],s[N],n) if y.any() else None
        P=Z[y].assign(s=s[y],z=z[y]);base=dict(set=name,cars=fl,test=g,recipes=v,method=m,test_sessions=n,vehicles=Z[['session','vehicle']].drop_duplicates().shape[0],normal_seconds=int(N.sum()))
        for k in lim:x=share(fa[k],nn,W);base.update({f'{k}_false_per_1000':1000*x[0],f'{k}_false_lo':1000*x[1],f'{k}_false_hi':1000*x[2]})
        base['OP1_false_alarm_seconds']=int(fa['OP1'].sum())
        for fam,mode in [('all','all')]+[(q,'all') for q in MODES]+[(q,o) for q in MODES for o in MODES[q]]:
            k=np.ones(len(P),bool) if fam=='all' else (P.family==fam).to_numpy()&((mode=='all')|(P['mode']==mode).to_numpy());r=dict(base,family=fam,mode=mode,seconds=int(k.sum()),attacks=P.attack_id[k].nunique(),sessions=P.session[k].nunique(),rankable=P.session[k].nunique()>=10)
            if k.any():
                p=P[k];np_=np.bincount(p.s,minlength=n).astype(float)
                for o,l in lim.items():
                    tp=np.bincount(p.s,p.z>l,minlength=n);x=share(tp,np_,W);r.update({f'{o}_recall':x[0],f'{o}_recall_lo':x[1],f'{o}_recall_hi':x[2]})
                    pr=share(tp,tp+fa[o],W);r.update({f'{o}_precision':pr[0],f'{o}_precision_lo':pr[1],f'{o}_precision_hi':pr[2]});f1=share(2*tp,tp+fa[o]+np_,W);r.update({f'{o}_F1':f1[0],f'{o}_F1_lo':f1[1],f'{o}_F1_hi':f1[2]})
                    if o=='OP1':r.update(TP=int(tp.sum()),FN=int((np_-tp).sum()),FP=int(fa[o].sum()),TN=int((nn-fa[o]).sum()))
                e=p.assign(h=p.z>lim['OP1']).groupby(['s','attack_id']).h.max().reset_index();x=share(np.bincount(e.s,e.h,minlength=n),np.bincount(e.s,minlength=n).astype(float),W);r.update(found=x[0],found_lo=x[1],found_hi=x[2]);x=K.auroc(k,W);r.update(AUROC=x[0],AUROC_lo=x[1],AUROC_hi=x[2]);x=K.ap(k,W);r.update(PR_AUC=x[0],PR_AUC_lo=x[1],PR_AUC_hi=x[2],positive_share=k.sum()/(k.sum()+N.sum()))
            out.append(r)
    return out
def benign(a):
    f,m,lim,name,fl=a;R=pd.read_parquet(f,columns=['session','vehicle','split','attack','stratum',m]);R=R[R.split.isin(['T1','T2','T3','T4'])&~R.attack&R[m].notna()];S,s=np.unique(R.session,return_inverse=True);n=len(S);W=weights(n);h=R[m].to_numpy()>lim['OP1'];out=[];st=R.stratum.to_numpy();car=pd.factorize(R.session+R.vehicle)[0]
    P=st=='P-ordinary'
    for q in ['all normal',*ORDER,'N-attack-session','E-event','P-ordinary','margin']:
        k=np.ones(len(R),bool) if q=='all normal' else st==q
        if not k.any():continue
        d=np.bincount(s[k],minlength=n).astype(float);x=share(np.bincount(s[k],h[k],minlength=n),d,W);r=dict(set=name,cars=fl,method=m,stratum=q,sessions=int((d>0).sum()),vehicles=len(np.unique(car[k])),seconds=int(k.sum()),false_per_1000=1000*x[0],lo=1000*x[1],hi=1000*x[2])
        if q not in('all normal','P-ordinary'):                          # same vehicles in both strata: mean over vehicles of (rate in stratum - rate in ordinary seconds)
            nc=car.max()+1;a1,b1=np.bincount(car[k],minlength=nc),np.bincount(car[P],minlength=nc);u=(a1>0)&(b1>0)
            if u.any():
                ds=(np.bincount(car[k],h[k],minlength=nc)[u]/a1[u]-np.bincount(car[P],h[P],minlength=nc)[u]/b1[u]);cs=np.zeros(nc,int);cs[car]=s;c=np.bincount(cs[u],minlength=n).astype(float);t=np.bincount(cs[u],ds,minlength=n)
                with np.errstate(all='ignore'):b=q_((t@W)/(c@W))
                r.update(matched_vehicles=int(u.sum()),matched_difference_per_1000=1000*t.sum()/c.sum(),diff_lo=1000*b[0],diff_hi=1000*b[1])
        out.append(r)
    return out
q_=q
if __name__=='__main__':
    card=json.load(open(sys.argv[1]));REF,OUT,Wk=sys.argv[2],sys.argv[3],int(sys.argv[4]);J,JB=[],[]
    for a in sys.argv[5:]:
        name,r=a.split('=');pre,pkg=r.split(':');expo=set()
        if name!='x':
            O=pd.read_csv(pkg+'/KNOWN_OVERLAP.csv');A=pd.read_csv(pkg+'/ground_truth/attacks.csv',low_memory=False);O=O[O.also_in=='development'] if 'also_in' in O else O;expo=set(A.merge(O[['session','recipe']].drop_duplicates(),on=['session','recipe']).attack.dropna())
        for fl in('lightweight','comprehensive_TL'):
            f=f'{pre}_{fl}.parquet'
            try:R=pd.read_parquet(f)
            except FileNotFoundError:continue
            if 'stratum' not in R:R['stratum']=strata(R,pkg);R.to_parquet(f)
            for m in METHODS:
                for g in groups(name,R):
                    if groups(name,R)[g].any():J.append((f,m,card[fl]['limits'][m],name,fl,g,expo))
                JB.append((f,m,card[fl]['limits'][m],name,fl))
    with ProcessPoolExecutor(Wk) as ex:D=pd.DataFrame([r for o in ex.map(one,J) for r in o]);Bn=pd.DataFrame([r for o in ex.map(benign,JB) for r in o])
    D.to_csv(OUT+'_detection.csv',index=False,float_format='%.6g');Bn.to_csv(OUT+'_benign_strata.csv',index=False,float_format='%.6g');print('detection rows',len(D),'benign rows',len(Bn))
