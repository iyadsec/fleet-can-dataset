"""E5 and sensitivity. Pairs of attacks (or of vehicles in one harmless fleet event) in the same session; end-to-end campaign alarms from Task A detections. usage: a3_fleet.py CARD SCORES_PREFIX PACKAGE OUT"""
import sys,json,itertools;import numpy as np,pandas as pd;from stats7 import *;from sklearn.linear_model import LogisticRegression
CARD,PRE,PKG,OUT=sys.argv[1:5];card=json.load(open(CARD));FL=('lightweight','comprehensive_TL');rd=lambda n:pd.read_csv(f'{PKG}/ground_truth/{n}.csv',low_memory=False);spl=pd.read_csv(PKG+'/splits.csv');S=rd('sessions').merge(spl,on='session');A0=rd('attacks').merge(spl,on='session').merge(S[['session','clock_class','pair','scenario']],on='session');A=A0[(A0.status=='observed')&(A0.burst==0)];E=rd('benign_events');V=rd('vehicles')
A=A.assign(group=np.where(A.coordinated==True,A.campaign,A.lookalike_set)).dropna(subset=['group']);P=[]
for (s,g),x in A.groupby(['session','group']):
    r=x.iloc[0];co=bool(r.coordinated)
    for i,j in itertools.combinations(range(len(x)),2):
        a,b=x.iloc[i],x.iloc[j]
        P.append((s,r.split,r.fleet_type,r.clock_class,r['pair'],r.scenario,r.family,co,'campaign' if co else 'look-alike '+str(r.variant),str(r.pattern) if co else '',abs(a.start_local_ns-b.start_local_ns)/1e9,abs(np.log(max(a.duration_s,.1)/max(b.duration_s,.1))),a.recipe==b.recipe,a.vehicle==b.vehicle))
P=pd.DataFrame(P,columns='session split cars clock pair scenario family y kind pattern gap dur same_recipe same_vehicle'.split());P=P[~P.same_vehicle]
F=[]
ck={k:(g.sim0.to_numpy(),g.local0.to_numpy()/1e9-g.sim0.to_numpy()) for fl in FL for k,g in pd.read_parquet(f'{PRE}_{fl}.parquet',columns=['session','vehicle','sec','sim0','local0']).sort_values('sim0').groupby(['session','vehicle'])}   # each vehicle's own clock against simulation time, second by second
clock=lambda d:np.array([x+np.interp(x,*ck[s,v]) if (s,v) in ck else np.nan for s,v,x in zip(d.session,d.vehicle,d.start_s)])
fe=E[E.scope=='fleet'].merge(spl,on='session').merge(S[['session','clock_class']],on='session');fe['loc']=clock(fe);fe=fe.dropna(subset=['loc'])
e_=np.abs(A.start_local_ns/1e9-clock(A));print('own-clock conversion, error in s against start_local_ns: median',round(float(np.nanmedian(e_)),6),'largest',round(float(np.nanmax(e_)),6),'attacks',int(np.isfinite(e_).sum()))
for (s,e),x in fe.groupby(['session','event']):
    t=x['loc'].to_numpy()
    if len(t)>1:i,j=np.triu_indices(len(t),1);F.append(pd.DataFrame({'session':s,'split':x.split.iloc[0],'cars':x.fleet_type.iloc[0],'kind':'fleet event '+x.type.iloc[0],'gap':np.abs(t[i]-t[j]),'y':False}))
F=pd.concat(F) if F else pd.DataFrame(columns=['session','split','cars','kind','gap','y'])
T4=['T1','T2','T3','T4'];X=lambda d:np.c_[np.log1p(d.gap),d.dur];tr=P[P.split=='trainA'];lr=LogisticRegression().fit(X(tr),tr.y);P['start time']=-P.gap;P['pair model']=lr.decision_function(X(P));rows=[]
def au(name,d,m,by='session'):
    if not len(d) or d.y.all() or not d.y.any():return
    S_,s=np.unique(d[by],return_inverse=True);y=d.y.to_numpy(bool);z=d[m].to_numpy(float);n=len(S_);W=weights(n);R=Ranks(z[y],s[y],z[~y],s[~y],n);v=R.auroc(np.ones(y.sum(),bool),W);rows.append(dict(comparison=name,method=m,AUROC=v[0],lo=v[1],hi=v[2],campaign_pairs=int(y.sum()),other_pairs=int((~y).sum()),campaign_sessions=d.session[y].nunique(),other_sessions=d.session[~y].nunique(),resampled=by))
