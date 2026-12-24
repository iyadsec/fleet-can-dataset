"""Structure decision of Amendment 10 section 4.4 (rule of Amendment 4: median distance below AND at least 9 of 16 closer, ties count as not closer). usage: g4_struct.py calibration|development_3"""
import sys,os;sys.path[:0]=[os.path.expanduser('~/validation/'+x) for x in('stage2/scripts','stage4/final')];from struct32 import *;import f0_data as G
REF={'calibration':dict(TL=['TOYOTA_CAMRY','TOYOTA_AVALON_2019','TOYOTA_SIENNA','LEXUS_RX_TSS2'],HL=['HONDA_ACCORD','HONDA_CRV_5G','HONDA_INSIGHT','HONDA_ODYSSEY','HONDA_PILOT']),'sealedA':dict(TL=['LEXUS_ES_TSS2','LEXUS_NX_TSS2','TOYOTA_HIGHLANDER_TSS2'],HL=[]),'sealedB':dict(TL=[],HL=[]),'rehearsal':dict(TL=['TOYOTA_RAV4_TSS2_2023','TOYOTA_PRIUS_TSS2','TOYOTA_CAMRY_TSS2','TOYOTA_RAV4_TSS2_2022','LEXUS_RX','TOYOTA_RAV4_PRIME'],HL=[])}
def real_of(part):
    d,ff,_=G.where(part);X=pd.read_csv(ff).set_index('key');o=[]
    for r in G.metas(part):
        if r['key'] not in X.index:continue
        I=pd.read_parquet(d+f"ids/{r['key']}.parquet");c=I[I.id.isin(MAIN.get(r['sig_brkp'].split('/')[0],[]))].sort_values('n');b=int(c.bus.iloc[-1]) if len(c) else int(I.groupby('bus').n.sum().idxmax());o.append(dict(platform=r['platform'],**table(I[I.bus==b],r['dur_s']),**X.loc[r['key']].drop(['platform','device']).to_dict()))
    return pd.DataFrame(o)
if __name__=='__main__':
    part=sys.argv[1];B=ST+'stage3b/work/pilot5/str/';pd.set_option('display.width',220);X=[]
    for l in('P4l','P4c'):
        for r in pd.read_csv(B+f'meta_{l}.csv').itertuples():X.append(dict(fam=r.platform,session=r.session,**table(pd.read_parquet(B+f'ids/{r.key}.parquet'),60.),**{k[2:]:getattr(r,k) for k in r._fields if k.startswith('f_')}))
    X=pd.DataFrame(X);S=X.groupby('fam').median(numeric_only=True);D=real_of(part);print('recordings per platform; classic CAN:');print(D.groupby('platform').classic.agg(['size','mean']).to_string());D=D[D.classic.astype(bool)];R=D.groupby('platform').median(numeric_only=True);sp=pd.read_csv(ST+'stage2/evidence/k3_spread.csv',index_col=0).iloc[:,0];rng=np.random.default_rng(20261221);out=[]
    for c,l in(('TL','profile_B'),('HL','profile_F')):
        f='comprehensive_'+c;pl=[p for p in R.index if p in REF[part][c]] if part!='calibration' else [p for p in R.index if any(q in p for q in REF[part][c])];print('\n====',f,'usable reference platforms',pl)
        if part!='calibration' and len(pl)<3:print('NO DECISION: fewer than 3 platforms');continue
        T,o=decide(S.loc[f],S.loc[l],R.loc[pl],sp);tie=(T.d_comp-T.d_light).abs()<1e-9;n=[]
        for _ in range(300):ss=rng.choice(X.session.unique(),X.session.nunique());Y=pd.concat([X[X.session==s] for s in ss]).groupby('fam').median(numeric_only=True);n.append(decide(Y.loc[f],Y.loc[l],R.loc[pl],sp)[1])
        n=pd.DataFrame(n);print('RULE',o,'| same decision in %.0f%% of session resamples, closer %d to %d'%(100*(n.kept==o['kept']).mean(),n.closer.quantile(.025),n.closer.quantile(.975)));print('reported only, cannot change the decision: ties',list(T.index[tie]),'| closer of the decided ones %d of %d'%(T.closer.sum(),(~tie).sum()),'| single platforms',{p:(decide(S.loc[f],S.loc[l],R.loc[[p]],sp)[1]['closer'],decide(S.loc[f],S.loc[l],R.loc[[p]],sp)[1]['kept']) for p in pl});print(T.round(3).to_string());k=['ids','rate','load_500k','counter2_ids','counter4_ids','flips_per_frame','cooc_avoid','cochange_ids'];print(pd.DataFrame({'reference':R.loc[pl,k].mean(),'light':S.loc[l,k],'comp':S.loc[f,k]}).round(3).to_string());out.append(T.assign(profile=f))
        if c=='TL':                                                                  # protocol v2.0 section 4: interval of the median distance for the structure limit 1.24, resampling simulated sessions, reference models, then their recordings
            DD=D[D.platform.isin(pl)];m=[]
            for _ in range(300):
                ss=rng.choice(X.session.unique(),X.session.nunique());Y=pd.concat([X[X.session==s] for s in ss]).groupby('fam').median(numeric_only=True)
                RR=pd.DataFrame([DD[DD.platform==p].sample(int((DD.platform==p).sum()),replace=True,random_state=int(rng.integers(1<<30))).median(numeric_only=True) for p in rng.choice(pl,len(pl))]).reset_index(drop=True)
                m.append(decide(Y.loc[f],Y.loc[l],RR,sp)[1]['median_comp'])
            lo,hi=np.quantile(m,[.025,.975]);L=1.24;print('STRUCTURE LIMIT (protocol v2.0): median distance %.2f, 95%% %.2f to %.2f, limit %.2f ->'%(o['median_comp'],lo,hi,L),'WITHIN' if hi<=L else 'OUTSIDE' if lo>L else 'INCONCLUSIVE','| value outside:','yes' if o['median_comp']>L else 'no')
    pd.concat(out).to_csv(G.E3+f'g4_structure_{part}.csv')
