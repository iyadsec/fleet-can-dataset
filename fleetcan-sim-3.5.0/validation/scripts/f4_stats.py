"""Points 1 to 3 in full: driving against all generator versions with the proposed limits; traffic and payload measures against every usable platform. usage: f4_stats.py PART"""
import sys,os;ST=os.path.expanduser('~/validation/');sys.path[:0]=[ST+'stage3b/scripts',ST+'stage4/final'];from b1_select import *;import f0_data as G,f2_drive as F2
LIM=dict(a=1.56,j=1.80,st=1.57,la=1.47,tl=1.62,bd=1.48,bkm=2.26,still=2.05,stops=2.06);NAME=dict(a='acceleration',j='jerk',st='braking to a stop',la='launch',tl='sideways acceleration per turn',bd='brake length',bkm='brakes per km',still='time stationary',stops='stops per km')
part=sys.argv[1];pd.set_option('display.width',260);RC=F2.real_of('calibration');sc,wid=scale7(RC),ctx(RC)[1];R=F2.real_of(part);c9=(ctx(R)[0],wid);rng=np.random.default_rng(20261222);plat=collections.defaultdict(lambda:collections.defaultdict(list));[plat[p][d].append(x) for p,d,x in R];pl=list(plat)
sys.path.insert(0,D31);new=pd.read_pickle(ST+'stage3b/work/g2_drive.pkl');V={'3.0':pd.read_pickle(ST+'stage1/work/p1_compare.pkl')['M0'],'3.1':pd.read_pickle(ST+'stage2/work/q2_compare.pkl')['S0'],'3.2':pd.read_pickle(ST+'stage3a/work/g2_drive.pkl')['stage2'],'3.3.1':new['g331'],'final':new['g340']};T={};CI={}
for v,O in V.items():
    s,d=score9(S(O),[x for *_,x in R],sc,c9);T[v]=dict(MEAN=s,**d);b=[]
    for _ in range(300):
        RR=[(str(k),0,x) for k,i in enumerate(rng.integers(0,len(pl),len(pl))) for ds in [list(plat[pl[i]])] for j in rng.integers(0,len(ds),len(ds)) for x in plat[pl[i]][ds[j]]];s2,d2=score9(S([O[i] for i in rng.integers(0,len(O),len(O))]),[x for *_,x in RR],sc,(ctx(RR)[0],wid));b.append(dict(MEAN=s2,**d2))
    CI[v]=pd.DataFrame(b).quantile([.025,.975])
T=pd.DataFrame(T);print('DRIVING',part,'recordings',len(R),'models',len(pl),'cars',sum(len(v) for v in plat.values()),'| runs',{v:len(O) for v,O in V.items()});X=T.round(2).copy();X['final 95%']=['%.2f to %.2f'%tuple(CI['final'][k]) for k in X.index];X['proposed limit']=[LIM.get(k,np.nan) for k in X.index];X['classification (protocol v2.0 section 4)']=['' if k not in LIM else 'WITHIN' if CI['final'][k][.975]<=LIM[k] else 'OUTSIDE' if CI['final'][k][.025]>LIM[k] else 'INCONCLUSIVE' for k in X.index];X['value outside']=['' if k not in LIM else 'yes' if T['final'][k]>LIM[k] else 'no' for k in X.index];X.index=[NAME.get(k,k) for k in X.index];print(X.to_string())
print('physical description');print(pd.DataFrame({'real':describe([x for *_,x in R]),**{v:describe(S(O)) for v,O in V.items()}}).T.round(2).to_string())
import f3_struct as F3;from struct32 import M16
Z=F3.real_of(part);print('\nTRAFFIC AND PAYLOAD; recordings on classic CAN %d of %d'%(Z.classic.sum(),len(Z)));Z=Z[Z.classic.astype(bool)];Q=Z.groupby('platform').median(numeric_only=True);B=ST+'stage3b/work/pilot5/str/';Y=[]
for l in('P4l','P4c'):
    for r in pd.read_csv(B+f'meta_{l}.csv').itertuples():
        if 'HL' not in r.platform:Y.append(dict(type='detailed' if r.platform.startswith('compr') else 'lightweight',**F3.table(pd.read_parquet(B+f'ids/{r.key}.parquet'),60.),**{k[2:]:getattr(r,k) for k in r._fields if k.startswith('f_')}))
Y=pd.DataFrame(Y).groupby('type').median(numeric_only=True);sp=pd.read_csv(ST+'stage2/evidence/k3_spread.csv',index_col=0).iloc[:,0];o=[]
for k in [*M16,'ids','rate','load_500k','flips_per_frame']:
    q=Q[k].dropna();r=dict(measure=k,real_median=q.median(),real_min=q.min(),real_max=q.max(),detailed=Y[k]['detailed'],lightweight=Y[k]['lightweight'])
    if k in M16 and len(q)>1:
        for t in('detailed','lightweight'):
            e=(q-Y[k][t]).abs()/sp[k];bb=[e.sample(len(e),replace=True,random_state=int(i)).mean() for i in range(300)];r['distance '+t]=e.mean();r['95% '+t]='%.2f to %.2f'%tuple(np.quantile(bb,[.025,.975]))
    o.append(r)
O=pd.DataFrame(o);print('models',len(Q),list(Q.index));print(O.round(3).to_string());print('median distance, 16 measures:',O[['distance detailed','distance lightweight']].median().round(2).to_dict())
