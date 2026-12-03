import { basename, join } from "node:path";
import { expect, test } from "@playwright/test";

test("creator reviews exact terms and sends private guidance", async ({ page }) => {
  await page.route("http://127.0.0.1:4174/", (route) => route.fulfill({ path: "dist/index.html" }));
  await page.route("**/assets/*", (route) => route.fulfill({
    path: join("dist/assets", basename(new URL(route.request().url()).pathname)),
  }));
  await page.route("**/api/creators", (route) => route.fulfill({
    json: [{ id: "tomas", name: "Tomás Ibarra" }],
  }));
  await page.route("**/api/creators/tomas/inbox?*", (route) => route.fulfill({ json: [] }));
  let submitted = false;
  const proposal = {
    id: "draft", revision: 8, brand_name: "Clear Audio", conversation_id: "chat",
    source: "One dedicated YouTube video for our headphones.",
    reasons: ["dedicated_video"], action: "offer", expires_at: "2027-02-05T00:00:00Z",
    guidance_prompt: null,
    candidate: {
      publication_date: "2027-02-12", content_language: "es", category: "consumer_electronics",
      product: "headphones", amount: "9000.00", payment_days: 30, organic_only: true, no_exclusivity: true,
    },
  };
  await page.route("**/api/creators/tomas/approvals", (route) =>
    route.fulfill({ json: submitted ? [] : [proposal] }));
  await page.route("**/api/creators/tomas/approvals/draft/decision", (route) => {
    expect(route.request().headers()["x-dealroom-actor"]).toBe("tomas");
    expect(route.request().postDataJSON()).toEqual({
      action: "instruct", revision: 8, instruction: "Offer USD 8500",
    });
    submitted = true;
    return route.fulfill({ status: 202, json: { conversation_id: "chat", action_id: "job" } });
  });
  await page.goto("/");
  await page.getByRole("combobox", { name: "View as" }).selectOption("tomas");
  await expect(page.getByText("One dedicated YouTube video for our headphones.")).toBeVisible({ timeout: 2500 });
  await expect(page.getByText("USD 9,000.00")).toBeVisible();
  await expect(page.getByText("Dedicated video requires creator approval.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve offer" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Reject offer" })).toBeVisible();
  await page.getByRole("textbox", { name: "Guidance" }).fill("Offer USD 8500");
  await page.getByRole("button", { name: "Send guidance" }).click();
  await expect(page.getByText("Decision sent.")).toBeVisible();
  await expect(page.getByText("No decisions need your review.")).toBeVisible();
});

test("the brand sees when a pending decision expires and can request a fresh offer", async ({ page }) => {
  const now = new Date("2027-01-10T10:00:00Z");
  await page.clock.install({ time: now });
  await page.route("http://127.0.0.1:4174/?conversation=chat", (route) =>
    route.fulfill({ path: "dist/index.html" }));
  await page.route("**/assets/*", (route) => route.fulfill({
    path: join("dist/assets", basename(new URL(route.request().url()).pathname)),
  }));
  await page.route("**/api/creators", (route) =>
    route.fulfill({ json: [{ id: "lucia", name: "Lucía Ferraro" }] }));
  await page.route("**/api/conversations/chat", (route) => route.fulfill({ json: {
    id: "chat", creator_id: "lucia", brand_name: "Harbor", messages: [], last_event_id: 5,
    pending_action_id: null, failed_action_id: null, waiting_for_creator: true,
    approval_expires_at: new Date(now.getTime() + 60_000).toISOString(), firm_offer_available: true,
  } }));
  await page.route("**/api/conversations/chat/events?*", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: ": heartbeat\n\n" }));
  await page.goto("/?conversation=chat");
  await expect(page.getByText("Waiting for creator review.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send firm offer" })).toBeVisible();
  await page.clock.fastForward(61_000);
  await expect(page.getByText("Creator review expired. Send a message to request a fresh offer.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send firm offer" })).toHaveCount(0);
  await page.getByRole("textbox", { name: "Message" }).fill("Could we review the offer again?");
  await expect(page.getByRole("button", { name: "Send message" })).toBeEnabled();
});
