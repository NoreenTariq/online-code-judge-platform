import { test, expect } from "@playwright/test";

test("full role flow: admin -> judge -> student -> submit -> release -> view", async ({ page }) => {
  // 1. Admin logs in via separate admin-login portal
  await page.goto("/admin-login");
  await page.fill('input[type="email"]', process.env.ADMIN_EMAIL || "admin@codejudge.local");
  await page.fill('input[type="password"]', process.env.ADMIN_PASSWORD || "AdminChangeMe123!");
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/\/admin/);
  await expect(page.getByText("OCJ Admin Console")).toBeVisible();

  // Logout admin
  await page.getByRole("button", { name: "Logout" }).click();

  // 2. Judge logs in and checks Question Bank & Tests
  await page.goto("/login");
  await page.fill('input[type="email"]', "judge1@codejudge.local");
  await page.fill('input[type="password"]', "JudgePass123!");
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/\/judge/);
  await expect(page.getByText("Question Bank")).toBeVisible();
  await page.getByRole("button", { name: "Logout" }).click();

  // 3. Student logs in, joins demo test OCJ-DEMO26, runs & submits code
  await page.goto("/login");
  await page.fill('input[type="email"]', "student6@codejudge.local");
  await page.fill('input[type="password"]', "StudentPass123!");
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/\/student/);

  await page.fill('input[placeholder*="Access Code"]', "OCJ-DEMO26");
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/\/student\/tests\//);
  const testUrl = page.url();

  // Run public tests
  await page.getByRole("button", { name: "Run Public Tests" }).click();
  await expect(page.getByText(/Public Case #1/)).toBeVisible({ timeout: 25000 });

  // Submit code
  await page.getByRole("button", { name: "Submit", exact: true }).click();
  await expect(page.getByText(/Status: finished/)).toBeVisible({ timeout: 45000 });

  // 4. Judge releases results
  await page.goto("/login");
  await page.fill('input[type="email"]', "judge1@codejudge.local");
  await page.fill('input[type="password"]', "JudgePass123!");
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/\/judge/);
  await page.getByRole("button", { name: "Grading & Analytics" }).click();
  await page.getByRole("button", { name: "Release Results" }).click();
  await expect(page.getByText(/Results released/)).toBeVisible();
  await page.getByRole("button", { name: "Logout" }).click();

  // 5. Student views released results & leaderboard
  await page.goto("/login");
  await page.fill('input[type="email"]', "student6@codejudge.local");
  await page.fill('input[type="password"]', "StudentPass123!");
  await page.click('button[type="submit"]');
  await page.goto(testUrl);
  await page.getByRole("button", { name: /Results & Leaderboard/ }).click();
  await expect(page.getByText(/Total Score:/)).toBeVisible();
});
