#include <assert.h>
#include <math.h>
#include <stdio.h>
int buyer_graph_round(const double *, const double *, int, int, double, double *);
int buyer_pack_value(const double *,const int *,const double *,const double *,const double *,const double *,const double *,int,int,int,int,double,int,const double *,int,double *,double *);
double buyer_straight_probability(const int *,int,int,int,int);
int buyer_policy_match(const double *,const double *,const int *,int);
static void direct_math_checks(void) {
    double values[]={0,0,0,1,10},weight[]={1},zero[]={0,0},fallback[]={0},levels[]={1,10},out[4],tails[2];
    int sizes[]={5};
    assert(buyer_pack_value(values,sizes,weight,zero,zero,zero,fallback,1,3,1,0,0,0,levels,2,out,tails));
    assert(fabs(out[0]-6.3)<1e-12);
    assert(buyer_pack_value(values,sizes,weight,zero,zero,zero,fallback,1,3,2,0,0,0,levels,2,out,tails));
    assert(fabs(out[0]-6.6)<1e-12);
    double v[]={1,2},w[]={.8,.2},soul[]={.25,.25},hole[]={0,.5},special[]={3,4},fb[]={1,2},lv[]={1,2,3,4},tail[4];
    int n[]={1,1};
    for(int r=0;r<2;r++) {
        assert(buyer_pack_value(v,n,w,soul,hole,special,fb,2,8,8,r,3,1,lv,4,out,tail));
        assert(fabs(out[1]-1)<1e-12 && fabs(out[2]-8)<1e-12);
    }
    int ranks[13]={2,2,2,2,2};
    assert(fabs(buyer_straight_probability(ranks,10,5,5,0)-32.0/252)<1e-12);
    assert(buyer_straight_probability(ranks,10,0,5,0)==0);
    assert(buyer_straight_probability(ranks,9,5,5,0)<0);
    double a[]={10,5},b[]={5,5};int ops[]={4,2};
    assert(buyer_policy_match(a,b,ops,2)==1);ops[1]=0;
    assert(buyer_policy_match(a,b,ops,2)==0);
    assert(buyer_policy_match(a,b,ops,33)==-1);
}
int main(void) {
    direct_math_checks();
    double scores[11], weights[11], out[5];
    for (int n=1;n<=10;n++) {
        for (int i=0;i<n;i++) {scores[i]=i*17;weights[i]=1.0/n;}
        for (int h=1;h<=6;h++) {
            assert(buyer_graph_round(scores,weights,n,h,180,out));
            for (int i=0;i<5;i++) assert(isfinite(out[i]));
            assert(out[0]>=0 && out[0]<=1 && out[1]>=0 && out[1]<=h-1);
            assert(out[2]>=1 && out[2]<=h && out[4]>=0 && out[4]<=1);
        }
    }
    assert(!buyer_graph_round(NULL,weights,1,1,10,out));
    assert(!buyer_graph_round(scores,weights,11,1,10,out));
    assert(!buyer_graph_round(scores,weights,1,7,10,out));
    assert(!buyer_graph_round(scores,weights,1,1,NAN,out));
    weights[0]=-1;assert(!buyer_graph_round(scores,weights,1,1,10,out));
    puts("Compiled probability graph: all 60 dimensions and invalid inputs passed.");
    return 0;
}
