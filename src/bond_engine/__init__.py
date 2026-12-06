from decimal import getcontext

# 1/360 and 1/365 are non-terminating in base 10; the default 28-digit context
# can disagree in its last digit between a chained sum of divisions and a
# single combined division (pure finite-precision rounding, not a logic bug).
# A higher precision pushes that disagreement far past any digit a financial
# output boundary would ever round to, per CLAUDE.md's "avoid rounding
# intermediate calculations unnecessarily" mandate.
getcontext().prec = 50
