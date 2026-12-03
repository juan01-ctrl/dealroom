import { basename, join } from "node:path";
import { expect, test } from "@playwright/test";

test("the deal sheet reprices the Reel when paid rights arrive over the stream", async ({ page }) => {
  await page.route("http://127.0.0.1:4174/", (route) => route.fulfill({ path: "dist/index.html" }));
  await page.route("**/assets/*", (route) => route.fulfill({
    path: join("dist/assets", basename(new URL(route.request().url()).pathname)),
  }));
  await page.route("**/api/creators", (route) => route.fulfill({ json: [{ id: "lucia", name: "Lucía Ferraro" }] }));
  const firstDeal = {
    status: "quoted", stage: 0, brand: { first_amount: "800.00", latest_amount: "800.00", product_only: false },
    terms: {
      deliverables: [{ code: "instagram_reel", quantity: 1 }], paid_usage_days: 0, exclusivity_days: 0,
      payment_days: 30, publication_date: "2027-02-15", category: "fitness_apparel", content_language: "es",
    },
    quote: { total: "1200.00", paid_usage: "0.00", exclusivity: "0.00", content_subtotal: "1200.00" },
    defaults: [], valid_until: "2027-01-10T00:00:00Z", unresolved: [],
  };
  const revised = {
    ...firstDeal,
    offer_id: "second",
    quote: {
      ...firstDeal.quote, total: "1920.00", paid_usage: "720.00",
      offer_terms: { ...firstDeal.terms, paid_usage_days: 31, usage_territory: "worldwide", usage_channel: "direct" },
    },
    brand: { ...firstDeal.brand, latest_amount: "1500.00" },
    scope_alternative: { total: "1500.00", offer_terms: firstDeal.terms },
  };
  let updated = false;
  let selected = false;
  let stale = false;
  await page.route("**/api/conversations/chat/scope-alternative", async (route) => {
    expect(route.request().postDataJSON()).toEqual({ offer_id: stale ? "refreshed" : "second" });
    await expect(page.getByRole("button", { name: "Request this scope" })).toBeDisabled();
    if (!stale) {
      stale = true;
      return route.fulfill({
        status: 409, json: { error: { message: "This alternative is no longer available." } },
      });
    }
    selected = true;
    return route.fulfill({ status: 202, json: { conversation_id: "chat", action_id: "third" } });
  });
  await page.route("**/api/conversations", (route) => route.fulfill({
    status: 202, json: { conversation_id: "chat", action_id: "first" },
  }));
  await page.route("**/api/conversations/chat/messages", (route) => {
    updated = true;
    return route.fulfill({ status: 202, json: { conversation_id: "chat", action_id: "second" } });
  });
  await page.route("**/api/conversations/chat", (route) => route.fulfill({ json: {
    id: "chat", creator_id: "lucia", brand_name: "Harbor", messages: [], last_event_id: 5,
    pending_action_id: selected || stale ? null : updated ? "second" : null, failed_action_id: null,
    confirmable: selected || stale, deal: selected ? {
      ...firstDeal, offer_id: "third", quote: { ...firstDeal.quote, total: "1500.00" },
    } : stale ? { ...revised, offer_id: "refreshed" } : firstDeal,
  } }));
  await page.route("**/api/conversations/chat/events?*", (route) => {
    const frames = [
      { id: 6, action_id: "second", type: "deal.updated", data: revised },
      { id: 7, action_id: "second", type: "reply.done", data: {} },
    ];
    return route.fulfill({
      contentType: "text/event-stream",
      body: frames.map((frame) => `id: ${frame.id}\ndata: ${JSON.stringify(frame)}\n\n`).join(""),
    });
  });

  await page.goto("/");
  await page.getByRole("combobox", { name: "Creator", exact: true }).selectOption("lucia");
  await page.getByRole("textbox", { name: "Brand name" }).fill("Harbor");
  await page.getByRole("textbox", { name: "Outreach" }).fill("One Reel for USD 800.");
  await page.getByRole("button", { name: "Start conversation" }).click();
  const sheet = page.getByRole("complementary", { name: "Deal sheet" });
  await expect(sheet.getByText("USD 1,200.00", { exact: true }).first()).toBeVisible({ timeout: 3000 });
  await page.getByRole("textbox", { name: "Message" }).fill("Add 31 days of worldwide paid usage.");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(sheet.getByText("USD 1,920.00", { exact: true })).toBeVisible();
  await expect(sheet.getByText("USD 720.00", { exact: true })).toBeVisible();
  await expect(sheet.getByText(/31 days · worldwide · direct/)).toBeVisible();
  await expect(sheet.getByText("USD 1,500.00", { exact: true }).first()).toBeVisible();
  const alternative = sheet.getByRole("region", { name: "Alternative scope" });
  await expect(alternative.getByText("USD 1,500.00", { exact: true })).toBeVisible();
  await expect(alternative.getByText("Organic use only", { exact: true })).toBeVisible();
  await alternative.getByRole("button", { name: "Request this scope" }).click();
  await expect(page.getByRole("alert")).toContainText("This alternative is no longer available.");
  await alternative.getByRole("button", { name: "Request this scope" }).click();
  await expect(sheet.getByText("Organic only", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirm terms" })).toBeVisible();
  expect(selected).toBe(true);
});
