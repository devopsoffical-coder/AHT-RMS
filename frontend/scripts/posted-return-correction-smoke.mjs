import { chromium } from "playwright";
import { spawn } from "node:child_process";
import assert from "node:assert/strict";

const server = spawn("npm", ["run", "dev", "--", "--host", "127.0.0.1"], { stdio: "inherit" });
const base = "http://127.0.0.1:5173";
const returnDetail = {
  id: 701, return_no: "RT-UI-000701", return_type: "sales", status: "posted",
  request_date: "2026-12-29", original_invoice_no: "INV-UI-1", original_invoice_date: "2026-12-01",
  warehouse_id: 1, lines: [{
    id: 801, item_id: 11, item_name: "صنف اختبار الواجهة", item_code: "UI-ITEM",
    original_unit_price: "100.00", original_unit_cost: "60.00",
    requested_quantity: "1.000", accepted_quantity: "1.000", rejected_quantity: "0.000",
    rejection_reason: null, pieces: [{
      id: 901, piece_code: "26-12-000001", production_date: "2026-11-01",
      supplier_id: null, supplier_name: null, inspection_status: "accepted", rejection_reason: null,
      consumption_amount: "0.00", consumption_date_basis: "invoice"
    }]
  }]
};
let failCorrectionRequests = 1;
const correctionRequests = [];
let browser;
try {
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(base)).ok) break; } catch {}
    await new Promise(resolve => setTimeout(resolve, 500));
    if (i === 59) throw new Error("Vite did not start");
  }
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const pageErrors = [];
  page.on("pageerror", error => pageErrors.push(String(error)));
  await page.route("**/api/**", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path.endsWith("/api/auth/csrf/")) return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    if (path.endsWith("/api/auth/setup-status/")) return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ setup_required: false }) });
    if (path.endsWith("/api/auth/me/")) return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ authenticated: true, user: { username: "ui-admin", is_superuser: true, permissions: [] } }) });
    if (path === "/api/returns/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 701, return_no: "RT-UI-000701", return_type: "sales", status: "posted", request_date: "2026-12-29", customer: "عميل اختبار", supplier: null, branch: "الفرع الرئيسي", source_type: "external" }]) });
    if (path === "/api/returns/701/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(returnDetail) });
    if (path === "/api/returns/701/correct/" && request.method() === "POST") {
      correctionRequests.push(request.postDataJSON());
      if (failCorrectionRequests > 0) {
        failCorrectionRequests -= 1;
        return route.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: "رفض تجريبي للتأكد من بقاء المسودة." }) });
      }
      if (correctionRequests.length === 2) returnDetail.lines[0].original_unit_price = correctionRequests[1].changes["801"].original_unit_price;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    }
    if (path.endsWith("/api/dashboard/")) return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ received_returns: 0, inspecting_returns: 0, pending_customer_due: "0", customer_credit_total: "0", supplier_credit_total: "0" }) });
    if (path.startsWith("/api/lookups/")) return route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
    return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
  });
  await page.goto(base);
  await page.getByRole("button", { name: /إدارة المرتجعات/ }).click();
  await page.getByRole("button", { name: "طلبات المرتجعات", exact: true }).click();
  await page.getByRole("button", { name: "فتح", exact: true }).click();

  // Price correction: a rejected request must preserve both the edited price and reason.
  await page.getByLabel("السعر الجديد صنف اختبار الواجهة").fill("125.50");
  await page.getByLabel("سبب تصحيح السعر").fill("اختبار واجهة تصحيح السعر");
  await page.getByRole("button", { name: "حفظ تصحيح الأسعار" }).click();
  await page.getByText("رفض تجريبي للتأكد من بقاء المسودة.").waitFor();
  assert.equal(await page.getByLabel("السعر الجديد صنف اختبار الواجهة").inputValue(), "125.50");
  assert.equal(await page.getByLabel("سبب تصحيح السعر").inputValue(), "اختبار واجهة تصحيح السعر");
  await page.getByRole("button", { name: "حفظ تصحيح الأسعار" }).click();
  try { await page.getByLabel("السعر الجديد صنف اختبار الواجهة").waitFor(); await page.waitForFunction(() => document.querySelector('[aria-label="السعر الجديد صنف اختبار الواجهة"]')?.value === ""); } catch (e) { console.error("Correction requests:", JSON.stringify(correctionRequests), "reason:", await page.getByLabel("سبب تصحيح السعر").inputValue(), "alerts:", await page.getByRole("alert").allTextContents(), "body:", await page.locator("body").innerText()); throw e; }
  assert.equal(await page.getByLabel("السعر الجديد صنف اختبار الواجهة").inputValue(), "");
  assert.deepEqual(correctionRequests[0].changes["801"].original_unit_price, "125.50");
  assert.deepEqual(correctionRequests[1].changes["801"].original_unit_price, "125.50");

  // Fail the first piece correction request independently of the price scenario.
  failCorrectionRequests = 1;
  // Piece correction: failure keeps the status/code/reason draft; retry sends it intact.
  const pieceSection = page.locator("section.create-box").filter({ has: page.getByRole("heading", { name: "تصحيح قطع المرتجع المرحّل" }) });
  const pieceRow = pieceSection.locator("table tbody tr").first();
  await pieceRow.locator("input").nth(0).fill("26-12-000099");
  await pieceRow.locator("select").selectOption("rejected");
  await pieceRow.locator("input").nth(1).fill("تلف مثبت");
  await pieceSection.getByLabel("سبب تعديل بيانات القطع الحالية").fill("اختبار واجهة تصحيح القطع");
  await pieceSection.getByRole("button", { name: "حفظ تعديلات القطع الحالية" }).click();
  await page.getByText("رفض تجريبي للتأكد من بقاء المسودة.").waitFor();
  assert.equal(await pieceRow.locator("input").nth(0).inputValue(), "26-12-000099");
  assert.equal(await pieceRow.locator("select").inputValue(), "rejected");
  assert.equal(await pieceRow.locator("input").nth(1).inputValue(), "تلف مثبت");
  assert.equal(await pieceSection.getByLabel("سبب تعديل بيانات القطع الحالية").inputValue(), "اختبار واجهة تصحيح القطع");
  await pieceSection.getByRole("button", { name: "حفظ تعديلات القطع الحالية" }).click();
  await page.getByRole("heading", { name: "تصحيح قطع المرتجع المرحّل" }).waitFor();
  const piecePayload = correctionRequests[3];
  assert.equal(piecePayload.changes["801"].pieces[0].piece_code, "26-12-000099");
  assert.equal(piecePayload.changes["801"].pieces[0].status, "rejected");
  assert.equal(piecePayload.changes["801"].pieces[0].reason, "تلف مثبت");
  assert.equal(piecePayload.reason, "اختبار واجهة تصحيح القطع");
  assert.deepEqual(pageErrors, []);
  console.log("Posted return correction UI smoke test passed (price + piece correction, failure preservation, successful retry).");
} finally {
  await browser?.close();
  server.kill();
}
