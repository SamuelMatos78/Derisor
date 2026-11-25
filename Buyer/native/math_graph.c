/* Evaluate the compiled multinomial DAG, not future game states. */
#include <math.h>
#include "../../human_data/buyer/generated/rounds.h"

int buyer_graph_abi(void) { return 1; }
const char *buyer_graph_id(void) { return GRAPH_DATA_ID; }
int buyer_graph_round(const double *scores, const double *weights, int bins, int hands, double target, double *out) {

    if (!scores || !weights || !out || bins<1 || bins>10 || hands<1 || hands>6 || !isfinite(target) || target<=0) return 0;

    double powers[10][7], mass=0, average=0;
    for (int i=0;i<bins;i++) {
        if (!isfinite(scores[i]) || scores[i]<0 || !isfinite(weights[i]) || weights[i]<0) return 0;

        mass+=weights[i];average+=scores[i]*weights[i];powers[i][0]=1;
        for (int j=1;j<=hands;j++) powers[i][j]=powers[i][j-1]*weights[i];
    }
    if (fabs(mass-1)>1e-8 || !isfinite(average)) return 0;
    double unused=0, clear=0, utility=0;
    for (int h=1;h<=hands;h++) {
        double probability=0;int can_fail=0,can_clear=0;
        unsigned int start=GRAPH_RANGES[bins][h][0], count=GRAPH_RANGES[bins][h][1];
        for (unsigned int r=start;r<start+count;r++) {
            const GraphMonomial *term=&GRAPH_TERMS[r];
            double p=term->coefficient, total=0;
            for (int i=0;i<bins;i++) {
                p*=powers[i][term->powers[i]];
                total+=scores[i]*term->powers[i];
            }
            if (total>=target) { probability+=p;if (p>0) can_clear=1; }
            else if (p>0) can_fail=1;
            if (h==hands) utility+=p*fmin(1,total/target);
        }
        probability=fmin(1,fmax(0,probability));
        if (!can_fail) probability=1;
        else if (!can_clear) probability=0;
        if (h<hands) unused+=probability;
        else clear=probability;
    }
    out[0]=clear;out[1]=unused;out[2]=hands-unused;
    out[3]=average*out[2];out[4]=fmin(1,fmax(0,utility));
    if (!isfinite(out[3])) return 0;
    return 1;
}

/* Order-statistic integral. State counts categories and at most two special
   replacements, never item layouts. Within a category, favorable names obey
   a finite-population hypergeometric law. Omen Globe and special exclusions
   remain conditional on the already generated category counts. */
#include <stdlib.h>
#include <string.h>

