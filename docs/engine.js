/* Liquid metal that listens, and every way this page looks at it. WebGL2, no libraries.
   sim     331 spikes on ten rings, each one a spring; a song's envelope, a magnet and a falling drop pull on them
   height  the pool as one texture: spikes, standing waves, ripples, the rim of the record
   metal   that texture ray-marched under a painted studio, with one bounce between the spikes
   looks   metal, type, dots, pencil, x-ray, dither, contour, and the masks between them
   rods    seven stems, or a few numbers, as strands of the same metal that stick, stretch and can be plucked
   beads   the disc as ~26k drops that can burst, sort into atoms and run home */
(() => {
'use strict';
const VS = `#version 300 es
in vec2 a; out vec2 v; void main(){ v=a*.5+.5; gl_Position=vec4(a,0,1); }`;
const RINGS = 11, STEP = .0905, EXT = 1.02;                          // ring k holds 6k spikes, STEP apart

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

// the studio everything reflects: a window behind the metal, strips beside and behind the viewer, a long bank overhead, one warm lamp.
// gS widens every light: a patch of metal that turns too fast for one pixel sees a blurred studio instead of sparkling
const STUDIO = `
uniform float uEnv,uHot,uWet; float gS=0.,gH=1.;
float strip(float x,float c,float w,float s){ return smoothstep(w+s,w,abs(x-c)); }
float box(vec2 q,vec2 c,vec2 h,float s){ vec2 k=h/(h+gS*.6), d=smoothstep(h+s+gS,max(h-gS*.6,0.),abs(q-c)); return d.x*d.y*k.x*k.y; }
vec3 env(vec3 d){
  float az=atan(d.x,-d.z)+uEnv, el=asin(clamp(d.y,-1.,1.));
  az=mod(az+PI,TAU)-PI; vec2 q=vec2(az*cos(min(abs(el),1.35)),el);
  vec3 c=vec3(.006,.007,.010)+vec3(.030,.035,.046)*smoothstep(-.1,.5,el)*smoothstep(1.5,.4,el)*(1.-.55*uWet);
  float w=box(q,vec2(.10,.70),vec2(.40,.20),.05); c+=(1.-uWet)*vec3(.93,.98,1.08)*w*(.10+1.25*pow(clamp((el-.46)/.46,0.,1.),1.7))*(.75+.25*smoothstep(-.4,.5,az));
  c+=uWet*vec3(.94,.98,1.07)*(box(q,vec2(.06,.74),vec2(.62,.050),.045)*1.65+box(q,vec2(.30,1.02),vec2(.22,.016),.02)*1.2);
  c+=vec3(1.,1.02,1.05)*box(q,vec2(-.86,.62),vec2(.045,.42),.03)*2.3;
  c+=vec3(.90,.96,1.08)*box(q,vec2(1.02,.50),vec2(.13,.30),.09)*1.15;
  c+=vec3(1.)*box(q,vec2(2.2,.40),vec2(.05,.30),.04)*1.5;
  // standing flanks look sideways and back at us: give them tall, thin lights and a glowing horizon
  if(uWet>.01){
    c+=uWet*vec3(.92,.97,1.06)*box(q,vec2(-1.70,.16),vec2(.050,.66),.035)*2.1;
    c+=uWet*vec3(.80,.88,1.02)*box(q,vec2(2.62,.10),vec2(.030,.50),.03)*1.25;
    c+=uWet*vec3(.62,.72,.92)*smoothstep(-.50-gS,-.03,el)*smoothstep(.10+gS,-.03,el)*smoothstep(2.1,.5,abs(az+.25))*.30;
    c+=uWet*vec3(1.,.27,.055)*box(q,vec2(-2.24,.22),vec2(.085,.62),.07)*2.6*uHot*gH;
  }
  vec2 t=d.xz/max(d.y,.10); float ov=box(rot(.42)*t,vec2(.02,.0),vec2(.80,.055),.07)*step(0.,d.y); c+=vec3(1.,1.02,1.06)*ov*1.9*(1.-.80*uWet);
  c+=vec3(.7,.78,.9)*exp(-dot(t-vec2(-.5,.35),t-vec2(-.5,.35))*7.)*.35*step(0.,d.y);
  c+=(1.-uWet)*vec3(1.,.33,.085)*box(q,vec2(-2.35,.20),vec2(.22,.20),.18)*2.0*uHot;
  c+=vec3(1.,.40,.12)*exp(-pow((el-.03)/(.05+gS*.5),2.))*(.25+.75*smoothstep(1.5,.1,abs(az-.15)))*.50*uHot*(1.-.7*uWet);
  c+=vec3(.55,.62,.74)*exp(-pow((el-.30)/(.012+gS*.4),2.))*.35*smoothstep(1.6,.6,abs(az))*.012/(.012+gS*.4);
  return c;
}
`;
const HEIGHT = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
in vec2 v; out vec4 o;                                               // height, slope x, slope z, heat
${COMMON}
uniform float uT,uAmp,uGroove,uThick,uModeMix,uSpike,uFlow,uSharp; uniform vec4 uPh; uniform float uRing[${RINGS}];
uniform vec4 uMode,uHit[6]; uniform sampler2D uCells;
float bess(float n,float x){ float a=pow(min(1.,x/(n*1.05+.5)),n+.001); return a*sqrt(.9/(x+.9))*cos(x-n*1.5708-.6); }
float wave(vec2 p){
  float r=length(p), th=atan(p.y,p.x), w=0.;
  if(uAmp>.0005){
    float a=bess(uMode.x,uMode.y*r)*cos(uMode.x*th)*1.25+.55*bess(0.,uMode.y*r*1.02);
    float b=bess(uMode.z,uMode.w*r)*cos(uMode.z*th)*1.25+.55*bess(0.,uMode.w*r*1.02);
    w=mix(a,b,uModeMix)*(.70+.30*cos(uT*2.1)); w=w>0.?pow(w,1.5)*1.7:w*.55; w*=uAmp;
  }
  for(int i=0;i<6;i++){ float age=uT-uHit[i].z; if(uHit[i].w>0.&&age>0.&&age<3.2){ float d=length(p-uHit[i].xy), q=d-age*.62; w+=uHit[i].w*exp(-age*1.7)*exp(-q*q*70.)*cos(q*46.)*(1.-exp(-age*14.)); } }
  return w*smoothstep(1.,.80,r);
}
void main(){
  vec2 p=(v*2.-1.)*${EXT}; float r=length(p); if(r>1.){ o=vec4(-1.,0.,0.,0.); return; }
  float e=mix(.13,.035,uGroove), x=clamp((r-(1.-e))/e,0.,1.), prof=sqrt(max(0.,1.-x*x));
  float h=uThick*prof+uGroove*(smoothstep(.352,.338,r)*.006-smoothstep(.052,.044,r)*.05); vec2 g=vec2(0); float heat=0.;
  if(x>0.) g+=-uThick*x/max(prof,.12)/e*p/r;
  { float w=wave(p), q=.0032; h+=w; g+=vec2(wave(p+vec2(q,0))-w,wave(p+vec2(0,q))-w)/q; heat=smoothstep(.45,1.15,w/max(uAmp,.02))*step(.0006,uAmp); }
  if(uFlow>.0001){                                                   // slow swell: long wavelengths, so the light runs in long lines
    float k=uFlow*smoothstep(1.,.86,r)*(1.-uGroove); vec2 a=vec2(4.1,2.3),b=vec2(-2.7,5.2),c=vec2(6.4,-3.8); float A=dot(p,a)+uPh.x,B=dot(p,b)-uPh.y+1.3*sin(p.x*2.1+uPh.w),C=dot(p,c)+uPh.z;
    h+=k*(sin(A)+.8*sin(B)+.45*sin(C)); g+=k*(a*cos(A)+.8*(b+vec2(2.73*cos(p.x*2.1+uPh.w),0.))*cos(B)+.45*c*cos(C)); }
  if(uSpike>.001){
    float th=atan(p.y,p.x)/TAU, soft=smoothstep(1.,.90,r), R=${(STEP * 1.34).toFixed(5)}; int k0=int(floor(r/${STEP}+.5));
    for(int dk=-1;dk<=1;dk++){ int k=k0+dk; if(k<0||k>=${RINGS}) continue; float n=max(1.,6.*float(k)), rr=float(k)*${STEP}; float id0=k==0?0.:floor((th-uRing[k])*n+.5); int reach=k==0?0:k==1?2:1;
      for(int di=-reach;di<=reach;di++){ float id=id0+float(di), an=(id/n+uRing[k])*TAU; vec4 s=texelFetch(uCells,ivec2(int(mod(id,n)),k),0); float a=s.x*uSpike*soft; if(a<.0008) continue;
        vec2 q=p-rr*vec2(cos(an),sin(an)); float f0=1.-length(q)/R; if(f0<=0.) continue; q-=s.yz*f0*f0;                    // the tip leans further than the foot
        float d=sqrt(dot(q,q)+${(.0074 ** 2).toFixed(7)}), f=1.-d/R; if(f<=0.) continue;
        float ex=1.75+uSharp*clamp(a,0.,.42), sh=pow(f,ex), br=f*f*(3.-2.*f), pt=.86*smoothstep(.015,.13,a);
        h+=a*mix(br,sh,pt); g-=a*mix(6.*f*(1.-f),ex*pow(f,ex-1.),pt)/R*q/d; heat=max(heat,s.w*smoothstep(.35,.95,sh)); } }
  }
  o=vec4(h,g,heat);
}`;

const METAL = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
in vec2 v; layout(location=0) out vec4 oC; layout(location=1) out vec4 oI; layout(location=2) out float oD;
${COMMON}${CAMERA}${STUDIO}
uniform float uT,uSpin,uGroove,uHeat,uThick,uPlay,uTop,uLow,uNeck; uniform float uMelt; uniform vec4 uDrop; uniform vec3 uLamp; uniform vec2 uFall;
uniform sampler2D uLabel,uH;
vec4 at(vec2 p){ return textureLod(uH,p*${(.5 / EXT).toFixed(6)}+.5,0.); }
float smin(float a,float b,float k){ float h=max(k-abs(a-b),0.)/k; return min(a,b)-h*h*k*.25; }
float sd(vec3 p){ return smin((p.y-at(p.xz).x)*.34,length(p-uDrop.xyz)-uDrop.w,uNeck); }
vec3 slope(vec4 k){ return normalize(vec3(-k.y,1.,-k.z)); }
// what the metal sees: another flank, the drop, or the studio
vec3 look(vec3 P,vec3 n,vec3 R){
  if(uDrop.w>.001){ vec3 o=P-uDrop.xyz; float b=dot(o,R), c=dot(o,o)-uDrop.w*uDrop.w, D=b*b-c; if(D>0.&&-b-sqrt(D)>.02){ vec3 q=P+R*(-b-sqrt(D)); return env(reflect(R,normalize(q-uDrop.xyz)))*.80; } }
  vec3 q=P+n*.010; float t=q.y>uTop&&R.y<0.?(uTop-q.y)/R.y:0.;
  for(int i=0;i<30;i++){ vec3 s=q+R*t; if((s.y>uTop&&R.y>=0.)||dot(s.xz,s.xz)>1.||t>1.4) break; vec4 k=at(s.xz); float d=s.y-k.x; if(d<0.){ vec3 m=slope(k); vec3 R2=reflect(R,m); R2.y=abs(R2.y); gS=max(gS*2.,.16); return env(R2)*(.50+.40*pow(1.-max(0.,dot(m,-R)),4.))*smoothstep(-.02,.10,s.y+.01)+vec3(1.,.27,.055)*k.w*k.w*1.6*uHeat; } t+=max(.0085,d*.48); }
  return env(R);
}
void main(){
  float mn=min(uRes.x,uRes.y); vec2 s=(v*2.-1.)*uRes/mn; s=(s-uPos)/uScale; s=rot(uCam.z)*s;
  vec3 ro,f,rt,up; camera(ro,f,rt,up); vec3 rd=normalize(f*uCam.y+rt*s.x+up*s.y);
  oC=vec4(0); oI=vec4(9.,9.,0.,1.); oD=99.; if(ro.y>uTop&&rd.y>-1e-4) return; if(abs(rd.y)<1e-4) rd.y=rd.y<0.?-1e-4:1e-4;
  float ta=(uTop-ro.y)/rd.y, tb=(uLow-ro.y)/rd.y, t0=max(min(ta,tb),0.), t1=max(ta,tb); bool hit=false; vec3 P,Nn; vec4 K=vec4(0);
  bool near=false; if(uDrop.w>.001){ vec3 o=ro-uDrop.xyz; float b=dot(o,rd); near=dot(o,o)-b*b<pow(uDrop.w+uNeck*.9+.05,2.); if(near) t0=min(t0,-b-uDrop.w-uNeck-.05); }
  if(near){
    float t=t0; for(int i=0;i<90;i++){ vec3 p=ro+rd*t; float d=sd(p); if(d<.0012){ hit=true; break; } t+=max(.002,d*.85); if(t>t1) break; }
    if(hit){ P=ro+rd*t; vec2 e=vec2(.0035,0); Nn=normalize(vec3(sd(P+e.xyy)-sd(P-e.xyy),sd(P+e.yxy)-sd(P-e.yxy),sd(P+e.yyx)-sd(P-e.yyx))); K=at(P.xz); K.w*=smoothstep(.05,.0,P.y-K.x); if(length(P.xz)>1.) K=vec4(0); }
  } else {
    vec2 o=ro.xz,d=rd.xz; float A=dot(d,d),B=dot(o,d),D2=B*B-A*(dot(o,o)-1.); if(D2<0.&&A>1e-6) return;
    if(A>1e-6){ float q=sqrt(D2); t0=max(t0,(-B-q)/A); t1=min(t1,(-B+q)/A); } if(t1<=t0) return;
    float t=t0,pt=t0,lz=length(d); bool flatD=uTop<uThick+.09;
    if(flatD){ float dt=(t1-t0)/40.; for(int i=0;i<=40;i++){ vec3 p=ro+rd*t; if(p.y<at(p.xz).x){ hit=true; break; } pt=t; t+=dt; } }
    else for(int i=0;i<150;i++){ vec3 p=ro+rd*t; float y=p.y-at(p.xz).x; if(y<0.){ hit=true; break; } pt=t; t+=clamp(y/(max(-rd.y,0.)+(2.0+24.*max(p.y-uThick,0.))*lz),.0014+.00013*float(i)*(1.-smoothstep(.02,.10,p.y-uThick)),.05); if(t>t1) break; }
    if(!hit) return;
    float a=pt,b=t; for(int i=0;i<6;i++){ float m=.5*(a+b); vec3 p=ro+rd*m; if(p.y<at(p.xz).x) b=m; else a=m; }
    P=ro+rd*b; K=at(P.xz); Nn=slope(K);
  }
  if(!hit) return; float r=length(P.xz); if(!near&&r>.9995) return;
  vec3 rr=vec3(P.x,0,P.z)/max(r,1e-4); float th=atan(P.z,P.x)+uSpin; vec2 L2=r*vec2(cos(th),sin(th)); float foot=2./(mn*uScale)/max(.25,sin(uCam.x)), ndv=max(0.,dot(Nn,-rd)); vec3 c=vec3(0);
  { vec2 q=P.xz-uLamp.xy; gH=mix(1.,.05+1.15*exp(-dot(q,q)/(uLamp.z*uLamp.z)),uWet); }                                          // the warm lamp hangs over one place
  if(!near&&uWet>.01){                                              // how far the normal turns inside one pixel
    vec2 away=normalize(P.xz-ro.xz+1e-5)*foot*.75, side=vec2(-away.y,away.x)*max(.25,sin(uCam.x)); vec3 na=slope(at(P.xz+away)), nb=slope(at(P.xz+side)); gS=clamp((length(na-Nn)+length(nb-Nn))*.9-.03,0.,.55)*uWet; }
  if(uGroove<.02){
    c=look(P,Nn,reflect(rd,Nn)); float fr=pow(1.-ndv,5.); c*=mix(vec3(.80,.82,.86),vec3(1.),fr);
    float cav=clamp(.55+(K.x-textureLod(uH,P.xz*${(.5 / EXT).toFixed(6)}+.5,5.).x)*6.5,.16,1.); if(!near) c*=mix(1.,cav,uWet);
  } else {
    // the record: grooves only tilt the normal along the radius, which is what draws the bow tie of light
    float band=smoothstep(.372,.382,r)*smoothstep(.968,.958,r), gap=0.; gap=max(gap,strip(r,.505,.0035,.0025)); gap=max(gap,strip(r,.622,.0035,.0025)); gap=max(gap,strip(r,.742,.0035,.0025)); gap=max(gap,strip(r,.868,.0035,.0025));
    float g=uGroove*band*(1.-gap*.92), fine=0.,fr=1.; for(int i=0;i<4;i++){ float fq=48.*fr; fine+=(n1(r*fq+float(i)*17.)-.5)*smoothstep(.55,.12,foot*fq)*.9; fr*=3.1; }
    float wob=(n2(vec2(cos(th),sin(th))*2.6+vec2(41.+r*8.,37.-r*6.))-.5)*.06, lab=uGroove*smoothstep(.345,.335,r), sp=mix(.012,.40,g)+lab*.07, ws=0.;
    for(int i=-4;i<=4;i++){ float k=float(i)/4., w=exp(-k*k*1.7); vec3 n=normalize(Nn+rr*(k*sp+(fine*.34+wob)*g+fine*.05*lab)); vec3 R=reflect(rd,n); c+=env(R)*w; ws+=w; if(sp<.02) break; }
    c/=ws; c*=mix(vec3(.88,.90,.93),vec3(1.),pow(1.-ndv,3.));
    float lc=dot(c,vec3(.3,.59,.11)); c*=mix(1.,clamp(pow(lc*2.15,1.55)/max(lc*2.15,.001),0.,2.6)*1.45,g); c*=1.-.40*g*(1.-smoothstep(.0,.5,abs(fine)));
    float ink=texture(uLabel,L2/.70+.5).r*step(r,.35); c=mix(c,c*.16,ink*lab); c*=1.-uGroove*smoothstep(.050,.044,r)*.97;
    if(uGroove<.98&&uTop>uThick+.09) c=mix(look(P,Nn,reflect(rd,Nn))*.82,c,smoothstep(0.,.9,uGroove));
    float rp=mix(.945,.40,fract(uPlay)), dr=abs(r-rp-.0016*sin(th*3.)), ang=fract((th+uT*.9)/TAU), tr=exp(-dr*dr/(.0000095+foot*foot*.6))*pow(1.-ang,2.2)*g, core=uGroove*(exp(-pow((r-.058)/.012,2.)))*.55;
    c+=(vec3(1.,.27,.055)*(tr*4.2+core)+vec3(1.,.72,.38)*tr*tr*3.)*uHeat;
  }
  c*=mix(1.,.06+.94*smoothstep(uFall.x,uFall.y,P.z),uWet);                             // the light dies away toward the viewer
  c+=(vec3(1.,.27,.055)*K.w*K.w*2.7+vec3(1.,.72,.38)*pow(K.w,5.)*2.2)*uHeat;
  float edge=near?1.:smoothstep(.9995,.9995-foot*1.6,r); edge*=mix(1.,smoothstep(uFall.x,uFall.y,P.z),uMelt); oC=vec4(c*edge,edge); oI=vec4(L2,P.y-uThick*.5,ndv); oD=dot(P-ro,f);
}`;

// a real lens has one plane in focus. Gather on a spiral; a sharp point never bleeds, a blurred one spreads
const LENS = `#version 300 es
precision highp float; in vec2 v; out vec4 o; uniform sampler2D uC,uD; uniform vec2 uTex; uniform float uFocus,uDof;
float coc(float z){ return z>50.?0.:clamp((1.-uFocus/z)*uDof,-1.,1.)*uTex.y*.030; }
void main(){
  float z=textureLod(uD,v,0.).r, c0=coc(z), R=abs(c0); vec2 px=1./uTex;
  { float m=R; for(int i=0;i<16;i++){ float a=float(i)*.785+.4; vec2 q=v+px*vec2(cos(a),sin(a))*uTex.y*(i<8?.010:.023); float zq=textureLod(uD,q,0.).r, cq=coc(zq); cq=z>50.?abs(cq):-cq; if(cq>(i<8?.008:.020)*uTex.y||i<8) m=max(m,cq); } R=max(R,m*.92); }          // something blurred in front reaches over this pixel
  vec4 s=textureLod(uC,v,0.); float w=1.; if(R<.7){ o=s; return; }
  float lod=clamp(log2(R*.30),0.,3.);
  for(int i=0;i<34;i++){ float r=sqrt((float(i)+.5)/34.)*R, a=float(i)*2.39996; vec2 q=v+px*r*vec2(cos(a),sin(a)); float zz=textureLod(uD,q,0.).r, c=abs(coc(zz)); if(zz>50.) c=R;
    float k=smoothstep(r-1.,r+1.,zz>z+.02?min(c,max(abs(c0),.01)*1.0):c); vec4 t=textureLod(uC,q,lod); k*=1.+dot(t.rgb,vec3(.33))*.5; s+=t*k; w+=k; }
  o=s/w;
}`;
const LOOKS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
in vec2 v; out vec4 o;
${COMMON}
uniform vec2 uRes,uPos,uTex; uniform float uTx,uScale,uT,uMix,uDpr,uLight,uWarp,uGain,uBloom,uFade,uDraw,uAberr,uWedge,uGrain,uCell;
uniform int uA,uB,uMask; uniform vec3 uInk;
uniform sampler2D uC,uI,uGlyph,uStems; uniform highp usampler2D uText; uniform int uTextN;
uniform vec4 uBox;             // lens: x,y,r in half-min units
vec3 tone(vec3 c){ c*=uGain; c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14); return pow(clamp(c,0.,1.),vec3(1./2.2)); }
float lum(vec3 c){ return dot(c,vec3(.3,.59,.11)); }
vec4 C(vec2 u,float l){ if(u.x<0.||u.y<0.||u.x>1.||u.y>1.) return vec4(0); return textureLod(uC,u,l); }
vec4 T(vec2 u,float l){ vec4 c=C(u,l); if(c.a<.002) return vec4(0); return vec4(tone(c.rgb/c.a),c.a); }   // display colour, straight alpha
vec4 PM(vec2 u){ vec4 c=C(u,0.); if(c.a<.002) return vec4(0); return vec4(tone(c.rgb/c.a)*c.a,c.a); }
float key(vec4 c){ return dot(c.rgb,vec3(.3,.59,.11))+c.a*.22; }
vec4 clean(vec2 u){                                                  // thin bright edges on black alias badly: smooth along the edge only
  vec2 e=.75/uTex; vec4 m=PM(u),a=PM(u-e),b=PM(u+vec2(e.x,-e.y)),c=PM(u+vec2(-e.x,e.y)),d=PM(u+e); float A=key(a),B=key(b),G=key(c),D=key(d),M=key(m),lo=min(M,min(min(A,B),min(G,D))),hi=max(M,max(max(A,B),max(G,D)));
  if(hi-lo<max(.035,hi*.09)) return m; vec2 k=vec2(G+D-A-B,A+G-B-D); k*=1./(min(abs(k.x),abs(k.y))+max((A+B+G+D)*.03,.008)); k=clamp(k,-7.,7.)/uTex;
  vec4 p=.5*(PM(u-k*.1667)+PM(u+k*.1667)), q=p*.5+.25*(PM(u-k*.5)+PM(u+k*.5)); float Q=key(q); return Q<lo||Q>hi?p:q;
}
vec4 metal(vec2 u){
  vec4 c=clean(u);
  if(uAberr>.0005){ vec2 d=(u-.5)*uAberr; c.r=PM(u+d).r; c.b=PM(u-d).b; }
  return c;
}
vec3 inked(vec3 c){ float sat=clamp((c.r-c.b)*2.2-.18,0.,1.); return mix(uInk,vec3(1.,.42,.14),sat); }
vec4 type_(vec2 u){
  vec2 cell=vec2(.62,1.12)*uCell*uDpr, px=u*uRes; vec2 id=floor(px/cell), f=fract(px/cell); vec2 cu=(id+.5)*cell/uRes;
  vec4 m=T(cu,log2(cell.x)-.6); if(m.a<.25) return vec4(0);
  float l=lum(m.rgb); float rows=floor(uRes.y/cell.y), cols=ceil(uRes.x/cell.x);
  int n=int(mod((rows-id.y)*cols+id.x+floor(uTx*3.),float(uTextN))); uint g=texelFetch(uText,ivec2(n,0),0).r;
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
// round drops that swell until they run together: the way one surface leaves and the next arrives
float drops(vec2 q,float cs,float grow,float seed,float ray){
  vec2 g=q/cs, id=floor(g); float f=0.; for(int j=-1;j<=1;j++) for(int i=-1;i<=1;i++){ vec2 c=id+vec2(i,j), o=vec2(h21(c+seed),h21(c+seed+17.)), d=g-(c+.5+(o-.5)*.62); float k=grow-ray*length((c+.5)*cs)-(h21(c+seed+31.)-.5)*.42; float r=smoothstep(-.10,.50,k), w=max(0.,1.-dot(d,d)/1.32); f+=2.9*r*w*w*w; } return f; }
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
  else if(uMask==2||uMask==3){ float f=uMask==2?drops(q,.085,p*2.1-.30,0.,1.):drops(q,.070,p*1.35-.22,3.,0.); m=smoothstep(.92,1.08,f); hot=exp(-pow((f-1.)/.16,2.))*.85*smoothstep(0.,.12,p)*smoothstep(1.,.88,p); }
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
const RODS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
in vec2 v; out vec4 o;
${COMMON}${STUDIO}
uniform vec2 uRes; uniform float uT,uX0,uR,uMin,uK,uFade,uHead,uGain,uWave,uEven,uLight; uniform int uN; uniform float uY[7],uX1[7],uTone[7],uOld[7],uOldY[7]; uniform vec4 uPl[7],uM; uniform sampler2D uE;
vec3 tone(vec3 c){ c*=uGain; c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14); return pow(clamp(c,0.,1.),vec3(1./2.2)); }
float smin(float a,float b,float k){ float h=max(k-abs(a-b),0.)/k; return min(a,b)-h*h*k*.25; }
float lane(int l,vec2 p,out float R){
  float x1=uX1[l], w=max(x1-uX0,1e-4), u=(p.x-uX0)/w, y=uY[l];
  float e=uEven; if(uWave>.001){ vec2 q=vec2(clamp(u,.001,.999),(float(l)+.5)/7.), h=vec2(.5/192.,0.); e=mix(uEven,.5*texture(uE,q).r+.25*(texture(uE,q-h).r+texture(uE,q+h).r),uWave); }
  float swell=exp(-pow((p.x-uHead)/.045,2.))*step(uX0,uHead);
  R=uMin+uR*pow(e,.92)*(1.+.40*swell);
  vec4 q=uPl[l]; if(q.x>.0001) y+=q.x*sin(PI*clamp(u,0.,1.)*q.w)*sin(q.y*q.z)*exp(-q.z*1.9);                                  // plucked: a standing wave that dies away
  float g=exp(-pow((p.x-uM.x)/.13,2.))*exp(-pow((uM.y-uY[l])/uM.w,2.))*uM.z; y+=(uM.y-y)*g; R*=1.-.35*g;                       // the magnet draws the strand toward it, and draws it thin
  float dx=max(max(uX0+R-p.x,p.x-x1+R),0.); return length(vec2(dx,p.y-y))-R;
}
// one skin over all strands: signed distance, how thick the body is here, how much of it is molten
float skin(vec2 p,out float m,out float hot){
  float d=1e3,R,ws=0.,tw=0.; m=0.; float k=uK+.055*exp(-pow((p.x-uHead)/.035,2.))*step(uX0,uHead);
  for(int l=0;l<uN;l++){ float q=lane(l,p,R), w=exp(-max(q,-.02)*70.); d=l==0?q:smin(d,q,k); m+=w*max(R,1e-4); tw+=w*uTone[l]; ws+=w; }
  m/=max(ws,1e-6); hot=tw/max(ws,1e-6); return d;
}
void main(){
  float mn=min(uRes.x,uRes.y); vec2 p=(v*2.-1.)*uRes/mn; float px=2./mn, m,hot,a,b; if(uFade<.002) discard;
  float d=skin(p,m,hot), cov=clamp(.5-d/px,0.,1.), lit=0.;
  for(int l=0;l<uN;l++) if(uTone[l]>.01&&p.x<uX1[l]+.1){ float y=(p.y-uY[l])/.13; lit+=uTone[l]*exp(-y*y)*smoothstep(uX1[l]+.05,uX1[l]-.05,p.x)*smoothstep(uX0-.05,uX0+.05,p.x); }
  if(cov<=0.){
    float g=lit*.11*exp(-max(d,0.)*24.); o=vec4(vec3(1.,.30,.08)*g,g);
    for(int l=0;l<uN;l++) if(uOld[l]>0.){ float R=uMin+uR; vec2 q=vec2(max(max(uX0+R-p.x,p.x-uOld[l]+R),0.),p.y-uOldY[l]); float e=abs(length(q)-R), k=smoothstep(px*1.5,px*.4,e)*.62; o=max(o,vec4(vec3(.62,.66,.72)*k,k)); }
    o*=uFade; return; }
  float e=px*.8; vec2 g=vec2(skin(p+vec2(e,0),a,b)-skin(p-vec2(e,0),a,b),skin(p+vec2(0,e),a,b)-skin(p-vec2(0,e),a,b))/(2.*e);
  float sheet=smoothstep(1.0,1.5,-d/m); m=max(m,-d); float t=clamp(1.+d/m,0.,1.); vec3 n=vec3(g*t,sqrt(max(0.,1.-t*t))+.03); n.y+=sheet*.62*sin(p.y*74.+6.5*n2(vec2(p.x*1.7-uT*.22,p.y*5.+uT*.05))); n=normalize(n);          // where strands have run together: long lines of light on the sheet
  float up=n.y+n.x*.10, dr=n2(vec2(p.x*2.3-uT*.06,uY[0]*3.+p.y*2.))-.5;
  float win=smoothstep(.26,.44,up)*smoothstep(.985,.76,up), low=smoothstep(-.16,-.52,up)*smoothstep(-1.,-.80,up);                 // a long window above, a dark horizon, a cool floor
  vec3 c=vec3(.026,.030,.038)+vec3(.92,.96,1.04)*win*(1.02+.7*dr)+vec3(.27,.33,.43)*low*(.95+.7*dr)+vec3(.09,.11,.14)*pow(1.-n.z,4.);
  float s=exp(-pow((p.x-uHead)/.05,2.))*step(uX0,uHead); { float wl=clamp(s*s*.95+lit*.62*smoothstep(-.1,.9,up)*smoothstep(1.,.8,up),0.,1.)*(1.-hot); c=mix(c,c*vec3(1.06,.36,.085),wl)+vec3(1.,.17,.02)*wl*.11; }        // the molten one lights its neighbours
  float core=pow(n.z,1.7), fl=.74+.42*n2(vec2(p.x*7.-uT*.55,p.y*20.)); vec3 lava=(mix(vec3(.62,.030,.002),vec3(1.,.115,.012),hot)*(.34+.92*core)+vec3(.70,.22,.05)*pow(core,5.)*.55*hot)*fl; c=mix(c,c*vec3(.50,.20,.08),smoothstep(0.,.42,hot))+lava*hot;      // cooling: the glow goes dark red before the silver comes back
  if(uLight>.5) c*=mix(1.,.50*mix(1.,.10,smoothstep(.50,.98,t)),1.-hot);            // on a white page the silver has to be darker than the page
  o=vec4(tone(c)*cov,cov)*uFade;
}`;

const BEADS_V = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
layout(location=0) in vec4 aHome; layout(location=1) in vec4 aAtom; layout(location=2) in vec4 aLane;
${COMMON}${CAMERA}
uniform float uT,uP,uSwirl,uThick,uBitPx,uStag,uGain,uFade; uniform int uS0,uS1; uniform sampler2D uC; uniform vec3 uInk,uMag;
out vec4 vC; flat out vec4 vD;                                       // direction, half length, size in pixels
vec3 tone(vec3 c){ c*=uGain; c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14); return pow(clamp(c,0.,1.),vec3(1./2.2)); }
vec4 metalC; float mn;
void state(int k,out vec2 pos,out float sz,out vec4 col){
  float z; vec3 H=vec3(aHome.x,uThick,aHome.y);
  if(k==0){ pos=project(H,z); sz=uBitPx; col=metalC; }
  else if(k==1){ float a=aHome.z*TAU, e=pow(aHome.w,.6), big=pow(aHome.z,9.); vec3 d=normalize(vec3(aHome.x*1.3+cos(a)*.6,.25+1.5*aHome.w,aHome.y*1.3+sin(a)*.6));
    vec3 P=H+d*(.35+1.5*e)+.12*vec3(sin(uT*.7+a*3.),cos(uT*.6+a*5.),sin(uT*.5+a*7.)); P.xz=rot(.35+aHome.w*.5)*P.xz; pos=project(P,z); sz=uBitPx*clamp(uCam.y/z,.3,3.2)*(.34+.5*aHome.w+5.2*big*big); col=vec4(mix(metalC.rgb,vec3(.86,.90,.96),.45),metalC.a); if(aHome.w>.972){ col.rgb=vec3(1.,.42,.12); } }
  else if(k==2){ pos=aAtom.xy; sz=aAtom.z; vec2 dm=uMag.xy-pos; float g=exp(-dot(dm,dm)/.0110)*uMag.z; pos+=dm*g*.26; sz*=1.+.95*g; col=vec4(aAtom.w>1.?vec3(1.,.44,.13):uInk*(.42+.58*aAtom.w),step(.0001,aAtom.z)); }
  else { pos=aLane.xy; sz=aLane.z; col=vec4(aLane.w>1.?vec3(1.,.44,.13):uInk*mix(.55,1.,aLane.w),step(.0001,aLane.z)); }
}
vec2 a,b; float q;
vec2 path(float p){
  vec2 pos=mix(a,b,p);
  if(abs(uSwirl)>.001){                                              // spiral into place: the turn left to go shrinks to zero
    vec2 da=a-uPos,db=b-uPos; float ra=length(da),rb=length(db),ta=atan(da.y,da.x),tb=atan(db.y,db.x),dt=mod(tb-ta+PI,TAU)-PI;
    float turn=uSwirl*TAU*(.6+.4*q)*(1.-p), rr=mix(ra,rb,p)*(1.-.30*sin(p*PI)), t=ta+dt*p-turn;
    pos=mix(a,uPos+rr*vec2(cos(t),sin(t)),smoothstep(0.,.10,p)); }
  return pos;
}
void main(){
  mn=min(uRes.x,uRes.y); float z; vec2 h=project(vec3(aHome.x,uThick,aHome.y),z); vec2 uv=(h*mn/uRes+1.)*.5; vec4 m=textureLod(uC,uv,2.); metalC=vec4(tone(m.rgb/max(m.a,.01)),smoothstep(.1,.5,m.a));
  q=fract(aHome.z*7.31+aHome.w*3.17); float lin=clamp(uP*(1.+uStag)-q*uStag,0.,1.), p=lin*lin*(3.-2.*lin);
  float sa,sb; vec4 ca,cb; state(uS0,a,sa,ca); state(uS1,b,sb,cb); vec2 pos=path(p);
  float sz=mix(sa,sb,p), sp=6.*lin*(1.-lin); vec2 dv=(path(min(1.,p+.012))-path(max(0.,p-.012)))/.024*sp; float L=clamp(length(dv)*.028/max(sz,.0015),0.,3.2)*smoothstep(0.,.02,lin)*smoothstep(1.,.98,lin);
  vC=mix(ca,cb,p); vC.a*=uFade; float full=sz*(1.+L); vD=vec4(length(dv)>1e-5?normalize(dv):vec2(1,0),L,full*mn*.5);
  gl_Position=vec4(pos*mn/uRes,0,1); gl_PointSize=clamp(full*mn*.5+1.5,1.5,240.);
  if(vC.a<.004||sz<.00005) gl_Position=vec4(9,9,0,1);
}`;
const BEADS_F = `#version 300 es
precision highp float; in vec4 vC; flat in vec4 vD; out vec4 o;
void main(){
  vec2 q=(gl_PointCoord*2.-1.)*vec2(1,-1); float S=vD.w+1.5; q*=S/max(vD.w,.8); q=vec2(dot(q,vD.xy),dot(q,vec2(-vD.y,vD.x)));     // along and across the way it flies
  float L=vD.z/(1.+vD.z), R=1./(1.+vD.z); float t=clamp(q.x,-L,L); vec2 c=vec2(q.x-t,q.y)/R; float d=length(c), px=2./max(vD.w*R,.8); float a=smoothstep(1.+px*.5,1.-px*.5,d); if(a<.01) discard;
  vec3 col=vC.rgb; if(vD.w*R>2.6){ vec2 w=vD.xy*c.x+vec2(-vD.y,vD.x)*c.y; float nz=sqrt(max(0.,1.-min(d*d,1.))); vec3 n=vec3(w,nz);                          // a small mirror ball: window, dark band, floor
    float up=n.y*.86+n.x*-.18; float win=smoothstep(.30,.46,up)*smoothstep(.93,.74,up), dark=smoothstep(.34,.02,abs(up+.02)), fl=smoothstep(-.28,-.75,up);
    float k=smoothstep(2.6,4.6,vD.w*R), big=smoothstep(5.,11.,vD.w*R); vec3 b=vC.rgb*(mix(.44,.24,big)+1.0*win+mix(.30,.42,big)*fl-mix(.10,.16,big)*dark)+vec3(1.)*win*win*.34; b+=vC.rgb*pow(1.-nz,3.)*.35; col=mix(col,b,k); }
  o=vec4(col,1.)*a*vC.a;
}`;
const LOOK = {metal: 0, type: 1, dots: 2, pencil: 3, xray: 4, dither: 5, contour: 6, mosaic: 7, none: 8};
const MASK = {fade: 0, scan: 1, burst: 2, pixel: 3, vortex: 4, ember: 5, lens: 6, sweep: 7};
const STATE = {home: 0, burst: 1, atoms: 2, lanes: 3};

// ---------- the spikes: springs on rings. Angle is time, so a ring is one stem's last few seconds standing up
function Ferro() {
  const CW = 6 * (RINGS - 1), n = (k) => k ? 6 * k : 1, N = CW * RINGS, a = new Float32Array(N), v = new Float32Array(N), lx = new Float32Array(N), lz = new Float32Array(N), ht = new Float32Array(N), out = new Float32Array(N * 4), ring = new Float32Array(RINGS);
  const LANE = [0, 0, 1, 0, 3, 2, 4, 1, 5, 6, 2], WEIGHT = [1.22, 1.12, 1.04, .97, .90, .80, .62, .36, .12, .02, 0], TAU = Math.PI * 2; let env = null, cols = 0, top = 0;
  const level = (l, c) => { if (!env) return .4; c = ((c % cols) + cols) % cols; const i = c | 0, f = c - i, b = l * cols; return (env[b + i] * (1 - f) + env[b + (i + 1) % cols] * f) / 255; };
  function step(dt, o) {                                              // o: t (seconds of song), gain, drift, mag [x,z,strength], hits [x,z,when,amp], clock
    const sub = Math.max(1, Math.ceil(dt / .0125)), h = dt / sub, F = (f) => o.loop ? Math.max(1, Math.round(f * o.loop / TAU)) * TAU / o.loop : f, f1 = F(1.3), f2 = F(.9), f3 = F(.8); top = 0;      // loop: every slow tremble comes round once per film
    for (let k = 0; k < RINGS; k++) ring[k] = (((k * .381966 + (k & 1 ? 1 : -1) * (o.drift || 0) * (.6 + .4 / (k + 1))) % 1) + 1) % 1;
    const mg = o.mag || [0, 0, 0], hits = o.hits || [], C = o.clock || 0, lv = [...Array(7)].map((_, l) => level(l, o.t * 11.3));
    for (let k = 0; k < RINGS; k++) for (let i = 0, m = n(k); i < m; i++) {
      const id = k * CW + i, an = (i / m + ring[k]) * TAU, r = k * STEP, x = r * Math.cos(an), z = r * Math.sin(an), l = LANE[k], e = k ? level(l, o.t * 11.3 - i / m * 84 - k * 2.3) : lv[0];
      const pulse = lv[1] * .22 * Math.exp(-r * 2.2); let tg = (o.gain ?? .30) * WEIGHT[k] * ((o.even ?? .34) + (1 - (o.even ?? .34)) * Math.pow(e, 1.5) + pulse) + (o.floor ?? .006) * (1 + Math.sin(C * f1 + k * 1.7 + i * 2.4)) * WEIGHT[k]; let tx = .010 * Math.sin(C * f2 + i * 1.9 + k), tz = .010 * Math.cos(C * f3 + i * 2.3 + k * 2);
      if (mg[2] > .001) { const dx = mg[0] - x, dz = mg[1] - z, d2 = dx * dx + dz * dz, w = Math.exp(-d2 / .040), far = Math.exp(-d2 / .30) * (1 - w); tg = tg * (1 - .62 * far * mg[2]) + mg[2] * .27 * w * w; const pull = mg[2] * Math.exp(-d2 / .075) * .62; tx += dx * pull; tz += dz * pull; }
      const hot = (l === 0 ? 1 : l === 1 ? .5 : 0) * Math.max(0, Math.min(1, (e - .80) / .18)) * Math.min(1, tg * 5) * (o.glow ?? 1);
      for (let s = 0; s < sub; s++) { const up = tg > a[id]; let f = (tg - a[id]) * (up ? 190 : 62) - v[id] * (up ? 15 : 13); v[id] += f * h; a[id] = Math.max(0, a[id] + v[id] * h); }
      for (const q of hits) { const age = C - q[2]; if (age > 0 && age < 2.6) { const d = Math.hypot(x - q[0], z - q[1]) - age * .62; v[id] += q[3] * 210 * Math.exp(-d * d * 90) * Math.exp(-age * 1.5) * dt * (o.kick ?? 1); } }
      const kl = 1 - Math.exp(-dt * 8); lx[id] += (tx - lx[id]) * kl; lz[id] += (tz - lz[id]) * kl; ht[id] += (hot - ht[id]) * (1 - Math.exp(-dt * (hot > ht[id] ? 12 : 3.2)));
      if (a[id] > top) top = a[id]; const j = id * 4; out[j] = a[id]; out[j + 1] = lx[id]; out[j + 2] = lz[id]; out[j + 3] = ht[id];
    }
  }
  return {step, out, ring, CW, level, set(b, c) { env = b; cols = c; }, get top() { return top; }};
}

function Engine(canvas, opt = {}) {
  const gl = canvas.getContext('webgl2', {alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: 'high-performance', preserveDrawingBuffer: !!opt.keep});
  if (!gl || !(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'))) return null;       // half floats are enough
  const prog = (vs, fs, attrs) => {
    const p = gl.createProgram();
    for (const [t, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) { const sh = gl.createShader(t); gl.shaderSource(sh, s); gl.compileShader(sh); gl.attachShader(p, sh); p[t] = sh; }
    for (const i in attrs) gl.bindAttribLocation(p, +i, attrs[i]);
    gl.linkProgram(p); return p;
  };
  const P = {height: prog(VS, HEIGHT, {0: 'a'}), metal: prog(VS, METAL, {0: 'a'}), lens: prog(VS, LENS, {0: 'a'}), looks: prog(VS, LOOKS, {0: 'a'}), rods: prog(VS, RODS, {0: 'a'}), beads: prog(BEADS_V, BEADS_F, {})};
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
  const tC = tex(M, L), tI = tex(NN, NN), tGlyph = tex(L, L), tText = tex(NN, NN), tStems = tex(NN, NN), tEnv = tex(L, L), tLabel = tex(M, L), tH = tex(M, L), tCells = tex(NN, NN), tD = tex(NN, NN), tB = tex(M, L), fb = gl.createFramebuffer(), fh = gl.createFramebuffer(), fl = gl.createFramebuffer();
  let W = 0, H = 0, w = 0, h = 0, textN = 1, HR = 0;
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  const ferro = Ferro(); gl.bindTexture(gl.TEXTURE_2D, tCells); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, ferro.CW, RINGS, 0, gl.RGBA, gl.FLOAT, ferro.out);
  function relief(n) { if (n === HR) return; HR = n; gl.bindTexture(gl.TEXTURE_2D, tH); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, n, n, 0, gl.RGBA, gl.HALF_FLOAT, null); gl.bindFramebuffer(gl.FRAMEBUFFER, fh); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tH, 0); gl.bindFramebuffer(gl.FRAMEBUFFER, null); }
  relief(opt.relief || 1024);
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
    stems = {n, b}; ferro.set(b, n); const m = 192, q = new Uint8Array(m * 7);           // the strands want the outline of the sound, not every hair of it
    for (let l = 0; l < 7; l++) for (let i = 0; i < m; i++) { let a = 0, w = 0; for (let k = -7; k <= 7; k++) { const x = Math.min(n - 1, Math.max(0, Math.round((i + .5) / m * n + k))), g = Math.exp(-k * k / 14); a += g * b[l * n + x]; w += g; } q[l * m + i] = a / w; }
    for (let l = 0; l < 7; l++) { const top = Math.max(60, [...q.subarray(l * m, l * m + m)].sort((a, b) => a - b)[Math.floor(m * .97)]), k = 246 / top; for (let i = 0; i < m; i++) q[l * m + i] = Math.min(255, q[l * m + i] * k); }
    for (const [t, c, d] of [[tStems, n, b], [tEnv, m, q]]) { gl.bindTexture(gl.TEXTURE_2D, t); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, c, 7, 0, gl.RED, gl.UNSIGNED_BYTE, d); }
  }
  setStems(btoa(String.fromCharCode(...new Uint8Array(7 * 64).fill(90))));

  // beads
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
    counts.forEach((c, b) => { const cx = box.x0 + (b + .5) * bw; for (let i = 0; i < c; i++, k++) { const x = cx + (i % across - (across - 1) / 2) * s, y = box.y0 + (Math.floor(i / across) + .5) * s, r = Math.sin(k * 12.9898) * 43758.5453, f = .2 + .8 * (r - Math.floor(r)); if (k < N) d.set([x, y, s * .80, f], k * 4); atomPos.push([x, y, b, i]); atomF.push(f); } });
    atomS = s * .80; put(1, d); return {pos: atomPos, step: s, bars: counts.map((c, b) => [box.x0 + (b + .5) * bw, box.y0 + Math.ceil(c / across) * s])};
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
    for (const [t, f, g] of [[tI, gl.RGBA16F, gl.RGBA], [tB, gl.RGBA16F, gl.RGBA], [tD, gl.R16F, gl.RED]]) { gl.bindTexture(gl.TEXTURE_2D, t); if (t === tB) gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAX_LEVEL, Math.min(8, Math.floor(Math.log2(Math.max(w, h))))); gl.texImage2D(gl.TEXTURE_2D, 0, f, w, h, 0, g, gl.HALF_FLOAT, null); }
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tC, 0); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, tI, 0); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT2, gl.TEXTURE_2D, tD, 0); gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1, gl.COLOR_ATTACHMENT2]); gl.bindFramebuffer(gl.FRAMEBUFFER, fl); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tB, 0); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  const base = {t: 0, pitch: .6, dist: 3.4, roll: 0, x: 0, y: 0, scale: .8, spin: 0, amp: 0, groove: 1, heat: 1, hot: 1, thick: .05, play: .3, env: 0, light: 0, n1: 6, k1: 17, n2: 8, k2: 21, modeMix: 0, spike: 0, sharp: 6, flow: 0, wet: 0, dof: 0, focus: 2, lamp: [.1, .1, .42], fall: [1.02, .40], drop: [0, 0, 0, 0], neck: .10, a: 'metal', b: 'metal', mix: 0, mask: 'fade', warp: 0, gain: 1, bloom: 1, fade: 1, draw: 1, aberr: 0, wedge: 0, grain: .035, cell: 12, lens: [0, 0, 0], ink: [.93, .95, .98], hits: [], bits: 0, s0: 'home', s1: 'home', p: 0, swirl: 0, stag: .7, rods: null};
  function set(k, vals) {
    const u = U[k]; gl.useProgram(P[k]);
    for (const n in vals) {
      const e = u[n]; if (!e) continue; const x = vals[n], l = e[0];
      switch (e[1]) { case gl.FLOAT: x.length === undefined ? gl.uniform1f(l, x) : gl.uniform1fv(l, x); break; case gl.FLOAT_VEC2: gl.uniform2fv(l, x); break; case gl.FLOAT_VEC3: gl.uniform3fv(l, x); break; case gl.FLOAT_VEC4: gl.uniform4fv(l, x); break; default: gl.uniform1i(l, x); }
    }
  }
  const bind = (i, t) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, t); };
  let tOut = tC;
  function render(st) {
    if (!ready() || !W) return false;
    const s = Object.assign({}, base, st), cam = [s.pitch, s.dist, s.roll, 0], pos = [s.x, s.y], hits = new Float32Array(24); s.hits.slice(-6).forEach((q, i) => hits.set(q, i * 4));
    gl.disable(gl.BLEND); gl.bindVertexArray(quad);
    if (s.fade > .002 || s.bits > .002) {
      bind(1, null); bind(2, null); bind(0, tCells); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, ferro.CW, RINGS, gl.RGBA, gl.FLOAT, ferro.out);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fh); gl.viewport(0, 0, HR, HR);
      set('height', {uT: s.t, uAmp: s.amp, uGroove: s.groove, uThick: s.thick, uModeMix: s.modeMix, uSpike: s.spike, uSharp: s.sharp, uFlow: s.flow, uPh: s.ph || [s.t * .62, s.t * .48, s.t * .35, s.t * .2], uRing: ferro.ring, uMode: [s.n1, s.k1, s.n2, s.k2], uHit: hits, uCells: 0}); gl.drawArrays(gl.TRIANGLES, 0, 3);
      bind(0, tH); gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.generateMipmap(gl.TEXTURE_2D); gl.viewport(0, 0, w, h); bind(1, tLabel); let hit = 0; for (const q of s.hits) if (s.t - q[2] < 3.2 && s.t > q[2]) hit = Math.max(hit, q[3]);
      set('metal', {uRes: [w, h], uPos: pos, uCam: cam, uScale: s.scale, uT: s.t, uSpin: s.spin, uGroove: s.groove, uHeat: s.heat, uHot: s.hot, uWet: s.wet, uThick: s.thick, uPlay: s.play, uEnv: s.env, uLamp: s.lamp, uFall: s.fall, uMelt: s.melt || 0, uDrop: s.drop, uNeck: s.neck, uTop: s.thick * 1.02 + s.amp * 1.5 + ferro.top * 1.12 * s.spike + hit * .9 + s.flow * 2.3 + .012, uLow: -s.amp * 1.1 - (s.flow * 2.3 + .03) * (1 - s.groove) + .0015 * s.groove, uH: 0, uLabel: 1});
      gl.drawArrays(gl.TRIANGLES, 0, 3); bind(0, tC); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.generateMipmap(gl.TEXTURE_2D); tOut = tC;
      if (s.dof > .01) { bind(1, tD); gl.bindFramebuffer(gl.FRAMEBUFFER, fl); set('lens', {uC: 0, uD: 1, uTex: [w, h], uFocus: s.focus, uDof: s.dof}); gl.drawArrays(gl.TRIANGLES, 0, 3); gl.bindFramebuffer(gl.FRAMEBUFFER, null); bind(0, tB); gl.generateMipmap(gl.TEXTURE_2D); tOut = tB; }
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    if (s.fade > .002) {
      bind(0, tOut); bind(1, tI); bind(2, tGlyph); bind(3, tStems); bind(4, tText);
      set('looks', {uRes: [W, H], uTex: [w, h], uPos: pos, uScale: s.scale, uT: s.t, uTx: s.tx ?? s.t, uMix: s.mix, uDpr: E.dpr, uLight: s.light, uWarp: s.warp, uGain: s.gain, uBloom: s.bloom, uFade: s.fade, uDraw: s.draw, uAberr: s.aberr, uWedge: s.wedge, uGrain: s.grain, uCell: s.cell, uA: LOOK[s.a], uB: LOOK[s.b], uMask: MASK[s.mask], uInk: s.ink, uC: 0, uI: 1, uGlyph: 2, uStems: 3, uText: 4, uTextN: textN, uBox: [...s.lens, 0]});
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    for (const q of s.rods || []) if (q.fade > .002) {               // y, x1, tone, old, pluck: one entry per strand
      const pad = (a, d) => { const f = new Float32Array(7).fill(d); (a || []).forEach((x, i) => { f[i] = x; }); return f; }, pl = new Float32Array(28); (q.pluck || []).forEach((x, i) => pl.set(x, i * 4));
      bind(0, tEnv); set('rods', {uRes: [W, H], uT: s.t, uX0: q.x0, uR: q.r, uMin: q.min, uK: q.k, uFade: q.fade, uHead: q.head ?? -9, uGain: s.gain, uN: q.y.length, uWave: q.wave ?? 1, uEven: q.even ?? 1, uY: pad(q.y, 0), uX1: pad(q.x1, 0), uTone: pad(q.tone, 0), uOld: pad(q.old, 0), uOldY: pad(q.oldY || q.y, 0), uPl: pl, uM: q.mag || [9, 9, 0, .1], uE: 0, uEnv: q.env || 0, uHot: s.hot, uWet: 1, uLight: s.light});
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    if (s.bits > .002) {
      bind(0, tOut); gl.bindVertexArray(va);
      set('beads', {uRes: [W, H], uPos: pos, uCam: cam, uScale: s.scale, uT: s.t, uP: s.p, uSwirl: s.swirl, uThick: s.thick, uBitPx: 2 / grid * s.scale * 1.16, uStag: s.stag, uGain: s.gain, uFade: s.bits, uS0: STATE[s.s0], uS1: STATE[s.s1], uInk: s.ink, uMag: s.magnet || [9, 9, 0], uC: 0});
      gl.drawArrays(gl.POINTS, 0, N);
    }
    return true;
  }
  const E = {gl, canvas, size, render, text, setStems, layoutAtoms, layoutLanes, lightAtom, ready, relief, ferro, dpr: 1, base, N, get atoms() { return atomPos; }, get failed() { return state < 0; }};
  return E;
}
window.MetalEngine = Engine;
})();
