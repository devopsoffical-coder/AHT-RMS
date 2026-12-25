import { chromium } from "playwright";
import { spawn } from "node:child_process";
import assert from "node:assert/strict";

const server = spawn("npm", ["run","dev","--","--host","127.0.0.1"], {stdio:"inherit"});
const base="http://127.0.0.1:5173";
async function waitForServer(){
  for(let i=0;i<60;i++){try{if((await fetch(base)).ok)return}catch{} await new Promise(r=>setTimeout(r,500))}
  throw new Error("Vite did not start");
}
let browser;
try{
  await waitForServer();
  browser=await chromium.launch({headless:true});
  const page=await browser.newPage({viewport:{width:1280,height:900}});
  const errors=[];page.on("pageerror",e=>errors.push(String(e)));
  await page.route("**/api/**",async route=>{
    const p=new URL(route.request().url()).pathname;
    let data=[];
    if(p.endsWith("/setup-status/"))data={setup_required:false};
    else if(p.endsWith("/dashboard/"))data={received_returns:0,inspecting_returns:0,pending_customer_due:"0",customer_credit_total:"0",supplier_credit_total:"0"};
    await route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(data)});
  });
  await page.goto(base);
  await page.getByText("AHT RMS",{exact:true}).waitFor();
  await page.evaluate(()=>localStorage.setItem("aht-rms-ui-theme","sand"));
  await page.reload();
  await page.waitForFunction(()=>document.documentElement.dataset.theme==="sand");
  await page.getByRole("button",{name:"تسجيل الدخول"}).click().catch(()=>{});
  // Simulate a successful authenticated session in a separate page.
  await page.close();
  const auth=await browser.newPage({viewport:{width:1280,height:900}});
  auth.on("pageerror",e=>errors.push(String(e)));
  await auth.route("**/api/**",async route=>{
    const p=new URL(route.request().url()).pathname;
    let data=[];
    if(p.endsWith("/setup-status/"))data={setup_required:false};
    else if(p.endsWith("/me/"))data={username:"test"};
    else if(p.endsWith("/dashboard/"))data={received_returns:0,inspecting_returns:0,pending_customer_due:"0",customer_credit_total:"0",supplier_credit_total:"0"};
    await route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(data)});
  });
  await auth.goto(base);
  await auth.getByRole("button",{name:/الإعدادات/}).click();
  const ids=["classic","emerald","purple","midnight","gold","sand"];
  const buttons=auth.locator(".theme-option");
  assert.equal(await buttons.count(),6);
  for(let i=0;i<ids.length;i++){
    await buttons.nth(i).click();
    assert.equal(await auth.locator("html").getAttribute("data-theme"),ids[i]);
    assert.equal(await buttons.nth(i).getAttribute("aria-pressed"),"true");
    assert.equal(await auth.evaluate(()=>localStorage.getItem("aht-rms-ui-theme")),ids[i]);
    const colors=await auth.locator(".panel").first().evaluate(el=>({bg:getComputedStyle(el).backgroundColor,fg:getComputedStyle(el).color}));
    assert.notEqual(colors.bg,colors.fg);
  }
  await auth.reload();
  await auth.waitForFunction(()=>document.documentElement.dataset.theme==="sand");
  assert.deepEqual(errors,[]);
  console.log("Theme smoke test passed");
}finally{await browser?.close();server.kill();}
