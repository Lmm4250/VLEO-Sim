/* v12 free-molecular first-impact model. Units: SI; right-handed body axes.
   Implementation for a convex prism union. No meshes, file I/O or per-step
   heap state. The old six-panel and reference entry points are independent.

   options[17] = mask, bus Lxyz, square rail width, lens R/H/X/Y, K300,
                 binding energy/k, 3 clean offsets, alpha, full heat, MSIS21.
   mask bits 1 = geometry and shadowing; 2 = surface response.
   A 16-sided lens and five cuboids give at most 48 candidate faces. */
typedef struct {double x,y,z;} G3;
typedef struct {double x,y;} G2;
typedef struct {int n; G2 p[96];} GPoly;
typedef struct {int n; G3 p[32];} GPrism;
typedef struct {G3 o,u,v,n; GPoly polygon; double x0,x1,y0,y1;int blockers[5],k;} GFace;
typedef struct {double a,x,y,xx,xy,yy;} GMoment;
static const double g_molar[7]={4,15.9994,28.0134,31.9988,39.948,1,14.0067};
static double g_mass(int i,const double *q){return q[16]?g_molar[i]/6.02214076e26:atom[i]*AMU;}
static G3 g_add(G3 a,G3 b){return (G3){a.x+b.x,a.y+b.y,a.z+b.z};}
static G3 g_sub(G3 a,G3 b){return (G3){a.x-b.x,a.y-b.y,a.z-b.z};}
static G3 g_mul(G3 a,double s){return (G3){s*a.x,s*a.y,s*a.z};}
static double g_dot(G3 a,G3 b){return a.x*b.x+a.y*b.y+a.z*b.z;}
static G3 g_xyz(const double *v){return (G3){v[0],v[1],v[2]};}
static void g_store(double *out,G3 x){out[0]=x.x;out[1]=x.y;out[2]=x.z;}
static G3 g_uv(const GFace *f,double x,double y){return g_add(g_mul(f->u,x),g_mul(f->v,y));}
static G2 g_plane(const GFace *f,G3 r){return (G2){g_dot(f->u,r),g_dot(f->v,r)};}
static double g_side(G2 p,G2 q,G2 r){return (q.x-p.x)*(r.y-p.y)-(r.x-p.x)*(q.y-p.y);}
static void g_box(GPrism *pr,double x,double y,double hx,double hy,double hz){
    pr->n=4;
    for(int i=0;i<8;i++){
        int j=i%4;
        pr->p[i]=(G3){x+(j==1||j==2?hx:-hx),y+(j>=2?hy:-hy),i<4?-hz:hz};
    }
}
static int g_shape(GPrism *p,const double *l,const double *q){
    if(!((int)q[0]&1)){
        g_box(p,0,0,.5*l[0],.5*l[1],.5*l[2]);
        return 1;
    }
    double w=q[4],r=q[5],h=q[6],x=q[7],y=q[8];
    if(!(w>0&&w<.5*fmin(l[1],l[2])&&q[1]>0&&q[1]<l[0]&&
         q[2]>l[1]-2*w&&q[2]<l[1]&&q[3]>l[2]-2*w&&q[3]<l[2]&&h>=0))return -11;
    g_box(p,0,0,.5*q[1],.5*q[2],.5*q[3]);
    for(int k=0;k<4;k++){
        double sy=(k&1)?1:-1,sz=(k&2)?1:-1;
        g_box(p+1+k,0,.5*sy*(l[1]-w),.5*l[0],.5*w,.5*w);
        for(int i=0;i<8;i++)p[k+1].p[i].z+=.5*sz*(l[2]-w);
    }
    if(h==0)return 5;
    if(!(r>0&&fabs(x)+r<.5*q[1]&&fabs(y)+r<.5*l[1]-w))return -12;
    p[5].n=16;
    for(int i=0;i<16;i++){
        double a=i*(2*PI/16);
        p[5].p[i]=(G3){x+r*cos(a),y+r*sin(a),.5*q[3]};
        p[5].p[i+16]=p[5].p[i];p[5].p[i+16].z+=h;
    }
    return 6;
}
/* Return thermal group. Rail end caps go to +/-X; lateral sides go to the
   attached wall, including the inward faces. The whole lens heats +Z. */
