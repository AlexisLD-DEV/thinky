// Mesure de la passe O — page privée servie par le proxy 8899.
// Usage : node qa-passe-o.cjs <tag>
// Écrit qa-passe-o-<tag>.json + passe-o-<tag>-<format>.png
const fs = require('fs'); const WS = require('ws');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const tag = process.argv[2] || 'mesure';
const root = '/srv/preview/carte/da-robot/';
(async () => {
  const tabs = await (await fetch('http://127.0.0.1:9229/json/list')).json();
  const ws = new WS(tabs.find(t => t.type === 'page').webSocketDebuggerUrl);
  await new Promise(r => ws.on('open', r));
  let seq = 0; const pending = new Map(); let errors = [];
  function send(m, p = {}) { return new Promise((res, rej) => { const id = ++seq; pending.set(id, { res, rej }); ws.send(JSON.stringify({ id, method: m, params: p })) }) }
  ws.on('message', raw => { const m = JSON.parse(raw);
    if (m.id) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(m.error) : p.res(m.result) }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(String(m.params.exceptionDetails.text || '').slice(0, 200));
    else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push((m.params.args || []).map(a => a.value || a.description || '').join(' ').slice(0, 200));
  });
  async function ev(e) { const r = await send('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 300)); return r.result.value }
  await Promise.all(['Page.enable', 'Runtime.enable', 'Log.enable'].map(m => send(m)));
  async function shot(n) { const s = await send('Page.captureScreenshot', { format: 'png' }); const p = root + 'passe-o-' + tag + '-' + n + '.png'; fs.writeFileSync(p, Buffer.from(s.data, 'base64')); return p }
  async function probe() {
    return ev(`(()=>{
      const R=e=>{if(!e)return null;const b=e.getBoundingClientRect();return[Math.round(b.x),Math.round(b.y),Math.round(b.width),Math.round(b.height)]};
      const S=e=>{if(!e)return null;const c=getComputedStyle(e);return{bg:c.backgroundColor,op:c.opacity,filter:c.backdropFilter,bd:c.borderTopColor,bw:c.borderTopWidth,sh:c.boxShadow.slice(0,40),rad:c.borderRadius}};
      const ask=document.querySelector('#ask-block'),title=document.querySelector('#ask-title'),
            bubble=document.querySelector('#bubble'),rows=[...document.querySelectorAll('.thought-row')],
            sug=[...document.querySelectorAll('#suggestions button')],voice=document.querySelector('#ask-voice');
      const inf=window.sceneRobot&&window.sceneRobot.infos;
      const ar=ask&&ask.getBoundingClientRect(),tr=title&&title.getBoundingClientRect();
      return {
        viewport:[innerWidth,innerHeight], layout:document.body.dataset.layout, theme:document.body.dataset.theme,
        scene:inf,
        ask:{rect:R(ask),style:S(ask),display:ask&&getComputedStyle(ask).display,hidden:ask&&ask.hidden},
        title:{rect:R(title),text:title&&title.textContent.trim(),
          centerDelta:ar&&tr?Math.round(((tr.left+tr.right)/2)-((ar.left+ar.right)/2)):null},
        bubble:{rect:R(bubble),style:S(bubble),inside:(()=>{const b=bubble.getBoundingClientRect();return b.x>=0&&b.y>=0&&b.right<=innerWidth+1&&b.bottom<=innerHeight+1})()},
        rows:rows.map(r=>({rect:R(r),style:S(r),type:r.dataset.type||null,text:(r.dataset.text||'').slice(0,60)})),
        suggestions:sug.map(b=>({text:b.textContent.trim(),chars:b.textContent.trim().length,rect:R(b)})),
        voiceBtn:voice?{rect:R(voice),label:voice.getAttribute('aria-label')}:null,
        agent:inf?{box:inf.robotBounds,scale:inf.robotScale,y:inf.robotY,drawCalls:inf.drawCalls,triangles:inf.triangles,points:inf.points,cell:inf.cell}:null,
        problems:{
          scrollX:document.documentElement.scrollWidth>innerWidth+1,
          scrollY:document.documentElement.scrollHeight>innerHeight+1,
          agentClipped:inf?(()=>{const b=inf.robotBounds;return b.left<0||b.right>innerWidth||b.top<0||b.bottom>innerHeight})():null,
          askOverAgent:ar&&inf?!(ar.right<inf.robotBounds.left||ar.left>inf.robotBounds.right||ar.bottom<inf.robotBounds.top||ar.top>inf.robotBounds.bottom):null,
          bubbleOverAgent:inf?(()=>{const b=bubble.getBoundingClientRect(),r=inf.robotBounds;return !(b.right<r.left||b.left>r.right||b.bottom<r.top||b.top>r.bottom)})():null
        }
      }})()`)
  }
  const out = { tag, sizes: {} };
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await send('Page.navigate', { url: (process.env.PAGE_URL || 'http://127.0.0.1:8899/carte/da-robot/') + '?q=' + Date.now() });
  await sleep(12000);
  await ev(`(()=>{const v='${process.env.THEME || 'clair'}';const r=document.querySelector('input[name=theme][value='+v+']');if(r&&!r.checked){r.checked=true;r.dispatchEvent(new Event('change',{bubbles:true}))}})()`);
  await ev("(()=>{const s=document.querySelector('#layout-choice');if(s){s.value='wide';s.dispatchEvent(new Event('change',{bubbles:true}))}})()");
  // source Pensée : le panneau QUESTIONS n'apparaît que dans ce mode
  await ev("(()=>{const r=document.querySelector('input[name=source-pensee][value=profond]');if(r&&!r.checked){r.checked=true;r.dispatchEvent(new Event('change',{bubbles:true}))}})()");
  await sleep(5000);
  out.sizes.wide = await probe(); out.sizes.wide.png = await shot('wide');
  await send('Emulation.setDeviceMetricsOverride', { width: 960, height: 480, deviceScaleFactor: 1, mobile: false });
  await ev("(()=>{const s=document.querySelector('#layout-choice');if(s){s.value='echo';s.dispatchEvent(new Event('change',{bubbles:true}))}})()");
  await sleep(5000); out.sizes.echo = await probe(); out.sizes.echo.png = await shot('echo');
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await ev("(()=>{const s=document.querySelector('#layout-choice');s.value='mobile';s.dispatchEvent(new Event('change',{bubbles:true}))})()");
  await sleep(5000); out.sizes.mobile = await probe(); out.sizes.mobile.png = await shot('mobile');
  out.errors = [...new Set(errors)];
  fs.writeFileSync(root + 'qa-passe-o-' + tag + '.json', JSON.stringify(out, null, 1));
  const brief = Object.fromEntries(Object.entries(out.sizes).map(([k, v]) => [k, {
    viewport: v.viewport, agent: v.agent && v.agent.box, draw: v.agent && v.agent.drawCalls, tri: v.agent && v.agent.triangles,
    ask: v.ask.rect, title: v.title, sug: v.suggestions.map(s => s.text + ' (' + s.chars + ')'),
    voice: v.voiceBtn, bubble: v.bubble.rect, rows: v.rows.length, problems: v.problems }]));
  console.log(JSON.stringify({ tag, brief, errors: out.errors.slice(0, 5) }, null, 1));
  ws.close();
})().catch(e => { console.error('ERREUR', e.message || e); process.exit(1) });
