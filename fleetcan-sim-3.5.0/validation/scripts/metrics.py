"""Frozen measurement definitions for driving behaviour and CAN structure (real logs and simulated streams use the SAME code).
Grid 10 Hz. speed v [m/s]; acceleration a = (v(t+0.5s)-v(t-0.5s))/1s; jerk j = (a(t+0.5s)-a(t-0.5s))/1s.
'human' = no cruise control and no driver assistance engaged within +-2 s."""
import numpy as np, pandas as pd
def prep(D,meta,yaw_unit='deg'):
    t=D.t.to_numpy(); k=(t*10+1e-6).astype(int); g=D.assign(k=k).groupby('k'); G=pd.DataFrame({'v':g.v.mean()}); 
    for c in('brkP','gasP','cruise','ctrl','steer','gas','rpm','yaw','ax'):
        if c in D: G[c]=g[c].last()
    G=G.reindex(range(k.max()+1)).ffill(); n=len(G); v=G.v.to_numpy(float); a=np.full(n,np.nan); a[5:-5]=v[10:]-v[:-10]; j=np.full(n,np.nan); j[10:-10]=a[15:-5]-a[5:-15]
    G['a']=a; G['j']=j; eng=(G.cruise.astype(bool)|G.ctrl.astype(bool)).to_numpy(); e=np.convolve(eng,np.ones(41),'same')>0; G['human']=~e
    if 'steer' in G: G['yawc']=np.degrees(v*np.tan(np.radians(G.steer.astype(float)/meta['steerRatio']))/meta['wheelbase'])
    G['lat']=np.abs(np.radians((G.yawc if 'yawc' in G else G.yaw).astype(float))*v); return G
def events(G):
    """stops, launches, brake applications, pedal transfers, turns; only fully human windows"""
    v=G.v.to_numpy(); h=G.human.to_numpy(); a=G.a.to_numpy(); n=len(v); st=[];la=[];br=[];tu=[]
    slow=v<0.3; s=np.flatnonzero(slow[1:]&~slow[:-1])+1
    for i in s:
        w=slice(max(0,i-150),i+1)
        if v[w].max()>5 and h[w].all():
            q=np.flatnonzero(v[w]>5)[-1]+w.start; b=max(0,q-50); st.append((np.nanmin(a[b:i+1]) if i>b else np.nan, (i-q)/10))
    for i in np.flatnonzero(~slow[1:]&slow[:-1])+1:
        w=slice(i,min(n,i+80))
        if v[w].max()>5 and h[w].all(): la.append(np.nanmax(a[w]))
    if 'brkP' in G:
        b=G.brkP.astype(bool).to_numpy(); d=np.diff(np.r_[0,b.astype(int),0]); on=np.flatnonzero(d==1); off=np.flatnonzero(d==-1); gs=G.gasP.astype(bool).to_numpy() if 'gasP' in G and G.gasP.notna().all() else None
        for x,y in zip(on,off):
            if v[x]>1 and h[x:y].all():
                rel=np.nan
                if gs is not None:
                    p=np.flatnonzero(gs[max(0,x-50):x]); rel=(x-(max(0,x-50)+p[-1])-1)/10 if len(p) else np.nan
                br.append((x>0 and y<n,(y-x)/10,v[x],rel,np.nanmin(a[x:y]) if np.isfinite(a[x:y]).any() else np.nan))
    r=np.radians(np.nan_to_num((G.yawc if 'yawc' in G else G.yaw).to_numpy(float)))*0.1; H=np.cumsum(r); i=0
    while i+120<n:
        dh=H[min(i+100,n-1)]-H[i]
        if abs(dh)>np.radians(60) and h[i:i+100].all() and v[i:i+100].max()>2: tu.append((np.nanpercentile(G.lat.to_numpy()[i:i+100],98),v[i:i+100][np.argmax(G.lat.to_numpy()[i:i+100])])); i+=100
        else: i+=5
    return st,la,br,tu
