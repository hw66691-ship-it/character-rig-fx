'use strict'
// Execute the documented sampler, test boundary handling and compare direct
// seeks to ordinary playback. Uses only built-in modules. Optional path is
// the containing skill directory when validating the integrated bundle.
const assert=require('node:assert/strict')
const path=require('node:path'),fs=require('node:fs'),vm=require('node:vm')
const dir=process.argv[2]?path.resolve(process.argv[2]):path.resolve(__dirname,"..")
const read=file=>fs.readFileSync(path.join(dir,file),'utf8')
const sheet=JSON.parse(read('assets/attack.cues.json'))
const md=read('references/art-effects.md')
const code=md.match(/~~~js\n([\s\S]*?)\n~~~/)[1]
const sample=vm.runInNewContext(code+'\nsampleCue',Object.create(null),{timeout:300})
assert.equal(sheet.schema,'attack-cues/1')
assert.equal(sheet.timeUnit,'s')
assert.equal(sheet.duration,1.36)
assert.ok(Number.isInteger(sheet.seed))
assert.deepEqual(sheet.contacts,[.46,.82])
const branches=['hit','block','miss']
const ids=['windup','charge','slash','hit','block','miss','second','embers']
assert.deepEqual(sheet.cues.map(c=>c.id),ids)
assert.equal(new Set(sheet.anchors).size,sheet.anchors.length)
for(const row of sheet.cues){
 assert.ok(row.label&&row.start>=0&&row.start<row.end&&row.end<=sheet.duration)
 assert.ok(['always',...branches].includes(row.when))
 assert.ok(sheet.anchors.includes(row.anchor))
 assert.ok(['follow','trail','world','impact'].includes(row.space))
 assert.ok(Number.isInteger(row.count)&&row.count>0)
 assert.match(sheet.palette[row.color],/^#[0-9a-f]{6}$/i)
}
const peaks={},step=0.001
let checked=0,dispatches=0
for(const outcome of branches){
 const bySample=(t)=>Array.from(sample(sheet,t,outcome),c=>c.id)
 const has=(t,id)=>bySample(t).includes(id)
 const stop=sheet.duration
 assert.deepEqual(bySample(-.1),[])
 assert.deepEqual(bySample(stop),[])
 assert.deepEqual(bySample(0),['windup'])
 assert.deepEqual(bySample(sheet.contacts[0]-.001),['slash'])
 assert.deepEqual(bySample(sheet.contacts[0]),['slash',outcome])
 assert.equal(has(sheet.contacts[1],'second'),outcome==='hit')
 assert.deepEqual(bySample(stop-.001),['embers'])
 for(const c of sheet.cues){
  assert.equal(has(c.start,c.id),c.when==='always'||c.when===outcome)
  assert.equal(has(c.end,c.id),false)
 }
 let peak=0
 const recorded=[]
 for(let i=0;i<1360;i++){
  const t=i*step
  const current=Array.from(sample(sheet,t,outcome))
  assert.ok(current.length)
  assert.ok(current.every(c=>c.u>=0&&c.u<1&&c.tint===sheet.palette[c.color]))
  assert.ok(current.filter(c=>branches.includes(c.id)).length<=1)
  assert.ok(current.every(c=>c.when==='always'||c.when===outcome))
  if(outcome!=='hit')assert.ok(!has(t,'hit')&&!has(t,'second'))
  peak=Math.max(peak,current.reduce((n,c)=>n+c.count,0))
  recorded.push(JSON.stringify(current));checked++
 }
 for(let i=recorded.length-1;i>=0;i--)assert.equal(JSON.stringify(sample(sheet,i*step,outcome)),recorded[i])
 peaks[outcome]=peak
 for(const fps of [12,30,60,90,144])for(const speed of [.25,1,2]){
  let t=0,prev=-Number.EPSILON
  const visits=[]
  const marks=sheet.contacts.slice(0,outcome==='hit'?2:1)
  while(prev<stop){
   for(const e of marks)if(prev<e&&e<=t)visits.push(e)
   prev=t;t+=speed/fps
  }
  assert.deepEqual(visits,marks)
  dispatches++
 }
}
assert.deepEqual(peaks,{hit:98,block:62,miss:62})
console.log({checked,reverse:checked,dispatches,peaks})
