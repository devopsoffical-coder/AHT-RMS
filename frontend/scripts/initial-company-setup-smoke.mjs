import { chromium } from "playwright";
import assert from "node:assert/strict";

const base = process.env.RMS_URL || "http://127.0.0.1:8080";
const username = process.env.RMS_TEST_USER;
const password = process.env.RMS_TEST_PASSWORD;
assert.ok(username && password, "CI-only initial setup credentials are required");
assert.ok(password.length >= 8, "CI setup password must satisfy the minimum length");

const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  const pageErrors = [];
  page.on("pageerror", error => pageErrors.push(String(error)));

  await page.goto(base, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "الإعداد الأول لبرنامج AHT Trading" }).waitFor();

  await page.getByLabel("اسم الشركة *").fill("CI Browser Setup Company");
  await page.getByLabel("اسم المدير بالكامل *").fill("CI First Administrator");
  await page.getByLabel("اسم المستخدم *").fill(username);

  const passwordInput = page.getByLabel(/كلمة المرور \* \(8 أحرف على الأقل\)/);
  const confirmationInput = page.getByLabel("تأكيد كلمة المرور *");
  const submit = page.getByRole("button", { name: "إنشاء الشركة وحساب المدير والبدء" });

  await passwordInput.fill("short7");
  await confirmationInput.fill("short7");
  await page.getByText("كلمة المرور يجب ألا تقل عن 8 أحرف.").waitFor();
  assert.equal(await submit.isDisabled(), true, "Short password must disable setup submission");

  await passwordInput.fill(password);
  await confirmationInput.fill(password + "-mismatch");
  await page.getByText("تأكيد كلمة المرور غير مطابق. اكتب نفس كلمة المرور في الحقلين.").waitFor();
  assert.equal(await submit.isDisabled(), true, "Mismatched confirmation must disable setup submission");

  await confirmationInput.fill(password);
  assert.equal(await submit.isEnabled(), true, "Valid matching password must enable setup submission");

  const setupResponsePromise = page.waitForResponse(response =>
    response.url().endsWith("/api/auth/initial-setup/") &&
    response.request().method() === "POST"
  );
  await submit.click();
  const setupResponse = await setupResponsePromise;
  assert.equal(setupResponse.status(), 201, await setupResponse.text());

  await page.getByRole("button", { name: /إدارة المرتجعات/ }).waitFor({ timeout: 30000 });
  const meResponse = await page.request.get(base + "/api/auth/me/");
  assert.equal(meResponse.status(), 200, await meResponse.text());
  const me = await meResponse.json();
  assert.equal(me.user?.username, username);
  assert.equal(me.user?.is_superuser, true);

  const statusResponse = await page.request.get(base + "/api/auth/setup-status/");
  assert.equal(statusResponse.status(), 200);
  assert.equal((await statusResponse.json()).setup_required, false);

  assert.deepEqual(pageErrors, [], "Initial setup must not produce browser runtime errors");
  console.log("Initial company setup browser test passed: form rendered, short password rejected, mismatch rejected, company/admin created, and session authenticated.");
} finally {
  await browser.close();
}
