import { chromium } from "playwright";
import assert from "node:assert/strict";

const base = process.env.RMS_URL || "http://127.0.0.1:8080";
const username = process.env.RMS_TEST_USER;
const password = process.env.RMS_TEST_PASSWORD;
assert.ok(username && password, "CI-only test credentials are required");
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  await page.goto(base);
  await page.getByLabel("اسم المستخدم").fill(username);
  await page.getByLabel("كلمة المرور").fill(password);
  await page.getByRole("button", { name: "تسجيل الدخول", exact: true }).click();
  await page.getByRole("button", { name: /إدارة المرتجعات/ }).waitFor();
  const me = await page.request.get(base + "/api/auth/me/");
  assert.equal(me.status(), 200);
  assert.equal((await me.json()).user?.username, username);
  await page.getByRole("button", { name: /إدارة المرتجعات/ }).click();
  await page.getByRole("button", { name: "طلبات المرتجعات", exact: true }).click();
  const response = await page.request.get(base + "/api/returns/");
  assert.equal(response.status(), 200);
  assert.ok(Array.isArray(await response.json()));
  await page.getByRole("heading", { name: "سجل طلبات المرتجعات" }).waitFor();
  await page.getByRole("button", { name: /استلام طلب مرتجع/ }).click();
  await page.getByRole("heading", { name: "طلب مرتجع جديد" }).waitFor();
  const returnType = page.getByLabel("نوع المرتجع");
  const source = page.getByLabel("مصدر المرتجع");
  await assert.doesNotReject(() => page.getByLabel("المخزن").waitFor());
  await returnType.selectOption("purchase");
  assert.equal(await returnType.inputValue(), "purchase");
  await returnType.selectOption("sales");
  await source.selectOption("external");
  assert.equal(await source.inputValue(), "external");
  await source.selectOption("invoice");
  assert.deepEqual(errors, []);
  console.log("Real browser session and returns API smoke passed.");
} finally {
  await browser.close();
}
