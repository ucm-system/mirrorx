// @ts-check
const { test, expect } = require("@playwright/test");

const BASE_TASK = {
  id: 1,
  source_image: "docker.io/library/nginx:latest",
  source_proxy: "",
  target_image: "registry.dev.huawei.com/flash_stor/nginx:latest",
  target_proxy: "",
  schedule: "0 2 * * *",
  task_type: "scheduled",
  status: "active",
  src_tls_verify: false,
  dest_tls_verify: false,
  last_run_time: null,
  last_status: "",
  created_at: "2025-01-01T12:00:00",
  updated_at: "2025-01-01T12:00:00",
};

const BASE_STATS = {
  total: 1,
  active: 1,
  paused: 0,
  completed: 0,
  success: 1,
  failed: 0,
  running: 0,
};

function paginatedResponse(tasks) {
  return { items: tasks || [], total: (tasks || []).length, skip: 0, limit: 50 };
}

test.describe("MirrorX Dashboard", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/tasks", async (route) => {
      if (route.request().method() === "GET") {
        await route.fulfill({ status: 200, json: paginatedResponse() });
      } else if (route.request().method() === "POST") {
        const body = await route.request().postDataJSON();
        await route.fulfill({ status: 201, json: { ...BASE_TASK, ...body } });
      }
    });

    await page.route("**/api/tasks/stats", async (route) => {
      await route.fulfill({ status: 200, json: BASE_STATS });
    });

    await page.route("**/api/tasks/1", async (route) => {
      if (route.request().method() === "GET") {
        await route.fulfill({ status: 200, json: BASE_TASK });
      } else if (route.request().method() === "DELETE") {
        await route.fulfill({ status: 200, json: { message: "Task 1 deleted", task_id: 1 } });
      } else if (route.request().method() === "PUT") {
        const body = await route.request().postDataJSON();
        await route.fulfill({ status: 200, json: { ...BASE_TASK, ...body } });
      }
    });

    await page.route("**/api/tasks/1/run", async (route) => {
      await route.fulfill({ status: 200, json: { message: "Task 1 execution started", task_id: 1 } });
    });
    await page.route("**/api/tasks/1/pause", async (route) => {
      await route.fulfill({ status: 200, json: { message: "Task 1 paused", task_id: 1 } });
    });
    await page.route("**/api/tasks/1/resume", async (route) => {
      await route.fulfill({ status: 200, json: { message: "Task 1 resumed", task_id: 1 } });
    });
    await page.route("**/api/tasks/1/logs**", async (route) => {
      await route.fulfill({
        status: 200,
        json: [{ id: 1, task_id: 1, started_at: "2025-01-01T12:00:00", finished_at: "2025-01-01T12:05:00", status: "success", output: "Copying blob sha256:abc123\nDone.", error: "" }],
      });
    });
    await page.route("**/api/tasks/batch-run", async (route) => {
      await route.fulfill({ status: 200, json: { message: "Started 0 sync tasks", task_id: null } });
    });
    await page.route("**/health", async (route) => {
      await route.fulfill({ status: 200, json: { status: "ok", version: "1.0.0" } });
    });

    await page.goto("/");
  });

  const newTaskBtn = (page) => page.getByRole("button", { name: "+ 新建任务" });

  test("shows task list (database has mock data)", async ({ page }) => {
    // 测试真实数据显示（数据库已有153个mock任务）
    await page.goto("/");
    await page.waitForLoadState('networkidle');

    // 验证表格显示任务数据
    await page.waitForSelector('tbody tr', { timeout: 10000 });
    const rowCount = await page.locator('tbody tr').count();
    expect(rowCount).toBeGreaterThan(0);

    // 验证新建任务按钮可见
    await expect(newTaskBtn(page)).toBeVisible();

    // 验证至少有一行数据包含常见字段
    const firstRow = page.locator('tbody tr').first();
    await expect(firstRow.locator('td').nth(1)).toBeVisible(); // task_type
    await expect(firstRow.locator('td').nth(5)).toBeVisible(); // status
  });

  test("opens create task modal", async ({ page }) => {
    await newTaskBtn(page).click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeVisible();
    await expect(page.getByPlaceholder("docker.io/library/nginx:latest")).toBeVisible();
  });

  test("creates a new task", async ({ page }) => {
    await newTaskBtn(page).click();
    // 确保在单个任务模式
    await page.getByRole("button", { name: "单个任务" }).click();
    // 切换到定时任务模式（默认是单次） - 使用force click避开label
    await page.locator('#type_scheduled').click({ force: true });
    // 等待Cron输入框出现
    await page.waitForSelector('input[placeholder="0 2 * * *"]', { timeout: 5000 });
    await page.getByPlaceholder("docker.io/library/nginx:latest").fill("docker.io/library/nginx:latest");
    await page.getByPlaceholder("registry.dev.huawei.com/flash_stor/nginx:latest").fill("registry.dev.huawei.com/flash_stor/nginx:latest");
    await page.getByPlaceholder("0 2 * * *").fill("0 3 * * *");
    await page.getByRole("button", { name: "创建" }).click();
    await expect(page.getByText("任务已创建")).toBeVisible();
  });

  test("creates a one-time task", async ({ page }) => {
    await newTaskBtn(page).click();
    // 确保在单个任务模式
    await page.getByRole("button", { name: "单个任务" }).click();
    // 单次同步默认已选中，填写表单
    await page.getByPlaceholder("docker.io/library/nginx:latest").fill("docker.io/nginx:latest");
    await page.getByPlaceholder("registry.dev.huawei.com/flash_stor/nginx:latest").fill("registry.dev.huawei.com/flash_stor/nginx:latest");
    // Cron字段在单次模式下不显示
    await expect(page.getByPlaceholder("0 2 * * *")).not.toBeVisible();
    await page.getByRole("button", { name: "创建并执行" }).click();
    await expect(page.getByText("任务已创建")).toBeVisible();
  });

  test("validates required fields", async ({ page }) => {
    await newTaskBtn(page).click();
    await page.getByRole("button", { name: "创建" }).click();
    await expect(page.getByText("请输入源镜像")).toBeVisible();
    await expect(page.getByText("请输入目标镜像")).toBeVisible();
  });

  test("closes modal on cancel", async ({ page }) => {
    await newTaskBtn(page).click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeVisible();
    await page.getByRole("button", { name: "取消" }).click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).not.toBeVisible();
  });

  test("displays task table columns correctly", async ({ page }) => {
    await page.goto("/");
    await page.waitForLoadState('networkidle');
    await page.waitForSelector('tbody tr', { timeout: 10000 });

    // 验证表格列存在
    const headers = ['ID', '类型', '源镜像', '目标镜像', '调度', '状态', '上次执行', '结果', '操作'];
    for (const header of headers) {
      await expect(page.locator('thead th').filter({ hasText: header })).toBeVisible();
    }

    // 验证第一行数据结构正确
    const firstRow = page.locator('tbody tr').first();
    const cellCount = await firstRow.locator('td').count();
    expect(cellCount).toBe(9); // 9列数据

    // 验证操作按钮存在
    await expect(firstRow.locator('button[title="执行同步"]')).toBeVisible();
    await expect(firstRow.locator('button[title="查看日志"]')).toBeVisible();
    await expect(firstRow.locator('button[title="编辑"]')).toBeVisible();
    await expect(firstRow.locator('button[title="删除"]')).toBeVisible();
  });

  test("pauses a task", async ({ page }) => {
    await page.unroute("**/api/tasks");
    await page.unroute("**/api/tasks/stats");
    await page.route("**/api/tasks", async (route) => {
      if (route.request().method() === "GET") {
        await route.fulfill({ status: 200, json: paginatedResponse([{ ...BASE_TASK }]) });
      }
    });
    await page.route("**/api/tasks/stats", async (route) => {
      await route.fulfill({ status: 200, json: BASE_STATS });
    });
    await page.reload();
    await page.waitForSelector(".loading", { state: "hidden", timeout: 10000 });
    await page.waitForSelector("table tbody tr", { timeout: 5000 });
    // 使用.first()确保只点击第一个
    await page.locator('button[title="暂停"]').first().click();
    await expect(page.locator('.toast')).toContainText("已暂停");
  });

  test("resumes a task", async ({ page }) => {
    await page.unroute("**/api/tasks");
    await page.unroute("**/api/tasks/stats");
    await page.route("**/api/tasks", async (route) => {
      if (route.request().method() === "GET") {
        await route.fulfill({ status: 200, json: paginatedResponse([{ ...BASE_TASK, status: "paused" }]) });
      }
    });
    await page.route("**/api/tasks/stats", async (route) => {
      await route.fulfill({ status: 200, json: { ...BASE_STATS, active: 0, paused: 1 } });
    });
    await page.reload();
    await page.waitForSelector(".loading", { state: "hidden", timeout: 10000 });
    await page.waitForSelector("table tbody tr", { timeout: 5000 });
    await page.locator('button[title="恢复"]').first().click();
    await expect(page.getByText("已恢复")).toBeVisible();
  });

  test("opens log viewer modal", async ({ page }) => {
    await page.goto("/");
    await page.waitForLoadState('networkidle');
    await page.waitForSelector('tbody tr', { timeout: 10000 });

    // 点击任意任务的日志按钮
    const logButton = page.locator('button[title="查看日志"]').first();
    await logButton.click({ timeout: 5000 });

    // 等待modal出现（使用多个选择器尝试）
    try {
      await page.waitForSelector('.modal-overlay', { timeout: 3000 });
    } catch {
      await page.waitForSelector('.modal', { timeout: 2000 });
    }

    // 验证modal打开（检查heading或modal内容）
    await expect(page.locator('.modal-header h2')).toBeVisible();

    // 关闭modal
    const closeButton = page.locator('.modal-close');
    if (await closeButton.isVisible()) {
      await closeButton.click();
    }
  });

  test("deletes a task", async ({ page }) => {
    await page.unroute("**/api/tasks");
    await page.unroute("**/api/tasks/stats");
    await page.route("**/api/tasks", async (route) => {
      if (route.request().method() === "GET") {
        await route.fulfill({ status: 200, json: paginatedResponse([{ ...BASE_TASK }]) });
      }
    });
    await page.route("**/api/tasks/stats", async (route) => {
      await route.fulfill({ status: 200, json: BASE_STATS });
    });
    await page.reload();
    await page.waitForSelector(".loading", { state: "hidden", timeout: 10000 });
    await page.waitForSelector("table tbody tr", { timeout: 5000 });
    page.on("dialog", (dialog) => dialog.accept());
    await page.locator('button[title="删除"]').first().click();
    await expect(page.getByText("已删除")).toBeVisible();
  });

  test("switches to batch import mode", async ({ page }) => {
    await newTaskBtn(page).click();
    // 点击批量导入按钮
    await page.getByRole("button", { name: "批量导入" }).click();
    // 验证批量导入UI显示
    await expect(page.getByPlaceholder(/每行一个源镜像/)).toBeVisible();
    await expect(page.getByText("目标仓库地址")).toBeVisible();
    // 验认镜像计数显示
    await expect(page.getByText("已输入")).toBeVisible();
  });

  test("shows MirrorX branding", async ({ page }) => {
    await expect(page.getByText("MirrorX")).toBeVisible();
    await expect(page.locator('img[alt="MirrorX"]')).toBeVisible();
  });
});
