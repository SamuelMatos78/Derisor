#ifndef DERISOR_POLICY_H
#define DERISOR_POLICY_H
/* Work limits, not probability thresholds. Override with CPPFLAGS=-D... . */
#ifndef REDRAW_EXACT_LIMIT
#define REDRAW_EXACT_LIMIT 128
#endif
#ifndef REDRAW_EXACT_BUDGET
#define REDRAW_EXACT_BUDGET 20000
#endif
#define POLICY_EPSILON 1e-12
/* Numerical resolution/work budgets, never purchase/discard thresholds. */
#ifndef REDRAW_SCORE_BINS
#define REDRAW_SCORE_BINS 64
#endif
#ifndef REDRAW_RESOURCE_WORK
#define REDRAW_RESOURCE_WORK 2000000
#endif
#endif