static int g_face(const GPrism *pr,int body,int k,GFace *f){
    int b=pr->n,group=0;
    if(k<2){
        double sign=k?-1:1;
        f->u=(G3){1,0,0};f->v=(G3){0,sign,0};f->n=(G3){0,0,sign};
        f->o=pr->p[k?0:b];
        f->polygon.n=b;
        for(int j=0;j<b;j++){
            G3 a=pr->p[k?(b-j)%b:b+j];
            f->polygon.p[j]=g_plane(f,g_sub(a,f->o));
        }
        group=(body?f->o.z:sign)>0?2:5;
    }else{
        int i=k-2;
        f->o=pr->p[i];
        G3 d=g_sub(pr->p[(i+1)%b],f->o);
        double length=sqrt(g_dot(d,d)),height=pr->p[i+b].z-f->o.z;
        f->u=g_mul(d,1/length);f->v=(G3){0,0,1};f->n=(G3){f->u.y,-f->u.x,0};
        f->polygon.n=4;
        f->polygon.p[0]=(G2){0,0};f->polygon.p[1]=(G2){length,0};
        f->polygon.p[2]=(G2){length,height};f->polygon.p[3]=(G2){0,height};
        if(fabs(f->n.x)>.5)group=f->n.x>0?0:3;
        else group=(body?f->o.y:f->n.y)>0?1:4;
    }
    return body==5?2:group;
}
static void g_candidates(const GPrism *pr,int bodies,int b,GFace *f){
    f->x0=f->y0=1e6;f->x1=f->y1=-1e6;
    for(int i=0;i<f->polygon.n;i++){
        double x=f->polygon.p[i].x,y=f->polygon.p[i].y;
        if(x<f->x0)f->x0=x;
        if(x>f->x1)f->x1=x;
        if(y<f->y0)f->y0=y;
        if(y>f->y1)f->y1=y;
    }
    f->k=0;
    for(int i=0;i<bodies;i++){
        if(i==b)continue;
        for(int j=0;j<2*pr[i].n;j++){
            if(g_dot(f->n,g_sub(pr[i].p[j],f->o))>1e-13){
                f->blockers[f->k++]=i;
                break;
            }
        }
    }
}
static void g_hull(G2 *a,int count,GPoly *out){
    /* At most 32 vertices and 48 clipped edges. */
    G2 h[160];int k=0;
    for(int i=1;i<count;i++){
        G2 p=a[i];int j=i;
        while(j>0&&(a[j-1].x>p.x||(a[j-1].x==p.x&&a[j-1].y>p.y))){a[j]=a[j-1];j--;}
        a[j]=p;
    }
    for(int i=0;i<count;i++){
        while(k>=2&&g_side(h[k-2],h[k-1],a[i])<=0)k--;
        h[k++]=a[i];
    }
    for(int i=count-2,m=k+1;i>=0;i--){
        while(k>=m&&g_side(h[k-2],h[k-1],a[i])<=0)k--;
        h[k++]=a[i];
    }
    out->n=k>3?k-1:0;
    for(int i=0;i<out->n;i++)out->p[i]=h[i];
}
/* Clip each blocker to the positive side of the receiver plane before
   projecting its silhouette. A buried section must not shadow another body
   from behind. The projection direction goes from receiver towards the gas. */
