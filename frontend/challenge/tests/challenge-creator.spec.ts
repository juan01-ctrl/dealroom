import { basename, join } from "node:path";
import { expect, test } from "@playwright/test";
import type { Settings } from "../src/api";

test("creator saves a versioned rate and compares closed outcomes", async ({ page }) => {
  await page.route("http://127.0.0.1:4174/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/") return route.fulfill({ path: "dist/index.html" });
    if (path.startsWith("/assets/")) return route.fulfill({ path: join("dist/assets", basename(path)) });
    return route.fallback();
  });
  await page.route("**/api/creators", (route) => route.fulfill({ json: [{ id: "lucia", name: "Lucía Ferraro" }] }));
  await page.route("**/api/creators/lucia/{approvals,inbox}*", (route) => route.fulfill({ json: [] }));
  const settings: Settings = {
    rates: { instagram_reel: ["1200.00", "1000.00"] },
    paid_usage: { percentage: 40, maximum_days: 90 },
    exclusivity: { percentage: 15, maximum_days: 120 },
    bundle: null, maximum_net_days: 30, content_languages: ["es"], minimum_lead_days: 0,
    blocked_categories: [], needs_approval: [], voice: { tone: "warm", length: "standard", emoji: false, note: "" },
  };
  await page.route("**/api/creators/lucia/settings", (route) => {
    const request = route.request();
    expect(request.headers()["x-dealroom-actor"]).toBe("lucia");
    const updating = request.method() === "PUT";
    if (updating) {
      expect(request.postDataJSON()).toMatchObject({
        version: 1, settings: { rates: { instagram_reel: ["1500", "1000.00"] }, voice: { tone: "direct" } },
      });
    }
    return route.fulfill({ json: {
      settings: updating ? request.postDataJSON().settings : settings, version: updating ? 2 : 1,
      creator_id: "lucia", blocked_category_options: ["betting"], approval_options: ["english_content"],
    } });
  });
  let outcomesRequests = 0;
  let allowOutcomeFailure: () => void = () => {};
  const firstOutcome = new Promise<void>((resolve) => { allowOutcomeFailure = resolve; });
  await page.route("**/api/creators/lucia/outcomes", async (route) => {
    outcomesRequests += 1;
    if (outcomesRequests === 1) {
      await firstOutcome;
      return route.fulfill({ status: 503 });
    }
    if (outcomesRequests === 2) return route.fulfill({ json: {
      deals: [], summary: { contracted_cash: "0.00", weighted_ratio: null, comparable_count: 0, excluded_count: 0 },
    } });
    return route.fulfill({ json: {
      deals: [{
        id: "a", brand_name: "Trail Supply", conversation_id: "chat", amount: "1920.00",
        comparison: { status: "changed_scope", first_amount: "800.00", current_amount: "1920.00",
          delta: "1120.00", ratio: "2.40", changes: [{ field: "paid_usage_days", before: 0, after: 31 }], unknown_fields: [] },
      }],
      summary: { contracted_cash: "1920.00", weighted_ratio: null, comparable_count: 0, excluded_count: 1 },
    } });
  });
  await page.route("**/api/creators/lucia/activity", (route) => route.fulfill({ json: [
    { id: 1, brand_name: "Trail Supply", conversation_id: "chat", type: "closed", created_at: "2026-12-01T10:00:00Z" },
  ] }));
  await page.goto("/");
  await page.getByLabel("View as").selectOption("lucia");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByLabel("Instagram Reel list price").fill("1500");
  await page.getByLabel("Tone").selectOption("direct");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Settings saved.")).toBeVisible();
  await page.getByRole("button", { name: "Outcomes" }).click();
  await expect(page.getByRole("status")).toHaveText("Loading outcomes…");
  allowOutcomeFailure();
  await expect(page.getByRole("alert")).toContainText("503");
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByText("No closed agreements yet.")).toBeVisible();
  await page.getByRole("button", { name: "Activity" }).click();
  await expect(page.getByRole("button", { name: "Trail Supply" })).toBeVisible();
  await page.getByRole("button", { name: "Outcomes" }).click();
  await expect(page.getByText("1 excluded")).toBeVisible();
  await page.getByText("Compare scope and price").click();
  await expect(page.getByText("Organic only → 31 days")).toBeVisible();
  await expect(page.getByText("2.40× cash")).toBeVisible();
});
