function fxStream(T,root,label,capacity,order,additive=false){
    const opacity=x=>Math.max(0,Math.min(1,x));
    const g=new T.BufferGeometry(),xyz=new T.BufferAttribute(new Float32Array(capacity*3),3),
          rgb=new T.BufferAttribute(new Float32Array(capacity*4),4);
    for(const a of [xyz,rgb])a.setUsage(T.DynamicDrawUsage);
    g.setAttribute('position',xyz);g.setAttribute('color',rgb);
    const m=new T.MeshBasicMaterial({transparent:true,opacity:1,depthTest:true,depthWrite:false,side:T.DoubleSide,
      vertexColors:true,blending:additive?T.AdditiveBlending:T.NormalBlending,toneMapped:false});
    m.forceSinglePass=true;
    const obj=new T.Mesh(g,m);obj.frustumCulled=false;obj.renderOrder=order;obj.name=label;root.add(obj);
    let n=0;
    const put=(p,c,a)=>{xyz.setXYZ(n,p.x,p.y,p.z);rgb.setXYZW(n,c.r,c.g,c.b,opacity(a));n++};
    return {
      tri(a,b,c,col,alpha=1){put(a,col,alpha);put(b,col,alpha);put(c,col,alpha)},
      radial(o,p,q,col,alpha){put(o,col,alpha);put(p,col,0);put(q,col,0)},
      band(a,b,c,d,col,aa=1,bb=aa,other=col){
        put(a,col,aa);put(b,other,aa);put(c,col,bb);put(c,col,bb);put(b,other,aa);put(d,other,bb);
      },
      clear(){n=0},
      submit(){
        if(n>capacity)throw Error(label+' 超过预分配容量');
        g.setDrawRange(0,n);obj.visible=n>0;
        for(const a of [xyz,rgb]){
          a.clearUpdateRanges();a.addUpdateRange(0,Math.max(a.itemSize,n*a.itemSize));a.needsUpdate=true;
        }
      },
      dispose(){m.dispose();g.dispose()}
    }
  }

