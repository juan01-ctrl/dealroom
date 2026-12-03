import { basename, join } from "node:path";
import { expect, test } from "@playwright/test";

test("opens brand chat and resumes streaming after a lost connection", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("http://127.0.0.1:4174/", (route) => route.fulfill({ path: "dist/index.html" }));
  await page.route("**/assets/*", (route) => route.fulfill({
    path: join("dist/assets", basename(new URL(route.request().url()).pathname)),
  }));
  let connections = 0;
  const frames = [
    { id: 2, action_id: "job", type: "reply.delta", data: { message_id: 11, offset: 0, text: "Which deliverables " } },
    { id: 3, action_id: "job", type: "reply.delta", data: { message_id: 11, offset: 1, text: "and dates?" } },
    { id: 4, action_id: "job", type: "reply.done", data: { message_id: 11 } },
  ];
  await page.route("**/api/creators", (route) => route.fulfill({ json: [
    { id: "lucia", name: "Lucía Ferraro" }, { id: "tomas", name: "Tomás Ibarra" },
  ] }));
  await page.route("**/api/conversations", (route) =>
    route.fulfill({ status: 202, json: { conversation_id: "conversation", action_id: "job" } }));
  await page.route("**/api/conversations/conversation", (route) => route.fulfill({ json: {
    id: "conversation", brand_name: "Harbor", creator_id: "lucia", last_event_id: 1,
    pending_action_id: "job", failed_action_id: null, messages: [{ id: 10, role: "brand", text: "Let's work together." }],
  } }));
  await page.route("**/api/conversations/conversation/events?*", async (route) => {
    connections += 1;
    if (connections === 1) await expect(page.getByText("Thinking…")).toBeVisible();
    if (connections > 1) expect(route.request().headers()["last-event-id"]).toBe("2");
    const events = connections === 1 ? frames.slice(0, 1) : frames.slice(1);
    return route.fulfill({
      contentType: "text/event-stream",
      body: "retry: 50\n\n" + events.map(
        (frame) => `id: ${frame.id}\ndata: ${JSON.stringify(frame)}\n\n`,
      ).join(""),
    });
  });
  await page.goto("/");
  await page.getByRole("combobox", { name: "Creator", exact: true }).selectOption("lucia");
  await page.getByLabel("Brand name").fill("Harbor");
  await page.getByLabel("Outreach").fill("Let's work together.");
  await page.getByRole("button", { name: "Start conversation" }).click();
  await expect(page.getByText("Which deliverables and dates?")).toHaveCount(1);
  await expect(page.getByText("Thinking…")).toHaveCount(0);
  expect(connections).toBe(2);
  expect(errors).toEqual([]);
});
