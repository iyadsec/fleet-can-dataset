"""the transfer protocol: features and scores on real recordings. usage: t3_score.py features TARGET WORKERS | score TARGET[,TARGET] | synthetic
Features: tools/baseline.py (seconds) unchanged; only its file reader is replaced. Detectors: d1_score.fit, unchanged. No tuning."""
import sys,os,json,glob;from concurrent.futures import ProcessPoolExecutor;from paths import HERE,WORK,TOOLS;sys.path[:0]=[TOOLS]
import numpy as np,pandas as pd,baseline as B
W=WORK+'transfer/';SET={'set_01':'Impala','set_02':'Traverse','set_03':'Silverado','set_04':'Forester'};CARS=list(SET.values());TIMING=['early','very_early','late','gap_mean','gap_p95'];ALL=list(B.FEATURES)
class One:
    def __init__(s,k):
        z=np.load(W+f'npz/{k}.npz');s.arr=(z['t'],z['id'].astype(int),z['dlc'].astype(int),z['data']);s.y=z['y']
    def labels(s,*a):k=np.where(s.y,'attack','normal');return pd.DataFrame({'kind':k,'attack':np.where(s.y,'1','')})
B.arrays=lambda ds,s,v:ds.arr
def ref(k):return B.reference(*One(k).arr)
def sec(a):
    k,r=a;x=B.seconds(One(k),k,k,r)
    return None if x is None or not len(x) else x.drop(columns=['vehicle','attack_id'],errors='ignore').rename(columns={'session':'key'})