static int g_shadow(const GFace *f,const GPrism *b,G3 ray,GPoly *out){
    G3 p[32];double h[32];G2 a[80];int n=0,m=b->n;
    for(int i=0;i<2*m;i++){
        p[i]=g_sub(b->p[i],f->o);
        h[i]=g_dot(p[i],f->n);
    }
    G3 d=g_mul(ray,1/g_dot(f->n,ray));
    for(int i=0;i<2*m;i++){
        if(h[i]>=0)a[n++]=g_plane(f,g_sub(p[i],g_mul(d,h[i])));
        for(int k=0;k<(i<m?2:1);k++){
            int j=k?i+m:(i/m)*m+(i+1)%m;
            if(h[i]*h[j]<0){
                double t=h[i]/(h[i]-h[j]);
                a[n++]=g_plane(f,g_add(p[i],g_mul(g_sub(p[j],p[i]),t)));
            }
        }
    }
    if(n<3)return 0;
    int overlap=0;
    for(int i=0;i<n;i++){
        if(a[i].x>f->x0)overlap|=1;
        if(a[i].x<f->x1)overlap|=2;
        if(a[i].y>f->y0)overlap|=4;
        if(a[i].y<f->y1)overlap|=8;
        if(overlap==15)break;
    }
    if(overlap!=15)return 0;
    g_hull(a,n,out);
    return out->n>=3;
}
static int g_intersection(const GPoly *p,const GPoly *cut,GPoly *out){
    GPoly a;
    const GPoly *src=p;
    for(int i=0;i<cut->n;i++){
        GPoly *dst=(cut->n-i)%2?out:&a;dst->n=0;
        G2 s=cut->p[i],e=cut->p[(i+1)%cut->n];
        for(int k=0;k<src->n;k++){
            G2 u=src->p[k],v=src->p[(k+1)%src->n];
            double du=g_side(s,e,u),dv=g_side(s,e,v);
            if(dst->n>94)return -13;
            if(du>=0)dst->p[dst->n++]=u;
            if(du*dv<0){
                double t=du/(du-dv);
                dst->p[dst->n++]=(G2){u.x+t*(v.x-u.x),u.y+t*(v.y-u.y)};
            }
        }
        if(dst->n<3)return 0;
        src=dst;
    }
    return 1;
}
static GMoment g_moments(const GPoly *p){
    GMoment r={0};
    for(int i=0;i<p->n;i++){
        G2 u=p->p[i],v=p->p[(i+1)%p->n];
        double a=u.x*v.y-u.y*v.x;
        r.a+=a;r.x+=a*(u.x+v.x);r.y+=a*(u.y+v.y);
        r.xx+=a*(u.x*u.x+u.x*v.x+v.x*v.x);
        r.yy+=a*(u.y*u.y+u.y*v.y+v.y*v.y);
        r.xy+=a*(2*u.x*u.y+u.x*v.y+v.x*u.y+2*v.x*v.y);
    }
    r.a*=.5;r.x/=6;r.y/=6;r.xx/=12;r.xy/=24;r.yy/=12;
    return r;
}
/* Inclusion/exclusion of up to five convex shadows, including overlaps.
   Preserve area and first/second moments even for disjoint visible pieces. */
static int g_visible(const GPoly *p,const GPoly *shadow,int count,GMoment *out){
    *out=g_moments(p);
    for(int i=0;i<count;i++){
        GPoly overlap;
        int active=g_intersection(p,shadow+i,&overlap);
        if(active<0)return active;
        if(!active)continue;
        GMoment b;
        int err=g_visible(&overlap,shadow+i+1,count-i-1,&b);
        if(err)return err;
        out->a-=b.a;out->x-=b.x;out->y-=b.y;out->xx-=b.xx;out->yy-=b.yy;out->xy-=b.xy;
    }
    return 0;
}
static int g_expose(const GPrism *shape,const GFace *f,G3 ray,GMoment *r){
    GPoly shadow[5];int k=0;
    for(int i=0;i<f->k;i++)k+=g_shadow(f,shape+f->blockers[i],ray,shadow+k);
    return g_visible(&f->polygon,shadow,k,r);
}
/* Incident half-space moments of normal particle speed in the surface frame.
   First moment weights mass flux, second normal momentum, third kinetic heat. */
static void g_kernels(double vn,double var,double *m1,double *m2,double *m3){
    double f=.5*erfc(-vn/sqrt(2*var)),g=sqrt(var/(2*PI))*exp(-.5*vn*vn/var);
    *m1=fmax(0,vn*f+g);*m2=fmax(0,(vn*vn+var)*f+vn*g);
    *m3=fmax(0,vn*(vn*vn+3*var)*f+(vn*vn+2*var)*g);
}
static void g_accumulate(GMoment *r,GMoment p,double w){
    r->a+=w*p.a;r->x+=w*p.x;r->y+=w*p.y;r->xx+=w*p.xx;r->xy+=w*p.xy;r->yy+=w*p.yy;
}
/* Upper-tail integrals of positive normal speed and its square. */
static void g_tail(double lower,double vn,const double *air,const double *q,double *a,double *c){
    *a=*c=0;
    for(int j=0;j<7;j++){
        double var=K*air[1]/g_mass(j,q),z=(lower-vn)/sqrt(var);
        double p=.5*erfc(z/sqrt(2.)),g=sqrt(var/(2*PI))*exp(-.5*z*z);
        *a+=air[j+2]*fmax(0,vn*p+g);
        *c+=air[j+2]*fmax(0,(vn*vn+var)*p+(vn+lower)*g);
    }
}
/* Visibility is averaged with the incident mass-flux distribution, not the
   ambient speed distribution. Partition the normal flux into four bands and
   evaluate visibility at each band's flux-weighted mean. */
