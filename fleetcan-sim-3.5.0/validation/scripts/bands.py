"""Brake applications per km, by the speed at which braking began. Works on the stored summaries: nb, nub, km, ukm."""
import numpy as np
def bands(S):
    u,n,k,uk=(sum(x[a] for x in S) for a in('nub','nb','km','ukm'));return dict(town=u/uk,fast=(n-u)/(k-uk),town_share=uk/k)