// Deterministic strike preview. All geometry is rebuilt from local time, never frame count.
// The example is a visual probe. In a game, use a confirmed collision's time and world position.
function makeStrike(scene, cfg, sample, branch, renderer, camera) {
  'use strict';
  const T=THREE,V=(...a)=>new T.Vector3(...a),X=V(1,0,0),Y=V(0,1,0),Z=V(0,0,1);
  const {sin,cos,PI,abs,min,max,sqrt,pow}=Math,tau=2*PI;
  const sheet=cfg.fx,cues=Object.fromEntries(sheet.cues.map(q=>[q.id,q]));
  const beats=sheet.contacts,L=sample(0,1).distanceTo(sample(0,0));
  if(!(L>1e-6))throw Error('刃尖和刃根重合，请先在模型中设置两个挂点。');
  const opacity=x=>min(1,max(0,x));
  const ease=t=>1-pow(1-opacity(t),3);
  const point=(t,r=.5)=>sample(t,0).lerp(sample(t,1),r);
  const seed=sheet.seed>>>0;
  const rand=(i,j)=>{let h=seed^Math.imul(i+127,0x992c23af)^Math.imul(j+2,0x7f4a7c15);
    h=Math.imul(h^(h>>>16),0x45d9f3b);h=Math.imul(h^(h>>>16),0x45d9f3b);
    return ((h^(h>>>16))>>>0)/4294967296};
  const root=new T.Group();root.name='Strike study';scene.add(root);
  const palettes={
    ember:sheet.palette,volt:{ink:'#102943',body:'#1068ef',edge:'#22e3fe',core:'#defff6',guard:'#fca34c'},
    void:{ink:'#170c36',body:'#7027c0',edge:'#f45dec',core:'#a3fbfc',guard:'#88ddff'}
  };
  for(const p of Object.keys(palettes)){
    palettes[p]=Object.fromEntries(Object.entries(palettes[p]).map(([k,c])=>[k,new T.Color(c)]));
  }
  const cameraX=V(),cameraY=V(),view=V(),size=new T.Vector2();
  let visiblePx=1,preset='ember',colors=palettes.ember;
  // Each of the three streams is a single draw, even with hundreds of sparks.
  const batch=(...v)=>fxStream(T,root,...v);
  const body=batch('swept surface',17408,20),sparks=batch('splinters',19968,21),shine=batch('glints',4608,22,true);
  const batches=[body,sparks,shine];
  const beatsWorld=beats.map((t,i)=>{
    const goal=cfg.targets?.[i]?V(...cfg.targets[i]):point(t);
    const base=sample(t,0),tip=sample(t,1),edge=tip.clone().sub(base);
    const u=opacity(goal.clone().sub(base).dot(edge)/edge.lengthSq());
    const contact=base.clone().lerp(tip,u);
    if(branch!=='miss'&&(!i||branch==='hit')&&contact.distanceTo(goal)>.04*L){
      root.userData.offset=true;
    }
    const velocity=point(t+.004,u).sub(point(t-.004,u)).normalize();
    return {goal,contact,velocity,edge:edge.normalize()};
  });
  function perp(direction,dir,base){
    const p=V().crossVectors(direction,dir);
    return p.lengthSq()>1e-8?p.normalize():base.clone();
  }
  const pointAt=(o,f,s,x,y)=>o.clone().addScaledVector(f,x*L).addScaledVector(s,y*L);
  // View-facing facets with a pixel floor. All centres and velocities are in 3D.
  function leaf(o,axis,length,half,color,alpha=1,batch=sparks){
    if(alpha<.01||half<=0||length<=0)return;
    const w=max(half*L,min(half*L*2.1,visiblePx*(.58+alpha*.78)));
    const tip=o.clone().addScaledVector(axis,L*length*.44);
    const prev=o.clone().addScaledVector(axis,-L*length*.56);
    const n=perp(axis,view,cameraX);
    const p=o.clone().addScaledVector(n,w),q=o.clone().addScaledVector(n,-w);
    batch.tri(tip,p,q,color,alpha);batch.tri(prev,q,p,color,alpha*.86);
  }
  function ring(group,origin,a,b,r,width,phase,extent,col,alpha,tear=.1,seg=52){
    let s,p;
    for(let i=0;i<=seg;i++){
      const x=i/seg,t=phase+x*extent;
      const rad=r*(1+tear*(.15*sin(t*7+phase)+.11*sin(13*t)));
      const v=pointAt(origin,a,b,cos(t)*rad,sin(t)*rad);
      const w=width*pow(max(0,sin(x*PI)),.66);
      const u=pointAt(origin,a,b,cos(t)*(rad+w),sin(t)*(rad+w));
      if(i)group.band(s,p,v,u,col,alpha);
      s=v;p=u;
    }
  }
  function glint(origin,r,amount,tint){
    if(amount<.01)return;
    for(let j=0;j<2;j++){
      const basis=j?cameraY:cameraX;
      leaf(origin,basis,r*(j?.75:1.25),r*.034,tint,amount,shine);
    }
  }
  function halo(pos,amount,r,hot){
    if(amount<=.01)return;
    let prior;
    const n=25;
    for(let j=0;j<=n;j++){
      const a=tau*j/n,outer=pointAt(pos,cameraX,cameraY,cos(a)*r,sin(a)*r);
      if(j)shine.radial(pos,prior,outer,hot,amount);
      prior=outer;
    }
  }
  function trail(t,q,u,id){
    const strength=opacity(u*4)*opacity((1-u)*3), start=max(q.start,t-(q.end-q.start)*.45),
          delay=(id===0?0:1.6), tEnd=t;
    if(tEnd-start<.0001)return;
    const steps=52;
    let prev=null;
    // Edge-lit sheets taper to a flame tip. The coloured bands run at
    // different speeds across the swept blade. Geometry is in world space.
    const slots=preset==='void'?[[.02,.99,'ink','ink',.87],[.13,.89,'ink','body',.90],[.64,.81,'body','edge',.94],[.87,.963,'edge','core',.91],[.985,1.016,'core','edge',1]]:
      [[.10,1.016,'ink','body',.48],[.19,.987,'body','edge',.93],[.47,.929,'body','edge',.92],[.78,.932,'edge','core',1],[.958,1.015,'core','core',.96]];
    const rows=[];
    for(let i=0;i<=steps;i++){
      const s=i/steps,k=start+(tEnd-start)*s,top=sample(k,1),base=sample(k,0);
      const dir=top.clone().sub(base);
      const mid=.69+.17*pow(1-s,2),narrow=1-pow(1-s,2.5),opacity0=opacity(s*2.8)*strength;
      const slice=[],crop=sin(s*PI);
      rows.push({k,dir,base,top,s});
      for(let j=0;j<slots.length;j++){
        const layer=slots[j],rim=j/(slots.length-1);
        const flame=sin(24*s-t*60+delay)*sin(14*s+t*18)+.48*sin(41*s-t*82);
        const grit=preset==='volt'?((rand(i,id+22)-.5)*.155):preset==='void'?sin(9*PI*s+t*28)*.06:flame*.058;
        const shift=(grit+.012*sin(j*1.2+17*s))*crop;
        const fire=preset==='ember'?pow(.5+.5*sin(s*19+j*.56-t*38+delay+1.4*sin(10*s)),3):0;
        const rip=crop*(sin(s*31+4*j+delay-24*t)*.055+fire*.2)*(1-.62*rim);
        const x0=mid+(layer[0]-mid)*narrow+shift*(.2+rim)-rip;
        const x1=mid+(layer[1]-mid)*narrow+shift;
        const a=base.clone().addScaledVector(dir,x0);
        const b=base.clone().addScaledVector(dir,x1);
        const alpha=opacity0*layer[4]*(j===3&&preset==='volt'?.56:1);
        if(i){
          const old=prev[j];
          body.band(old.a,old.b,a,b,colors[layer[2]],old.alpha,alpha,colors[layer[3]]);
        }
        slice.push({a,b,alpha});
      }
      prev=slice;
    }
    for(let j=0;j<13;j++){
      const r=rand(j,123),z=rand(j,124),inner=j>6;
      const tail=rand(j,121)*.55,head=min(1,tail+.19+.64*z);
      let old=null;
      for(let i=1;i<=steps;i++){
        const {dir,base,s}=rows[i];
        if(s<=tail||s>=head)continue;
        const p=(s-tail)/(head-tail),v=sin(p*PI);
        const jitter=preset==='volt'?.12*(rand(i,j+23)-.5):.016*sin(26*s+3*j-24*t);
        const tube=inner?(.08+.50*r+.17*sin(s*9+2*r-t*12)):(1.008+.17*r*(1-p)+.08*z*v);
        const x=tube+jitter,thick=v*(inner?.022+.043*z:.008+.010*z);
        const a=base.clone().addScaledVector(dir,x),b=a.clone().addScaledVector(dir,thick);
        const alpha=opacity(4*v)*strength*(inner?.73:.91);
        if(old)body.band(old.a,old.b,a,b,j%2?colors.edge:colors.core,old.alpha,alpha,
                         j%3===0?colors.body:colors.core);
        old={a,b,alpha};
      }
    }
    const count=id?Math.ceil(q.count*.42):q.count;
    for(let i=0;i<count;i++){
      const x=rand(i,20),y=rand(i,22),z=rand(i,23);
      const when=start+(tEnd-start)*x;
      const p=sample(when,1),d=p.clone().sub(sample(when-.003,1)).normalize();
      p.y+=L*(.18*y-.055)*(1-x);
      p.addScaledVector(d,L*.12*(z-.7));
      leaf(p,d,.046+.096*y,.0025+.007*z,i%3===0?colors.core:colors.edge,strength*(.16+.83*x));
    }
  }
  function impact(t,idx,q,block=false){
    const ref=beatsWorld[idx],age=t-beats[idx],maxAge=idx?(q.end-beats[idx]):q.end-q.start;
    const u=age/maxAge;
    if(u<0||u>=1||branch==='miss')return;
    if(ref.velocity.lengthSq()<.25)ref.velocity.copy(X);
    const o=ref.contact;
    if(root.userData.offset)return;
    const hue=block?colors.guard:colors.edge,peak=block?new T.Color('#d1f7ff'):colors.core;
    const m=1-u,vel=ref.velocity;
    const a=block?X:perp(vel,ref.edge,Y),b=block?Y:vel;
    const s=idx?1.08:1,ringR=.06+ease(u*1.25)*(block?.37:.6);
    if(block){
      for(let i=0;i<6;i++){
        const phi=i*PI/3+.11;
        const p=pointAt(o,a,b,Math.cos(phi)*ringR,Math.sin(phi)*ringR);
        const p1=pointAt(o,a,b,Math.cos(phi+PI/3)*ringR,Math.sin(phi+PI/3)*ringR);
        const p0=p.clone().lerp(o,.09),p2=p1.clone().lerp(o,.09);
        body.tri(o,p0,p2,hue,.2*m);body.band(p,p0,p1,p2,hue,.94*m);
      }
      ring(body,o,a,b,ringR*.78,.018,6*u,PI*1.84,peak,m,.0);
    }else{
      for(let j=0;j<3;j++){
        const amp=j===0?1:.73;
        ring(body,o,a,b,ringR*amp,.034*m,PI*(j*.72+u),PI*(.69+.18*j),j===1?peak:hue,m*m,.27);
      }
    }
    const count=idx?q.count-Math.ceil(q.count*.42):q.count;
    for(let i=0;i<count;i++){
      const a0=rand(i,idx+57),a1=rand(i,idx+67),a2=rand(i,idx+74),r=rand(i,91);
      const delay=i%3===0?-.086:.122*a1;
      const life=.42+.58*r, g=opacity((u-delay)/life);
      if(g>=1 || u<delay)continue;
      const angle=tau*a0;
      let vec;
      if(block)vec=V(cos(angle),sin(angle),-.08-r*.42);
      else if(i%3===1)vec=V(cos(angle),sin(angle),a2-.5);
      else vec=vel.clone().multiplyScalar(.58+.48*a1).addScaledVector(a,cos(angle)*(.3+a1)).addScaledVector(ref.edge,sin(angle)*.68);
      vec.normalize();
      let span=ease(g)*(.16+.73*a2)*s*(block?.58:1);
      if(preset==='void'&&!block)span=(.06+.68*a2)*m*(1-.19*sin(g*PI));
      const p=o.clone().addScaledVector(vec,L*span);
      p.y-=L*.19*g*g;
      const color=i%3===0?peak:i%3===1||block?hue:colors.body;
      leaf(p,vec,(.067+.22*a2)*(1-.7*g),(.004+.017*a1)*(1-.61*g),color,opacity(3.8*(1-g))*m);
      if(i%10===0 && g<.8) glint(p,.078*(1-g),1-g,peak);
    }
    // The discharge and spiral are silhouettes in space, not tint filters.
    if(preset==='volt'&&!block){
      for(let i=0;i<5;i++){
        const v=tau*i/5+.57*idx;
        let p=o, q=o;
        for(let j=1;j<=9;j++){
          const x=j/9,r=(.28+.56*ease(u))*x,ang=v+.43*(rand(i*20+j,160)-.5);
          const to=pointAt(o,a,b,cos(ang)*r,sin(ang)*r);
          to.addScaledVector(ref.edge,L*.18*(rand(i*80+j,162)-.5));
          const outer=to.clone().addScaledVector(perp(to.clone().sub(p),view,cameraX),.025*L*(1-x));
          sparks.band(p,q,to,outer,peak,m*m,m*m,hue);
          p=to;q=outer;
        }
      }
    }else if(preset==='void'&&!block){
      for(let i=0;i<4;i++)ring(body,o,a,b,.18+.39*m*(i/5+.28),.06*m,PI*(.5*i+u*1.8),PI*.9,
                               i%2?colors.body:colors.ink,m,.2,34);
    }
    const shineTime=m**5;
    for(let i=0;i<10;i++){
      const f=tau*i/10+.06*idx, d=V(cos(f),sin(f),.2*cos(f*3)).normalize();
      const rad=(i%3===0?.4:.21)*shineTime*(block?.63:1);
      leaf(o.clone().addScaledVector(d,rad*L*.33),d,rad*1.72,.014+.029*shineTime,hue,m**3);
    }
    glint(o,.18+.54*shineTime,opacity(shineTime*1.6),peak);
    halo(o,shineTime*.88,.49,hue);
    leaf(o,vel,.02+.43*shineTime,.011+.128*shineTime,peak,m**3);
  }
  function run(q,t,u){
    const envelope=opacity(6*u)*opacity(4*(1-u));
    const color=colors[q.color]||colors.edge, id=q.id;
    if(id==='slash'||id==='second'){
      trail(t,q,u,id==='slash'?0:1);
      if(id==='second')impact(t,1,q);
    }else if(id==='hit'||id==='block'){
      impact(t,0,q,id==='block');
    }else if(id==='charge'){
      const hand=sample(t,2),f=sample(t,1).sub(hand).normalize(),a=perp(f,Y,X),b=perp(f,a,Z);
      for(let i=0;i<q.count;i++){
        const j=rand(i,1),k=rand(i,2),r=rand(i,3),p=(u*1.2+j)%1;
        const radius=(.055+.39*(1-p))*(.72+.29*k),theta=PI*i+4.5*p+u*3.4+r*.58;
        const v=pointAt(hand,a,b,radius*cos(theta),radius*sin(theta)).addScaledVector(f,(r-.4)*.15*L);
        const d=V().addScaledVector(a,-sin(theta)).addScaledVector(b,cos(theta));
        leaf(v,d,.063+r*.071,.004+k*.009,i%4?color:colors.core,envelope*opacity(p*6)*opacity((1-p)*6));
      }
      for(let i=0;i<2;i++) ring(body,hand,a,b,.07+.146*(1-u),.013+u*.02,t*18+i*PI,2.45,color,envelope);
      glint(hand,.35,envelope*.8,colors.core);
      halo(hand,envelope*.34,.29,color);
    }else if(id==='windup'){
      const origin=sample(q.start,3);
      origin.y+=.009*L;
      ring(body,origin,X,Z,.295+.21*ease(u),.018,2.4+1.76*u,PI*1.19,color,envelope*.81);
      for(let i=0;i<q.count;i++){
        const p=V(rand(i,8)-.5,.16*rand(i,12),-.6-rand(i,10)).normalize();
        leaf(origin.clone().addScaledVector(p,(.15+.56*ease(u))*L),p,.084,.006+rand(i,7)*.006,color,envelope);
      }
    }else if(id==='embers'||id==='miss'){
      const cool=id==='embers', birth=q.start;
      for(let i=0;i<q.count;i++){
        const j=rand(i,34),r=rand(i,35),a=rand(i,37),p=opacity((u-.23*j)/(.58+.18*a));
        if(p<=0||p>=1)continue;
        const at=birth+.23*j*(q.end-birth),v=sample(at,1),d=v.clone().sub(sample(at-.007,1)).normalize();
        v.addScaledVector(d,L*(.1+.37*r)*ease(p));
        v.x+=(r-.5)*.31*p*L;
        v.y+=L*p*(cool?.18+.47*a:.04+.12*a);
        leaf(v,cool?V(.4*r-.2,1,.3*a):d,(cool?.044:.118)*(.57+r),.004+.009*a,i%4?color:colors.core,sin(p*PI));
      }
    }
  }
  return {
    render(t,kind,visible){
      root.visible=visible;
      if(!visible)return '';
      preset=kind;colors=palettes[kind]||palettes.ember;
      renderer.getDrawingBufferSize(size);
      cameraX.setFromMatrixColumn(camera.matrixWorld,0);
      cameraY.setFromMatrixColumn(camera.matrixWorld,1);
      camera.getWorldDirection(view);
      visiblePx=2*abs(camera.position.distanceTo(point(t)))/(size.y*camera.projectionMatrix.elements[5]);
      for(const b of batches)b.clear();
      let label='收势';
      for(const q of sheet.cues){
        if((q.when!=='always'&&q.when!==branch)||t<q.start||t>=q.end)continue;
        run(q,t,(t-q.start)/(q.end-q.start));
        if(q.id!=='embers'||label==='收势')label=q.label;
      }
      for(const b of batches)b.submit();
      return root.userData.offset?'触点偏移':label;
    },
    dispose(){
      scene.remove(root);
      batches.forEach(b=>b.dispose());
    }
  };
}