t=P[P.split.isin(T4)];t5=P[P.split=='T5'].dropna(subset=['pair'])
for m in('start time','pair model'):
    au('T5 twins (controlled)',t5,m,'pair');au('T1 to T4, look-alike sets',t,m)
    for v in('sep','ovl','cc'):au(f'T1 to T4, look-alike {v}',t[t.y|(t.kind=='look-alike '+v)],m)
    for f in sorted(t.family.unique()):au(f'T1 to T4, family {f}',t[t.family==f],m);au(f'T5 twins, family {f}',t5[t5.family==f],m,'pair')
    for c in sorted(P.clock.unique()):au(f'T5 twins, clock {c}',t5[t5.clock==c],m,'pair');au(f'T1 to T4, clock {c}',t[t.clock==c],m)
    for c in sorted(set(t5.pattern)-{''}):pp=set(t5[t5.pattern==c]['pair']);au(f'T5 twins, pattern {c}',t5[t5['pair'].isin(pp)],m,'pair')
    for c in FL:au(f'T5 twins, {c}',t5[t5.cars==c],m,'pair');au(f'T1 to T4, {c}',t[t.cars==c],m)
G=F.assign(**{'start time':-F.gap});c=t[t.y]
for k in ['all',*sorted(F.kind.unique())]:g=G[G.split.isin(T4)&((k=='all')|(G.kind==k))];au('T1 to T4, against harmless '+('fleet events' if k=='all' else k),pd.concat([c[['session','start time','y']],g[['session','start time','y']]]),'start time')
R=pd.DataFrame(rows)
R.to_csv(OUT+'_campaign_pairs.csv',index=False,float_format='%.6g');print('pair rows',len(R),'pair model coefficients (log start gap, duration ratio)',lr.coef_.round(3).tolist())
# S2: one cue at a time
C2=[]
for w,d,by in(('T1 to T4, look-alike sets',t,'session'),('T5 twins',t5,'pair')):
    for cue,z in(('same recipe',d.same_recipe.astype(float)),('start times close',-d.gap),('durations close',-d.dur)):
        for f in ['all',*sorted(d.family.unique())]:
            k=(d.family==f)|(f=='all');e=d[k].assign(z=z[k]);n0=len(rows);au(w,e,'z',by)
            if len(rows)>n0:C2.append(dict(rows.pop(),cue=cue,family=f))
pd.DataFrame(C2).drop(columns='method').to_csv(OUT+'_S2_cues.csv',index=False,float_format='%.6g')
# end to end: alarms at OP1 -> episodes -> campaign alarm if two vehicles start an episode within tau
TAU=[.5,1,2,5,10,30,60];ob=A0[(A0.status=='observed')];hrs=S.set_index('session').duration_s/3600;EE=[]
def episodes(Z,m,lim):
    z=Z.loc[Z[m]>lim,['session','vehicle','sec','local0','sim0']].sort_values(['session','vehicle','sec']);new=(z.session!=z.session.shift())|(z.vehicle!=z.vehicle.shift())|(z.sec-z.sec.shift()>5);return z[new].assign(t=lambda d:d.local0/1e9)
def close(e,tau):                                                              # vehicles whose episode start is within tau of another vehicle's
    e=e.sort_values('t');t,v=e.t.to_numpy(),e.vehicle.to_numpy();hit=np.zeros(len(e),bool)
    for i in range(len(t)):
        j=i+1
        while j<len(t) and t[j]-t[i]<=tau:
            if v[j]!=v[i]:hit[i]=hit[j]=True
            j+=1
    return e[hit]
