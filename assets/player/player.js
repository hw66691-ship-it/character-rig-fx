// Reusable single-scene inspector. All coordinates here are glTF world coordinates (Y up).
(() => {
'use strict';
const T=THREE,$=id=>document.getElementById(id), V=(...v)=>new T.Vector3(...v),
      byId=(id,fn)=>$(id).onclick=fn, chip=$('chip'),stage=$('stage'),
      short=(k,n=2)=>Number(k).toFixed(n);
let app, last=performance.now(), nextFrame, ticket=0, toastId;
let renderer,dirty=true;
const config=JSON.parse($('cfg').textContent);
const canvas=document.createElement('canvas');
stage.prepend(canvas);
try {
  renderer=new T.WebGLRenderer({canvas,antialias:true,powerPreference:'high-performance',alpha:false,preserveDrawingBuffer:false});
} catch(e) {
  $('loading').textContent='当前窗口未提供 WebGL 2。请在支持硬件加速的现代浏览器中打开本地文件。';
  return;
}
renderer.outputColorSpace=T.SRGBColorSpace;
renderer.toneMapping=T.NoToneMapping;
renderer.shadowMap.enabled=true;
renderer.shadowMap.type=T.PCFSoftShadowMap;
const scene=new T.Scene(), camera=new T.PerspectiveCamera(32,1,.01,100);
const orbit=new T.OrbitControls(camera,canvas);
orbit.enableDamping=true;
orbit.addEventListener('change',()=>{dirty=true});
orbit.dampingFactor=.16;
orbit.maxPolarAngle=Math.PI*.515;
orbit.minPolarAngle=.06;
orbit.enablePan=true;
orbit.zoomSpeed=.86;
const studio=new T.RoomEnvironment(), pmrem=new T.PMREMGenerator(renderer);
const roomTexture=pmrem.fromScene(studio,.025);
scene.environment=roomTexture.texture;
scene.environmentIntensity=.36;
pmrem.dispose();
studio.dispose();
const sky=new T.HemisphereLight(0xe4efff,0xf5cbb9,1.04);
scene.add(sky);
function sun(color,power,cast=false){
  const light=new T.DirectionalLight(color,power);
  scene.add(light,light.target);
  if(cast) {
    light.castShadow=true;
    light.shadow.mapSize.set(1024,1024);
    light.shadow.bias=-.00035;
  }
  return light;
}
const key=sun(0xffe7d1,1.62,true), edge=sun(0xbedbff,2.0), soft=sun(0xffdec2,.35);
const plane=new T.Group();
scene.add(plane);
const disk=new T.Mesh(new T.CylinderGeometry(1,1.012,.026,128),
                      new T.MeshStandardMaterial({roughness:.7, metalness:.15}));
disk.position.y=-.013;
disk.receiveShadow=true;
plane.add(disk);
const tints=[];
for(const [r,w] of [[.992,.003],[.965,.0013],[.72,.00065]]){
  const m=new T.Mesh(new T.RingGeometry(r-w,r,160),new T.MeshBasicMaterial());
  m.rotation.x=-Math.PI*.5; m.position.y=.00015; plane.add(m);tints.push(m);
}
const floor=new T.Mesh(new T.PlaneGeometry(2.1,2.1),new T.ShaderMaterial({
  vertexShader:'varying vec2 coord;void main(){ coord=position.xy; gl_Position=vec4(position.xy,1.,1.); }',
  fragmentShader:`varying vec2 coord;
  uniform vec3 base,spot;
  void main(){
    vec2 uv=coord*vec2(.8,1.)-vec2(.1,.02);
    float k=exp(-2.*dot(uv,uv));
    gl_FragColor=vec4(mix(base,spot,.8*k+.08*coord.y),1.);
    #include <colorspace_fragment>
  }`,uniforms:{base:{value:new T.Color()},spot:{value:new T.Color()}},depthWrite:false,depthTest:false
}));
floor.frustumCulled=false;floor.renderOrder=-9000;
scene.add(floor);
let lightMode=false;
function lighting(){
  dirty=true;
  stage.classList.toggle('light',lightMode);
  $('light').textContent=lightMode?'暗场':'亮场';
  const u=floor.material.uniforms;
  u.base.value.set(lightMode?0xd7dedf:0x101922);
  u.spot.value.set(lightMode?0xfff9ef:0x405463);
  disk.material.color.setHex(lightMode?0xaab8b9:0x182735);
  for(const m of tints) m.material.color.setHex(lightMode?0xdce4e1:0x415464);
  sky.intensity=lightMode?1.32:1.04;
}
lighting();
function resize(){
  dirty=true;
  const w=Math.max(1,stage.clientWidth),h=Math.max(1,stage.clientHeight);
  renderer.setPixelRatio(Math.min(2,window.devicePixelRatio||1,Math.sqrt(3100000/(w*h))));
  renderer.setSize(w,h,false);
  const prev=camera.aspect;
  camera.aspect=w/h;
  if(app && Math.abs(prev-camera.aspect)>.01){
    const ratio=dist(app)/app.baseDistance;
    camera.position.sub(orbit.target).multiplyScalar(ratio).add(orbit.target);
    app.baseDistance=dist(app);
  }
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(stage);
resize();
function toast(s){
  clearTimeout(toastId);$('notice').hidden=false;
  $('notice').textContent=s;
  toastId=setTimeout(()=>$('notice').hidden=true,5400);
}
function highlight(id,value){
  for(const el of $(id).querySelectorAll('button')){
    const active=el.dataset.value===String(value);
    el.classList.toggle('active',active);
    el.setAttribute('aria-pressed',String(active));
  }
}
function setGroup(id,fn){
  byId(id,e=>{
    const b=e.target.closest('button');
    if(!b||b.disabled||!app)return;
    fn(b.dataset.value);
  });
}
function originalName(b){return b.userData.name||b.name}
function findBone(state,name){return state.bones.find(b=>originalName(b)===name)||state.bones.find(b=>b.name===name)}
function button(text,title,action){
  const b=document.createElement('button');
  b.type='button'; b.textContent=text;b.title=title;b.onclick=action;return b;
}
function viewRig(state){
  const n=state.bones.length,pts=new T.Group();
  if(!n)return {group:pts,update(){},dispose(){}};
  const pole=new T.OctahedronGeometry(1),dot=new T.SphereGeometry(1,10,7);
  const material=new T.MeshBasicMaterial({color:0xf7edc4,depthTest:false,depthWrite:false,transparent:true,opacity:.86}),
        jointMat=new T.MeshBasicMaterial({color:0x74f3e2,depthTest:false,depthWrite:false,transparent:true,opacity:1});
  const lines=new T.InstancedMesh(pole,material,n),nodes=new T.InstancedMesh(dot,jointMat,n);
  for(const obj of [lines,nodes]){
    obj.instanceMatrix.setUsage(T.DynamicDrawUsage);obj.frustumCulled=false;pts.add(obj);
  }
  lines.renderOrder=61; nodes.renderOrder=62;
  const helper=new T.Object3D(), up=V(0,1,0),src=V(),dst=V(),diff=V();
  function update(selected){
    let count=0;
    for(let i=0;i<n;i++){
      const bone=state.bones[i],hot=bone===selected||bone.parent===selected;
      dst.setFromMatrixPosition(bone.matrixWorld);
      helper.position.copy(dst);helper.quaternion.identity();
      helper.scale.setScalar(state.size*(hot?.015:.009));
      helper.updateMatrix();nodes.setMatrixAt(i,helper.matrix);
      nodes.setColorAt(i,new T.Color(hot?0xff944f:0xffffff));
      if(!bone.parent?.isBone) continue;
      src.setFromMatrixPosition(bone.parent.matrixWorld);diff.subVectors(dst,src);
      const len=diff.length();if(len<1e-7)continue;
      helper.position.lerpVectors(src,dst,.5);
      helper.quaternion.setFromUnitVectors(up,diff.normalize());
      const thick=Math.min(state.size*.014,len*.112);
      helper.scale.set(thick,len*.5,thick);helper.updateMatrix();
      lines.setMatrixAt(count,helper.matrix);
      lines.setColorAt(count,new T.Color(hot?0xfa6e34:0xfafdfb));count++;
    }
    lines.count=count;nodes.count=n;
    for(const mesh of [lines,nodes]){
      mesh.instanceMatrix.needsUpdate=true;
      if(mesh.instanceColor)mesh.instanceColor.needsUpdate=true;
    }
  }
  return {group:pts,update,dispose(){for(const m of [pole,dot,material,jointMat,lines,nodes])m.dispose()}};
}
function disposeAsset(state){
  if(!state)return;
  scene.remove(state.root,state.debug.group);
  state.mixer.stopAllAction();state.mixer.uncacheRoot(state.root);
  state.debug.dispose();state.fx?.dispose();state.wake?.dispose();
  const trash=new Set();
  for(const row of state.rows){
    for(const mat of [row.source,row.wire,row.debug,row.weight].flat().filter(Boolean)){
      for(const v of Object.values(mat))if(v?.isTexture)trash.add(v);
      trash.add(mat);
    }
    if(row.obj.skeleton)trash.add(row.obj.skeleton);
    trash.add(row.geometry);trash.add(row.obj.geometry);
  }
  for(const o of trash){if(o.source?.data?.close)o.source.data.close();o.dispose()}
  if(renderer.renderLists)renderer.renderLists.dispose();
}
function buildState(model,options,raw){
  const root=model.scene, rows=[], bones=new Set();
  root.updateMatrixWorld(true);
  root.traverse(o=>{
    if (o.isBone)bones.add(o);
    if(o.isMesh){
      o.frustumCulled=false;o.castShadow=true;
      if(o.skeleton)for(const b of o.skeleton.bones)bones.add(b);
      rows.push({obj:o,source:o.material,geometry:o.geometry});
    }
    if(o.isCamera||o.isLight)o.visible=false;
  });
  if(!rows.length)throw Error('该 GLB 没有可见三角网格');
  const box=new T.Box3().setFromObject(root,true);
  const center=box.getCenter(V()), extent=box.getSize(V());
  if(!(extent.length()>1e-9&&Number.isFinite(extent.length())))throw Error('模型尺寸无效');
  const state={root,rows,bones:[...bones],clips:model.animations,mixer:new T.AnimationMixer(root),box,extent,
               center,options,raw,branch:'hit',preset:'ember',wakeStyle:'full',mode:'solid',speed:options.fx?.5:1,
               time:0,playing:false,clip:null,duration:0,pause:0,
               size:options.fx?Math.max(extent.y,.01):Math.max(extent.y,extent.x*.75,extent.z*.7)};
  state.debug=viewRig(state);
  return state;
}
function dist(a){
  const p=Math.tan(T.MathUtils.degToRad(camera.fov/2));
  let width=a.options.fx?a.size*1.70:Math.max(a.extent.x,a.extent.z,a.size*.86);
  let height=a.options.fx?a.size*1.26:Math.max(a.extent.y,a.size*.81);
  const zoom=a.options.view?.zoom||1;
  return (Math.max(height*.63/p/zoom,width*(a.options.fx?.614:.58)/(camera.aspect*p))+a.size*.18);
}
function frame(dir='home'){
  if(!app)return;
  dirty=true;
  const a=app,h=a.size;
  if(a.closeBone){
    a.closeBone=null;highlight('posePair','');
    $('clipInfo').textContent='拖动时间轴逐帧检查动作。';
  }
  const view=a.options.view||{};
  const target=view.target?V(...view.target):a.center.clone();
  orbit.target.copy(target);
  const angular=dir==='front'?V(0,.064,1):dir==='side'?V(1,.064,0):view.direction?V(...view.direction):V(-.48,.34,1);
  a.baseDistance=dist(a);
  camera.near=h*.005;camera.far=h*100;camera.updateProjectionMatrix();
  camera.position.copy(angular.normalize()).multiplyScalar(a.baseDistance).add(target);
  orbit.minDistance=h*.18;orbit.maxDistance=Math.max(h*10,a.baseDistance*2.3);
  orbit.update();
  if(dir==='home'){
    plane.position.set(target.x,(view.ground??a.box.min.y)-h*.001,target.z);
    plane.scale.setScalar(h*(a.options.fx?1.34:1.20));
    for(const [l,p] of [[key,V(-2.6,4.5,3.5)],[edge,V(1.4,2.0,-2.4)],[soft,V(2,1,2)]]){
      l.position.copy(p.multiplyScalar(h)).add(target);l.target.position.copy(target);
      l.target.updateMatrixWorld(true);
    }
    Object.assign(key.shadow.camera,{left:-1.48*h,right:1.48*h,bottom:-1.48*h,top:1.48*h,near:h*.1,far:h*12});
    key.shadow.normalBias=h*.001;key.shadow.camera.updateProjectionMatrix();
  }
}
function changeMode(value){
  const a=app;
  a.mode=value;highlight('modes',value);
  $('weightPane').hidden=value!=='weights';
  $('modeInfo').textContent={
    solid:'旋转角色，检查轮廓、材质与关节衔接。',
    rig:'浅金显示骨链，青色标记关节。拖动时间轴观察运动。',
    weights:'从深蓝到红色表示当前骨骼对顶点的影响。红色为完全跟随。',
    wire:'查看导出后三角网格。弯曲部位需要足够的支撑环。'
  }[value];
  a.selected=a.bones[Number($('joint').value)];
  const palette=['#292b65','#1285dc','#29ccba','#f4d237','#ff5234'].map(c=>new T.Color(c));
  for(const r of a.rows){
    const obj=r.obj;
    obj.material=r.source;
    if(obj.geometry!==r.geometry){obj.geometry.dispose();obj.geometry=r.geometry}
    if(value==='wire'){
      r.wire??=new T.MeshBasicMaterial({wireframe:true,color:lightMode?0x253f4c:0x7ce5d9});
      r.wire.color.setHex(lightMode?0x253f4c:0x7ce5d9);obj.material=r.wire;
    }else if(value==='rig'){
      r.debug??=new T.MeshStandardMaterial({color:0x60788b,roughness:.9,metalness:0,flatShading:false});
      obj.material=r.debug;
    }else if(value==='weights'){
      r.weight??=new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide});
      const g=obj.geometry=r.geometry.clone(),idx=g.attributes.skinIndex,w=g.attributes.skinWeight;
      const target=obj.skeleton?.bones.indexOf(a.selected)??-1;
      const colors=new Float32Array(g.attributes.position.count*3),c=new T.Color();
      for(let i=0;i<g.attributes.position.count;i++){
        let val=0;
        if(target!==-1 && w && idx) for(let j=0;j<4;j++)
          if(idx.getComponent(i,j)===target)val+=w.getComponent(i,j);
        const x=T.MathUtils.clamp(val,0,1)*4,j=Math.min(3,x|0);
        c.copy(palette[j]).lerp(palette[j+1],x-j).toArray(colors,i*3);
      }
      g.setAttribute('color',new T.BufferAttribute(colors,3));obj.material=r.weight;
    }
    obj.castShadow=value==='solid'||value==='rig';
  }
  a.debug.group.visible=value==='rig';
  $('wakes').hidden=!a.wake;
  $('wakeStyle').querySelectorAll('button').forEach(b=>b.disabled=value!=='solid');
  $('palette').hidden=value!=='solid';
  if(value!=='solid')$('status').textContent='仅看模型';
  renderPose();
}
function pose(a,when){
  if(a.action){
    a.action.enabled=true; a.action.paused=true;
    a.action.time=T.MathUtils.clamp(when,0,a.duration);
    a.mixer.update(0);
  }
  a.root.updateMatrixWorld(true);
}
function animateAt(a,t){
  const cues=a.options.fx;
  if(a.activeFx && a.branch!=='hit'){
    // Contact and whiff previews share the strike. Without a hit there is
    // no follow-up swing: ease back along the recovery sample to the stance.
    const turn=cues.contacts[0]+(a.branch==='miss'?.114:.055);
    if(t>turn) t=turn*(1-T.MathUtils.smootherstep(t,turn,cues.duration));
  }
  pose(a,t);
}
function sampleAnchors(a){
  const basis=a.options.anchors;
  const anchor=k=>findBone(a,basis[k])||a.root.getObjectByName(basis[k]);
  const points=['blade_base','blade_tip','hand.R','root'].map(anchor);
  if(points.some(b=>!b))throw Error('挂点未找到，已保留原动作。请核对骨名与大小写。');
  const n=Math.min(3200,Math.max(1,Math.round(a.duration*200))),path=[];
  for(let i=0;i<=n;i++){
    animateAt(a,i/n*a.duration);
    path.push(points.map(p=>V().setFromMatrixPosition(p.matrixWorld)));
  }
  const get=(t,k)=>{
    const u=T.MathUtils.clamp(t/a.duration,0,1)*n,j=Math.min(n-1,Math.floor(u));
    return path[j][k].clone().lerp(path[j+1][k],u-j);
  };
  return get;
}
function wakePaths(a){
  const data=a.options.wake;
  if(!(a.duration>0))throw Error('漂迹需要有长度的动作');
  const tracks=data.sources.map(src=>{
    const anchor=findBone(a,src.node)||a.root.getObjectByName(src.node);
    if(!anchor)throw Error('未找到漂迹挂点 '+src.node);
    return {...src,anchor,offset:V(...(src.local||[0,0,0])),path:[]};
  });
  const count=Math.min(3200,Math.max(64,Math.round(a.duration*90)));
  for(let i=0;i<=count;i++){
    pose(a,a.duration*i/count);
    for(const tr of tracks)tr.path.push(tr.offset.clone().applyMatrix4(tr.anchor.matrixWorld));
  }
  return makeWake(scene,data,tracks,a.duration,camera);
}
function setEffect(){
  const a=app;a.fx?.dispose();a.fx=null;
  a.wake?.dispose();a.wake=null;
  if(a.options.wake&&a.clip?.name===a.options.clip){
    try{a.wake=wakePaths(a)}catch(e){toast(e.message)}
  }
  $('wakes').hidden=!a.wake;
  highlight('wakeStyle',a.wakeStyle);
  a.activeFx=!!a.options.fx&&a.clip?.name===a.options.clip;
  if(a.activeFx){
    try{
      if(Math.abs(a.duration-a.options.fx.duration)>.004)throw Error('动作和特效时间表时长不同，先校准时基。');
      a.fx=makeStrike(scene,a.options,sampleAnchors(a),a.branch,renderer,camera);
    }catch(e){a.activeFx=false;toast(e.message)}
  }
  $('effects').hidden=!a.activeFx;
  $('marks').replaceChildren();
  if(a.activeFx){
    a.options.fx.contacts.forEach((t,i)=>{
      if(i&&a.branch!=='hit')return;
      const node=document.createElement('div');node.className='tick';node.style.left=t/a.duration*100+'%';
      const btn=button(i?'二段':a.branch==='hit'?'命中':a.branch==='block'?'格挡':'落空','定位到 '+t+' 秒',()=>seek(t));
      btn.id='impact'+i;
      node.append(btn);$('marks').append(node);
    });
  }
  renderPose();
}
function play(on){
  if(!app)return;
  app.playing=!!on && app.duration>0;app.pause=0;
  if(app.playing)$('pin').value='';
  $('play').textContent=app.playing?'Ⅱ':'▶';
  $('play').title=app.playing?'暂停':'播放';
}
function seek(t){
  if(!app||!Number.isFinite(t))return;
  if(!$('pin').hidden&&$('pin').value!==''&&Math.abs(app.options.pins[Number($('pin').value)].time-t)>.001)$('pin').value='';
  play(false);app.time=T.MathUtils.clamp(t,0,app.duration);renderPose();
}
function initCompare(a){
  const group=$('posePair'),def=a.options.posePair;
  group.replaceChildren();group.hidden=true;a.closeBone=null;
  if(!def)return;
  const b=findBone(a,def.bone);
  if(!b)return;
  group.hidden=false;
  for(const [i,n] of def.clips.entries()){
    const idx=a.clips.findIndex(c=>c.name===n);
    const action=()=>{
      const preserve=a.closeBone===b;
      const t=preserve?a.time:def.time;
      clipAt(idx,false,true);
      a.closeBone=b;
      $('joint').value=String(a.bones.indexOf(b));
      changeMode(a.mode);
      seek(t);
      if(!preserve){
        const size=a.size*def.span;
        const radius=size*.56/Math.tan(T.MathUtils.degToRad(camera.fov/2))/Math.min(1,camera.aspect);
        orbit.target.copy(b.getWorldPosition(V(0,0,0))).add(V(...def.offset));
        camera.position.copy(V(...def.direction).normalize()).multiplyScalar(radius).add(orbit.target);
        orbit.minDistance=a.size*.065;
        camera.updateProjectionMatrix();orbit.update();dirty=true;
      }
      highlight('posePair',i);
      $('clipInfo').textContent='同一时间、同一视角切换两段动作。点「复位」看全身。';
    };
    const el=button(def.labels[i],n,action);
    el.dataset.value=String(i);
    group.append(el);
  }
}
function followCloseup(a){
  if(!a.closeBone)return;
  const dest=a.closeBone.getWorldPosition(V(0,0,0)).add(V(...a.options.posePair.offset));
  camera.position.add(dest.clone().sub(orbit.target));orbit.target.copy(dest);orbit.update();
}
function clipAt(index,autoplay=true,keepFocus=false){
  if(!keepFocus&&app?.closeBone)frame();
  const a=app;
  a.mixer.stopAllAction();
  a.clip=a.clips[index];a.duration=a.clip?.duration||0;a.time=0;
  a.action=null;
  if(a.clip){
    a.action=a.mixer.clipAction(a.clip).reset().setLoop(T.LoopOnce,1).play();
    a.action.clampWhenFinished=true;
    const times=a.clip.tracks.flatMap(k=>Array.from(k.times.slice(0,10)));
    const frames=[...new Set(times)].sort((x,y)=>x-y);
    const samples=frames.map((v,i)=>i?v-frames[i-1]:Infinity).filter(x=>x>1/241);
    a.step=1/(a.options.fps||T.MathUtils.clamp(Math.round(1/(Math.min(...samples,1/12))),12,240));
    $('clipInfo').textContent=a.options.fx&&a.clip.name===a.options.clip?'拖动定位，逐帧检查蓄力、出刀和收势。':'在首帧和末帧之间切换，检查循环接缝与意外漂移。';
    highlight('clips',index);
  }
  const pins=(a.clip&&a.clip.name===a.options.clip&&a.options.pins)||[];
  $('pin').hidden=!pins.length;
  $('pin').replaceChildren(new Option('跳到动作关键帧…',''));
  if(pins.length){
    pins.forEach((p,i)=>$('pin').add(new Option(p.label,String(i))));
    $('clipInfo').textContent='选择关键帧暂停，再切到权重查看对应的骨骼。';
  }
  $('motion').hidden=!a.clips.length;
  $('seek').max=String(a.duration||1);$('total').textContent=short(a.duration);
  for(const id of ['play','prev','next','seek'])$(id).disabled=!a.duration;
  setEffect();play(autoplay);
}
function renderPose(){
  const a=app;if(!a)return;
  dirty=true;
  animateAt(a,a.time);
  followCloseup(a);
  a.wake?.render(a.time,a.mode==='solid'?a.wakeStyle:'off');
  if(a.debug.group.visible)a.debug.update(a.selected);
  if(a.fx){
    const visible=a.mode==='solid'&&a.preset!=='off';
    const label=a.fx.render(a.time,a.preset,visible);
    $('status').textContent=a.mode!=='solid'?'仅看模型':visible?label:'已关闭';
  }
  chip.textContent=a.clip?(a.options.aliases?.[a.clip.name]||a.clip.name):'静态模型';
  $('seek').value=String(a.time);$('now').textContent=short(a.time);
  const clock=$('frameClock'),{startFrame,fps}=a.options;
  clock.hidden=!(a.clip&&Number.isInteger(startFrame)&&fps);
  if(!clock.hidden){
    const frame=startFrame+Math.round(a.time*fps);
    if(clock.dataset.at!==String(frame)||clock.dataset.fps!==String(fps)){
      clock.dataset.at=String(frame);clock.dataset.fps=String(fps);
      clock.textContent='第 '+frame+' 帧 · '+fps+' fps';
    }
  }
}
function refreshUI(){
  const a=app,aliases=a.options.aliases||{};
  $('title').textContent=a.options.title;
  document.title=a.options.title+' · 角色制作室';
  $('joint').replaceChildren();$('clips').replaceChildren();
  a.bones.forEach((b,i)=>{
    const opt=document.createElement('option');opt.textContent=originalName(b);opt.value=String(i);$('joint').append(opt);
  });
  const bone=findBone(a,a.options.weightBone)||a.bones[Math.min(1,a.bones.length-1)];
  $('joint').value=String(a.bones.indexOf(bone));
  const tris=a.rows.reduce((acc,r)=>acc+(r.geometry.index||r.geometry.attributes.position).count/3,0);
  $('stats').textContent=Math.floor(tris).toLocaleString('en-US')+' 三角面  ·  '+a.bones.length+' 骨';
  for(const k of ['rig','weights'])$('modes').querySelector('[data-value="'+k+'"]').disabled=!a.bones.length;
  $('base').hidden=a.options===config;
  $('save').disabled=false;
  initCompare(a);
  a.clips.forEach((c,i)=>{
    const b=button('',c.name,()=>clipAt(i));b.dataset.value=String(i);
    const name=document.createElement('i');name.textContent=aliases[c.name]||c.name;
    const time=document.createElement('small');time.textContent=short(c.duration)+' s';time.className='nums';
    b.append(name,time);$('clips').append(b);
  });
  for(const [id,v]of [['rate',a.speed===1?'1':'.5'],['branches',a.branch],['palette',a.preset]])highlight(id,v);
  clipAt(Math.max(0,a.clips.findIndex(c=>c.name===a.options.clip)));
  changeMode('solid');
  frame();
}
async function load(raw,options){
  const seq=++ticket;
  $('loading').hidden=false;
  $('loading').textContent='正在装配骨架…';
  try{
    const v=new DataView(raw);
    if(raw.byteLength<20||v.getUint32(0,true)!==0x46546c67||v.getUint32(4,true)!==2||
        v.getUint32(8,true)!==raw.byteLength||v.getUint32(16,true)!==0x4e4f534a)
      throw Error('请选择完整的二进制 GLB 2.0 文件。');
    const info=JSON.parse(new TextDecoder().decode(new Uint8Array(raw,20,v.getUint32(12,true))));
    if([...(info.images||[]),...(info.buffers||[])].some(b=>b.uri&&!b.uri.startsWith('data:')))
      throw Error('请打包为单文件 GLB，外部资源不会被请求。');
    if((info.extensionsRequired||[]).some(e=>/meshopt|draco|basisu/i.test(e)))
      throw Error('该文件需要额外解码器。请先导出未压缩 GLB。');
    if((info.meshes||[]).some(m=>m.primitives.some(p=>p.attributes.WEIGHTS_1!==undefined)))
      throw Error('此预览器每点最多读四个骨影响。请制作四权重预览副本，在 Blender 复查完整版。');
    const manager=new T.LoadingManager();
    manager.setURLModifier(url=>{
      if(/^(?:blob:|data:)/.test(url))return url;
      throw Error('已阻止外部引用。请打包完整 GLB。');
    });
    const gltf=await new T.GLTFLoader(manager).parseAsync(raw,'');
    const state=buildState(gltf,options,raw);
    if(seq!==ticket){disposeAsset(state);return}
    disposeAsset(app);app=state;
    scene.add(app.root,app.debug.group);
    $('loading').hidden=true;
    refreshUI();
    if(options.fx&&!state.activeFx)toast('请核对配置里的动作名及挂点。现在只显示模型动作。');
  }catch(e){
    if(seq!==ticket)return;
    if(app){$('loading').hidden=true;toast(e.message)}
    else $('loading').textContent='加载未完成\n'+e.message;
  }
}
function fromBundle(){
  const payload=$('payload').textContent.trim();
  const raw=Uint8Array.fromBase64?Uint8Array.fromBase64(payload):Uint8Array.from(atob(payload),x=>x.charCodeAt(0));
  load(raw.buffer,config);
}
byId('base',fromBundle);
byId('save',()=>{
  if(!app)return;
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([app.raw],{type:'model/gltf-binary'}));
  link.download=app.options.title.replace(/[\\/:*?"<>|]/g,'_')+'.glb';
  document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(link.href),16000);
});
byId('open',()=>$('localfile').click());
async function openFile(f){
  if(!f)return;
  if(!/\.glb$/i.test(f.name)||f.size>128*1024*1024)return toast('请选择小于等于 128 MiB 的单文件 GLB。');
  try{await load(await f.arrayBuffer(),{title:f.name.replace(/\.glb$/i,'')})}catch(e){toast(e.message)}
}
$('localfile').onchange=e=>{openFile(e.target.files[0]);e.target.value=''};
stage.ondragover=e=>e.preventDefault();
stage.ondrop=e=>{e.preventDefault();openFile(e.dataTransfer.files[0])};
for (const id of ['home','front','side'])byId(id,()=>frame(id));
byId('light',()=>{lightMode=!lightMode;lighting();if(app?.mode==='wire')changeMode('wire')});
byId('clean',()=>{$('clean').textContent=stage.classList.toggle('stage-quiet')?'显示':'净屏'});
byId('play',()=>{if(app?.time>=app?.duration)app.time=0;play(!app?.playing)});
byId('reset',()=>{seek(0);play(true)});
byId('prev',()=>seek(app?.time-app?.step));byId('next',()=>seek(app?.time+app?.step));
$('seek').oninput=e=>seek(Number(e.target.value));
$('pin').onchange=()=>{
  if(!app||$('pin').value==='')return;
  const p=app.options.pins[Number($('pin').value)],b=findBone(app,p.bone);
  if(b){$('joint').value=String(app.bones.indexOf(b));changeMode(app.mode)}
  seek(p.time);
};
$('joint').onchange=()=>changeMode('weights');
setGroup('modes',changeMode);
setGroup('wakeStyle',v=>{app.wakeStyle=v;highlight('wakeStyle',v);renderPose()});
setGroup('branches',v=>{app.branch=v;highlight('branches',v);setEffect()});
setGroup('palette',v=>{app.preset=v;highlight('palette',v);renderPose()});
setGroup('rate',v=>{app.speed=Number(v);highlight('rate',v)});
window.addEventListener('keydown',e=>{
  if(e.target.matches('input,select')||e.ctrlKey||e.metaKey||e.altKey)return;
  if(e.code==='Space'){e.preventDefault();$('play').click()}
  if(e.code==='ArrowLeft')$('prev').click();
  if(e.code==='ArrowRight')$('next').click();
});
document.onvisibilitychange=()=>{last=performance.now()};
canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();play(false);toast('显卡上下文已暂停，等待恢复。')});
canvas.addEventListener('webglcontextrestored',()=>{if(app){renderPose();toast('画面已恢复，可继续播放。')}});
function update(n){
  nextFrame=requestAnimationFrame(update);
  const dt=Math.max(0,Math.min(.1,(n-last)/1000));last=n;
  orbit.update();
  if(!app||document.hidden)return;
  if(app.playing){
    if(app.pause>0){
      app.pause-=dt;
      if(app.pause<=0)app.time=0;
    }else {
      app.time+=dt*app.speed;
      if(app.time>=app.duration){
        if(app.activeFx){app.time=app.duration;app.pause=.68}
        else app.time%=app.duration;
      }
    }
    renderPose();
  }else if(dirty && app.mode==='solid'){
    if(app.fx && app.preset!=='off')app.fx.render(app.time,app.preset,true);
    if(app.wake)app.wake.render(app.time,app.wakeStyle);
  }
  if(dirty){renderer.render(scene,camera);dirty=false}
}
fromBundle();
nextFrame=requestAnimationFrame(update);
})();
