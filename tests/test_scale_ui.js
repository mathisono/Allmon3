/* Real integrated HTML/JS, fake 1000-node API. No Asterisk or radio connection. */
const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE||undefined,headless:true,args:['--no-sandbox']});
 try {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const root=path.join(__dirname,'../web'),nodes=Array.from({length:1000},(_,i)=>10000+i);
  const errors=[],requests=[];page.on('pageerror',e=>errors.push(String(e)));
  await page.addInitScript(()=>{window.loggedIn=true;});
  await page.route('http://scale/**',async route=>{
   const url=new URL(route.request().url());
   if(url.pathname==='/master/audio/state') {
    requests.push(url.searchParams.toString());
    const node=Number(url.searchParams.get('node')||10000),offset=Number(url.searchParams.get('jobs_offset')||0);
    const jobs=Array.from({length:Math.min(100,251-offset)},(_,i)=>({id:String(offset+i),name:'Job '+(offset+i),node,status:'done',items:[],created_at:1}));
    return route.fulfill({json:{SUCCESS:{nodes,selected_node:node,assets:[],sources:[],schedules:[],jobs,active_jobs:[{id:'active',node,status:'playing',name:'Active',items:[]}],playback_enabled:true,command_enabled:false,can_manage_playback:true,paging:{jobs:{offset,limit:100,total:251},assets:{offset:0,limit:100,total:0},schedules:{offset:0,limit:100,total:0}}}}});
   }
   if(url.pathname==='/master/logs/state')return route.fulfill({json:{SUCCESS:{nodes:nodes.map(n=>({node:String(n),enabled:true})),messages_allowed:true}}});
   if(url.pathname.startsWith('/master/logs/'))return route.fulfill({json:{SUCCESS:{lines:['test'],exists:true}}});
   if(url.pathname.endsWith('.js')&&!['audio.js','logs.js'].includes(path.basename(url.pathname)))return route.fulfill({contentType:'application/javascript',body:''});
   const file=path.join(root,url.pathname==='/'?'index.html':url.pathname);
   return fs.existsSync(file)&&fs.statSync(file).isFile()?route.fulfill({path:file}):route.fulfill({status:404,body:''});
  });
  await page.goto('http://scale/');
  await page.evaluate(async()=>{await audioAuthChanged();await logsAuthChanged();});
  assert.equal(await page.locator('#audio-node option').count(),1000);
  assert.equal(await page.locator('#logs-node-controls input').count(),50);
  await page.evaluate(()=>{document.getElementById('logs-manager').open=true;});
  await page.locator('#logs-nodes-next').click();
  assert.equal(await page.locator('#logs-node-controls input').first().getAttribute('id'),'logs-enable-10050');
  assert.equal(await page.locator('#logs-node-controls input').count(),50);
  await page.evaluate(()=>{document.getElementById('audio-manager').open=true;});
  await page.waitForFunction(()=>!audioRefreshing);
  await page.locator('#audio-jobs-paging button').last().click();
  await page.waitForFunction(()=>!audioRefreshing&&audioState.paging.jobs.offset===100);
  assert.equal(await page.locator('#audio-stop').isEnabled(),true);
  await page.locator('#audio-jobs-paging button').last().click();
  await page.waitForFunction(()=>!audioRefreshing&&audioState.jobs.length===51);
  assert.equal(await page.locator('#audio-jobs-paging button').last().isDisabled(),true);
  await page.locator('#audio-node').selectOption('10999');
  await page.waitForFunction(()=>!audioRefreshing&&audioState.selected_node===10999);
  assert.equal(await page.evaluate(()=>audioState.paging.jobs.offset),0);
  assert.equal(await page.locator('#audio-stop').isEnabled(),true);
  // A burst of 1000 status updates performs just one full per-node shortcut scan.
  const scans=await page.evaluate(async()=>{
   const original=refreshAudioNodes;let count=0;refreshAudioNodes=()=>count++;
   for(let i=0;i<1000;i++)scheduleAudioNodesRefresh();
   await new Promise(requestAnimationFrame);refreshAudioNodes=original;return count;
  });
  assert.equal(scans,1);
  await page.evaluate(()=>{loggedIn=false;audioAuthChanged();logsAuthChanged();});
  assert.equal(await page.locator('#audio-jobs').innerText(),'');
  assert.equal(await page.locator('#logs-node-controls input').count(),0);
  assert.deepEqual(errors,[]);
  console.log('PASS 1000-node UI: bounded 50-node controls, 100-row history pages, active controls on every page, node-switch page reset, coalesced status bursts, logout cleanup. Mock backend only.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