def summarise(Gs,raw=None):
    """one dictionary of measures from the recordings of one vehicle or platform"""
    E=[events(G) for G in Gs]; st,la,br,tu=[sum((e[i] for e in E),[]) for i in range(4)]; X=pd.concat([G[G.human] for G in Gs]); o={}
    v=X.v; mv=v>0.5; o['human_min']=len(X)/600; o['km']=v.sum()*.1/1000; o['mean_speed_moving_kmh']=v[mv].mean()*3.6; o['still_share']=(~mv).mean()
    urb=mv&(v<16.7); a=X.a; o['urban_min']=urb.sum()/600
    for n,m in(('urban',urb),('all',mv)):
        for q in(1,5,50,95,99): o[f'a_{n}_p{q}']=a[m].quantile(q/100) if m.sum()>300 else np.nan
        o[f'a_{n}_sd']=a[m].std() if m.sum()>300 else np.nan; o[f'j_{n}_sd']=X.j[m].std() if m.sum()>300 else np.nan; o[f'j_{n}_absp99']=X.j[m].abs().quantile(.99) if m.sum()>300 else np.nan
    ac=urb&(a>0.2); o['share_accel_above_2.4']=(a[ac]>2.4).mean() if ac.sum()>100 else np.nan; dc=urb&(a<-0.2); o['share_decel_above_3']=(a[dc]<-3).mean() if dc.sum()>100 else np.nan
    o['n_stops']=len(st); o['stop_peak_decel_med']=np.median([-s[0] for s in st]) if len(st)>=5 else np.nan; o['n_launch']=len(la); o['launch_peak_acc_med']=np.median(la) if len(la)>=5 else np.nan
    if 'brkP' in X and X.brkP.notna().all():
        b=X.brkP.astype(bool); o['brake_still_share']=b[~mv].mean() if (~mv).sum()>100 else np.nan; o['brake_move_share']=b[mv].mean(); km=o['km']; o['brake_apps']=len(br); o['brake_per_km']=len(br)/km if km>1 else np.nan
        ukm=v[urb].sum()*.1/1000; o['brake_per_km_urban']=sum(x[2]<16.7 for x in br)/ukm if ukm>1 else np.nan; full=[x for x in br if x[0]]
        o['brake_dur_med_s']=np.median([x[1] for x in full]) if len(full)>=5 else np.nan; o['brake_dur_lt0.5s']=np.mean([x[1]<.5 for x in full]) if len(full)>=5 else np.nan
        o['a_when_braking_med']=a[b&mv].median() if (b&mv).sum()>100 else np.nan; o['brake_on_when_a_lt_-1.5']=b[mv&(a<-1.5)].mean() if (mv&(a<-1.5)).sum()>50 else np.nan; o['brake_on_when_a_-0.3_-0.8']=b[mv&a.between(-.8,-.3)].mean() if (mv&a.between(-.8,-.3)).sum()>50 else np.nan
        rel=[x[3] for x in br if np.isfinite(x[3])]; o['gas_to_brake_med_s']=np.median(rel) if len(rel)>=5 else np.nan
        if 'gasP' in X and X.gasP.notna().all(): gp=X.gasP.astype(bool); o['gas_and_brake_share']=(gp&b)[mv].mean(); o['gas_on_steady']=gp[mv&(a.abs()<.2)&(v>5)].mean() if (mv&(a.abs()<.2)&(v>5)).sum()>100 else np.nan; o['coast_share']=(~gp&~b)[mv].mean()
    o['n_turns']=len(tu); o['turn_peak_lat_med']=np.median([x[0] for x in tu]) if len(tu)>=5 else np.nan; o['lat_p99']=X.lat[mv].quantile(.99) if mv.sum()>300 else np.nan
    return o
GRID=np.array([5,10,12.5,15,16.67,20,25,30,40,50,60,80,100,120,150,200,250,300,400,500,600,750,1000,1500,2000,3000,4000,5000,10000.])
def structure(I,dur):
    """traffic structure of one bus in one recording"""
    I=I[I.n>=3]; n=I.n.to_numpy(float); p=n/n.sum(); o=dict(ids=len(I),rate=n.sum()/dur); ok=I.dlc.max()<=8; o['classic']=bool(ok)
    o['load_500k']=((n*(47+8*I.dlc)*1.1).sum()/dur/5e5) if ok else np.nan; o['entropy_norm']=-(p*np.log(p)).sum()/np.log(len(p)) if len(p)>1 else np.nan; s=np.sort(n); o['gini']=(2*np.arange(1,len(s)+1)-len(s)-1).dot(s)/(len(s)*s.sum())
    cy=(I.n>=30)&(I.near>=.9); per=I.period[cy]*1000; dev=per.map(lambda x:np.min(np.abs(GRID-x)/GRID)); o['cyclic_ids']=cy.mean(); o['noncyclic_frames']=n[~cy.to_numpy()].sum()/n.sum(); o['period_within_0.5pct']=(dev<.005).mean() if cy.any() else np.nan; o['n_period_classes']=per[dev<.005].map(lambda x:GRID[np.argmin(np.abs(GRID-x))]).nunique()
    o['static_ids']=(I.distinct==1).mean(); o['slow_ids']=((I.distinct>1)&(I.change<.05)).mean(); o['every_frame_ids']=(I.change>.95).mean(); o['counter4_ids']=(I.ctr4>.9).mean(); o['counter2_ids']=((I.ctr2>.9)&~(I.ctr4>.9)).mean(); o['const_bits_med']=I.const_bits.median(); o['dlc8_ids']=(I.dlc>=8).mean()
    b=(I.chg_move.notna()&I.chg_still.notna()&(I.distinct>1)); o['context_ids']=((I.chg_move-I.chg_still).abs()[b]>.1).mean() if b.sum()>=3 else np.nan; o['top10pct_share']=np.sort(n)[::-1][:max(1,round(len(n)*.1))].sum()/n.sum(); return o
