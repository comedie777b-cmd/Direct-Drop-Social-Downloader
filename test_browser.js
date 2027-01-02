const assert = require('assert');
const { chromium } = require(process.env.PLAYWRIGHT_CORE || '/usr/lib/node_modules/playwright-core');
const { spawn } = require('child_process');
const path = require('path');
const http = require('http');
(async () => {
  const server = spawn('python', [path.join(__dirname, 'server.py')], {env:{...process.env, PORT:'18763', HOST:'127.0.0.1', RENDER:'false'}, stdio:'pipe'});
  let browser;
  try {
    await new Promise((resolve,reject) => {server.stdout.once('data',resolve); server.once('exit',code=>reject(new Error('Server exited '+code))); server.once('error',reject);});
    const base='http://127.0.0.1:18763';
    browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH||'/usr/local/bin/chrome-headless-shell',args:['--no-sandbox']});
    const page = await browser.newPage(); let attempted = [];
    await page.route('**/*', async route => {
      const req=route.request(), u=new URL(req.url());
      if (u.hostname === '127.0.0.1') return route.continue();
      if (u.hostname === 'en1.savefrom.net' && req.isNavigationRequest()) attempted.push({url:u.href,method:req.method()});
      return route.abort();
    });
    const cases=[
      ['YouTube','https://youtu.be/abcdefghijk?t=3','/1-youtube-video-downloader-26it/','https://www.youtube.com/watch?v=abcdefghijk'],
      ['TikTok','https://www.tiktok.com/@user/video/123456789?lang=en','/17wR/download-from-tiktok','https://www.tiktok.com/@user/video/123456789?lang=en'],
      ['Instagram','https://www.instagram.com/reel/Abc_12/?igsh=xyz','/15xA/download-from-instagram','https://www.instagram.com/reel/Abc_12/?igsh=xyz'],
      ['Facebook','https://www.facebook.com/watch/?v=123456','/9-how-to-download-facebook-video-9wx.html','https://www.facebook.com/watch/?v=123456']
    ];
    for (const [platform,input,destination,expected] of cases) {
      await page.goto(base+'/'); await page.click(`[data-platform="${platform}"]`);
      assert.strictEqual(await page.locator('#heading').textContent(),platform+' Video Downloader');
      assert(await page.locator(`[data-platform="${platform}"]`).evaluate(e=>e.classList.contains('selected')));
      await page.fill('#url',input); const n=attempted.length;
      await page.click('#submit'); await page.waitForTimeout(100);
      assert.strictEqual(attempted.length,n+1,platform+' navigated');
      const target=new URL(attempted[n].url); assert.strictEqual(attempted[n].method,'GET'); assert.strictEqual(target.origin,'https://en1.savefrom.net'); assert.strictEqual(target.pathname,destination); assert.strictEqual(target.searchParams.get('url'),expected);
      console.log('PASS '+platform+' redirect');
    }
    const rejected=['https://youtube.com@evil.example/watch?v=abcdefghijk','https://user:secret@www.instagram.com/reel/ABC','https://instagram.com.evil.example/reel/ABC','ftp://instagram.com/reel/ABC','https://youtube.com/watch?v=abcdefghijk&v=abcdefghijk','https://www.tiktok.com:444/@u/video/12345'];
    for(const input of rejected){await page.goto(base+'/');await page.fill('#url',input);const n=attempted.length;await page.click('#submit');await page.waitForTimeout(30);assert.strictEqual(attempted.length,n,'rejected '+input);}
    await page.goto(base+'/'); await page.fill('#url','https://fb.watch/abc/'); await page.click('#clear'); assert.strictEqual(await page.inputValue('#url'),'');
    await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{readText:async()=> 'https://fb.watch/abc/'},configurable:true})); await page.click('#paste'); assert.strictEqual(await page.inputValue('#url'),'https://fb.watch/abc/');
    assert.strictEqual(await page.locator('select').count(),0); assert.strictEqual(await page.locator('#cancel').count(),0);
    const status=await new Promise((resolve,reject)=>{const req=http.request(base+'/api/download',{method:'POST'},r=>{r.resume();resolve(r.statusCode)});req.on('error',reject);req.end('{}')}); assert.strictEqual(status,404);
    console.log('PASS validation, clear, paste, controls and absent API');
  } finally {if(browser)await browser.close(); server.kill();}
})().catch(err=>{console.error(err);process.exitCode=1});