// Attach a time-sampled wake to a set of moving glTF nodes. Each sample is
// released in world space, so a change of pose can't pull old dust back.
function makeWake(scene,data,tracks,duration,camera) {
  const T=THREE,V=(...v)=>new T.Vector3(...v);
  const root=new T.Group();scene.add(root);
  const line=fxStream(T,root,'wake ribbons',tracks.length*1100,18);
  const glints=fxStream(T,root,'wake motes',tracks.length*600,19,true);
  const {min,max,abs,sin,cos,floor,PI}=Math, vel=V(...data.velocity),life=data.seconds;
  const spin=(i,j)=>{const v=sin(i*3.314+j*7.108)*7321.78;return v-floor(v)};
  const ice=new T.Color(0xfffbdd),view=V(),x=V(),y=V();
  for(const tr of tracks)tr.col=new T.Color(tr.color);
  function at(tr,time,age){
    const u=data.loop?T.MathUtils.euclideanModulo(time-age,duration):max(0,time-age);
    const n=tr.path.length-1,q=u/duration*n,i=min(n-1,floor(q));
    return tr.path[i].clone().lerp(tr.path[i+1],q-i).addScaledVector(vel,age);
  }
  function gleam(o,axis,side,len,width,color,k){
    const tip=o.clone().addScaledVector(axis,len),tail=o.clone().addScaledVector(axis,-len);
    const a=o.clone().addScaledVector(side,width),b=o.clone().addScaledVector(side,-width);
    glints.tri(tip,a,b,color,k);glints.tri(tail,b,a,color,k);
  }
  function render(time,style){
    root.visible=style!=='off'; if(!root.visible)return;
    x.setFromMatrixColumn(camera.matrixWorld,0);y.setFromMatrixColumn(camera.matrixWorld,1);camera.getWorldDirection(view);
    line.clear();glints.clear();
    const phase=time/duration*PI*2;
    for(const [j,tr] of tracks.entries()){
      const scale=tr.width;
      if(style==='full'){
        let prev=null,w=V(),prevW=V(),edge=V(),oldEdge=V();
        for(let i=0;i<=52;i++){
          const s=i/52,age=(data.loop?life:min(life,time))*s;
          const pos=at(tr,time,age),next=at(tr,time,age+.004);
          w.crossVectors(next.sub(pos),view);
          if(w.lengthSq()<1e-8)w.copy(x);else w.normalize();
          if(w.dot(prevW)<0)w.negate();
          w.multiplyScalar(scale*(1-s)**.75*(.77+.21*sin(phase+14*s)));
          edge.copy(pos).addScaledVector(w,1.72+.59*sin(12*s+phase));
          const alpha=.72*(1-s)**.7*(data.loop?1:min(1,time*10));
          if(prev){
            const a=prev.clone().sub(prevW),b=pos.clone().sub(w),c=prev.clone().add(prevW),d=pos.clone().add(w);
            line.band(a,c,b,d,tr.col,alpha,alpha,ice);
            line.band(prev,c,pos,d,ice,alpha,alpha,tr.col);
            line.band(oldEdge,oldEdge.clone().addScaledVector(prevW,.23),edge,edge.clone().addScaledVector(w,.23),tr.col,alpha,alpha,ice);
          }
          prev=pos;prevW.copy(w);oldEdge.copy(edge);
        }
      }
      for(let i=0;i<40;i++){
        const seed=i+67*j;
        const age=((time/duration*max(1,Math.round(duration/life))+spin(seed,1))%1)*life;
        if(!data.loop&&age>time)continue;
        const u=age/life,amp=sin(PI*u)**.8,p=at(tr,time,age);
        p.y+=scale*(.48+3*u)*(spin(seed,2)-.32);p.x+=scale*(1.42+4*u)*(spin(seed,3)-.5);
        p.z+=scale*(spin(seed,4)-.5)*2.4;
        const r=scale*(.12+spin(seed,5)**3*.53)*amp;
        gleam(p,y,x,r,r*.44,i%3?tr.col:ice,.96*amp);
        if(i%3===0)gleam(p,x,y,r*1.25,r*.26,ice,amp);
      }
    }
    line.submit();glints.submit();
  }
  return {render,dispose(){scene.remove(root);line.dispose();glints.dispose()}};
}
