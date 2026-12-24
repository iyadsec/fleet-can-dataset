"""E6 six-way overlap audit and E7 unseen attack targets. usage: a4_overlap.py OUT NAME=FRAMES_PREFIX[,PREFIX...]:PACKAGE ... ; E7 needs --e7 SCORES_PREFIX:FRAMES_PREFIX:PACKAGE:CARD:NAME (repeatable)"""
import sys,json,itertools;import numpy as np,pandas as pd;from stats7 import *
OUT=sys.argv[1];ar=sys.argv[2:];e7=[ar[i+1] for i,a in enumerate(ar) if a=='--e7'];ed=[a for a in ar if '=' in a and not a.startswith('--')];rows=[]
def target(A):return (A.family=='malfunction')|((A.family=='fuzzy')&(A['mode']=='payload'))|((A.family=='flooding')&(A['mode']=='own_target'))
def frames(pres,pkg):
    a=pd.concat([pd.read_parquet(p+'_attackframes.parquet') for p in pres]).drop_duplicates('attack');T=pd.read_csv(pkg+'/ground_truth/attacks.csv',low_memory=False).dropna(subset=['attack']);return a.merge(T[['attack','family','mode','recipe']],on='attack').merge(pd.read_csv(pkg+'/splits.csv'),on='session')
for e in ed:
    nm,r=e.split('=');pr,pkg=r.split(':');sp=pd.read_csv(pkg+'/splits.csv');A=frames(pr.split(','),pkg);I=pd.concat([pd.read_parquet(p+'_ids.parquet',columns=['session','vehicle','can_id']) for p in pr.split(',')]).merge(sp,on='session');V=pd.read_csv(pkg+'/ground_truth/vehicles.csv').merge(sp,on='session');S=pd.read_csv(pkg+'/ground_truth/sessions.csv').merge(sp,on='session');C=pd.read_csv(pkg+'/ground_truth/campaigns.csv').merge(sp,on='session');AT=pd.read_csv(pkg+'/ground_truth/attacks.csv',low_memory=False).merge(sp,on='session')
    A['tgt']=target(A)
    for fl in sorted(sp.fleet_type.unique()):
        g=lambda d,s:d[(d.fleet_type==fl)&(d.split==s)];sets={s:dict(ids=set(g(I,s).can_id),tid={x for z in g(A[A.tgt],s).ids for x in z},rec={x for x in g(AT,s).recipe.dropna() if x[0]=='C'},car=set(g(V,s).car),seed=set(g(S,s).seed),ses=set(g(S,s).session),sch=set(g(C,s).timing.dropna())) for s in sorted(sp[sp.fleet_type==fl].split.unique())}
        for a,b in itertools.combinations(sets,2):
            x,y=sets[a],sets[b];at=g(A[A.tgt],b);tr=x['tid'];rows.append(dict(edition=nm,cars=fl,a=a,b=b,benign_ids_jaccard=len(x['ids']&y['ids'])/max(1,len(x['ids']|y['ids'])),target_ids_a=len(x['tid']),target_ids_b=len(y['tid']),target_ids_shared=len(x['tid']&y['tid']),id_targeted_attacks_b=len(at),share_of_b_attacks_on_target_seen_in_a=np.mean([bool(set(z)&tr) for z in at.ids]) if len(at) else np.nan,specific_recipes_shared=len(x['rec']&y['rec']),car_instances_shared=len(x['car']&y['car']),seeds_shared=len(x['seed']&y['seed']),sessions_shared=len(x['ses']&y['ses']),campaign_schedules_shared=len(x['sch']&y['sch'])))
O=pd.DataFrame(rows);O.to_csv(OUT+'_overlap.csv',index=False,float_format='%.6g');z=O[['specific_recipes_shared','car_instances_shared','seeds_shared','sessions_shared','campaign_schedules_shared']];print('pairs of partitions',len(O),'| zero-tolerance categories, sum over pairs:',z.sum().to_dict())
r7=[]
for e in e7:
    sc,fr,pkg,card,nm,trn,trp=e.split(':');fl='lightweight';card=json.load(open(card))[fl]['limits'];TR=frames([trn],trp);TR=TR[(TR.fleet_type==fl)&TR.split.isin(['trainA','validationA'])&target(TR)];seen={x for z in TR.ids for x in z};A=frames(fr.split(','),pkg);A=A[(A.split=='T2')&(A.fleet_type==fl)];A['kind']=np.where(~target(A),'not aimed at one ID',np.where([bool(set(z)&seen) for z in A.ids],'seen target ID','unseen target ID'))
    for m in('timing and new-ID rule','isolation forest','logistic regression','random forest','gradient boosting','XGBoost'):
        Z=pd.read_parquet(f'{sc}_{fl}.parquet',columns=['session','vehicle','split','new_model','attack','attack_id','family',m]);Z=Z[Z.split=='T2'].copy();Z['kind']=Z.attack_id.map(A.set_index('attack').kind)
        for w,k0 in(('new models',Z.new_model),('known models',~Z.new_model)):
            Y=Z[k0];U,s=np.unique(Y.session,return_inverse=True);n=len(U);W=weights(n);h=Y[m].to_numpy()>card[m]['OP1'];y=Y.attack.to_numpy();fa=share(np.bincount(s[~y],h[~y],minlength=n),np.bincount(s[~y],minlength=n).astype(float),W);R=Ranks(Y[m].to_numpy(float)[y],s[y],Y[m].to_numpy(float)[~y],s[~y],n)
            for kd in('unseen target ID','seen target ID','not aimed at one ID'):
                for f in('all','flooding','fuzzy','malfunction','replay'):
                    k=y&(Y.kind==kd).to_numpy()&((f=='all')|(Y.family==f).to_numpy())
                    if not k.any():continue
                    a=share(np.bincount(s[k],h[k],minlength=n),np.bincount(s[k],minlength=n).astype(float),W);E_=pd.DataFrame({'a':Y.attack_id.to_numpy()[k],'h':h[k]}).groupby('a').h.max();au=R.auroc(k[y],W);r7.append(dict(set=nm,vehicles=w,target=kd,family=f,method=m,sessions=len(np.unique(s[k])),attacks=len(E_),seconds=int(k.sum()),recall=a[0],lo=a[1],hi=a[2],found=E_.mean(),AUROC=au[0],AUROC_lo=au[1],AUROC_hi=au[2],false_per_1000=1000*fa[0],false_lo=1000*fa[1],false_hi=1000*fa[2],rankable=len(np.unique(s[k]))>=10))
if r7:pd.DataFrame(r7).to_csv(OUT+'_unseen_ids.csv',index=False,float_format='%.6g');print('unseen rows',len(r7),'target IDs attacked in training and validation',len(seen))
