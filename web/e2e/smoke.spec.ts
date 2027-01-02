import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

async function registerAndLogin(request: APIRequestContext): Promise<string> {
  const suffix = Date.now();
  const email = `e2e-${suffix}@example.com`;
  const registered = await request.post("/auth/register", {
    data: { username: `e2e-${suffix}`, email, password: "secret123" },
  });
  expect(registered.ok()).toBeTruthy();
  const login = await request.post("/auth/login", {
    form: { username: email, password: "secret123" },
  });
  expect(login.ok()).toBeTruthy();
  return (await login.json()).access_token as string;
}

async function enableProBeforeLoad(target: {
  addInitScript: (fn: () => void) => Promise<unknown>;
}): Promise<void> {
  await target.addInitScript(() => window.localStorage.setItem("alphaloop-app-mode-v1", "pro"));
}

function mainNav(page: Page) {
  return page.getByRole("navigation", { name: "主导航" });
}

test("login, combat terminal, settings and member creation/removal", async ({ page, request }) => {
  const token = await registerAndLogin(request);
  const memberName = `e2e-member-${Date.now()}`;
  await enableProBeforeLoad(page);
  await page.goto(`/?e2e_token=${token}`);
  await expect(mainNav(page).getByRole("link", { name: "盘面与机会" })).toBeVisible({ timeout: 20_000 });

  await mainNav(page).getByRole("link", { name: "连接与设置" }).click();
  await page.getByRole("tab", { name: /工作站偏好/ }).click();
  await page.getByRole("button", { name: "显示平台 SaaS 管理" }).click();
  await expect(page.getByText("租户", { exact: true })).toBeVisible();

  await page.getByText("成员", { exact: true }).click();
  await page.getByPlaceholder("用户名", { exact: true }).fill(memberName);
  await page.getByPlaceholder("邮箱", { exact: true }).fill(`${memberName}@example.com`);
  await page.getByPlaceholder("初始密码", { exact: true }).fill("secret123");
  await page.getByRole("button", { name: "添加成员" }).click();
  await expect(page.getByText(memberName, { exact: true })).toBeVisible();

  await page.locator(`button[aria-label="移除 ${memberName}"]`).click();
  await expect(page.getByText(memberName, { exact: true })).toHaveCount(0);

  await page.getByText("审计日志", { exact: true }).click();
  await expect(page.getByText("添加成员", { exact: true }).last()).toBeVisible();
  await expect(page.getByText("移除成员", { exact: true }).last()).toBeVisible();
  await expect(page.getByText("导出 CSV", { exact: true })).toBeVisible();
  await expect(page.getByText("归档", { exact: true })).toBeVisible();
});

test("create strategy and submit backtest", async ({ page, request }) => {
  const token = await registerAndLogin(request);
  await page.goto(`/?e2e_token=${token}`);
  await page.getByRole("link", { name: /策略工坊/ }).click();
  await page.getByRole("button", { name: "新建策略" }).first().click();
  await page.getByPlaceholder("策略名称").fill("E2E Strategy");
  await page.getByRole("button", { name: "创建", exact: true }).click();
  await expect(page.getByText("E2E Strategy", { exact: true })).toBeVisible();
  await page.getByText("E2E Strategy", { exact: true }).click();
  await page.getByRole("radio", { name: "回测" }).click();
  await page.getByRole("button", { name: "启动回测" }).click();
  await expect(page.getByText("回测已提交", { exact: false }).first()).toBeVisible();
});

test("accept invite and login as the new user", async ({ browser, request }) => {
  const token = await registerAndLogin(request);
  const suffix = Date.now();
  const invite = await request.post("/auth/invites", {
    headers: { Authorization: `Bearer ${token}` },
    data: { email: `invite-${suffix}@example.com`, role: "viewer" },
  });
  expect(invite.ok()).toBeTruthy();
  const inviteToken = (await invite.json()).token as string;

  const context = await browser.newContext();
  await enableProBeforeLoad(context);
  const page = await context.newPage();
  await page.goto(`/?invite_token=${inviteToken}`);
  await page.locator("#invite-username").fill(`invitee-${suffix}`);
  await page.locator("#invite-password").fill("secret123");
  await page.getByRole("button", { name: /接受邀请|完成注册/ }).click();
  // InviteAcceptPage auto-logs in immediately and enters the workspace
  await expect(mainNav(page).getByRole("link", { name: "盘面与机会" })).toBeVisible({ timeout: 20_000 });
  await context.close();
});

test("whole-market radar, 24/7 scanner bootstrap, and journal & expectancy workbench", async ({ page, request }) => {
  const token = await registerAndLogin(request);
  await enableProBeforeLoad(page);
  await page.goto(`/?e2e_token=${token}`);
  const nav = mainNav(page);
  await expect(nav.getByRole("link", { name: "盘面与机会" })).toBeVisible({ timeout: 20_000 });

  await nav.getByRole("link", { name: "盘面与机会" }).click();
  await page.getByRole("button", { name: "激活 24/7 自动巡检" }).click();
  await expect(page.getByText("24/7 自动巡检已激活", { exact: false }).first()).toBeVisible({ timeout: 15_000 });

  await nav.getByRole("link", { name: "全景雷达" }).click();
  await expect(page.getByRole("heading", { name: "全景反操纵雷达控制室" })).toBeVisible({ timeout: 15_000 });

  await nav.getByRole("link", { name: "交易与风控" }).click();
  await expect(page.getByRole("heading", { name: "交易中心" })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("tab", { name: /绩效与复盘/ }).click();
  await expect(page.getByText("信号源期望值榜", { exact: false }).first()).toBeVisible({ timeout: 15_000 });
});

test("market side panel shows venue rows or says the source is unavailable", async ({ page, request }) => {
  const token = await registerAndLogin(request);
  await enableProBeforeLoad(page);
  await page.goto(`/?e2e_token=${token}`);
  const nav = mainNav(page);
  await expect(nav.getByRole("link", { name: "盘面与机会" })).toBeVisible({ timeout: 20_000 });
  await nav.getByRole("link", { name: "交易与风控" }).click();
  // The /trade workbench is lazy-loaded, so a cold dev server spends ~10s transforming its
  // graph before the heading exists at all.
  await expect(page.getByRole("heading", { name: "交易中心" })).toBeVisible({ timeout: 30_000 });

  const sidePanel = page
    .getByRole("tablist")
    .filter({ has: page.getByRole("tab", { name: "盘口" }) });
  const rows = page.getByRole("button", { name: /^填入限价 / });

  // A ladder that is still loading, or one that drew nothing at all, would read as "no liquidity".
  // The panel must settle on venue rows or on an explicit unavailable state — never on a blank.
  await expect(sidePanel.getByRole("tab", { name: "盘口" })).toBeVisible();
  await expect(rows.or(page.getByText("盘口不可用")).first()).toBeVisible({ timeout: 20_000 });

  await sidePanel.getByRole("tab", { name: "成交" }).click();
  await expect(rows.or(page.getByText("逐笔成交不可用")).first()).toBeVisible({ timeout: 20_000 });

  await expect(page.locator("body")).not.toContainText("NaN");
});
