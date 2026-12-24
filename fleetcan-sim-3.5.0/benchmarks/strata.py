"""Strata of normal seconds , from ground truth only."""
import numpy as np,pandas as pd
KIND={'diag_session':'B-diag','ecu_reset':'B-reset','sensor_dropout':'B-drop','bus_load_spike':'B-spike','ota_rollout':'F-rollout','mode_change':'F-mode','scheduled_poll':'F-poll'};ORDER=['B-diag','B-reset','B-drop','B-spike','F-rollout','F-mode','F-poll'];MARGIN=5.
def strata(R,pkg):
    """R: session, vehicle, sim0, sim1, attack, event_driven. Returns one label per row; attacked seconds get 'attacked'; seconds within 5 s of an attack or event get 'margin'."""
    E=pd.read_csv(pkg+'/ground_truth/benign_events.csv');A=pd.read_csv(pkg+'/ground_truth/attacks.csv',low_memory=False);A=A[A.status=='observed'];s=set(R.session.unique());E=E[E.session.isin(s)];A=A[A.session.isin(s)]
    out=np.full(len(R),'',object);near=np.zeros(len(R),bool);a,b=R.sim0.to_numpy(),R.sim1.to_numpy();G=R.groupby(['session','vehicle']).indices;L=[[] for _ in ORDER]
    for x in E.itertuples():
        i=G.get((x.session,x.vehicle))
        if i is None:continue
        e=x.start_s+x.duration_s;near[i[(b[i]>=x.start_s-MARGIN)&(a[i]<=e+MARGIN)]]=True;L[ORDER.index(KIND[x.type])].append(i[(b[i]>=x.start_s)&(a[i]<=e)])
    for x in A.itertuples():
        i=G.get((x.session,x.vehicle))
        if i is not None:near[i[(b[i]>=x.start_s-MARGIN)&(a[i]<=x.end_s+MARGIN)]]=True
    for n,l in reversed(list(zip(ORDER,L))):
        if l:out[np.concatenate(l)]=n
    free=out=='';hit=pd.MultiIndex.from_frame(R[['session','vehicle']]).isin(pd.MultiIndex.from_frame(A[['session','vehicle']]));sess=R.session.isin(A.session.unique()).to_numpy()
    out[free&near]='margin';r=free&~near;out[r&sess&~hit]='N-attack-session';r&=~(sess&~hit);out[r]=np.where(R.event_driven.to_numpy()[r],'E-event','P-ordinary');out[R.attack.to_numpy()]='attacked';return out
