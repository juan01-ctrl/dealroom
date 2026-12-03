import { basename, join } from "node:path";
import { expect, test } from "@playwright/test";

test("brand confirms the exact displayed offer and opens a linked amendment", async ({ page }) => {
  await page.route("http://127.0.0.1:4174/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/") return route.fulfill({ path: "dist/index.html" });
    if (path.startsWith("/assets/")) return route.fulfill({ path: join("dist/assets", basename(path)) });
    return route.fallback();
  });
  const terms = {
    deliverables: [{ code: "instagram_reel", quantity: 1 }], publication_date: "2027-02-15",
    category: "fitness_apparel", content_language: "es", paid_usage_days: 0, exclusivity_days: 0, payment_days: 30,
  };
  const deal = {
    status: "quoted", revision_id: "offer-id", offer_id: "offer-id", terms, defaults: [],
    quote: { total: "1200.00", content_subtotal: "1200.00", paid_usage: "0.00", exclusivity: "0.00" },
    brand: { first_amount: "800.00", latest_amount: "800.00", product_only: false },
  };
  const agreement = {
    id: "signed-id", conversation_id: "chat", lineage_id: "chat", parent_agreement_id: null,
    terms, amount: "1200.00", currency: "USD", created_at: "2026-12-02T10:00:00Z",
  };
  let closed = false;
  let amended = false;
  await page.route("**/api/creators", (route) => route.fulfill({ json: [{ id: "lucia", name: "Lucía Ferraro" }] }));
  await page.route("**/api/conversations/chat", (route) => route.fulfill({ json: {
    id: "chat", creator_id: "lucia", brand_name: "Harbor", deal, last_event_id: 3,
    pending_action_id: null, failed_action_id: null, messages: closed ? [
      { id: 1, role: "brand", kind: "activity", text: "Brand confirmed the offer." },
      { id: 2, role: "agent", kind: "activity", text: "Agreement recorded." },
    ] : [], confirmable: !closed, firm_offer_available: !closed,
    agreement: closed ? agreement : null, current_agreement_id: closed ? agreement.id : null,
  } }));
  await page.route("**/api/conversations/chat/confirm", (route) => {
    expect(route.request().headers()["x-dealroom-actor"]).toBe("brand");
    expect(route.request().postDataJSON()).toEqual({ offer_id: "offer-id" });
    closed = true;
    return route.fulfill({ status: 202, json: { conversation_id: "chat", action_id: "confirmed" } });
  });
  await page.route("**/api/conversations/chat/messages", (route) => {
    expect(route.request().postDataJSON()).toEqual({ message: "Add 31 days of worldwide paid usage." });
    amended = true;
    return route.fulfill({ status: 202, json: { conversation_id: "amendment", action_id: "revision" } });
  });
  await page.route("**/api/conversations/amendment", (route) => route.fulfill({ json: {
    id: "amendment", creator_id: "lucia", brand_name: "Harbor", last_event_id: 3, deal,
    pending_action_id: null, failed_action_id: null, messages: [], parent_agreement: agreement,
  } }));
  await page.goto("/?conversation=chat");
  await expect(page.getByRole("button", { name: "Send firm offer" })).toBeVisible({ timeout: 2500 });
  await page.getByRole("button", { name: "Confirm terms" }).click();
  const summary = page.getByRole("complementary", { name: "Agreement summary" });
  await expect(summary.getByText("USD 1,200.00")).toBeVisible();
  await expect(summary.getByText("2027-02-15")).toBeVisible();
  const conversation = page.getByRole("list", { name: "Conversation" });
  await expect(conversation.locator("li.activity")).toHaveText([
    "Brand confirmed the offer.", "Agreement recorded.",
  ]);
  await expect(page.getByRole("button", { name: "Confirm terms" })).toHaveCount(0);
  await page.getByRole("textbox", { name: "Proposed change" }).fill("Add 31 days of worldwide paid usage.");
  await page.getByRole("button", { name: "Request amendment" }).click();
  await expect(page.getByRole("button", { name: "Open original agreement" })).toBeVisible();
  expect(amended).toBe(true);
});