def files(tg):
    """-> table key,car,unit,type,family,role,suitable; and references {car:[keys]}"""
    if tg=='ctt':
        S=pd.read_csv(W+'ctt_suitability.csv').set_index('name');paths={}
        for l in open(HERE+'ctt_hashes.txt'):
            h,p=l.rstrip().split('  ',1);paths.setdefault(h,[]).append(p)
        tr={p[0].replace('/','~')[:-4]:any('/train_01/' in q for q in p) for p in paths.values()};S['train']=S.index.map(tr);S['leak']=S.unit.map(S.groupby('unit').train.any());R={c:[f'ctt__{s}~train_01~attack-free-{1 if s<"set_03" else 3}'] for s,c in SET.items()};C={f'{s}~train_01~attack-free-{2 if s<"set_03" else 4}' for s in SET}
        S['role']=np.where(S.train,'train','evaluation');S.loc[(~S.train)&S.leak,'role']='left out: shares a training recording';S.loc[(S.role=='evaluation')&(S.attack_frames==0),'role']='left out: no attack frame';S.loc[list(C),'role']='calibration';S.loc[[r[0][5:] for r in R.values()],'role']='reference'
        S['family']=S.type.map({'DoS':'flooding','fuzzing':'fuzzing','systematic':'fuzzing'}).fillna('injection');S['key']='ctt__'+S.index;return S.reset_index(drop=True)[['key','car','unit','type','family','role','suitable']],R
    F=pd.read_csv(W+tg+'_files.csv');F=F[F.frames>0];n=F.name;F['key']=tg+'__'+n;F['suitable']=False;F['type']=n;F['unit']=n.str.replace('_masquerade','')
    if tg=='mirgu':
        d=n.str.extract(r'day(\d)')[0];F['car']='CAN-MIRGU car';F['role']=d.map({'2':'reference','3':'calibration'}).fillna('evaluation');F['family']=np.where(d.notna(),'normal',np.where(n.str.contains('masquerade'),'replaced',np.where(n.str.contains('replay'),'replay',np.where(n.str.startswith('Fuzzing_'),'fuzzing',np.where(n=='DoS_attack','flooding','injection')))))
        F['suitable']=F.family=='normal';R={'CAN-MIRGU car':list(F.key[F.role=='reference'])}
    elif tg=='road':
        import hashlib;a=n.str.startswith('ambient');o=sorted(n[a],key=lambda x:hashlib.sha256((x+'.log').encode()).hexdigest());r={k:['reference','calibration','evaluation'][j//4] for j,k in enumerate(o)};F['car']='ROAD car';F['role']=n.map(r).fillna('evaluation')
        F['family']=np.where(a,'normal',np.where(n.str.contains('accelerator'),'no injected frame',np.where(n.str.contains('masquerade'),'replaced',np.where(n.str.contains('fuzzing'),'fuzzing','injection'))));F['suitable']=F.family=='normal';R={'ROAD car':['road__'+k for k in o[:4]]}
    elif tg=='hcrl':
        g=n.str.split('~').str[0].replace('final_2nd','final_1st');c=n.map(lambda x:'Soul' if 'Soul' in x else 'Sonata' if 'onata' in x else 'Spark');F['car']=c;F['ref']=c+' '+g;af=n.str.contains('Attack_free');F['role']=np.where(af,'reference','evaluation');F['family']=np.where(af,'normal',np.where(n.str.contains('Flood'),'flooding',np.where(n.str.contains('Fuzz'),'fuzzing',np.where(n.str.contains('Replay'),'replay','injection'))));F['suitable']=F.role=='evaluation'
        R={k:list(F.key[(F.ref==k)&af]) for k in F.ref.unique()}
    elif tg=='comma':
        F['car']=n.str.split('~').str[0];F['unit']=F.car+' '+n.str.split('~').str[1];F['role']='evaluation';F['family']='normal';F['suitable']=True
        for c,g in F.groupby('car'):
            u=sorted(g.unit.unique());F.loc[F.unit==u[0],'role']='reference';F.loc[F.unit==u[1],'role']='calibration'
        R={c:list(g.key[g.role=='reference']) for c,g in F.groupby('car')}
    return F[['key','car','unit','type','family','role','suitable']+(['ref'] if 'ref' in F else [])],R
def features(tg,w):
    F,R=files(tg);F.to_csv(W+tg+'_roles.csv',index=False);k=F['ref'] if 'ref' in F else F.car
    with ProcessPoolExecutor(w) as ex:
        flat=[(c,x) for c,v in R.items() for x in v];r={}
        for (c,_),x in zip(flat,ex.map(ref,[x for _,x in flat])):r.setdefault(c,[]).append(x)
        r={c:B.merge(v) for c,v in r.items()};o=np.argsort([-os.path.getsize(W+f'npz/{x}.npz') for x in F.key]);use=[(F.key[i] if i in F.index else None,i) for i in F.index[o]]
        X=pd.concat([x for x in ex.map(sec,[(F.key[i],r[k[i]]) for _,i in use]) if x is not None]);X.to_parquet(W+tg+'_R.parquet')
        E=[(F.key[i],None) for _,i in use if F.role[i]=='evaluation'];first=lambda q:bool(One(q).y[One(q).arr[0]<B.WARM_UP_S].any());bad=[a for a,_ in E if first(a)];Z=[x for x in ex.map(sec,[e for e in E if e[0] not in bad]) if x is not None]
        pd.concat(Z).to_parquet(W+tg+'_Z.parquet');json.dump(dict(excluded_attack_in_first_30s=bad),open(W+tg+'_Z.json','w'),indent=1)
    print(tg,F.groupby(['role','family']).size().to_dict(),'rows R',len(X),'files excluded at level Z',len(bad),'of',len(E),flush=True)
def sources(feats):
    """name -> (detectors, medians, limits). FleetCAN: trainA/trainB, limit on its validation. Real: the transfer protocol section 5."""
    import d1_score as D;D.FEATURES=feats;out={}
    def fit(X):                                                              # repair 2: rules that need timing do not exist in the variant without timing
        d=D.fit(X);return d if 'early' in feats else {k:f for k,f in d.items() if k not in('timing and new-ID rule','timing alone')}
    for fl,n in(('comprehensive_TL','FleetCAN detailed'),('lightweight','FleetCAN lightweight')):
        X,med=D.load(WORK+'std',fl);d=fit(X);v=X[X.split.isin(['validationA','validationB'])&~X.attack];out[n]=(d,med,{k:D.limits(f(v)) for k,f in d.items()})
    F,_=files('ctt');X=pd.read_parquet(W+'ctt_R.parquet').merge(F,on='key');X['attack']=X.attack_frames>0;X['split']=X.role.map({'reference':'trainB','train':'trainA','calibration':'validationB'})
    def real(cars):
        x=X[X.car.isin(cars)&X.split.notna()].copy();x[feats]=x[feats].astype(float).replace([np.inf,-np.inf],np.nan);med=x[x.split=='trainB'][feats].median();x[feats]=x[feats].fillna(med);d=fit(x);v=x[x.split=='validationB'];return d,med,{k:D.limits(f(v)) for k,f in d.items()}
    for c in CARS:out['real, other cars than '+c]=real([k for k in CARS if k!=c]);out['real, same car '+c]=real([c])
    out['real, four cars']=real(CARS);return out
def apply(x,src,feats):
    d,med,_=src;z=x[feats].astype(float).replace([np.inf,-np.inf],np.nan).fillna(med);return {k:np.asarray(f(z),'float64') for k,f in d.items()}
def score(tgs,tags=('all','no timing')):
    import d1_score as D
    for tag,feats in(('all',ALL),('no timing',[f for f in ALL if f not in TIMING])):
        if tag not in tags:continue
        T=[t for t in tgs if tag=='all' or t in('road','mirgu','comma')]
        if not T:continue
        S=sources(feats);json.dump({k:v[2] for k,v in S.items()},open(W+f'limits_{tag.replace(" ","_")}.json','w'),indent=1)
        for tg in T:
            F,_=files(tg)
            for lv in 'RZ':
                X=pd.read_parquet(W+f'{tg}_{lv}.parquet').merge(F,on='key');X=X[X.role.isin(['evaluation','calibration'])].reset_index(drop=True);X['attack']=X.attack_frames>0;keep=['key','car','unit','type','family','role','suitable','sec','attack'];P=[]
                for c,g in X.groupby('car'):
                    use=[('FleetCAN detailed','fleet_d'),('FleetCAN lightweight','fleet_l')]+([('real, other cars than '+c,'real_other'),('real, same car '+c,'real_same')] if tg=='ctt' else [('real, four cars','real_other')]);r=g[keep].copy()
                    for s,q in use:
                        for k,v in apply(g,S[s],feats).items():
                            r[f'{q}|{k}']=v
                            for op,l in S[s][2][k].items():r[f'{q}|{k}|{op}']=np.float64(l)
                            cal=g.role.eq('calibration').to_numpy()&~g.attack.to_numpy()
                            if lv=='R' and cal.any():
                                for op,l in D.limits(v[cal]).items():r[f'{q}|{k}|C {op}']=l
                    P.append(r)
                P=pd.concat(P);P[P.role=='evaluation'].to_parquet(W+f'scores_{tg}_{lv}_{tag.replace(" ","_")}.parquet');print(tag,tg,lv,len(P),flush=True)
def synthetic():
    """real to synthetic: detectors of four real cars on the standard edition, detailed and lightweight vehicles"""
    import d1_score as D;S=sources(ALL)
    for fl in('comprehensive_TL','lightweight'):
        X,_=D.load(WORK+'std',fl);v=X[X.split.isin(['validationA','validationB'])&~X.attack];Z=X[X.split.isin(['T1','T2','T3','T4'])];r=Z[['session','vehicle','sec','split','attack','family','mode','new_model']].copy()
        for s,q in(('real, four cars','real'),(('FleetCAN detailed' if fl!='lightweight' else 'FleetCAN lightweight'),'fleet')):
            a,b=apply(Z,S[s],ALL),apply(v,S[s],ALL)
            for k in a:
                r[f'{q}|{k}']=a[k]
                for op,l in S[s][2][k].items():r[f'{q}|{k}|{op}']=l
                for op,l in D.limits(b[k]).items():r[f'{q}|{k}|C {op}']=l
        r.to_parquet(W+f'scores_synthetic_{fl}.parquet');print(fl,len(r),flush=True)
if __name__=='__main__':
    if sys.argv[1]=='features':features(sys.argv[2],int(sys.argv[3]))
    elif sys.argv[1]=='score':score(sys.argv[2].split(','),sys.argv[3:] or ('all','no timing'))
    else:synthetic()
