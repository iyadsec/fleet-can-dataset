import pandas as pd
def frames(pres,pkg):
    a=pd.concat([pd.read_parquet(p+'_attackframes.parquet') for p in pres]).drop_duplicates('attack');T=pd.read_csv(pkg+'/ground_truth/attacks.csv',low_memory=False).dropna(subset=['attack']);return a.merge(T[['attack','family','mode','recipe']],on='attack').merge(pd.read_csv(pkg+'/splits.csv'),on='session')