static int g_thermal_mask(const GPrism *pr,const GFace *f,
                          G3 v,double vn,const double *air,const double *q,GMoment *result,double *cov){
    double a=0,c=0,d=0,t=0;
    for(int j=0;j<7;j++){
        double var=K*air[1]/g_mass(j,q),m1,m2,m3;
        g_kernels(vn,var,&m1,&m2,&m3);
        double w=air[j+2];
        a+=w*m1;c+=w*m2;d+=w*m3;t+=w*var*m1;
    }
    *result=(GMoment){0};
    if(a<=1.e-30)return 0;
    double mean=c/a,std=sqrt(fmax(1.e-9,d/a-mean*mean)),s=sqrt(t/a),pa=a,pc=c;
    G3 base=g_sub(v,g_mul(f->n,vn));
    double energyMean=0;
    for(int i=0;i<4;i++){
        double na=0,nc=0;
        if(i<3)g_tail(fmax(0,mean+(i-1)*std),vn,air,q,&na,&nc);
        double weight=(pa-na)/a;
        if(weight>1.e-12){
            double u=fmax(1.e-4,(pc-nc)/(pa-na));
            for(int j=0;j<16;j++){
                static const double x[4]={-1.52513527616,-.45986222929,.45986222929,1.52513527616};
                static const double t[4]={.15865525393,.34134474607,.34134474607,.15865525393};
                int m1=j%4,m2=j/4;
                double wt=t[m1]*t[m2];
                G3 transverse=g_uv(f,x[m1]*s,x[m2]*s);
                G3 ray=g_add(base,g_add(g_mul(f->n,u),transverse));
                GMoment m;
                int err=g_expose(pr,f,ray,&m);
                if(err)return err;
                double prob=wt*weight;
                g_accumulate(result,m,prob);
                /* Preferential shielding is correlated with particle velocity.
                   Retain its effect on linear, angular and kinetic fluxes instead
                   of treating visibility as an independent scalar multiplier. */
                G3 dn=g_mul(f->n,u-mean),dv=g_add(transverse,dn);
                double first[3],delta[3],vertical[3];
                g_store(first,g_mul(g_add(g_mul(f->o,m.a),g_uv(f,m.x,m.y)),prob));
                g_store(delta,dv);g_store(vertical,dn);
                for(int k=0;k<3;k++)cov[k]+=prob*m.a*delta[k];
                addcross(cov+3,first,delta);addcross(cov+6,first,vertical);
                double energy=prob*((u-mean)*(u+mean)+g_dot(transverse,g_add(transverse,g_mul(base,2))));
                cov[9]+=m.a*energy;
                energyMean+=energy;
            }
        }
        pa=na;pc=nc;
    }
    cov[9]-=result->a*energyMean;
    return 0;
}
/* Output geometry only: up to 48 rows of [host,material,nxyz,area,centroid,
   two cubature vectors xyz, gross projected area, visible projected area,
   dV_int, (r x dV)_int, (r x dVn)_int, centered squared-speed integral].
   Returned row count includes fully hidden faces. Intended for independent
   replay of the collision integral; it does not calculate any force or heat. */