def judge(e,ss,tau):
    out=[]
    for s in ss:
        h=close(e[e.session==s],tau) if s in have else e.iloc[:0];a=ob[(ob.session==s)&(ob.coordinated==True)];r=dict(session=s,campaign=len(a)>0,alarm=len(h)>0,found=False,event_false=0,events=0)
        for c,g in a.groupby('campaign'):
            m=h.merge(g[['vehicle','start_s','end_s']],on='vehicle');m=m[(m.sim0+1>=m.start_s)&(m.sim0<=m.end_s)];r['found']|=len(close(m,tau).vehicle.unique())>=2 if len(m) else False
        b=E[(E.session==s)&(E.scope=='fleet')];r['events']=b.event.nunique()
        for c,g in b.groupby('event'):
            m=h.merge(g[['vehicle','start_s','duration_s']],on='vehicle');m=m[(m.sim0+1>=m.start_s)&(m.sim0<=m.start_s+m.duration_s)];r['event_false']+=len(m) and close(m,tau).vehicle.nunique()>=2
        out.append(r)
    return pd.DataFrame(out)
for m in('timing and new-ID rule','random forest','XGBoost'):
    ep=pd.concat([episodes(pd.read_parquet(f'{PRE}_{fl}.parquet',columns=['session','vehicle','sec','local0','sim0',m]),m,card[fl]['limits'][m]['OP1']) for fl in FL]);have=set(ep.session);sel=[]
    for tau in TAU:j=judge(ep,spl[spl.split.isin(['validationA','validationB'])].session,tau);sel.append((j[j.campaign].found.mean()-j[~j.campaign].alarm.mean(),-tau))
    tau=-max(sel)[1]
    for name,ss in(('T1 to T4',spl[spl.split.isin(T4)].session),('T5 coordinated',S[(S.split=='T5')&(S.pair_role=='coordinated')].session),('T5 independent',S[(S.split=='T5')&(S.pair_role=='independent')].session)):
        j=judge(ep,ss,tau);n=len(j);W=weights(n);co=j.campaign.to_numpy(float);f=share(j.found.to_numpy(float)*co,co,W);fa=share(j.alarm*(1-co),1-co,W);ev=share(j.event_false.to_numpy(float),j.events.to_numpy(float),W);h=j.session.map(hrs).to_numpy();EE.append(dict(detector=m,tau_s=tau,sessions=name,campaign_sessions=int(co.sum()),campaigns_found=f[0],found_lo=f[1],found_hi=f[2],other_sessions=int(n-co.sum()),other_sessions_with_campaign_alarm=fa[0],fa_lo=fa[1],fa_hi=fa[2],session_hours_other=(h*(1-co)).sum(),harmless_fleet_events=int(j.events.sum()),events_with_false_campaign=ev[0],ev_lo=ev[1],ev_hi=ev[2]))
pd.DataFrame(EE).to_csv(OUT+'_end_to_end.csv',index=False,float_format='%.6g');print('end-to-end rows',len(EE))
# descriptive sensitivity of single-vehicle detection
sz=S.assign(offline=np.where(S.dynamic_membership.astype(bool),'some vehicles offline','all online'),fleet=S.vehicles.astype(str)).set_index('session');Q=[]
pat=ob.drop_duplicates('attack').set_index('attack').pattern
for fl in FL:
    for m in('timing and new-ID rule','random forest','XGBoost','signal check'):
        Z=pd.read_parquet(f'{PRE}_{fl}.parquet',columns=['session','split','attack','attack_id',m]);Z=Z[Z.split.isin(T4)&Z[m].notna()];lim=card[fl]['limits'][m]['OP1'];h=Z[m].to_numpy()>lim
        for by in('clock_class','offline','fleet','road_network','scenario','campaign pattern'):
            L=Z.session.map(sz[by]).to_numpy(object) if by!='campaign pattern' else Z.attack_id.map(pat).to_numpy(object)
            for v in sorted({x for x in L if isinstance(x,str)}):
                k=L==v;U,s=np.unique(Z.session[k],return_inverse=True);n=len(U);W=weights(n);y=Z.attack.to_numpy()[k];hh=h[k];r=share(np.bincount(s[y],hh[y],minlength=n),np.bincount(s[y],minlength=n).astype(float),W);f=share(np.bincount(s[~y],hh[~y],minlength=n),np.bincount(s[~y],minlength=n).astype(float),W);Q.append(dict(cars=fl,method=m,setting=by,value=v,sessions=n,attacked_sessions=len(np.unique(s[y])),recall=r[0],recall_lo=r[1],recall_hi=r[2],false_per_1000=1000*f[0],false_lo=1000*f[1],false_hi=1000*f[2]))
pd.DataFrame(Q).to_csv(OUT+'_sensitivity.csv',index=False,float_format='%.6g');print('sensitivity rows',len(Q))
