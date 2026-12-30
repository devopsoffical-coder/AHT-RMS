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
  const loginColors=await page.locator("main").evaluate(el=>({bg:getComputedStyle(el).backgroundColor,expected:getComputedStyle(document.documentElement).getPropertyValue("--bg").trim()}));
  assert.equal(loginColors.bg,"rgb(244, 238, 228)");
  // Initial company setup: verify visible password validation and button state.
  const setup=await browser.newPage({viewport:{width:1280,height:900}});
  setup.on("pageerror",e=>errors.push(String(e)));
  await setup.route("**/api/**",async route=>{
    const p=new URL(route.request().url()).pathname;
    const data=p.endsWith("/setup-status/")?{setup_required:true}:{};
    await route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(data)});
  });
  await setup.goto(base);
  await setup.getByRole("heading",{name:"الإعداد الأول لبرنامج AHT RMS"}).waitFor();
  await setup.getByLabel(/اسم الشركة/).fill("شركة اختبار");
  await setup.getByLabel(/اسم المدير بالكامل/).fill("مدير اختبار");
  await setup.getByLabel(/اسم المستخدم/).fill("setup-test");
  const password=setup.locator('input[autocomplete="new-password"]').first();
  const confirm=setup.locator('input[autocomplete="new-password"]').nth(1);
  const submit=setup.getByRole("button",{name:/إنشاء الشركة وحساب المدير/});
  await password.fill("Xy!8qR#");
  await confirm.fill("Xy!8qR#");
  await setup.getByRole("alert",{name:""}).filter({hasText:"كلمة المرور يجب ألا تقل عن 8 أحرف."}).waitFor();
  assert.equal(await submit.isDisabled(),true);
  await password.fill("Xy!8qR#2");
  await setup.getByText("تأكيد كلمة المرور غير مطابق. اكتب نفس كلمة المرور في الحقلين.").waitFor();
  assert.equal(await submit.isDisabled(),true);
  await confirm.fill("Xy!8qR#2");
  await setup.getByText("تأكيد كلمة المرور غير مطابق. اكتب نفس كلمة المرور في الحقلين.").waitFor({state:"hidden"});
  assert.equal(await submit.isEnabled(),true);
  await setup.close();
  // Simulate a successful authenticated session in a separate page.
  await page.close();
  const auth=await browser.newPage({viewport:{width:1280,height:900}});
  auth.on("pageerror",e=>errors.push(String(e)));
  await auth.route("**/api/**",async route=>{
    const p=new URL(route.request().url()).pathname;
    let data=[];
    if(p.endsWith("/setup-status/"))data={setup_required:false};
    else if(p.endsWith("/me/"))data={authenticated:true,user:{username:"test",is_superuser:true,permissions:[]}};
    else if(p.endsWith("/dashboard/"))data={received_returns:0,inspecting_returns:0,pending_customer_due:"0",customer_credit_total:"0",supplier_credit_total:"0"};
    await route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(data)});
  });
  await auth.goto(base);
  await auth.locator(".sidebar").getByRole("button",{name:/الإعدادات/}).click();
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
    const returnsToggle=auth.locator(".sidebar").getByRole("button",{name:/إدارة المرتجعات/});
    if(await returnsToggle.getAttribute("aria-expanded")!=="true") await returnsToggle.click();
    await auth.locator(".sidebar").getByRole("button",{name:/طلبات المرتجعات/}).click();
    const primary=await auth.locator(".primary").first().evaluate(el=>({bg:getComputedStyle(el).backgroundColor,fg:getComputedStyle(el).color}));
    const lum=v=>{const a=v.match(/\d+/g).slice(0,3).map(x=>Number(x)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return .2126*a[0]+.7152*a[1]+.0722*a[2]};
    const ratio=(Math.max(lum(primary.bg),lum(primary.fg))+.05)/(Math.min(lum(primary.bg),lum(primary.fg))+.05);
    assert.ok(ratio>=4.5,"Primary button contrast for "+ids[i]+": "+ratio);
    await auth.locator(".sidebar").getByRole("button",{name:/الإعدادات/}).click();
  }
  await auth.reload();
  await auth.waitForFunction(()=>document.documentElement.dataset.theme==="sand");
  await auth.locator(".sidebar").getByRole("button",{name:/الإعدادات/}).click();
  await auth.setViewportSize({width:390,height:844});
  assert.ok(await auth.locator(".theme-picker").evaluate(el=>el.scrollWidth<=el.clientWidth));
  assert.deepEqual(errors,[]);
  console.log("Theme smoke test passed");
}finally{await browser?.close();server.kill();}
