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
  await returnType.selectOption("purchase");
  assert.equal(await returnType.inputValue(), "purchase");
  await returnType.selectOption("sales");
  await source.selectOption("external");
  assert.equal(await source.inputValue(), "external");
  await source.selectOption("invoice");

  // The CI database is seeded with one disposable posted invoice. Create the
  // return through the actual Arabic UI, then verify it through the read API.
  const warehouse = page.getByLabel("المخزن");
  await warehouse.selectOption({ label: "CI Return Warehouse · CI-RET-WH" });
  const invoiceSelect = page.locator("label").filter({
    hasText: "اختيار فاتورة سابقة من النظام",
  }).locator("select");
  const invoiceOption = invoiceSelect.locator("option").filter({ hasText: "CI-RET-SI" }).first();
  // <option> elements are intentionally hidden; wait for DOM attachment, not visibility.
  await invoiceOption.waitFor({ state: "attached" });
  await invoiceSelect.selectOption(await invoiceOption.getAttribute("value"));
  const itemRow = page.getByRole("row").filter({ hasText: "CI Return Item" });
  await itemRow.getByRole("spinbutton").fill("1");
  const createResponsePromise = page.waitForResponse(response =>
    response.url().endsWith("/api/returns/") &&
    response.request().method() === "POST"
  );
  await page.getByRole("button", { name: "حفظ واستلام الطلب", exact: true }).click();
  const createResponse = await createResponsePromise;
  assert.equal(createResponse.status(), 201, await createResponse.text());
  const created = await createResponse.json();
  assert.ok(created.id);
  assert.equal(created.status, "received");
  assert.equal(created.lines?.length, 1);
  assert.equal(created.lines[0].requested_quantity, "1.000");
  assert.equal(created.lines[0].pieces?.length, 1);

  const detailResponse = await page.request.get(base + `/api/returns/${created.id}/`);
  assert.equal(detailResponse.status(), 200);
  const detail = await detailResponse.json();
  assert.equal(detail.id, created.id);
  assert.equal(detail.status, "received");
  assert.equal(detail.lines?.[0]?.requested_quantity, "1.000");
  assert.equal(detail.lines?.[0]?.pieces?.length, 1);
  const listAfterCreate = await (await page.request.get(base + "/api/returns/")).json();
  assert.ok(listAfterCreate.some(row => row.id === created.id && row.status === "received"));
  // Open the persisted return in the real UI and inspect its disposable piece.
  await page.getByRole("button", { name: "طلبات المرتجعات", exact: true }).click();
  async function openPersistedReturn() {
    const heading = page.getByRole("heading", { name: `المرتجع ${created.return_no}` });
    for (let attempt = 0; attempt < 3; attempt++) {
      if (await heading.isVisible()) return;
      const button = page.getByRole("row").filter({ hasText: created.return_no }).getByRole("button", { name: "فتح", exact: true });
      try { await button.click({ timeout: 5000 }); await heading.waitFor({ timeout: 5000 }); return; }
      catch (error) { if (attempt === 2) throw error; }
    }
  }
  const returnRow = page.getByRole("row").filter({ hasText: created.return_no });
  await openPersistedReturn();
  const pieceSection = page.locator("div").filter({ has: page.getByRole("heading", { name: "تفاصيل قطع CI Return Item" }) }).last();
  await pieceSection.getByRole("combobox").filter({ has: page.getByRole("option", { name: "مقبول", exact: true }) }).selectOption("accepted");
  const inspectResponsePromise = page.waitForResponse(response =>
    response.url().includes(`/api/returns/${created.id}/inspect/`) &&
    response.request().method() === "POST"
  );
  await page.getByRole("button", { name: "حفظ فحص القطعة", exact: true }).click();
  const inspectResponse = await inspectResponsePromise;
  assert.ok(inspectResponse.ok(), await inspectResponse.text());
  const inspectedResponse = await page.request.get(base + `/api/returns/${created.id}/`);
  assert.equal(inspectedResponse.status(), 200);
  const inspected = await inspectedResponse.json();
  assert.equal(inspected.lines[0].pieces[0].inspection_status, "accepted");
  assert.deepEqual(errors, []);
  async function transition(buttonName, endpoint, expectedStatus) {
    const pending = page.waitForResponse(response =>
      response.url().includes(`/api/returns/${created.id}/${endpoint}/`) &&
      response.request().method() === "POST"
    );
    await page.getByRole("button", { name: buttonName, exact: true }).click();
    const response = await pending;
    assert.ok(response.ok(), await response.text());
    const persisted = await page.request.get(base + `/api/returns/${created.id}/`);
    assert.equal(persisted.status(), 200);
    const result = await persisted.json();
    assert.equal(result.status, expectedStatus);
    return result;
  }
  // Configure a zero-consumption policy only for the disposable CI item.
  const line = inspected.lines[0];
  const invoiceDate = line.original_invoice_date;
  assert.ok(invoiceDate, "Seed invoice date is required");
  const policyUrl = base + "/api/consumption-policies/";
  const policiesResponse = await page.request.get(policyUrl);
  assert.equal(policiesResponse.status(), 200);
  const policies = await policiesResponse.json();
  const existingPolicy = policies.find(policy =>
    policy.item_id === line.item_id &&
    policy.effective_from <= invoiceDate &&
    (!policy.effective_to || policy.effective_to >= invoiceDate)
  );
  if (!existingPolicy) {
    const itemsResponse = await page.request.get(base + "/api/master-data/items/");
    assert.equal(itemsResponse.status(), 200);
    const items = await itemsResponse.json();
    const item = items.find(row => row.id === line.item_id);
    assert.ok(item, "Seed item must exist");
    const months = Math.min(item.warranty_months || 12, 12);
    const csrf = (await page.context().cookies()).find(cookie => cookie.name === "csrftoken")?.value;
    assert.ok(csrf, "Authenticated session must have a CSRF cookie");
    const policyResponse = await page.request.post(policyUrl, { headers: {
      "X-CSRFToken": csrf,
      "Referer": base + "/",
    }, data: {
      item_id: line.item_id,
      effective_from: invoiceDate,
      tiers: Array.from({ length: months }, (_, index) => ({
        month_number: index + 1, value_type: "percent", value: 0,
      })),
    }});
    assert.equal(policyResponse.status(), 201, await policyResponse.text());
  }
  await transition("احتساب الاستهلاك والمستحقات", "calculate", "calculated");
  await transition("اعتماد المرتجع", "approve", "approved");
  const postingRequest = page.waitForRequest(request =>
    request.url().includes(`/api/returns/${created.id}/post/`) && request.method() === "POST"
  );
  const posted = await transition("ترحيل المرتجع", "post", "posted");
  const postingData = (await postingRequest).postDataJSON();
  assert.ok(postingData.idempotency_key, "Posting must supply an idempotency key");
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === "csrftoken")?.value;
  assert.ok(csrf);
  const retry = await page.request.post(base + `/api/returns/${created.id}/post/`, {
    headers: { "X-CSRFToken": csrf, "Referer": base + "/" }, data: postingData,
  });
  assert.equal(retry.status(), 200, await retry.text());
  assert.equal((await retry.json()).status, "posted");
  const conflictingRetry = await page.request.post(base + `/api/returns/${created.id}/post/`, {
    headers: { "X-CSRFToken": csrf, "Referer": base + "/" },
    data: { idempotency_key: postingData.idempotency_key + "-different" },
  });
  assert.equal(conflictingRetry.status(), 400, await conflictingRetry.text());
  assert.equal(posted.lines[0].pieces[0].inspection_status, "accepted");
  // Verify the posted sales return generated exactly one inbound stock ledger row.
  const stockResponse = await page.request.get(base + `/api/stock/movements/?warehouse_id=${posted.warehouse_id}&item_id=${line.item_id}`);
  assert.equal(stockResponse.status(), 200);
  const stockRows = await stockResponse.json();
  const returnMovements = stockRows.filter(row =>
    row.reference_no === created.return_no && row.movement_type === "sales_return"
  );
  const creditResponse = await page.request.get(base + `/api/customers/${posted.customer_id}/credit/`);
  assert.equal(creditResponse.status(), 200, await creditResponse.text());
  const credit = await creditResponse.json();
  const returnCredits = credit.transactions.filter(row => row.return_no === created.return_no && row.transaction_type === "return_credit");
  const customerDue = posted.lines.reduce((total, postedLine) => {
    assert.ok(postedLine.calculation, "Every posted line must have a persisted calculation");
    const due = Number(postedLine.calculation.customer_due);
    assert.ok(Number.isFinite(due) && due >= 0, "Customer due must be a valid nonnegative amount");
    return total + due;
  }, 0);
  assert.equal(returnCredits.length, customerDue > 0 ? 1 : 0,
    JSON.stringify({ customerDue, returnCredits }));
  if (returnCredits.length) {
    assert.ok(Math.abs(Number(returnCredits[0].amount) - customerDue) < 0.005,
      "Customer credit must equal the sum of posted line calculations");
    assert.equal(returnCredits[0].direction, 1);
  }
  assert.equal(returnMovements.length, 1, JSON.stringify({ expectedReturnNo: created.return_no, postedReturnNo: posted.return_no, warehouseId: posted.warehouse_id, itemId: line.item_id, stockRows }));
  assert.equal(Number(returnMovements[0].quantity), 1);
  assert.equal(Number(returnMovements[0].direction), 1);
  assert.ok(Number(returnMovements[0].unit_cost) > 0, "Posted return must retain historical stock cost");
  assert.equal(Number(returnMovements[0].movement_value), Number(returnMovements[0].unit_cost));
  await page.reload();
  // Reload resets the collapsible navigation; wait for session hydration and
  // explicitly expand the returns group before opening its list.
  const returnsMenu = page.getByRole("button", { name: /إدارة المرتجعات/ });
  await returnsMenu.waitFor({ state: "visible", timeout: 30000 });
  const returnList = page.getByRole("button", { name: "طلبات المرتجعات", exact: true });
  if (!(await returnList.isVisible())) await returnsMenu.click();
  await returnList.click();
  await openPersistedReturn();
  const persistedAfterReload = await page.request.get(base + `/api/returns/${created.id}/`);
  assert.equal((await persistedAfterReload.json()).status, "posted");


  // Compare detailed reports against the same posted line and customer credit.
  async function assertCorrectionReports(accepted, rejected, due, rejectionReason = "") {
    const date = posted.request_date;
    assert.ok(date, "Posted return must expose its request date");
    const query = new URLSearchParams({date_from: date, date_to: date});
    for (const mode of ["inspection", "consumption", "settlement"]) {
      const response = await page.request.get(base + "/api/reports/returns/detailed/?" + query + "&mode=" + mode);
      assert.equal(response.status(), 200, await response.text());
      const report = await response.json();
      assert.equal(report.truncated, false, "CI report must not be truncated");
      const matches = report.rows.filter(row => row[0] === created.return_no);
      assert.equal(matches.length, 1, mode + " must contain exactly one row for the return");
      const row = matches[0];
      const cell = name => row[report.columns.indexOf(name)];
      assert.ok(report.columns.includes("صافي المستحق") || mode === "settlement");
      if (mode === "inspection") {
        assert.equal(Number(cell("المقبول")), accepted);
        assert.equal(Number(cell("المرفوض")), rejected);
        assert.equal(cell("سبب الرفض"), rejectionReason);
      } else if (mode === "consumption") {
        assert.equal(Number(cell("الكمية المقبولة")), accepted);
      }
      const dueColumn = mode === "settlement" ? "الاستحقاق" : "صافي المستحق";
      assert.ok(report.columns.includes(dueColumn));
      assert.ok(Math.abs(Number(cell(dueColumn)) - due) < 0.005, mode + " due must match posted calculation");
    }
  }
  await assertCorrectionReports(1, 0, customerDue);

  // Reprice the already-posted disposable line without changing accepted stock.
  // The correction must persist, post exactly one credit delta, and be retry-safe.
  const correctedPrice = Number(posted.lines[0].original_unit_price) + 5;
  const correctionData = {
    changes: { [String(line.id)]: { original_unit_price: correctedPrice.toFixed(2) } },
    reason: "CI posted return price correction",
    request_key: "ci-return-price-correction",
  };
  const correctionUrl = base + `/api/returns/${created.id}/correct/`;
  const postCorrection = data => page.request.post(correctionUrl, {
    headers: { "X-CSRFToken": csrf, "Referer": base + "/" }, data,
  });
  const correction = await postCorrection(correctionData);
  assert.equal(correction.status(), 200, await correction.text());
  assert.equal((await correction.json()).status, "posted");
  const correctedDetail = await page.request.get(base + `/api/returns/${created.id}/`);
  assert.equal(correctedDetail.status(), 200);
  const corrected = await correctedDetail.json();
  assert.equal(corrected.status, "posted");
  assert.equal(Number(corrected.lines[0].original_unit_price), correctedPrice);
  assert.equal(Number(corrected.lines[0].calculation.customer_due), customerDue + 5);

  await assertCorrectionReports(1, 0, customerDue + 5);
  const stockAfterCorrection = await page.request.get(base + `/api/stock/movements/?warehouse_id=${posted.warehouse_id}&item_id=${line.item_id}`);
  assert.equal(stockAfterCorrection.status(), 200);
  const correctedStockRows = (await stockAfterCorrection.json()).filter(row => row.reference_no === created.return_no);
  assert.deepEqual(correctedStockRows, stockRows.filter(row => row.reference_no === created.return_no),
    "Price-only correction must not change stock history");
  const creditAfterCorrection = await page.request.get(base + `/api/customers/${posted.customer_id}/credit/`);
  assert.equal(creditAfterCorrection.status(), 200);
  const correctedCredit = await creditAfterCorrection.json();
  const correctedTransactions = correctedCredit.transactions.filter(row => row.return_no === created.return_no);
  const sumCredit = rows => rows.reduce((sum, row) => sum + Number(row.signed_amount), 0);
  assert.ok(Math.abs(sumCredit(correctedTransactions) - customerDue - 5) < 0.005,
    "Correction must add exactly the price delta to customer credit");
  assert.equal(correctedTransactions.length, returnCredits.length + 1);
  const correctionRetry = await postCorrection(correctionData);
  assert.equal(correctionRetry.status(), 200, await correctionRetry.text());
  const correctionConflict = await postCorrection({
    ...correctionData,
    changes: { [String(line.id)]: { original_unit_price: (correctedPrice + 1).toFixed(2) } },
  });
  assert.equal(correctionConflict.status(), 400, await correctionConflict.text());
  const creditAfterRetry = await page.request.get(base + `/api/customers/${posted.customer_id}/credit/`);
  assert.equal(creditAfterRetry.status(), 200);
  assert.deepEqual((await creditAfterRetry.json()).transactions, correctedCredit.transactions,
    "Correction retries must not duplicate or alter customer ledger rows");

  await assertCorrectionReports(1, 0, customerDue + 5);

  // Invalid corrections must be rejected atomically before any stock or ledger write.
  for (const [requestKey, changes] of [
    ["ci-invalid-negative-price", { original_unit_price: "-1.00" }],
    ["ci-invalid-quantity-total", { accepted_quantity: "0.000", rejected_quantity: "0.000" }],
    ["ci-invalid-precision", { original_unit_price: "1.001" }],
  ]) {
    const invalid = await postCorrection({
      changes: { [String(line.id)]: changes },
      reason: "CI invalid correction",
      request_key: requestKey,
    });
    assert.equal(invalid.status(), 400, await invalid.text());
  }
  const afterInvalidDetail = await page.request.get(base + `/api/returns/${created.id}/`);
  assert.equal(afterInvalidDetail.status(), 200);
  const unchanged = await afterInvalidDetail.json();
  assert.equal(Number(unchanged.lines[0].original_unit_price), correctedPrice);
  assert.equal(Number(unchanged.lines[0].calculation.customer_due), customerDue + 5);
  const afterInvalidStock = await page.request.get(base + `/api/stock/movements/?warehouse_id=${posted.warehouse_id}&item_id=${line.item_id}`);
  assert.equal(afterInvalidStock.status(), 200);
  assert.deepEqual((await afterInvalidStock.json()).filter(row => row.reference_no === created.return_no), correctedStockRows);
  const afterInvalidCredit = await page.request.get(base + `/api/customers/${posted.customer_id}/credit/`);
  assert.equal(afterInvalidCredit.status(), 200);
  assert.deepEqual((await afterInvalidCredit.json()).transactions, correctedCredit.transactions);

  await assertCorrectionReports(1, 0, customerDue + 5);

  // Change price and reclassify the only accepted piece in one atomic correction.
  // This must reverse exactly one stock unit and the full prior customer credit.
  const quantityData = {
    changes: { [String(line.id)]: {
      accepted_quantity: "0.000",
      rejected_quantity: "1.000",
      rejection_reason: "CI posted quantity correction",
      original_unit_price: (correctedPrice + 7).toFixed(2),
      pieces: [{ id: corrected.lines[0].pieces[0].id, status: "rejected",
        reason: "CI posted quantity correction" }],
    } },
    reason: "CI posted quantity correction",
    request_key: "ci-return-quantity-correction",
  };
  const quantityCorrection = await postCorrection(quantityData);
  assert.equal(quantityCorrection.status(), 200, await quantityCorrection.text());
  const quantityDetail = await page.request.get(base + `/api/returns/${created.id}/`);
  assert.equal(quantityDetail.status(), 200);
  const quantityCorrected = await quantityDetail.json();
  assert.equal(Number(quantityCorrected.lines[0].accepted_quantity), 0);
  assert.equal(Number(quantityCorrected.lines[0].rejected_quantity), 1);
  assert.equal(Number(quantityCorrected.lines[0].original_unit_price), correctedPrice + 7);
  assert.equal(quantityCorrected.lines[0].pieces[0].inspection_status, "rejected");
  assert.equal(Number(quantityCorrected.lines[0].calculation.customer_due), 0);
  await assertCorrectionReports(0, 1, 0, "CI posted quantity correction");
  const quantityStockResponse = await page.request.get(base + `/api/stock/movements/?warehouse_id=${posted.warehouse_id}&item_id=${line.item_id}`);
  assert.equal(quantityStockResponse.status(), 200);
  const quantityStock = (await quantityStockResponse.json()).filter(row => row.reference_no === created.return_no);
  const stockAdjustments = quantityStock.filter(row => row.movement_type === "adjustment");
  assert.equal(quantityStock.length, correctedStockRows.length + 1);
  assert.equal(stockAdjustments.length, 1);
  assert.equal(Number(stockAdjustments[0].direction), -1);
  assert.equal(Number(stockAdjustments[0].quantity), 1);
  const quantityCreditResponse = await page.request.get(base + `/api/customers/${posted.customer_id}/credit/`);
  assert.equal(quantityCreditResponse.status(), 200);
  const quantityCredit = await quantityCreditResponse.json();
  const quantityTransactions = quantityCredit.transactions.filter(row => row.return_no === created.return_no);
  assert.equal(quantityTransactions.length, correctedTransactions.length + 1);
  assert.ok(Math.abs(sumCredit(quantityTransactions)) < 0.005,
    "Removing the accepted piece must reverse the full prior credit even when price changes");
  const quantityRetry = await postCorrection(quantityData);
  assert.equal(quantityRetry.status(), 200, await quantityRetry.text());
  const retryStock = await page.request.get(base + `/api/stock/movements/?warehouse_id=${posted.warehouse_id}&item_id=${line.item_id}`);
  assert.equal(retryStock.status(), 200);
  assert.deepEqual((await retryStock.json()).filter(row => row.reference_no === created.return_no), quantityStock,
    "Quantity correction retry must not duplicate stock movements");
  const retryCredit = await page.request.get(base + `/api/customers/${posted.customer_id}/credit/`);
  assert.equal(retryCredit.status(), 200);
  assert.deepEqual((await retryCredit.json()).transactions, quantityCredit.transactions,
    "Quantity correction retry must not duplicate customer credit");
  await assertCorrectionReports(0, 1, 0, "CI posted quantity correction");
  assert.deepEqual(errors, []);
  console.log(`Real browser return creation, inspection, calculation, approval and posting passed (return id ${created.id}).`);
} finally {
  await browser.close();
}
