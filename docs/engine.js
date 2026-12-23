/* One disc of liquid metal, and every way this page looks at it. WebGL2, no libraries.
   pass 1  metal    a height field (pool, standing wave, record) lit by a painted studio
   pass 2  looks    metal, type, dots, pencil, x-ray, dither, contour, mosaic, and the masks between them
   pass 3  bits     the same disc as ~26k squares that can burst, sort into atoms, line up as stems, and swirl home */
(() => {
'use strict';
const VS = `#version 300 es
in vec2 a; out vec2 v; void main(){ v=a*.5+.5; gl_Position=vec4(a,0,1); }`;

const COMMON = `
#define PI 3.14159265
#define TAU 6.2831853
float h11(float p){ p=fract(p*.1031); p*=p+33.33; p*=p+p; return fract(p); }
float h21(vec2 p){ vec3 q=fract(vec3(p.xyx)*.1031); q+=dot(q,q.yzx+33.33); return fract((q.x+q.y)*q.z); }
float n1(float x){ float i=floor(x),f=fract(x); f=f*f*(3.-2.*f); return mix(h11(i),h11(i+1.),f); }
float n2(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f); return mix(mix(h21(i),h21(i+vec2(1,0)),f.x),mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x),f.y); }
float fbm(vec2 p){ return n2(p)*.55+n2(p*2.03+7.1)*.28+n2(p*4.1+3.7)*.17; }
mat2 rot(float a){ float c=cos(a),s=sin(a); return mat2(c,-s,s,c); }
`;

const CAMERA = `
uniform vec2 uRes, uPos; uniform vec4 uCam; uniform float uScale;   // uCam: pitch, distance, roll
void camera(out vec3 ro, out vec3 f, out vec3 r, out vec3 u){ float p=uCam.x,D=uCam.y; f=-vec3(0,sin(p),cos(p)); ro=-f*D; r=vec3(1,0,0); u=vec3(0,cos(p),-sin(p)); }
vec2 project(vec3 P, out float z){ vec3 ro,f,r,u; camera(ro,f,r,u); vec3 q=P-ro; z=dot(q,f); vec2 s=vec2(dot(q,r),dot(q,u))*uCam.y/max(z,.05); s=rot(-uCam.z)*s; return s*uScale+uPos; }
`;

const METAL = `#version 300 es
precision highp float; precision highp int;
in vec2 v; layout(location=0) out vec4 oC; layout(location=1) out vec4 oI;
${COMMON}${CAMERA}
uniform float uT,uSpin,uAmp,uGroove,uHeat,uThick,uPlay,uEnv,uLight,uHot;
uniform vec4 uMode;            // angular order a, radial k a, angular order b, radial k b
uniform float uModeMix;
uniform vec4 uHit[6];
uniform sampler2D uLabel;

float bess(float n,float x){ float a=pow(min(1.,x/(n*1.05+.5)),n+.001); return a*sqrt(.9/(x+.9))*cos(x-n*1.5708-.6); }
float wave(vec2 p){
  float r=length(p), th=atan(p.y,p.x), w=0.;
  if(uAmp>0.0005){
    float a=bess(uMode.x,uMode.y*r)*cos(uMode.x*th)*1.25+.55*bess(0.,uMode.y*r*1.02);
    float b=bess(uMode.z,uMode.w*r)*cos(uMode.z*th)*1.25+.55*bess(0.,uMode.w*r*1.02);
    w=mix(a,b,uModeMix)*(.70+.30*cos(uT*2.1));
    w=w>0.?pow(w,1.5)*1.7:w*.55;
    w*=uAmp;
  }
  for(int i=0;i<6;i++){ float age=uT-uHit[i].z; if(uHit[i].w>0.&&age>0.&&age<3.2){ float d=length(p-uHit[i].xy), q=d-age*.62; w+=uHit[i].w*exp(-age*1.7)*exp(-q*q*70.)*cos(q*46.)*(1.-exp(-age*14.)); } }
  return w;
}
float height(vec2 p){
  float r=length(p); if(r>1.) return -1.;
  float e=mix(.13,.035,uGroove), x=clamp((r-(1.-e))/e,0.,1.), prof=sqrt(max(0.,1.-x*x));
  float soft=smoothstep(1.,.80,r);
  float lab=uGroove*(smoothstep(.352,.338,r)*.006-smoothstep(.052,.044,r)*.05);
  return uThick*prof+lab+wave(p)*soft;
}
float strip(float x,float c,float w,float s){ return smoothstep(w+s,w,abs(x-c)); }
float box(vec2 q,vec2 c,vec2 h,float s){ vec2 d=smoothstep(h+s,h,abs(q-c)); return d.x*d.y; }
vec3 env(vec3 d){
  float az=atan(d.x,-d.z)+uEnv, el=asin(clamp(d.y,-1.,1.));
  az=mod(az+PI,TAU)-PI; vec2 q=vec2(az*cos(min(el,1.35)),el);
  vec3 c=vec3(.006,.007,.010)+vec3(.030,.035,.046)*smoothstep(-.1,.5,el)*smoothstep(1.5,.4,el);
  // the big window at the back, brighter at its top edge
  float w=box(q,vec2(.10,.70),vec2(.40,.20),.05); c+=vec3(.93,.98,1.08)*w*(.10+1.25*pow(clamp((el-.46)/.46,0.,1.),1.7))*(.75+.25*smoothstep(-.4,.5,az));
  // two strips and a hair light
  c+=vec3(1.,1.02,1.05)*box(q,vec2(-.86,.62),vec2(.045,.42),.03)*2.3;
  c+=vec3(.90,.96,1.08)*box(q,vec2(1.02,.50),vec2(.13,.30),.09)*1.15;
  c+=vec3(1.)*box(q,vec2(2.2,.40),vec2(.05,.30),.04)*1.5;
  // overhead: a long narrow bank, so a record seen from above still draws its bow tie
  vec2 t=d.xz/max(d.y,.10); float ov=box(rot(.42)*t,vec2(.02,.0),vec2(.80,.055),.07)*step(0.,d.y); c+=vec3(1.,1.02,1.06)*ov*1.9;
  c+=vec3(.7,.78,.9)*exp(-dot(t-vec2(-.5,.35),t-vec2(-.5,.35))*7.)*.35*step(0.,d.y);
  // warm floor light, low and behind the viewer
  c+=vec3(1.,.33,.085)*box(q,vec2(-2.35,.20),vec2(.22,.20),.18)*2.0*uHot;
  c+=vec3(1.,.40,.12)*exp(-pow((el-.03)/.05,2.))*(.25+.75*smoothstep(1.5,.1,abs(az-.15)))*.50*uHot;
  c+=vec3(.55,.62,.74)*exp(-pow((el-.30)/.012,2.))*.35*smoothstep(1.6,.6,abs(az));
  c+=uLight*vec3(.50,.53,.58)*smoothstep(-.3,.9,el)*.35;
  return c;
}
vec3 normalAt(vec2 p){ float e=.0035; float hx=height(p+vec2(e,0))-height(p-vec2(e,0)), hz=height(p+vec2(0,e))-height(p-vec2(0,e)); return normalize(vec3(-hx,2.*e,-hz)); }
void main(){
  float mn=min(uRes.x,uRes.y);
  vec2 s=(v*2.-1.)*uRes/mn; s=(s-uPos)/uScale; s=rot(uCam.z)*s;
  vec3 ro,f,rt,up; camera(ro,f,rt,up);
  vec3 rd=normalize(f*uCam.y+rt*s.x+up*s.y);
  oC=vec4(0); oI=vec4(9.,9.,0.,1.);
  if(rd.y>-1e-4) return;
  float H=uThick*1.02+uAmp*1.5+.05, L=-uAmp*1.1-.03;
  float t0=(H-ro.y)/rd.y, t1=(L-ro.y)/rd.y;
  // clip to the unit cylinder so no steps are wasted beside the disc
  vec2 o=ro.xz,d=rd.xz; float A=dot(d,d),B=dot(o,d),Cc=dot(o,o)-1.0,D2=B*B-A*Cc; if(D2<0.&&A>1e-6) return;
  if(A>1e-6){ float q=sqrt(D2); t0=max(t0,(-B-q)/A); t1=min(t1,(-B+q)/A); } if(t1<=t0) return;
  bool flatD=uAmp<.0005; int N=flatD?14:46; float t=t0,dt=(t1-t0)/float(N),pt=t0; bool hit=false;
  for(int i=0;i<=N;i++){ vec3 p=ro+rd*t; if(p.y<height(p.xz)){ hit=true; break; } pt=t; t+=dt; }
  if(!hit) return;
  float a=pt,b=t; for(int i=0;i<7;i++){ float m=.5*(a+b); vec3 p=ro+rd*m; if(p.y<height(p.xz)) b=m; else a=m; }
  vec3 P=ro+rd*b; float r=length(P.xz); if(r>.9995) return;
  vec3 Nn=normalAt(P.xz); vec3 rr=vec3(P.x,0,P.z)/max(r,1e-4);
  float th=atan(P.z,P.x)+uSpin; vec2 L2=r*vec2(cos(th),sin(th));
  float foot=2./(mn*uScale)/max(.25,sin(uCam.x));                     // size of a pixel on the disc
  // the record: grooves only tilt the normal along the radius, which is what draws the bow tie of light
  float band=smoothstep(.372,.382,r)*smoothstep(.968,.958,r);
  float gap=0.; gap=max(gap,strip(r,.505,.0035,.0025)); gap=max(gap,strip(r,.622,.0035,.0025)); gap=max(gap,strip(r,.742,.0035,.0025)); gap=max(gap,strip(r,.868,.0035,.0025));
  float g=uGroove*band*(1.-gap*.92);
  float fine=0.,fr=1.; for(int i=0;i<4;i++){ float fq=48.*fr; fine+=(n1(r*fq+float(i)*17.)-.5)*smoothstep(.55,.12,foot*fq)*.9; fr*=3.1; }
  float wob=(n2(vec2(cos(th),sin(th))*2.6+vec2(41.+r*8.,37.-r*6.))-.5)*.06;
  float lab=uGroove*smoothstep(.345,.335,r);
  float sp=mix(.012,.40,g)+lab*.07;
  vec3 c=vec3(0); float ws=0.;
  for(int i=-4;i<=4;i++){ float k=float(i)/4., w=exp(-k*k*1.7); vec3 n=normalize(Nn+rr*(k*sp+(fine*.34+wob)*g+fine*.05*lab)); vec3 R=reflect(rd,n);
    c+=env(R)*w; ws+=w; if(sp<.02) break; }
  c/=ws;
  // one more bounce between the crests
  if(!flatD){ vec3 R=reflect(rd,Nn); vec3 q=P+Nn*.01; float occ=0.; for(int i=0;i<9;i++){ q+=R*.035; if(length(q.xz)<1.&&q.y<height(q.xz)){ occ=1.; break; } if(q.y>H) break; }
    if(occ>.5){ vec3 n=normalAt(q.xz); c=mix(c,env(reflect(R,n))*.72,.9); } }
  float ndv=max(0.,dot(Nn,-rd)); c*=mix(vec3(.88,.90,.93),vec3(1.),pow(1.-ndv,3.));
  float lc=dot(c,vec3(.3,.59,.11)); c*=mix(1.,clamp(pow(lc*2.15,1.55)/max(lc*2.15,.001),0.,2.6)*1.45,g);   // grooves: deepen the dark, keep the flare
  c*=1.-.40*g*(1.-smoothstep(.0,.5,abs(fine)));
  if(uGroove>.01){ float ink=texture(uLabel,L2/.70+.5).r*step(r,.35); c=mix(c,c*.16,ink*lab); }
  c*=1.-uGroove*smoothstep(.050,.044,r)*.97;
  // heat: crests glow, and the record keeps a live groove under an unseen needle
  float hot=smoothstep(.45,1.15,(P.y-uThick)/max(uAmp,.02))*step(.0006,uAmp);
  float rp=mix(.945,.40,fract(uPlay)), dr=abs(r-rp-.0016*sin(th*3.)), ang=fract((th+uT*.9)/TAU);
  float tr=exp(-dr*dr/(.0000095+foot*foot*.6))*pow(1.-ang,2.2)*g;
  float core=uGroove*(exp(-pow((r-.058)/.012,2.)))*.55;
  vec3 em=vec3(1.,.27,.055)*(hot*hot*2.7+tr*4.2+core)+vec3(1.,.72,.38)*(pow(hot,5.)*2.2+tr*tr*3.);
  c+=em*uHeat;
  float edge=smoothstep(.9995,.9995-foot*1.6,r);
  oC=vec4(c*edge,edge); oI=vec4(L2,(P.y-uThick*.5),ndv);
}`;

const LOOKS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
in vec2 v; out vec4 o;
${COMMON}
uniform vec2 uRes,uPos; uniform float uScale,uT,uMix,uDpr,uLight,uWarp,uGain,uBloom,uFade,uDraw,uAberr,uWedge,uGrain,uCell;
uniform int uA,uB,uMask; uniform vec3 uInk;
uniform sampler2D uC,uI,uGlyph,uStems; uniform highp usampler2D uText; uniform int uTextN;
uniform vec4 uBox;             // lens: x,y,r in half-min units
vec3 tone(vec3 c){ c*=uGain; c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14); return pow(clamp(c,0.,1.),vec3(1./2.2)); }
float lum(vec3 c){ return dot(c,vec3(.3,.59,.11)); }
vec4 C(vec2 u,float l){ if(u.x<0.||u.y<0.||u.x>1.||u.y>1.) return vec4(0); return textureLod(uC,u,l); }
vec4 T(vec2 u,float l){ vec4 c=C(u,l); if(c.a<.002) return vec4(0); return vec4(tone(c.rgb/c.a),c.a); }   // display colour, straight alpha
vec4 metal(vec2 u){
  vec4 c=T(u,0.);
  if(uAberr>.0005){ vec2 d=(u-.5)*uAberr; c.r=T(u+d,0.).r; c.b=T(u-d,0.).b; }
  return vec4(c.rgb*c.a,c.a);
}
vec3 inked(vec3 c){ float sat=clamp((c.r-c.b)*2.2-.18,0.,1.); return mix(uInk,vec3(1.,.42,.14),sat); }
vec4 type_(vec2 u){
  vec2 cell=vec2(.62,1.12)*uCell*uDpr, px=u*uRes; vec2 id=floor(px/cell), f=fract(px/cell); vec2 cu=(id+.5)*cell/uRes;
  vec4 m=T(cu,log2(cell.x)-.6); if(m.a<.25) return vec4(0);
  float l=lum(m.rgb); float rows=floor(uRes.y/cell.y), cols=ceil(uRes.x/cell.x);
  int n=int(mod((rows-id.y)*cols+id.x+floor(uT*3.),float(uTextN))); uint g=texelFetch(uText,ivec2(n,0),0).r;
  vec2 gp=vec2(float(g%16u),float(g/16u)); vec2 gu=(gp+vec2(f.x,1.-f.y))/vec2(16.,8.); float ink=texture(uGlyph,gu).r;
  float k=mix(.16,1.,smoothstep(.06,.62,l)); if(uLight>.5) k=mix(1.,.46,smoothstep(.30,.95,l));
  float a=ink*k*smoothstep(.25,.7,m.a); return vec4(inked(m.rgb)*a,a);
}
vec4 dots_(vec2 u){
  float cs=uCell*.86*uDpr; vec2 px=(u-.5)*uRes, id=floor(px/cs), f=fract(px/cs)-.5; vec2 cu=(id+.5)*cs/uRes+.5; vec4 m=T(cu,log2(cs)-.7); if(m.a<.3) return vec4(0);
  float l=lum(m.rgb); if(uLight>.5) l=1.-l*.86; float r=.09+.40*sqrt(clamp(l,0.,1.)); float a=smoothstep(r+.7/cs,r-.7/cs,length(f)); return vec4(inked(m.rgb)*a,a);
}
float bayer(vec2 p){ ivec2 i=ivec2(mod(p,8.)); int x=i.x^i.y,y=i.y; int m=((x&1)<<5)|((y&1)<<4)|((x&2)<<2)|((y&2)<<1)|((x&4)>>1)|((y&4)>>2); return (float(m)+.5)/64.; }
vec4 dither_(vec2 u){
  float cs=max(2.,floor(uCell*.22*uDpr)); vec2 id=floor(u*uRes/cs); vec4 m=T((id+.5)*cs/uRes,log2(cs)); if(m.a<.4) return vec4(0);
  float l=lum(m.rgb); l=uLight>.5?1.-l:l; float a=step(bayer(id),pow(l,1.15)*1.05); return vec4(inked(m.rgb)*a,a);
}
vec4 contour_(vec2 u){
  vec4 m=T(u,2.2); float l=lum(m.rgb)*7.+texture(uI,u).z*46.; float w=fwidth(l); if(m.a<.02) return vec4(0); float d=abs(fract(l)-.5); float a=smoothstep(w*1.35,w*.35,.5-d)*smoothstep(.9,.3,w);
  vec4 e=T(u,0.); float ed=smoothstep(.0,.6,e.a)*smoothstep(1.,.6,e.a); a=max(a*.85,ed); return vec4(inked(m.rgb)*a,a);
}
vec4 mosaic_(vec2 u){ float cs=uCell*1.5*uDpr; vec2 id=floor((u-.5)*uRes/cs); vec4 m=T((id+.5)*cs/uRes+.5,log2(cs)-.4); vec2 f=abs(fract((u-.5)*uRes/cs)-.5); float a=step(.45,m.a)*step(max(f.x,f.y),.455); return vec4(m.rgb*a,a); }
vec4 pencil_(vec2 u){
  float boil=floor(uT*7.); vec2 px=u*uRes/uDpr; vec2 j=(vec2(n2(px*.045+boil*3.1),n2(px*.045+9.+boil*2.3))-.5)*2.6*uDpr/uRes; vec2 w=u+j;
  vec4 I=textureLod(uI,w,0.); vec4 m=T(w,1.4); vec2 e=1.3*uDpr/uRes;
  float ax=C(w+vec2(e.x,0),0.).a-C(w-vec2(e.x,0),0.).a, ay=C(w+vec2(0,e.y),0.).a-C(w-vec2(0,e.y),0.).a;
  float rim=clamp(length(vec2(ax,ay))*1.4,0.,1.);
  float r=length(I.xy), th=atan(I.y,I.x)/TAU+.5, l=lum(m.rgb);
  float ringF=30., fw=fwidth(r*ringF);
  if(m.a<.01&&rim<.02) return vec4(0);
  float dk=uLight>.5?1.-l:l;
  float grit=.45+.75*n2(px*.9+boil), a=0.;
  float rq=r*ringF+(n1(th*34.+floor(r*ringF)*7.)-.5)*.34, id=floor(rq), d=abs(fract(rq)-.5);
  float line=smoothstep(.10+fw*.9,.02,d); float start=h11(id*3.7);
  float order=fract(th-start), lead=uDraw*1.25-h11(id+40.)*.25; float drawn=smoothstep(lead,lead-.03,order);
  a+=line*drawn*(.22+.85*smoothstep(.08,.6,dk))*step(r,1.)*smoothstep(1.6,.6,fw);
  for(int k=0;k<3;k++){ float ang=.62+float(k)*.93; vec2 q=rot(ang)*px; float hl=abs(fract(q.x*.155+(n2(q*vec2(.02,.012)+float(k)*5.)-.5)*1.1)-.5); float th2=.30+.20*float(k); float seg=smoothstep(uDraw*1.5-.1,uDraw*1.5-.32,n2(q*vec2(.012,.004)+float(k)*11.));
    a+=smoothstep(.17,.03,hl)*smoothstep(th2,th2+.22,dk)*seg*.62*step(r,1.); }
  a=a*grit+rim*smoothstep(uDraw*1.3-.2,uDraw*1.3-.3,fract(th+.13))*1.1;
  a=clamp(a,0.,1.); return vec4(inked(m.rgb)*a,a);
}
vec4 xray_(vec2 u){
  vec4 c=T(u,0.); vec4 I=textureLod(uI,u,0.); float r=length(I.xy), th=fract(atan(I.y,I.x)/TAU+.5);
  float q=(r-.375)/.585*7., fr=fwidth(q), b=floor(q), f=fract(q)-.5; float on=step(0.,q)*step(q,7.);
  if(c.a<.01) return vec4(0);
  float fq=fr*300./TAU*.0836/max(r,.1); float seg=abs(fract(th*300.)-.5);
  float e=texture(uStems,vec2(floor(th*300.)/300.,(6.5-b)/7.)).r;
  float bar=smoothstep(e*.45+fr,e*.45-fr,abs(f))*mix(smoothstep(.36+fq*.5,.36-fq*.5,seg),.8,smoothstep(.25,.7,fq))*on;
  float rule=smoothstep(fr*1.2,0.,.5-abs(f))*on*.30; float voc=step(5.5,b)*on;
  float ghost=pow(1.-lum(c.rgb),2.)*.10+.05; float rim=smoothstep(.985,.998,r)+smoothstep(.006,.0,abs(r-.35))*.8+smoothstep(.006,0.,abs(r-.05))*.9;
  float hub=step(r,.35)*(.10+.10*smoothstep(.5,.0,abs(fract(r*46.)-.5)*2.));
  float base=clamp(ghost+rule+rim*.75+hub,0.,1.); vec3 bc=uLight>.5?vec3(.16,.19,.23):vec3(.78,.88,1.);
  vec3 bright=uLight>.5?mix(vec3(.10,.13,.17),vec3(.92,.32,.05),voc):mix(vec3(.90,.95,1.),vec3(1.,.48,.18),voc);
  vec3 rgb=mix(bc,bright,step(.02,bar)); float a=max(bar*(.45+.55*e),base*.8);
  a*=.90+.10*sin(u.y*uRes.y/uDpr*1.6); a+=(h21(u*uRes+fract(uT)*91.)-.5)*.07*step(.02,a);
  a=clamp(a,0.,1.)*c.a; return vec4(rgb*a,a);
}
vec4 look(int k,vec2 u){
  if(k==0) return metal(u); if(k==1) return type_(u); if(k==2) return dots_(u); if(k==3) return pencil_(u); if(k==4) return xray_(u);
  if(k==5) return dither_(u); if(k==6) return contour_(u); if(k==7) return mosaic_(u); return vec4(0);
}
void main(){
  float mn=min(uRes.x,uRes.y); vec2 s=(v*2.-1.)*uRes/mn; vec2 q=(s-uPos)/uScale; float R=length(q);
  vec2 u=v;
  if(abs(uWarp)>.001){ float k=smoothstep(1.7,0.,R); float ang=uWarp*k*k*5.2; vec2 w=rot(ang)*q; w*=1.+abs(uWarp)*.55*k; w=w*uScale+uPos; u=(w*mn/uRes+1.)*.5; }
  vec4 I=textureLod(uI,u,0.); float dr=length(I.xy); float p=uMix, m=0., hot=0.;
  if(uA==uB) m=0.; else if(uMask==6){ float d=length(s-uBox.xy); m=smoothstep(uBox.z+.004,uBox.z-.004,d)*smoothstep(0.,.05,uBox.z); }
  else if(p<=0.) m=0.; else if(p>=1.) m=1.;
  else if(uMask==0) m=smoothstep(0.,1.,p);
  else if(uMask==1){ float x=q.x*.49+.5+(n1(q.y*18.)-.5)*.012; float e=p*1.24-.12; m=smoothstep(e+.004,e-.004,x); hot=exp(-pow((x-e)/.006,2.))*1.6+exp(-abs(x-e)*26.)*.35; }
  else if(uMask==2){ float cs=.045; vec2 id=floor(q/cs); float d=length((id+.5)*cs); float e=p*1.7-.25; float k=e-d+(h21(id)-.5)*.42; m=step(0.,k); hot=step(0.,k)*step(k,.045)*.7; }
  else if(uMask==3){ float cs=.055; vec2 id=floor(q/cs); m=step(h21(id+3.),p); hot=step(abs(h21(id+3.)-p),.03)*.8; }
  else if(uMask==4){ float th=atan(q.y,q.x)/TAU+.5; float k=fract(th+R*.85)*.55+R*.45; float e=p*1.35-.15; m=smoothstep(e+.05,e-.05,k); hot=exp(-pow((k-e)/.03,2.))*.55; }
  else if(uMask==5){ float n=fbm(q*3.2+23.)*.8+.2*fbm(q*11.+61.); float e=p*1.15-.05; float k=e-n; m=step(0.,k); hot=(exp(-pow(k/.018,2.))*2.2+exp(-abs(k)*30.)*.5)*step(-.09,k); }
  else if(uMask==7){ float th=fract(atan(q.x,q.y)/TAU+1.); float e=p*1.02-.01; m=smoothstep(e+.004,e-.004,th); hot=exp(-pow((th-e)/.004,2.))*1.4; }
  vec2 uu=u; float ring=0.;
  if(uMask==6&&uBox.z>.01){ vec2 dl=s-uBox.xy; float d=length(dl)/uBox.z; if(d<1.){ float z=mix(1.,.80,1.-d*d*d*d); vec2 w=uBox.xy+dl*z; uu=(w*mn/uRes+1.)*.5; } ring=exp(-pow((d-1.)*uBox.z/.0045,2.))+.35*exp(-pow((d-.985)*uBox.z/.015,2.)); }
  vec4 ca=look(uA,u); vec4 c=ca; if(uA!=uB) c=mix(ca,look(uB,uu),m);
  // the part that is not finished yet: a wedge left as a drawing
  if(uWedge>.001){ float th=fract(atan(I.y,I.x)/TAU+.5); float a0=.60, w=.25*uWedge; float x=(th-a0)/w; float n=(n1(dr*22.)-.5)*.02/w; float in_=smoothstep(0.,.012,x+n)*smoothstep(1.,.988,x+n)*step(dr,1.5); vec4 k=pencil_(u); c=mix(c,k,in_); hot+=(exp(-pow((x+n)*w/.0022,2.))+exp(-pow((x+n-1.)*w/.0022,2.)))*step(dr,1.)*.9; }
  float a0=C(u,0.).a;
  hot*=max(a0,(uMask==1||uMask==7)?smoothstep(1.15,.9,R):0.); c.rgb+=vec3(1.,.40,.11)*hot*(1.-.3*c.a); c.a=max(c.a,min(1.,hot*.9));
  if(ring>.01){ c.rgb=mix(c.rgb,(uLight>.5?vec3(.1):vec3(1.)),min(1.,ring*.9)); c.a=max(c.a,min(1.,ring)); }
  if(uBloom>.001&&uLight<.5){ float gl=max(uA==0?1.-m:0.,uB==0?m:0.)*.9+.1; vec3 b=vec3(0); for(int i=3;i<7;i++){ vec4 z=C(u,float(i)); b+=max(z.rgb-vec3(.75,.55,.5),0.)*vec3(1.,.8,.75); } b*=.16*uBloom*gl; float bl=max(b.r,max(b.g,b.b)); b=b/(1.+bl*.7); c.rgb+=b*(1.-c.rgb*.6); c.a=max(c.a,min(1.,max(b.r,max(b.g,b.b))*.9)); }
  if(uGrain>.001) c.rgb+=(h21(gl_FragCoord.xy+fract(uT*7.)*133.)-.5)*uGrain*c.a;
  o=clamp(c,0.,1.)*uFade;
}`;

const BITS_V = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
layout(location=0) in vec4 aHome; layout(location=1) in vec4 aAtom; layout(location=2) in vec4 aLane;
${COMMON}${CAMERA}
uniform float uT,uP,uSwirl,uThick,uBitPx,uStag,uGain,uFade; uniform int uS0,uS1; uniform sampler2D uC; uniform vec3 uInk;
out vec4 vC; flat out float vR;
vec3 tone(vec3 c){ c*=uGain; c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14); return pow(clamp(c,0.,1.),vec3(1./2.2)); }
vec4 metalC; float mn;
void state(int k,out vec2 pos,out float sz,out vec4 col){
  float z; vec3 H=vec3(aHome.x,uThick,aHome.y);
  if(k==0){ pos=project(H,z); sz=uBitPx; col=metalC; }
  else if(k==1){ float a=aHome.z*TAU, e=pow(aHome.w,.6); vec3 d=normalize(vec3(aHome.x*1.3+cos(a)*.6,.25+1.5*aHome.w,aHome.y*1.3+sin(a)*.6));
    vec3 P=H+d*(.35+1.5*e)+.12*vec3(sin(uT*.7+a*3.),cos(uT*.6+a*5.),sin(uT*.5+a*7.)); P.xz=rot(.35+aHome.w*.5)*P.xz; pos=project(P,z); sz=uBitPx*clamp(uCam.y/z,.3,3.2)*(.55+.6*aHome.z); col=metalC; if(aHome.z>.965){ col.rgb=vec3(1.,.45,.15); sz*=1.25; } }
  else if(k==2){ pos=aAtom.xy; sz=aAtom.z; col=vec4(aAtom.w>1.?vec3(1.,.47,.17):uInk*(.38+.62*aAtom.w),step(.0001,aAtom.z)); }
  else { pos=aLane.xy; sz=aLane.z; col=vec4(aLane.w>1.?vec3(1.,.47,.17):uInk*mix(.55,1.,aLane.w),step(.0001,aLane.z)); }
}
void main(){
  mn=min(uRes.x,uRes.y); float z; vec2 h=project(vec3(aHome.x,uThick,aHome.y),z); vec2 uv=(h*mn/uRes+1.)*.5; vec4 m=textureLod(uC,uv,2.); metalC=vec4(tone(m.rgb/max(m.a,.01)),smoothstep(.1,.5,m.a));
  float q=fract(aHome.z*7.31+aHome.w*3.17); float p=clamp(uP*(1.+uStag)-q*uStag,0.,1.); p=p*p*(3.-2.*p);
  vec2 a,b; float sa,sb; vec4 ca,cb; state(uS0,a,sa,ca); state(uS1,b,sb,cb);
  vec2 pos=mix(a,b,p);
  if(abs(uSwirl)>.001){                                              // spiral into place: the turn left to go shrinks to zero
    vec2 da=a-uPos,db=b-uPos; float ra=length(da),rb=length(db),ta=atan(da.y,da.x),tb=atan(db.y,db.x),dt=mod(tb-ta+PI,TAU)-PI;
    float turn=uSwirl*TAU*(.6+.4*q)*(1.-p), rr=mix(ra,rb,p)*(1.-.30*sin(p*PI)), t=ta+dt*p-turn;
    pos=mix(a,uPos+rr*vec2(cos(t),sin(t)),smoothstep(0.,.10,p)); }
  float sz=mix(sa,sb,p); vC=mix(ca,cb,p); vC.a*=uFade; vC.rgb*=vC.a;
  gl_Position=vec4(pos*mn/uRes,0,1); gl_PointSize=max(1.,sz*mn*.5);
  vR=(uS1==2&&p>.98)||(uS0==2&&p<.02)?1.:0.; if(vC.a<.004||sz<.00005) gl_Position=vec4(9,9,0,1);
}`;
const BITS_F = `#version 300 es
precision highp float; in vec4 vC; flat in float vR; out vec4 o; void main(){ float a=1.; if(vR>.5){ vec2 q=gl_PointCoord*2.-1.; a=smoothstep(1.,.72,length(q)); if(a<.01) discard; } o=vC*a; }`;

const LOOK = {metal: 0, type: 1, dots: 2, pencil: 3, xray: 4, dither: 5, contour: 6, mosaic: 7, none: 8};
const MASK = {fade: 0, scan: 1, burst: 2, pixel: 3, vortex: 4, ember: 5, lens: 6, sweep: 7};
const STATE = {home: 0, burst: 1, atoms: 2, lanes: 3};

function Engine(canvas, opt = {}) {
  const gl = canvas.getContext('webgl2', {alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: 'high-performance', preserveDrawingBuffer: !!opt.keep});
  if (!gl || !(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'))) return null;       // half floats are enough
  const prog = (vs, fs, attrs) => {
    const p = gl.createProgram();
    for (const [t, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) { const sh = gl.createShader(t); gl.shaderSource(sh, s); gl.compileShader(sh); gl.attachShader(p, sh); p[t] = sh; }
    for (const i in attrs) gl.bindAttribLocation(p, +i, attrs[i]);
    gl.linkProgram(p); return p;
  };
  const P = {metal: prog(VS, METAL, {0: 'a'}), looks: prog(VS, LOOKS, {0: 'a'}), bits: prog(BITS_V, BITS_F, {})};
  const U = {}; const par = gl.getExtension('KHR_parallel_shader_compile');
  let state = 0;                                                      // 0 compiling, 1 ready, -1 failed
  function ready() {
    if (state) return state > 0;
    if (par) for (const k in P) if (!gl.getProgramParameter(P[k], par.COMPLETION_STATUS_KHR)) return false;
    for (const k in P) {
      const p = P[k];
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) { console.error('shader', k, gl.getShaderInfoLog(p[gl.VERTEX_SHADER]), gl.getShaderInfoLog(p[gl.FRAGMENT_SHADER]), gl.getProgramInfoLog(p)); state = -1; return false; }
      const u = U[k] = {}, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
      for (let i = 0; i < n; i++) { const a = gl.getActiveUniform(p, i); u[a.name.replace('[0]', '')] = [gl.getUniformLocation(p, a.name), a.type]; }
    }
    state = 1; return true;
  }
  const quad = gl.createVertexArray(); gl.bindVertexArray(quad); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  const tex = (min, mag) => { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, min); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, mag); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE); return t; };
  const L = gl.LINEAR, NN = gl.NEAREST, M = gl.LINEAR_MIPMAP_LINEAR;
  const tC = tex(M, L), tI = tex(NN, NN), tGlyph = tex(L, L), tText = tex(NN, NN), tStems = tex(NN, NN), tLabel = tex(M, L), fb = gl.createFramebuffer();
  let W = 0, H = 0, w = 0, h = 0, textN = 1;
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);

  {                                                                  // glyph sheet: printable ASCII, drawn once
    const c = document.createElement('canvas'), S = 64; c.width = 16 * S; c.height = 8 * S; const x = c.getContext('2d');
    x.fillStyle = '#000'; x.fillRect(0, 0, c.width, c.height); x.fillStyle = '#fff'; x.textAlign = 'center'; x.textBaseline = 'middle';
    for (let i = 33; i < 127; i++) { x.setTransform(1.62, 0, 0, 1, (i % 16 + .5) * S, ((i >> 4) + .52) * S); x.font = `600 ${S * .92}px Consolas,ui-monospace,Menlo,monospace`; x.fillText(String.fromCharCode(i), 0, 0, S * .6); }
    gl.bindTexture(gl.TEXTURE_2D, tGlyph); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, gl.RED, gl.UNSIGNED_BYTE, c);
  }
  function text(s) {
    const b = new Uint8Array([...s].map((c) => { const k = c.charCodeAt(0); return k > 32 && k < 127 ? k : 32; })); textN = b.length;
    gl.bindTexture(gl.TEXTURE_2D, tText); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8UI, textN, 1, 0, gl.RED_INTEGER, gl.UNSIGNED_BYTE, b);
  }
  text(opt.text || 'suno-producer ');
  {                                                                  // engraving on the label
    const S = 1024, c = document.createElement('canvas'); c.width = c.height = S; const x = c.getContext('2d');
    x.fillStyle = '#000'; x.fillRect(0, 0, S, S); x.fillStyle = x.strokeStyle = '#fff'; x.translate(S / 2, S / 2); x.textAlign = 'center';
    const ring = (t, r, px, a0) => { x.font = `600 ${px}px "Segoe UI",system-ui,sans-serif`; const n = t.length; [...t].forEach((ch, i) => { x.save(); x.rotate(a0 + i / n * Math.PI * 2); x.fillText(ch, 0, -r); x.restore(); }); };
    ring('SUNO-PRODUCER · PROMPT · TAKE · STEMS · MIX · MASTER · ', 404, 46, 0); ring('-14.0 LUFS · -1.0 dBTP · ', 296, 32, .4);
    x.lineWidth = 3; for (const r of [470, 372, 262]) { x.beginPath(); x.arc(0, 0, r, 0, 7); x.stroke(); }
    gl.bindTexture(gl.TEXTURE_2D, tLabel); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, gl.RED, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D);
  }
  let stems = null;
  function setStems(b64) {
    const s = atob(b64), n = s.length / 7, b = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) b[i] = s.charCodeAt(i);
    stems = {n, b}; gl.bindTexture(gl.TEXTURE_2D, tStems); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, n, 7, 0, gl.RED, gl.UNSIGNED_BYTE, b);
  }
  setStems(btoa(String.fromCharCode(...new Uint8Array(7 * 64).fill(90))));

  // bits
  const grid = opt.grid || 184, home = []; let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let j = 0; j < grid; j++) for (let i = 0; i < grid; i++) { const x = (i + .5) / grid * 2 - 1, y = (j + .5) / grid * 2 - 1, r = Math.hypot(x, y); if (r < .992 && r > .045) home.push([x, y, rnd(), rnd()]); }
  for (let i = home.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [home[i], home[j]] = [home[j], home[i]]; }
  const N = home.length, va = gl.createVertexArray(), bufs = [0, 1, 2].map(() => gl.createBuffer()); gl.bindVertexArray(va);
  bufs.forEach((b, i) => { gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, i ? new Float32Array(N * 4) : new Float32Array(home.flat()), gl.DYNAMIC_DRAW); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, 4, gl.FLOAT, false, 0, 0); });
  const put = (i, d, at = 0) => { gl.bindBuffer(gl.ARRAY_BUFFER, bufs[i]); gl.bufferSubData(gl.ARRAY_BUFFER, at, d); };

  // atoms per dimension, stacked like an equaliser. box in half-min units, y up. returns the dot positions for hit testing
  let atomPos = [], atomF = [], atomS = 0;
  function layoutAtoms(counts, box) {
    const n = counts.length, max = Math.max(...counts), bw = (box.x1 - box.x0) / n; let s = 0, across = 6;
    for (let k = 3; k < 15; k++) { const q = Math.min(bw * .80 / k, (box.y1 - box.y0) / Math.ceil(max / k)); if (q > s) { s = q; across = k; } }
    const d = new Float32Array(N * 4); atomPos = []; atomF = []; let k = 0;
    counts.forEach((c, b) => { const cx = box.x0 + (b + .5) * bw; for (let i = 0; i < c; i++, k++) { const x = cx + (i % across - (across - 1) / 2) * s, y = box.y0 + (Math.floor(i / across) + .5) * s, r = Math.sin(k * 12.9898) * 43758.5453, f = .2 + .8 * (r - Math.floor(r)); if (k < N) d.set([x, y, s * .68, f], k * 4); atomPos.push([x, y, b, i]); atomF.push(f); } });
    atomS = s * .68; put(1, d); return {pos: atomPos, step: s, bars: counts.map((c, b) => [box.x0 + (b + .5) * bw, box.y0 + Math.ceil(c / across) * s])};
  }
  const lightAtom = (k, on) => { if (atomPos[k]) put(1, new Float32Array([atomS * (on ? 2.6 : 1), on ? 2 : atomF[k]]), k * 16 + 8); };
  function layoutLanes(box, order) {
    const n = 7, d = new Float32Array(N * 4), lh = (box.y1 - box.y0) / n; let cell = lh * .86 / 15, cells = [];
    for (let k = 0; k < 40; k++) {
      cells = []; const cols = Math.floor((box.x1 - box.x0) / cell), rows = Math.floor(lh * .86 / cell / 2);
      for (let l = 0; l < n; l++) { const cy = box.y1 - (l + .5) * lh; for (let c = 0; c < cols; c++) { const e = stems.b[order[l] * stems.n + Math.floor(c / cols * stems.n)] / 255, q = Math.max(1, Math.round(e * rows)); for (let r = -q; r < q; r++) cells.push([box.x0 + (c + .5) * cell, cy + (r + .5) * cell, l, Math.abs(r + .5) / rows]); } }
      if (cells.length > N) cell *= 1.04; else break;
    }
    cells.slice(0, N).forEach((c, i) => d.set([c[0], c[1], cell * .78, c[2] === 0 ? 1.5 : .95 - c[3] * .5], i * 4));
    put(2, d); return {rows: [...Array(n)].map((_, l) => box.y1 - (l + .5) * lh), cell};
  }

  function size(cw, ch, dpr, ss) {
    W = Math.max(2, Math.round(cw * dpr)); H = Math.max(2, Math.round(ch * dpr)); if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
    const nw = Math.max(2, Math.round(W * ss)), nh = Math.max(2, Math.round(H * ss)); E.dpr = dpr; if (nw === w && nh === h) return; w = nw; h = nh;
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tC); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAX_LEVEL, Math.min(8, Math.floor(Math.log2(Math.max(w, h))))); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, w, h, 0, gl.RGBA, gl.HALF_FLOAT, null);
    gl.bindTexture(gl.TEXTURE_2D, tI); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, w, h, 0, gl.RGBA, gl.HALF_FLOAT, null);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tC, 0); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, tI, 0); gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  const base = {t: 0, pitch: .6, dist: 3.4, roll: 0, x: 0, y: 0, scale: .8, spin: 0, amp: 0, groove: 1, heat: 1, hot: 1, thick: .05, play: .3, env: 0, light: 0, n1: 6, k1: 17, n2: 8, k2: 21, modeMix: 0, a: 'metal', b: 'metal', mix: 0, mask: 'fade', warp: 0, gain: 1, bloom: 1, fade: 1, draw: 1, aberr: 0, wedge: 0, grain: .035, cell: 12, lens: [0, 0, 0], ink: [.93, .95, .98], hits: [], bits: 0, s0: 'home', s1: 'home', p: 0, swirl: 0, stag: .7};
  function set(k, vals) {
    const u = U[k]; gl.useProgram(P[k]);
    for (const n in vals) {
      const e = u[n]; if (!e) continue; const x = vals[n], l = e[0];
      switch (e[1]) { case gl.FLOAT: gl.uniform1f(l, x); break; case gl.FLOAT_VEC2: gl.uniform2fv(l, x); break; case gl.FLOAT_VEC3: gl.uniform3fv(l, x); break; case gl.FLOAT_VEC4: gl.uniform4fv(l, x); break; default: gl.uniform1i(l, x); }
    }
  }
  const bind = (i, t) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, t); };
  function render(st) {
    if (!ready() || !W) return false;
    const s = Object.assign({}, base, st), cam = [s.pitch, s.dist, s.roll, 0], pos = [s.x, s.y], hits = new Float32Array(24); s.hits.slice(-6).forEach((q, i) => hits.set(q, i * 4));
    gl.disable(gl.BLEND);
    if (s.fade > .002 || s.bits > .002) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.viewport(0, 0, w, h); gl.bindVertexArray(quad); bind(1, null); bind(0, tLabel);
      set('metal', {uRes: [w, h], uPos: pos, uCam: cam, uScale: s.scale, uT: s.t, uSpin: s.spin, uAmp: s.amp, uGroove: s.groove, uHeat: s.heat, uHot: s.hot, uThick: s.thick, uPlay: s.play, uEnv: s.env, uLight: s.light, uMode: [s.n1, s.k1, s.n2, s.k2], uModeMix: s.modeMix, uHit: hits, uLabel: 0});
      gl.drawArrays(gl.TRIANGLES, 0, 3); gl.bindFramebuffer(gl.FRAMEBUFFER, null); bind(0, tC); gl.generateMipmap(gl.TEXTURE_2D);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    if (s.fade > .002) {
      bind(0, tC); bind(1, tI); bind(2, tGlyph); bind(3, tStems); bind(4, tText); gl.bindVertexArray(quad);
      set('looks', {uRes: [W, H], uPos: pos, uScale: s.scale, uT: s.t, uMix: s.mix, uDpr: E.dpr, uLight: s.light, uWarp: s.warp, uGain: s.gain, uBloom: s.bloom, uFade: s.fade, uDraw: s.draw, uAberr: s.aberr, uWedge: s.wedge, uGrain: s.grain, uCell: s.cell, uA: LOOK[s.a], uB: LOOK[s.b], uMask: MASK[s.mask], uInk: s.ink, uC: 0, uI: 1, uGlyph: 2, uStems: 3, uText: 4, uTextN: textN, uBox: [...s.lens, 0]});
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    if (s.bits > .002) {
      bind(0, tC); gl.bindVertexArray(va);
      set('bits', {uRes: [W, H], uPos: pos, uCam: cam, uScale: s.scale, uT: s.t, uP: s.p, uSwirl: s.swirl, uThick: s.thick, uBitPx: 2 / grid * s.scale * 1.04, uStag: s.stag, uGain: s.gain, uFade: s.bits, uS0: STATE[s.s0], uS1: STATE[s.s1], uInk: s.ink, uC: 0});
      gl.drawArrays(gl.POINTS, 0, N);
    }
    return true;
  }
  const E = {gl, canvas, size, render, text, setStems, layoutAtoms, layoutLanes, lightAtom, ready, dpr: 1, base, N, get atoms() { return atomPos; }, get failed() { return state < 0; }};
  return E;
}
window.MetalEngine = Engine;
})();
