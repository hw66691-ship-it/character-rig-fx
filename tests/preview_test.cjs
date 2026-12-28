'use strict'
// Optional browser check. Use an existing Playwright package and browser.
// Run with node tests/preview_test.cjs. PW_CHANNEL=chrome uses local Chrome.
// PW_ENGINE=webkit selects an installed Playwright WebKit build.
const { chromium, webkit } = require(process.env.PW_PACKAGE || 'playwright')
const { pathToFileURL } = require('node:url')
const path = require('node:path')
const assert = require('node:assert/strict')
const useWebkit = process.env.PW_ENGINE === 'webkit'
const example = name=>pathToFileURL(path.resolve(__dirname,'../assets/examples',name+'.html')).href

async function check(browser,width,height,touch){
  const context = await browser.newContext({ isMobile:touch, hasTouch:touch, viewport:{width,height}, deviceScaleFactor:1 })
  const issues = []
  try{
    await context.route(/^https?:\/\//, r=>{ issues.push(r.request().url());return r.abort() })
    const page = await context.newPage()
    page.on('pageerror',e=>issues.push(e.message))
    page.on('console',m=>{if(m.type()==='error')issues.push(m.text().slice(0,240))})
    const go = async name=>{
      await page.goto(example(name),{timeout:100000})
      await page.waitForSelector('#save:enabled',{timeout:60000})
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    const press=target=>touch ? page.tap(target,{timeout:10000}) : page.click(target,{timeout:10000})
    const time=async()=>Number(await page.locator('#seek').inputValue())
    await go('ember')
    for(const branch of ['hit','block','miss']){
      await press('#branches button[data-value='+branch+']')
      const stops=branch==='hit'?[.46,.82]:[.46]
      assert.equal(await page.locator('#marks button').count(),stops.length)
      for(const [i,t] of stops.entries()){
        const target='#impact'+i
        // The old slider overlaid the labels. Test real pointer hit targets.
        assert(await page.locator(target).evaluate(el=>{
          const b=el.getBoundingClientRect(), seek=document.querySelector('#seek').getBoundingClientRect()
          return b.top>=seek.bottom-.5 && b.bottom<=innerHeight+.5 &&
            el.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2))
        }),'obscured label '+target)
        await press(target)
        assert.equal(await time(),t)
        assert(await page.locator('#seek').evaluate(el=>{
          const b=el.getBoundingClientRect()
          return document.elementFromPoint(b.left+b.width/2,b.top+b.height/2)===el
        }))
      }
    }
    await go('aster')
    for(const n of [0,1]){
      await press('#posePair button[data-value="'+n+'"]')
      assert.equal(await time(),1.3)
      assert.match(await page.locator('#frameClock').innerText(),/40/)
    }
    await press('#next')
    const stepped=await time()
    await press('#posePair button[data-value="0"]')
    assert(stepped>1.3 && Math.abs(stepped-1.3333)<.001)
    assert.equal(await time(),stepped)
    await press('#home')
    assert.equal(await page.locator('#posePair .active').count(),0)
    await press('#clips button[data-value="2"]')
    await page.selectOption('#pin','1')
    assert(Math.abs((await time())-2/3)<.001)
    assert.deepEqual(issues,[])
    console.log('PASS',width,height,touch?'touch':'mouse','hit, block, miss, grip, step, pulse')
  } finally { await context.close() }
}
;(async()=>{
  const browser = await (useWebkit?webkit:chromium).launch({headless:true,...(useWebkit?{}:{
    channel:process.env.PW_CHANNEL || undefined,args:['--disable-background-networking','--no-first-run']})})
  try{
    for(const args of [[1280,800,false],[390,844,true],[320,640,true],[844,390,true]])await check(browser,...args)
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
