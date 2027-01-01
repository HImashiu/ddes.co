
// One live camera over a real 3D slab and chair. Light and textures were rendered beforehand and are only displayed here.
const PARTS=[{"n":"A","v":0,"nv":8155,"lo":[0.19997,-0.00204,-0.61746],"s":[2.30157,2.4019,0.6205],"i":97860,"ni":44997},{"n":"B","v":187856,"nv":4347,"lo":[-3.20002,-0.00159,-0.84878],"s":[3.40004,2.40142,0.85185],"i":240020,"ni":20997},{"n":"C","v":282016,"nv":3825,"lo":[-16.0,-0.00093,-1.06193],"s":[12.80002,2.40153,1.0649],"i":327916,"ni":10494},{"n":"chair","v":348904,"nv":3491,"lo":[1.43313,0.63335,0.00098],"s":[0.70272,0.71275,0.87984],"i":390796,"ni":10068}];
const phone=()=>innerWidth<=600,FILE=n=>new URL(n,import.meta.url).href;
// how the shot moves (heights in metres, the rest in the picture's own units: 3840 x 2400)
const HI=.72,LO=-.20,CITY=.28,DOWN=175,LEFT=200;      // CITY: share of the movement given to the city; the rest goes to the slab
const F=2986,CX=5.710777,CY=-2.270113,PITCH=1.410757-Math.PI/2,YAW=.750492;
// s: the section, cv: its canvas, shot: a fixed point of the movement (only used to make the still pictures)
export default async function(s,cv,shot){
 const gl=cv.getContext('webgl2',{alpha:false,antialias:true,powerPreference:'low-power',preserveDrawingBuffer:shot!=null});if(!gl)return()=>{};
 gl.clearColor(.50,.64,.81,1);let dead=0;
 const sh=(t,c)=>{const o=gl.createShader(t);gl.shaderSource(o,c);gl.compileShader(o);if(!gl.getShaderParameter(o,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(o));return o};
 const prog=(v,f)=>{const p=gl.createProgram();gl.attachShader(p,sh(gl.VERTEX_SHADER,v));gl.attachShader(p,sh(gl.FRAGMENT_SHADER,f));gl.linkProgram(p);return p};
 const P=prog(`#version 300 es
 layout(location=0)in vec3 a;layout(location=1)in vec2 b;uniform vec3 lo,sz,cam;uniform vec4 rot;uniform vec4 view;uniform float lf;centroid out vec2 t;
 void main(){t=b;vec3 p=lo+a*sz-cam;                       // world, from the camera
  vec2 q=vec2(rot.x*p.x+rot.y*p.y,-rot.y*p.x+rot.x*p.y);   // yaw
  float up=rot.z*p.z-rot.w*q.y,d=rot.z*q.y+rot.w*p.z;      // pitch
  vec2 px=vec2(1920.-lf,1600.+view.w)*d+2986.*vec2(q.x,-up);     // picture units, times depth
  gl_Position=vec4((px.x-view.x*d)*view.y-d,d-px.y*view.z,d*1.002-.4,d);}`,`#version 300 es
 precision highp float;centroid in vec2 t;uniform sampler2D m0,m1;uniform float mx;out vec4 o;float g(vec2 p){return fract(sin(dot(floor(p),vec2(12.9898,78.233)))*43758.5453)-.5;}void main(){vec3 c=texture(m0,t).rgb;if(mx>0.)c=mix(c,texture(m1,t).rgb,mx);o=vec4(c+g(gl_FragCoord.xy)*.018,1);}`);
 const B=prog(`#version 300 es
 uniform vec4 r;out vec2 t;void main(){vec2 c=vec2(gl_VertexID&1,gl_VertexID>>1);t=c;gl_Position=vec4(mix(r.xy,r.zw,c),.9999,1);}`,`#version 300 es
 precision highp float;in vec2 t;uniform sampler2D m;out vec4 o;float g(vec2 p){return fract(sin(dot(floor(p),vec2(12.9898,78.233)))*43758.5453)-.5;}void main(){o=vec4(texture(m,t).rgb+g(gl_FragCoord.xy)*.018,1);}`);
 const U=(p,n)=>gl.getUniformLocation(p,n),u={};for(const n of['lo','sz','cam','rot','view','m0','m1','mx','lf'])u[n]=U(P,n);const ub={r:U(B,'r'),m:U(B,'m')};
 const an=gl.getExtension('EXT_texture_filter_anisotropic');
 let q=Promise.resolve();const turn=()=>q=q.then(()=>new Promise(r=>{const t0=performance.now(),g=()=>document.documentElement.classList.contains('is-scrolling')&&performance.now()-t0<4000?setTimeout(g,90):requestAnimationFrame(()=>setTimeout(r,0));g()})); // one thin strip per frame goes to the graphics chip, and only while the page is still; the photograph covers the wait
 const tex=async(f,mip)=>{let i;try{i=await createImageBitmap(await(await fetch(FILE(f))).blob(),{premultiplyAlpha:'none',colorSpaceConversion:'none'})}catch(e){i=new Image;i.src=FILE(f);await i.decode()}const w=i.width||i.naturalWidth,h=i.height||i.naturalHeight,t=gl.createTexture(),O={premultiplyAlpha:'none',colorSpaceConversion:'none'};gl.bindTexture(gl.TEXTURE_2D,t);gl.texStorage2D(gl.TEXTURE_2D,Math.floor(Math.log2(Math.max(w,h)))+1,gl.RGB8,w,h);
  const SH=Math.max(64,Math.floor(4e5/w));for(let y=0;y<h;y+=SH){const n=Math.min(SH,h-y),b=await createImageBitmap(i,0,y,w,n,O);await turn();if(dead)return t;gl.bindTexture(gl.TEXTURE_2D,t);gl.texSubImage2D(gl.TEXTURE_2D,0,0,y,gl.RGB,gl.UNSIGNED_BYTE,b);b.close()}
  await turn();if(dead)return t;gl.bindTexture(gl.TEXTURE_2D,t);for(const k of[gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,k,gl.CLAMP_TO_EDGE);gl.generateMipmap(gl.TEXTURE_2D);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);if(f.startsWith('ch'))gl.texParameterf(gl.TEXTURE_2D,gl.TEXTURE_MAX_LOD,1.5);if(an)gl.texParameterf(gl.TEXTURE_2D,an.TEXTURE_MAX_ANISOTROPY_EXT,mip?8:1);i.close&&i.close();return t};
 let T,vo,on=0,raf=0,last=0,pos=-1,goal=.5,q0=1,sl=0; // q0 falls when the phone cannot keep up
 const W=()=>cv.clientWidth,H=()=>cv.clientHeight;
 const draw=()=>{const w=W(),hh=H(),r=Math.max(phone()?1.5:1,q0*(phone()?Math.min(3,Math.max(2,devicePixelRatio||1)):Math.max(1.5,Math.min(devicePixelRatio||1,2)))),pw=Math.round(w*r),ph=Math.round(hh*r);if(cv.width!==pw||cv.height!==ph){cv.width=pw;cv.height=ph}gl.viewport(0,0,pw,ph);
  // the picture always fills the height; on wide screens it is centred, on phones the whole slab fits the width, with more sky above for the text
  const m=phone(),k=m?w/1900:Math.max(hh/2400,w/3840),vw=w/k,vh=hh/k,x0=m?732:(3840-vw)/2,y0=(m?2620:2400)-vh;
  const z=HI+(LO-HI)*pos,D=(z-.46)*F/4.9,hor=(m?0:DOWN)-CITY*D;
  gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.disable(gl.DEPTH_TEST);gl.useProgram(B);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,T.city);gl.uniform1i(ub.m,0);
  const nx=x=>(x-x0)/vw*2-1,ny=y=>1-(y-y0)/vh*2,cx0=narrow?.17*3840:0,cx1=narrow?.72*3840:3840,top=(narrow?-900:-400)+hor,tall=narrow?3568:2900;gl.uniform4f(ub.r,nx(cx0),ny(top),nx(cx1),ny(top+tall));gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
  gl.enable(gl.DEPTH_TEST);gl.useProgram(P);gl.uniform3f(u.cam,CX,CY,z);gl.uniform4f(u.rot,Math.cos(YAW),Math.sin(YAW),Math.cos(PITCH),Math.sin(PITCH));gl.uniform4f(u.view,x0,2/vw,2/vh,hor-y0);gl.uniform1f(u.lf,m?0:LEFT);gl.uniform1i(u.m0,0);gl.uniform1i(u.m1,1);
  PARTS.forEach((q,i)=>{gl.bindVertexArray(vo[i]);if(q.n==='chair')gl.enable(gl.CULL_FACE);gl.uniform3fv(u.lo,q.lo);gl.uniform3fv(u.sz,q.s);gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,T.c1);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,T[q.n]);gl.uniform1f(u.mx,q.n==='chair'?Math.max(0,Math.min(1,(.7-z)/.9)):0);gl.drawElements(gl.TRIANGLES,q.ni,gl.UNSIGNED_SHORT,q.i)});gl.disable(gl.CULL_FACE);gl.bindVertexArray(null)};
 const measure=()=>{const b=s.getBoundingClientRect(),v=innerHeight,d=v+b.height,p=(v-b.top)/d,left=document.documentElement.scrollHeight-v-scrollY,end=Math.min(.78,p+left/d)-.01;goal=Math.max(0,Math.min(1,(p-.2)/(end-.2)))};
 const tick=t=>{raf=0;const dt=Math.min(50,t-last||16);last=t;if(dt>25){if(++sl>3&&q0>.5){q0*=.75;sl=0}else if(sl>14&&dt>40){on=0;s.classList.remove('live');setTimeout(stop,900);return}}else sl&&(sl-=.5);pos+=(goal-pos)*(1-Math.exp(-dt/110));if(Math.abs(goal-pos)<.0004)pos=goal;draw();if(pos!==goal)raf=requestAnimationFrame(tick)};
 const go=()=>{if(!on||!T||dead||shot!=null)return;measure();if(pos<0)pos=goal;if(!raf){last=performance.now();raf=requestAnimationFrame(tick)}};
 let narrow=false;
 const start=async()=>{narrow=phone();const z=innerWidth<1500?'-2048':'-3072';
  const [g,A,Bt,C,c0,c1,city]=await Promise.all([fetch(FILE('geo.bin')).then(r=>r.ok?r.arrayBuffer():Promise.reject(r.status)),tex('A'+z+'.webp',1),tex('B-1536.webp',1),tex('C-768.webp',1),tex('ch0-'+(narrow?1536:2048)+'.webp',1),tex('ch1-'+(narrow?1536:2048)+'.webp',1),tex(narrow?'ciudad-m.webp':'ciudad.webp')]);
  const vb=gl.createBuffer(),ib=gl.createBuffer();vo=PARTS.map(q=>{const o=gl.createVertexArray();gl.bindVertexArray(o);gl.bindBuffer(gl.ARRAY_BUFFER,vb);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,3,gl.UNSIGNED_SHORT,true,12,q.v);gl.enableVertexAttribArray(1);gl.vertexAttribPointer(1,2,gl.UNSIGNED_SHORT,true,12,q.v+6);return o});gl.bindVertexArray(null);
  gl.bindBuffer(gl.ARRAY_BUFFER,vb);gl.bufferData(gl.ARRAY_BUFFER,g,gl.STATIC_DRAW);gl.bindVertexArray(vo[0]);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,g,gl.STATIC_DRAW);gl.bindVertexArray(null);
  if(dead)return;T={A,B:Bt,C,chair:c0,c1,city};if(shot!=null)pos=shot;else measure(),pos=goal;draw();
  // some phones give back an empty scene: then the photograph stays
  const pb=gl.createBuffer(),px=new Uint8Array(48);let n=0,ok=0;gl.bindBuffer(gl.PIXEL_PACK_BUFFER,pb);gl.bufferData(gl.PIXEL_PACK_BUFFER,48,gl.STREAM_READ);for(const v of[.12,.3,.5,.7])for(const h of[.2,.5,.8])gl.readPixels(cv.width*h|0,cv.height*v|0,1,1,gl.RGBA,gl.UNSIGNED_BYTE,4*n++);
  gl.bindBuffer(gl.PIXEL_PACK_BUFFER,null);const f=gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0);gl.flush();for(let w=0;w<200;w++){await new Promise(r=>setTimeout(r,30));if(dead)return;const z=gl.clientWaitSync(f,0,0);if(z===gl.ALREADY_SIGNALED||z===gl.CONDITION_SATISFIED)break}
  gl.deleteSync(f);gl.bindBuffer(gl.PIXEL_PACK_BUFFER,pb);gl.getBufferSubData(gl.PIXEL_PACK_BUFFER,0,px);gl.bindBuffer(gl.PIXEL_PACK_BUFFER,null);gl.deleteBuffer(pb);for(let i=0;i<48;i+=4)if(Math.abs(px[i]-128)+Math.abs(px[i+1]-163)+Math.abs(px[i+2]-207)>24&&px[i]+px[i+1]+px[i+2]>24)ok++;
  if(ok<3||gl.isContextLost())throw 0;s.classList.add('live')};
 const io=new IntersectionObserver(e=>{on=e[e.length-1].isIntersecting;go()});
 const size=()=>{if(!T||dead)return;if(narrow&&!phone())tex('ciudad.webp').then(t=>{T.city=t;narrow=false;draw()});draw();go()};
 const stop=()=>{if(dead)return;dead=1;io.disconnect();cancelAnimationFrame(raf);removeEventListener('scroll',go);removeEventListener('resize',size);s.classList.remove('live');const x=gl.getExtension('WEBGL_lose_context');x&&x.loseContext()};
 cv.addEventListener('webglcontextlost',stop); // the still picture underneath takes over
 addEventListener('scroll',go,{passive:true});addEventListener('resize',size);
 try{await start();io.observe(s)}catch(e){stop()}
 return stop}
