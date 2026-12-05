"""Does the 95% bootstrap interval for elasticity cover the truth? (seeded simulation)"""
import math
import random

from bondengine.demand import fit_elasticity

TRUE, TRIALS = -35.0, 1000

for n in (10, 40, 160):
    rng = random.Random(n)
    boot = hc1 = 0
    for _ in range(TRIALS):
        prices = [98.5 + 3 * rng.random() for _ in range(n)]
        quantities = [5000 * (p / 100) ** TRUE * math.exp(rng.gauss(0, 0.08)) for p in prices]
        fit = fit_elasticity(prices, quantities)
        boot += fit.ci_low <= TRUE <= fit.ci_high
        hc1 += abs(fit.elasticity - TRUE) <= 1.96 * fit.std_error
    print(f"n={n:<4} bootstrap 95% coverage {boot / TRIALS:.3f}   HC1 +/-1.96se {hc1 / TRIALS:.3f}")