API int vleo_facets12(const double *l,const double *flow,const double *air,const double *q,double *out){
    if(!l||!flow||!air||!q||!out||!(air[1]>0)||!(q[0]>=0&&q[0]<=3))return -10;
    double speed=sqrt(dot(flow,flow));
    if(!(speed>1&&speed<1.e6&&l[0]>0&&l[1]>0&&l[2]>0))return -10;
    GPrism pr[6];int bodies=g_shape(pr,l,q),count=0;
    if(bodies<0)return bodies;
    G3 v=g_xyz(flow);
    for(int b=0;b<bodies;b++)for(int k=0;k<pr[b].n+2;k++){
        GFace f;double *z=out+27*count++;
        for(int j=0;j<27;j++)z[j]=0;
        z[0]=g_face(pr+b,b,k,&f);z[1]=b==0?0:b==5?2:1;
        g_store(z+2,f.n);g_candidates(pr,bodies,b,&f);
        double vn=g_dot(f.n,v),mu=vn/speed;
        GMoment raw=g_moments(&f.polygon),lit=raw;
        if(mu>1.e-10){
            int err=g_expose(pr,&f,v,&lit);
            if(err)return err;
            z[15]=mu*raw.a;z[16]=mu*fmax(0,fmin(raw.a,lit.a));
        }
        if(f.k>0){
            int err=g_thermal_mask(pr,&f,v,vn,air,q,&lit,z+17);
            if(err)return err;
        }
        if(!(lit.a>1.e-14))continue;
        if(lit.a>raw.a+1.e-12)return -14;
        /* Four equal weights match the exact visible 2D second moments.
           For a rectangle this is the usual 2x2 Gauss rule. */
        double x=lit.x/lit.a,y=lit.y/lit.a;
        double dx=sqrt(fmax(0,lit.xx/lit.a-x*x)),var=fmax(0,lit.yy/lit.a-y*y);
        double t=dx>1.e-10?(lit.xy/lit.a-x*y)/dx:0;
        t=fmax(-sqrt(var),fmin(sqrt(var),t));
        z[5]=lit.a;g_store(z+6,g_add(f.o,g_uv(&f,x,y)));
        g_store(z+9,g_uv(&f,dx,t));g_store(z+12,g_uv(&f,0,sqrt(fmax(0,var-t*t))));
    }
    return count;
}
typedef struct {double mass,var,rho,outgoing;} GGas;
static void g_exchange(const GGas *species,const double *air,G3 v,G3 n,double tw,
                       double sn,double st,double ka,int full,double area,double *force,
                       double *heat,double *incident){
    double vn=g_dot(v,n);
    G3 vt=g_sub(v,g_mul(n,vn));
    double t2=g_dot(vt,vt),pressure=0,shear=0,energy=0,rate=0;
    for(int j=0;j<7;j++){
        const GGas *s=species+j;
        double m1,m2,m3;
        g_kernels(vn,s->var,&m1,&m2,&m3);
        rate+=s->rho*m1;
        pressure+=s->rho*((2-sn)*m2+sn*m1*s->outgoing);
        shear+=s->rho*st*m1;
        double rot=(j==2||j==3)?1:0;
        energy+=s->rho*(.5*(m3+(t2+2*s->var)*m1)+K/s->mass*(rot*(air[1]-tw)-2*tw)*m1);
    }
    if(!full)energy=.5*air[0]*g_dot(v,v)*fmax(vn,0);
    g_store(force,g_mul(g_add(g_mul(n,pressure),g_mul(vt,shear)),-area));
    *heat=ka*energy*area;*incident=rate*area;
}
/* Six host groups, identical loading ABI to vleo_panels. Flux is host heat in W
   divided by the old six thermal areas, NOT a second heat source. */