static long double choose_count(int n,int k) {
    if(k<0 || k>n)return 0;
    long double r=1;
    for(int i=1;i<=k;i++)r=r*(n-i+1)/i;
    return r;
}
static long double binomial_mass(int n,int k,long double p) {
    return choose_count(n,k)*powl(p,k)*powl(1-p,n-k);
}
int buyer_pack_value(const double *values,const int *sizes,const double *weights,
    const double *soul,const double *hole,const double *special,const double *fallback,
    int groups,int slots,int choices,int replacement,double forced,int has_forced,
    const double *levels,int level_count,double *out,double *tails) {
    if(!values||!sizes||!weights||!soul||!hole||!special||!fallback||!levels||!out||!tails ||
       groups<1||groups>2||slots<0||slots>8||choices<1||choices>8||level_count<0||
       !isfinite(forced)||forced<0||(replacement!=0&&replacement!=1))return 0;
    int stride[4]={1},dims=groups+2,base=slots+1,cells=1,offset[2]={0};
    long double total_weight=0;
    for(int i=0;i<dims;i++) {stride[i]=cells;cells*=base;}
    for(int g=0;g<groups;g++) {
        if(sizes[g]<0||sizes[g]>1024||!isfinite(weights[g])||weights[g]<0||
           !isfinite(soul[g])||soul[g]<0||soul[g]>1||!isfinite(hole[g])||hole[g]<0||hole[g]>1||
           !isfinite(fallback[g])||fallback[g]<0)return 0;
        total_weight+=weights[g];if(g)offset[g]=offset[g-1]+sizes[g-1];
        for(int i=0;i<sizes[g];i++)if(!isfinite(values[offset[g]+i])||values[offset[g]+i]<0)return 0;
    }
    for(int i=0;i<2;i++)if(!isfinite(special[i])||special[i]<0)return 0;
    if(fabsl(total_weight-1)>1e-9L)return 0;
    long double *law=calloc((size_t)cells,sizeof(*law)),*next=calloc((size_t)cells,sizeof(*next));
    if(!law||!next) {free(law);free(next);return 0;}law[0]=1;
    for(int d=0;d<slots;d++) {
        memset(next,0,(size_t)cells*sizeof(*next));
        for(int code=0;code<cells;code++)if(law[code]) {
            int ns=code/stride[groups]%base,nh=code/stride[groups+1]%base;
            for(int g=0;g<groups;g++)if(weights[g]) {
                long double s=(replacement||!ns)?soul[g]:0,h=(replacement||!nh)?hole[g]:0;
                next[code+stride[g]]+=law[code]*(weights[g]/total_weight)*(1-s)*(1-h);
                next[code+stride[groups]]+=law[code]*(weights[g]/total_weight)*s*(1-h);
                next[code+stride[groups+1]]+=law[code]*(weights[g]/total_weight)*h;
            }
        }
        long double *swap=law;law=next;next=swap;
    }
    memset(out,0,4*sizeof(*out));
    for(int t=0;t<level_count;t++) {
        double level=levels[t];if(!isfinite(level)||level<=0||(t&&level<=levels[t-1])) {free(law);free(next);return 0;}
        long double hits[2][9][9]={0};
        for(int g=0;g<groups;g++) {
            int n=sizes[g],k=0;
            for(int i=0;i<n;i++)k+=values[offset[g]+i]>=level;
            for(int c=0;c<=slots;c++) {
                if(replacement && n)for(int h=0;h<=c;h++)hits[g][c][h]=binomial_mass(c,h,(long double)k/n);
                else if(c<=n)for(int h=0;h<=c;h++)
                    hits[g][c][h]=choose_count(k,h)*choose_count(n-k,c-h)/choose_count(n,c);
                else hits[g][c][k+(c-n)*(fallback[g]>=level)]=1;
            }
        }
        long double expected=0,hit=0;
        for(int code=0;code<cells;code++)if(law[code]) {
            int a=code%base,b=groups==2?code/stride[1]%base:0;
            int fixed=(has_forced&&forced>=level)+(code/stride[groups]%base)*(special[0]>=level)+
                (code/stride[groups+1]%base)*(special[1]>=level);
            for(int h=0;h<=a;h++)for(int j=0;j<=b;j++) {
                long double p=law[code]*hits[0][a][h]*(groups==2?hits[1][b][j]:1);
                int count=fixed+h+j;
                expected+=p*(count<choices?count:choices);if(count)hit+=p;
            }
        }
        tails[t]=(double)expected;
        out[0]+=(level-(t?levels[t-1]:0))*(double)expected;
        if(!t) {out[1]=(double)hit;out[2]=(double)expected;}
    }
    for(int code=0;code<cells;code++)if(law[code])out[3]++;
    free(law);free(next);return 1;
}

/* Rank-absence Möbius transform: exact straight availability on a modified
   finite deck. Counts include duplicates; non-ranked cards stay in total. */
double buyer_straight_probability(const int *counts,int total,int draws,int needed,int shortcut) {
    if(!counts||total<0||draws<0||draws>total||(needed!=4&&needed!=5))return -1;
    int ranked=0;for(int i=0;i<13;i++) {if(counts[i]<0)return -1;ranked+=counts[i];}
    if(ranked>total)return -1;
    long double *mass=malloc(8192*sizeof(*mass));if(!mass)return -1;
    long double den=choose_count(total,draws);
    for(int mask=0;mask<8192;mask++) {
        int missing=0;for(int r=0;r<13;r++)if(mask&(1<<r))missing+=counts[r];
        mass[mask]=choose_count(total-missing,draws)/den;
    }
    for(int r=0;r<13;r++)for(int mask=0;mask<8192;mask++)if(!(mask&(1<<r)))mass[mask]-=mass[mask|(1<<r)];
    long double probability=0;
    for(int mask=0;mask<8192;mask++)if(mass[mask]>0) {
        int present=(~mask)&8191,run=0,last=-100,found=0;
        for(int rank=1;rank<=14;rank++) {
            int index=rank==1?12:rank-2;
            if(!(present&(1<<index)))continue;
            run=rank-last<=(shortcut?2:1)?run+1:1;last=rank;
            if(run>=needed)found=1;
        }
        if(found)probability+=mass[mask];
    }
    free(mass);return (double)fminl(1,fmaxl(0,probability));
}

/* Configured conjunctions. op: <, <=, ==, >=, >, != . No string evaluation,
   expression interpreter or policy-specific constant lives in the core. */
int buyer_policy_match(const double *left,const double *right,const int *ops,int count) {
    if(count<0||count>32||(!left&&count)||(!right&&count)||(!ops&&count))return -1;
    for(int i=0;i<count;i++) {
        double a=left[i],b=right[i];if(!isfinite(a)||!isfinite(b)||ops[i]<0||ops[i]>5)return -1;
        int yes=ops[i]==0?a<b:ops[i]==1?a<=b:ops[i]==2?a==b:ops[i]==3?a>=b:ops[i]==4?a>b:a!=b;
        if(!yes)return 0;
    }
    return 1;
}
