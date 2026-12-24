"""Amendment 10 section 3. K0 = 3.3.1; K1 = slowdowns only on town roads; K2 = K1 + smooth preferred speed. Calibration cars only.
usage: b1b_select.py fit | compare"""
import sys,os;H=os.path.expanduser('~/validation/');sys.path[:0]=[H+'stage3b/scripts',H+'stage3a/scripts']
import importlib.util as U;sp=U.spec_from_file_location('a3sel',H+'stage3a/scripts/b1_select.py');A3=U.module_from_spec(sp);sp.loader.exec_module(A3);sys.modules['b1_select_3a']=A3;globals().update({k:v for k,v in vars(A3).items() if not k.startswith('__')});from bands import bands
E4=ST+'stage3b/evidence/'
def P33():p={k:v['value'] for k,v in yaml.safe_load(os.popen(f'git -C {D31} show 0a411c6:config/v32/parameters.yaml').read()).items()};return dict(model=p['mobility'],netdir=D31+'/sumo/network/v33',turn_weight=p['route']['turn_weight'],bg=0.)
def cand(c,s):
    d=json.loads(json.dumps(P33()));m=d['model'];m['slowdowns']=dict(per_min=round(s['rate'],2),depth=round(s['depth'],3),length_s=round(s['length'],1),below_limit_kmh=60);m['speed_drift']=dict(sd_log=round(s['sd'],3),tau_s=round(s['dt'],1),**({'smooth':True} if c=='K2' else {}));return d
DIM=dict(rate=(.8,4.),depth=(.08,.30),length=(4.,10.),sd=(.01,.08),dt=(10,45))
def full(O,c,R9):
    b=brief(O,c,R9);x=S(O);z=bands(x);j=cat(x,'bd');return dict(b,town=z['town'],fast=z['fast'],under1=(j<1).mean())
if __name__=='__main__':
    pd.set_option('display.width',260,'display.max_columns',60);R,R9=load()
    with Pool(int(os.environ.get('W','9'))) as P:
        if sys.argv[1]=='fit':
            L=lhs(np.random.default_rng(20261222),30,DIM);rows=[];print(pd.DataFrame([full(P.map(sim32,jobs(P33(),[201000]),chunksize=1),'K0',R9)]).round(2).to_string(),flush=True)
            for c in('K1','K2'):
                O=P.map(sim32,[j for s in L for j in jobs(cand(c,s),[201000])],chunksize=2)
                for i,s in enumerate(L):rows.append(dict(full(O[6*i:6*i+6],c,R9),i=i,**s,job=json.dumps(cand(c,s))))
                F=pd.DataFrame([r for r in rows if r['cand']==c]);print(c,'removed by physical checks',(F.breach.map(len)>0).sum(),F.breach.explode().value_counts().to_dict());print(F.drop(columns='job').sort_values('score').head(8).round(2).to_string(),flush=True)
            pd.DataFrame(rows).to_csv(E4+'b1_fit.csv',index=False)
        else:
            F=pd.read_csv(E4+'b1_fit.csv');SD=[211000,212000,213000,214000];OUT={'K0':P.map(sim32,jobs(P33(),SD),chunksize=1)};J={'K0':P33()}
            for c in('K1','K2'):
                for _,r in F[(F.cand==c)&(F.breach=='[]')].sort_values('score').iterrows():
                    j=json.loads(r.job);O=P.map(sim32,jobs(j,SD),chunksize=1);b=brief(O,c,R9)
                    if b['breach']:print(c,'setting',r.i,'removed:',b['breach'],flush=True);continue
                    OUT[c]=O;J[c]=j;print(c,'setting',r.i);break
            rng=np.random.default_rng(7);n=24;idx=[rng.integers(0,n,n) for _ in range(200)];rows=[]
            for c,O in OUT.items():
                f=[score9(S([O[i] for i in ii]),*R9)[0] for ii in idx];g=[score9(S([OUT['K0'][i] for i in ii]),*R9)[0] for ii in idx];d=np.array(f)-g;rows.append(dict(full(O,c,R9),se=np.std(f),lo=np.quantile(d,.025),hi=np.quantile(d,.975)))
            print(pd.DataFrame(rows).round(2).to_string());print(pd.DataFrame({'real':describe(R9[0]),**{c:describe(S(O)) for c,O in OUT.items()}}).T.round(2).to_string());print('real bands',bands(R9[0]));json.dump(J,open(E4+'b1_jobs.json','w'),indent=1)