API int vleo_panels12(const double *l,const double *cm,const double *flow,const double *air,
        const double *wall,const double *normal,const double *tangent,const double *omega,
        int local,const double *q,double *out,double *flux,double *diag){
    if(!l||!cm||!flow||!air||!wall||!normal||!tangent||!omega||!q||!out||!flux||!diag||
        !(air[0]>=0&&air[1]>0&&air[9]>=0&&q[14]>=0&&q[14]<=1)||(local!=0&&local!=1))return -20;
    for(int j=0;j<6;j++)if(!(wall[j]>=1&&normal[j]>=0&&normal[j]<=1&&tangent[j]>=0&&tangent[j]<=1))return -21;
    for(int j=0;j<7;j++)if(!(air[2+j]>=0&&air[2+j]<=1.0000001))return -22;
    for(int j=0;j<51;j++)out[j]=0;
    for(int j=0;j<6;j++)flux[j]=0;
    for(int j=0;j<13;j++)diag[j]=0;
    double facets[48*27],speed=sqrt(dot(flow,flow)),d=3.7e-10,uniform[3]={0};
    int count=vleo_facets12(l,flow,air,q,facets);
    if(count<0)return count;
    diag[0]=q[0];diag[3]=count;
    out[47]=1;out[6]=.5*air[0]*speed*speed;
    out[9]=1/(sqrt(2)*PI*d*d*fmax(air[9],1.e-30)*fmax(l[0],fmax(l[1],l[2])));
    double incoming=0,pO=air[0]*air[3]*K*air[1]/g_mass(1,q);
    GGas species[7];
    for(int j=0;j<7;j++){
        species[j].mass=g_mass(j,q);species[j].var=K*air[1]/species[j].mass;
        species[j].rho=air[0]*air[j+2];
    }
    for(int i=0;i<count;i++){
        const double *f=facets+27*i;
        int host=(int)f[0],material=(int)f[1],quad=local?4:1;
        diag[1]+=f[15];diag[2]+=f[15]-f[16];diag[12]+=f[5];out[7]+=f[16];
        if(f[5]<=0||air[0]==0)continue;
        double *face=out+11+6*host,tw=wall[host],coverage=0,delta=0;
        if((int)q[0]&2){
            /* Engineering Langmuir surrogate. q[9] is 1/Pa, q[10] is E/k in K.
               Exponent is limited outside the useful thermal range. */
            double y=pO*q[9]*exp(fmin(60.,fmax(-60.,q[10]*(1/tw-1./300))));
            coverage=y/(1+y);delta=(1-coverage)*q[11+material];
        }
        double sn=fmax(0,normal[host]-delta),st=fmax(0,tangent[host]-delta),ka=fmax(0,q[14]-delta);
        for(int j=0;j<7;j++)species[j].outgoing=sqrt(PI*K*tw/(2*species[j].mass));
        double a[3],df[3],heat,dm;
        G3 center=g_sub(g_xyz(f+6),g_xyz(cm)),n=g_xyz(f+2);
        g_store(a,center);
        g_exchange(species,air,g_xyz(flow),n,tw,sn,st,ka,q[15]!=0,f[5],df,&heat,&dm);
        if(local)addcross(uniform,a,df);
        double rate=dm/f[5],dn=2-sn-st,dc[3],dt[3];
        G3 dv=g_xyz(f+17);
        g_store(dc,g_mul(g_add(g_mul(dv,st),g_mul(n,dn*g_dot(n,dv))),-rate));
        g_store(dt,g_mul(g_add(g_mul(g_xyz(f+20),st),g_mul(g_xyz(f+23),dn)),-rate));
        addcross(dt,dc,cm);  /* move torque reference to CM: -cm x dc */
        double dq=q[15]?.5*ka*rate*f[26]:0;
        for(int k=0;k<3;k++){
            face[k]+=dc[k];face[k+3]+=dt[k];if(local)uniform[k]+=dt[k];
        }
        flux[host]+=dq;
        if(material){diag[3+material]-=dot(dc,flow)/speed;diag[9+material]+=dq;}
        for(int j=0;j<quad;j++){
            G3 arm=center;
            double v[3]={flow[0],flow[1],flow[2]};
            if(local){
                arm=g_add(arm,g_mul(g_xyz(f+9),(j&1)?1:-1));
                arm=g_add(arm,g_mul(g_xyz(f+12),(j&2)?1:-1));
            }
            g_store(a,arm);
            if(local)addcross(v,omega,a);
            if(local)g_exchange(species,air,g_xyz(v),n,tw,sn,st,ka,q[15]!=0,f[5]/quad,df,&heat,&dm);
            for(int k=0;k<3;k++)face[k]+=df[k];
            addcross(face+3,a,df);
            flux[host]+=heat;
            incoming+=dm;diag[6]+=sn*dm;diag[7]+=st*dm;diag[8]+=ka*dm;diag[9]+=coverage*dm;
            if(material){diag[3+material]-=dot(df,flow)/speed;diag[9+material]+=heat;}
        }
    }
    if(incoming>0)for(int j=6;j<=9;j++)diag[j]/=incoming;
    for(int i=0;i<6;i++){
        for(int k=0;k<6;k++)out[k]+=out[11+6*i+k];
        flux[i]/=l[(i+1)%3]*l[(i+2)%3];
    }
    if(local)for(int j=0;j<3;j++)out[48+j]=out[3+j]-uniform[j];
    if(!(out[7]>0))return -23;
    out[10]=-dot(out,flow)/speed;
    out[8]=(out[6]>0)?out[10]/(out[6]*out[7]):0;
    for(int j=0;j<51;j++)if(!isfinite(out[j]))return -24;
    for(int j=0;j<13;j++)if(!isfinite(diag[j]))return -25;
    for(int j=0;j<6;j++)if(!isfinite(flux[j]))return -26;
    return 0;
}
