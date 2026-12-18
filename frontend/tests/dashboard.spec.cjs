// @ts-check
const { test, expect } = require("@playwright/test");

// ── Mock fixtures（与后端 PaginatedTasks / StatsResponse 契约一致）────────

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
  last_run_time: "2025-01-01T12:00:00",
  last_status: "",
  parent_id: null,
  children_stats: null,
  created_at: "2025-01-01T12:00:00",
  updated_at: "2025-01-01T12:00:00",
};

const REPO_TASK = {
  ...BASE_TASK,
  source_image: "",
  target_image: "",
  source_repo: "quay.io/ascend",
  target_repo: "registry.dev.huawei.com/flash_stor/ascend",
  repo_scope: "image",
  tag_filter: "^v0\\.",
  schedule: "",
  task_type: "repo",
  last_status: "success",
  children_stats: { queued: 0, running: 0, success: 3, failed: 1, cancelled: 0, total: 4 },
};

const RUNNING_PROGRESS_TASK = {
  ...BASE_TASK,
  last_status: "running",
  last_run_time: new Date().toISOString(),
  sync_progress: {
    percent: 40,
    layers_total: 12,
    layers_done: 5,
    size_bytes: 1288490188,
    architectures: ["linux/amd64", "linux/arm64"],
    rate_bytes_per_sec: 47185920,
  },
};

const RUNNING_ZERO_PERCENT_TASK = {
  ...RUNNING_PROGRESS_TASK,
  sync_progress: {
    percent: 0,
    layers_total: 10,
    layers_done: 3,
    size_bytes: 1288490188,
    architectures: ["linux/amd64", "linux/arm64"],
    rate_bytes_per_sec: null,
  },
};

const BASE_STATS = {
  total: 1,
  active: 1,
  paused: 0,
  completed: 0,
  queued: 0,
  success: 1,
  failed: 0,
  running: 0,
  children_total: 0,
};

const LOG_ENTRY = {
  id: 1,
  task_id: 1,
  started_at: "2025-01-01T12:00:00",
  finished_at: "2025-01-01T12:05:00",
  status: "success",
  output: "Copying blob sha256:abc123\nDone.",
  error: "",
};

const FAILED_LOG_ENTRY = {
  id: 2,
  task_id: 1,
  started_at: "2024-12-31T10:00:00",
  finished_at: "2024-12-31T10:01:30",
  status: "failed",
  output: "time=2024-12-31T10:01:30Z fatal: manifest unknown",
  error: "manifest unknown",
};

/**
 * 用单个处理器 mock 全部 /api 请求（pattern 带 origin 前缀，
 * 避免通配符误伤 Vite 的前端源码模块请求——src 下也有 api 目录）。
 * 返回记录器：created（POST /api/tasks 请求体）、actions（动作端点 query）、
 * listQueries（GET /api/tasks 的完整 query，用于 Tabs 过滤断言）。
 */
async function mockApi(page, { tasks = [BASE_TASK], childTasks = [], stats = BASE_STATS, logs = [LOG_ENTRY] } = {}) {
  const created = [];
  const actions = [];
  const listQueries = [];

  await page.route("http://localhost:3000/api/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();
    const json = (data, status = 200) =>
      route.fulfill({ status, json: typeof data === "function" ? data(url) : data });

    if (path === "/api/health") {
      return json({ status: "ok", version: "1.0.0", default_target_registry: "registry.dev.huawei.com/flash_stor" });
    }
    if (path === "/api/tasks/stats") {
      const running = stats.running ?? 0;
      return json({
        ...stats,
        concurrency: {
          max_concurrent: 3,
          currently_running: running,
          running_task_ids: [],
          slots_available: 3 - running,
        },
        network: { rx_bps: 47185920, tx_bps: 40894464 },
      });
    }
    if (path === "/api/tasks/cron/describe") {
      const expr = url.searchParams.get("expr") || "";
      return json({ expression: expr, description: `解析：${expr}` });
    }
    if (path === "/api/tasks" && method === "GET") {
      listQueries.push(url.search);
      const parentId = url.searchParams.get("parent_id");
      const items = parentId !== null ? childTasks : tasks;
      return json({
        items,
        total: items.length,
        skip: Number(url.searchParams.get("skip") ?? 0),
        limit: Number(url.searchParams.get("limit") ?? 50),
      });
    }
    if (path === "/api/tasks" && method === "POST") {
      const body = req.postDataJSON();
      created.push(body);
      return json({ id: 100, ...BASE_TASK, ...body }, 201);
    }
    if (path === "/api/tasks/batch" && method === "POST") {
      const body = req.postDataJSON();
      return json(
        {
          created: [],
          failed: [],
          total_requested: body.tasks.length,
          total_created: body.tasks.length,
          total_failed: 0,
        },
        201,
      );
    }
    if (path === "/api/tasks/batch-run") {
      const body = req.postDataJSON();
      if (Array.isArray(body?.ids)) {
        return json({
          total: body.ids.length,
          succeeded: body.ids.length,
          failed: 0,
          results: body.ids.map((id) => ({ id, success: true, error: null })),
        });
      }
      return json({ message: "Started 0 sync tasks", task_id: null });
    }
    if (path === "/api/tasks/batch-delete") {
      const body = req.postDataJSON();
      return json({
        total: body.ids.length,
        succeeded: body.ids.length,
        failed: 0,
        results: body.ids.map((id) => ({ id, success: true, error: null })),
      });
    }
    if (path === "/api/tasks/batch-cancel") {
      const body = req.postDataJSON();
      return json({
        total: body.ids.length,
        succeeded: body.ids.length,
        failed: 0,
        results: body.ids.map((id) => ({ id, success: true, error: null })),
      });
    }
    if (path === "/api/tasks/1/logs/stream") {
      // 发送一行实时输出 + done，覆盖 SSE 解析与"同步完成"追加行
      return route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body:
          'data: {"line":"Copying blob sha256:abc123"}\n\ndata: {"done":true}\n\n',
      });
    }
    if (path === "/api/tasks/1/logs") {
      return json(logs);
    }
    if (path === "/api/tasks/1" && method === "GET") {
      // 任务 1 的详情；repo 用例（children 视图）依赖详情携带 children_stats
      return json(tasks[0] && tasks[0].task_type === "repo" ? REPO_TASK : BASE_TASK);
    }
    if (path === "/api/tasks/1" && method === "PUT") {
      const body = req.postDataJSON();
      return json({ ...BASE_TASK, ...body });
    }
    if (path === "/api/tasks/1" && method === "DELETE") {
      return json({ message: "Task 1 deleted", task_id: 1 });
    }
    if (path === "/api/tasks/1/run") {
      actions.push(url.search);
      return json({ message: "Task 1 execution started", task_id: 1 });
    }
    if (path === "/api/tasks/1/pause") {
      return json({ message: "Task 1 paused", task_id: 1 });
    }
    if (path === "/api/tasks/1/resume") {
      return json({ message: "Task 1 resumed", task_id: 1 });
    }
    if (path === "/api/tasks/1/children/cancel") {
      return json({ message: "Cancelled 0 queued child tasks of task 1", task_id: 1 });
    }
    if (path === "/api/tasks/1/children/delete") {
      return json({ message: "Deleted 0 child tasks of task 1", task_id: 1 });
    }
    return json({ detail: `Not mocked: ${method} ${path}` }, 404);
  });

  return { created, actions, listQueries };
}

const newTaskBtn = (page) => page.getByRole("button", { name: "新任务", exact: true });
const drawer = (page) => page.getByLabel("任务检查器");

async function openCreateDialog(page) {
  await newTaskBtn(page).click();
  await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeVisible();
}

/** 点击首行（选中+钉住），等待抽屉滑入完成 */
async function openDrawerOnFirstRow(page) {
  await page.locator('[role="row"][data-task-id]').first().click();
  await expect(drawer(page)).toHaveAttribute("data-state", "open", { timeout: 5000 });
  // 等开合 transform 结束，避免 boundingBox 抖动
  await page.waitForTimeout(350);
}

test.describe("MirrorX Dashboard", () => {
  test("clicking another row switches drawer content without closing", async ({ page }) => {
    await mockApi(page, {
      tasks: [
        BASE_TASK,
        { ...BASE_TASK, id: 2, source_image: "docker.io/library/redis:7" },
      ],
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await page.locator('[role="row"][data-task-id]').first().click();
    await expect(drawer(page)).toHaveAttribute("data-state", "open");
    await expect(drawer(page)).toContainText("#1");

    // 点击行 B：内容切换且保持打开（不关闭再打开）
    await page.locator('[role="row"][data-task-id]').nth(1).click();
    await expect(drawer(page)).toHaveAttribute("data-state", "open");
    await expect(drawer(page)).toContainText("#2");
  });

  test("clicking outside the drawer closes it", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await openDrawerOnFirstRow(page);
    await expect(drawer(page)).toHaveAttribute("data-state", "open");

    // 点击抽屉外的统计条左缘 → 关闭
    await page.getByLabel("任务统计").click({ position: { x: 8, y: 8 } });
    await expect(drawer(page)).toHaveAttribute("data-state", "closed");
  });

  test("maximize toggle switches drawer width", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await openDrawerOnFirstRow(page);
    let box = await drawer(page).boundingBox();
    expect(Math.round(box.width)).toBe(560);

    await drawer(page).getByRole("button", { name: "最大化抽屉" }).click();
    await page.waitForTimeout(350);
    box = await drawer(page).boundingBox();
    const expected = Math.min(page.viewportSize().width * 0.85, 1100);
    expect(Math.abs(box.width - expected)).toBeLessThan(2);
    await expect(drawer(page)).toHaveAttribute("data-maximized", "true");

    await drawer(page).getByRole("button", { name: "还原抽屉宽度" }).click();
    await page.waitForTimeout(350);
    box = await drawer(page).boundingBox();
    expect(Math.round(box.width)).toBe(560);
    await expect(drawer(page)).toHaveAttribute("data-maximized", "false");
  });

  test("empty state shows CTA and opens the create form", async ({ page }) => {
    await mockApi(page, {
      tasks: [],
      stats: { ...BASE_STATS, total: 0, active: 0, success: 0 },
    });
    await page.goto("/");

    const cta = page.getByRole("button", { name: "新建第一个同步任务" });
    await expect(cta).toBeVisible();
    await cta.click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeVisible();
  });

  test("shows task ledger rows", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await expect(newTaskBtn(page)).toBeVisible();
    const firstRow = page.locator('[role="row"][data-task-id]').first();
    await expect(firstRow).toContainText("#1");
    await expect(firstRow).toContainText("定时");
    await expect(firstRow).toContainText("docker.io/library/nginx:latest");
    await expect(firstRow).toContainText("registry.dev.huawei.com/flash_stor/nginx:latest");
  });

  test("shows stats line", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    // 数字与单位分属不同节点（b + 文本），按分段断言
    await expect(page.getByText("槽位 0/3")).toBeVisible();
    await expect(page.getByText("45.0 MB/s")).toBeVisible();
    await expect(page.getByText("↑ 39.0 MB/s")).toBeVisible();
    await expect(page.getByText("任务").first()).toBeVisible();
    await expect(page.getByText("同步中").first()).toBeVisible();
    await expect(page.getByText("排队").first()).toBeVisible();
    await expect(page.getByText("成功").first()).toBeVisible();
    await expect(page.getByText("失败").first()).toBeVisible();
  });

  test("pins inspector with row click and shows details", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    // 默认关闭
    await expect(drawer(page)).toHaveAttribute("data-state", "closed");
    // 点击行 = 选中并打开（钉住）
    await page.locator('[role="row"][data-task-id]').first().click();
    await expect(drawer(page)).toHaveAttribute("data-state", "open");
    await expect(drawer(page)).toContainText("#1");
    await expect(drawer(page)).toContainText("docker.io/library/nginx:latest");
    // 钉住状态显示关闭按钮
    await expect(drawer(page).getByRole("button", { name: "关闭检查器" })).toBeVisible();
    // cron 描述（防抖 300ms，走 /api/tasks/cron/describe）
    await expect(drawer(page)).toContainText("0 2 * * * · 解析：0 2 * * *", { timeout: 5000 });
    await expect(drawer(page)).toContainText("源 跳过 · 目标 跳过");

    // 抽屉占满视口高度，避免响应式命令栏高度耦合
    await openDrawerOnFirstRow(page);
    const box = await drawer(page).boundingBox();
    const vh = page.viewportSize().height;
    expect(box.y).toBe(0);
    expect(box.y + box.height).toBe(vh);
  });

  test("drawer stays open until explicitly closed", async ({ page }) => {
    await mockApi(page, {
      tasks: [
        BASE_TASK,
        { ...BASE_TASK, id: 2, source_image: "docker.io/library/redis:7" },
      ],
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await openDrawerOnFirstRow(page);
    // 鼠标移回列表外——抽屉不再自动收起（hover 机制已移除）
    await page.mouse.move(20, 80);
    await page.waitForTimeout(500);
    await expect(drawer(page)).toHaveAttribute("data-state", "open");

    // esc 显式关闭；j/k 仍可移动选中
    await page.keyboard.press("Escape");
    await expect(drawer(page)).toHaveAttribute("data-state", "closed");
    await page.keyboard.press("j");
    await expect(page.locator('[role="row"][data-task-id]').nth(1)).toHaveAttribute("aria-selected", "true");
    await expect(drawer(page)).toHaveAttribute("data-state", "closed");
  });

  test("j key moves selection and pinned drawer follows", async ({ page }) => {
    await mockApi(page, {
      tasks: [
        BASE_TASK,
        { ...BASE_TASK, id: 2, source_image: "docker.io/library/redis:7" },
      ],
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await page.locator('[role="row"][data-task-id]').first().click();
    await expect(drawer(page)).toContainText("#1");
    await page.keyboard.press("j");
    await expect(drawer(page)).toContainText("#2");
    // 行选中样式：滑块跟随（第二行 aria-selected）
    await expect(page.locator('[role="row"][data-task-id]').nth(1)).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("k");
    await expect(drawer(page)).toContainText("#1");
    // esc 关闭抽屉但不清空选中（行仍选中）
    await page.keyboard.press("Escape");
    await expect(drawer(page)).toHaveAttribute("data-state", "closed");
    await expect(page.locator('[role="row"][data-task-id]').first()).toHaveAttribute("aria-selected", "true");
  });

  test("page is fixed to one screen (no vertical scroll)", async ({ page }) => {
    await mockApi(page, { tasks: Array.from({ length: 8 }, (_, i) => ({ ...BASE_TASK, id: i + 1 })) });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    const scroll = await page.evaluate(() => ({
      bodySh: document.body.scrollHeight,
      bodyCh: document.body.clientHeight,
      docSh: document.documentElement.scrollHeight,
      docCh: document.documentElement.clientHeight,
    }));
    expect(scroll.bodySh).toBe(scroll.bodyCh);
    expect(scroll.docSh).toBe(scroll.docCh);
  });

  test("tabs map to list filters", async ({ page }) => {
    const { listQueries } = await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await page.getByRole("tab", { name: /失败/ }).click();
    await expect
      .poll(() => listQueries.some((q) => q.includes("last_status=failed")))
      .toBe(true);

    await page.getByRole("tab", { name: /仓库/ }).click();
    await expect
      .poll(() => listQueries.some((q) => q.includes("task_type=repo")))
      .toBe(true);

    await page.getByRole("tab", { name: /全部/ }).click();
    await expect
      .poll(() => listQueries[listQueries.length - 1])
      .not.toContain("last_status=");
  });

  test("finished task shows recent runs and latest output", async ({ page }) => {
    await mockApi(page, { logs: [LOG_ENTRY, FAILED_LOG_ENTRY] });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await openDrawerOnFirstRow(page);

    // 默认「执行输出」Tab：最近一次的持久化 output（只读，附状态小结行）
    await expect(drawer(page)).toContainText("Copying blob sha256:abc123");
    await expect(drawer(page)).toContainText("成功 · 2025-01-01 12:00 → 2025-01-01 12:05 · 5m00s");

    // 切到「最近执行」Tab：两条历史（倒序），含失败原因
    await drawer(page).getByRole("tab", { name: /最近执行/ }).click();
    await expect(drawer(page)).toContainText("manifest unknown");

    // 点击历史条目 → 自动切回「执行输出」Tab，显示该次执行的输出与小结
    await drawer(page).getByText("manifest unknown").first().click();
    await expect(drawer(page).getByRole("tab", { name: /执行输出/ })).toHaveAttribute(
      "data-state",
      "active",
    );
    await expect(drawer(page)).toContainText("fatal: manifest unknown");
    await expect(drawer(page)).toContainText("失败 · 2024-12-31 10:00 → 2024-12-31 10:01 · 1m30s");
  });

  test("live terminal for running task", async ({ page }) => {
    await mockApi(page, {
      tasks: [{ ...BASE_TASK, last_status: "running" }],
      logs: [{ ...LOG_ENTRY, status: "running", output: "", finished_at: null }],
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await openDrawerOnFirstRow(page);
    // running → 实时 SSE：终端显示流式行 + done 后追加"同步完成"
    await expect(drawer(page)).toContainText("实时输出");
    await expect(drawer(page)).toContainText("Copying blob sha256:abc123");
    await expect(drawer(page)).toContainText("实时输出已结束", { timeout: 5000 });
  });

  test("opens create task modal", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);
    await expect(page.getByPlaceholder("docker.io/library/nginx:latest")).toBeVisible();
  });

  test("creates a new scheduled task with cron preview", async ({ page }) => {
    const { created } = await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);

    await page.getByRole("radio", { name: "定时任务" }).click();
    await page.getByPlaceholder("docker.io/library/nginx:latest").fill("docker.io/library/nginx:latest");
    await page
      .getByPlaceholder("registry.dev.huawei.com/flash_stor/nginx:latest")
      .fill("registry.dev.huawei.com/flash_stor/nginx:latest");
    await page.getByPlaceholder("0 2 * * *").fill("0 3 * * *");

    // cron describe 预览（防抖 300ms）
    await expect(page.getByText("解析：0 3 * * *")).toBeVisible({ timeout: 5000 });

    await page.getByRole("button", { name: "创建", exact: true }).click();
    await expect(page.getByText("任务已创建")).toBeVisible();

    expect(created).toHaveLength(1);
    expect(created[0].task_type).toBe("scheduled");
    expect(created[0].schedule).toBe("0 3 * * *");
  });

  test("creates a one-time task", async ({ page }) => {
    const { created } = await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);

    // 默认一次性类型，不显示 Cron 字段
    await expect(page.getByPlaceholder("0 2 * * *")).not.toBeVisible();
    await page.getByPlaceholder("docker.io/library/nginx:latest").fill("docker.io/nginx:latest");
    await page
      .getByPlaceholder("registry.dev.huawei.com/flash_stor/nginx:latest")
      .fill("registry.dev.huawei.com/flash_stor/nginx:latest");
    await page.getByRole("button", { name: "创建并入队" }).click();
    await expect(page.getByText("任务已创建")).toBeVisible();

    expect(created).toHaveLength(1);
    expect(created[0].task_type).toBe("once");
  });

  test("creates a repo sync task", async ({ page }) => {
    const { created } = await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);

    await page.getByRole("radio", { name: "仓库同步" }).click();
    // 仓库字段替代镜像字段显示，Cron 可选
    await page.getByPlaceholder("quay.io/ascend/vllm-ascend 或 quay.io/ascend").fill("quay.io/ascend");
    await page.getByPlaceholder("registry.dev.huawei.com/flash_stor").fill("registry.dev.huawei.com/flash_stor");
    await expect(page.getByPlaceholder("0 2 * * *")).toBeVisible();
    await page.getByRole("button", { name: "创建", exact: true }).click();
    await expect(page.getByText("任务已创建")).toBeVisible();

    expect(created).toHaveLength(1);
    expect(created[0].task_type).toBe("repo");
    expect(created[0].source_repo).toBe("quay.io/ascend");
    expect(created[0].repo_scope).toBe("image");
  });

  test("validates required fields", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);
    await page.getByRole("button", { name: "创建并入队" }).click();
    await expect(page.getByText("请输入源镜像")).toBeVisible();
    await expect(page.getByText("请输入目标镜像")).toBeVisible();
  });

  test("closes modal on cancel", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);
    await page.getByRole("button", { name: "取消" }).click();
    await expect(page.getByRole("heading", { name: "新建同步任务" })).not.toBeVisible();
  });

  test("runs the selected task from inspector", async ({ page }) => {
    const { actions } = await mockApi(page, {
      tasks: [{ ...BASE_TASK, last_status: "success" }],
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    await openDrawerOnFirstRow(page);
    await page.locator('button[title="执行同步"]').first().click();
    await expect(page.getByText("同步已入队")).toBeVisible();
    expect(actions.length).toBe(1);
  });

  test("pauses a task from inspector", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });
    await openDrawerOnFirstRow(page);
    await page.locator('button[title="暂停"]').first().click();
    await expect(page.getByText("已暂停", { exact: true })).toBeVisible();
  });

  test("resumes a task from inspector", async ({ page }) => {
    await mockApi(page, { tasks: [{ ...BASE_TASK, status: "paused" }] });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });
    await openDrawerOnFirstRow(page);
    await page.locator('button[title="恢复"]').first().click();
    await expect(page.getByText("已恢复", { exact: true })).toBeVisible();
  });

  test("deletes a task from inspector", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });
    await openDrawerOnFirstRow(page);
    await page.locator('button[title="删除"]').first().click();
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    await expect(page.getByText("已删除", { exact: false }).first()).toBeVisible();
    await expect(drawer(page)).toHaveAttribute("data-state", "closed");
  });

  test("shows batch bar when rows are checked", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    await page.getByRole("checkbox", { name: "选择任务 1" }).click();
    await expect(page.getByText("已选 1")).toBeVisible();

    await page.getByRole("button", { name: "批量删除" }).click();
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    await expect(page.getByText("已删除 1 个任务")).toBeVisible();
  });

  test("header checkbox selects every row on the current page", async ({ page }) => {
    await mockApi(page, {
      tasks: [
        BASE_TASK,
        { ...BASE_TASK, id: 2, source_image: "docker.io/library/redis:7" },
      ],
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    const selectAll = page.getByRole("checkbox", { name: "全选当前页任务" });
    await selectAll.click();
    await expect(page.getByText("已选 2")).toBeVisible();
    await expect(page.getByRole("checkbox", { name: "选择任务 1" })).toBeChecked();
    await expect(page.getByRole("checkbox", { name: "选择任务 2" })).toBeChecked();

    await page.getByRole("checkbox", { name: "选择任务 1" }).click();
    await expect(page.getByText("已选 1")).toBeVisible();
    await expect(selectAll).not.toBeChecked();

    await selectAll.click();
    await expect(page.getByText("已选 2")).toBeVisible();
  });


  test("batch bar runs selected tasks", async ({ page }) => {
    await mockApi(page, {
      tasks: [
        BASE_TASK,
        { ...BASE_TASK, id: 2, source_image: "docker.io/library/redis:7" },
      ],
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    await page.getByRole("checkbox", { name: "全选当前页任务" }).click();
    await expect(page.getByText("已选 2")).toBeVisible();

    await page.getByRole("button", { name: "批量运行" }).click();
    await expect(page.getByText("已入队 2 个任务")).toBeVisible();
    await expect(page.getByText("已选 2")).toBeHidden();
  });

  test("running task shows inline progress and ETA without growing the row", async ({ page }) => {
    await mockApi(page, { tasks: [RUNNING_PROGRESS_TASK] });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    const row = page.locator('[role="row"][data-task-id]').first();
    await expect(row).toContainText("40%");
    const eta = row.locator('[data-eta="1"]');
    await expect(eta).toBeVisible();
    await expect(eta).toHaveText(/\S/);
    await expect(page.locator('[data-progress-bar="1"]')).toBeVisible();
    const box = await row.boundingBox();
    expect(Math.round(box.height)).toBe(48);
  });

  test("zero percent falls back to the layer ratio for row progress and ETA", async ({ page }) => {
    await mockApi(page, { tasks: [RUNNING_ZERO_PERCENT_TASK] });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    const row = page.locator('[role="row"][data-task-id]').first();
    await expect(row).toContainText("30%");
    const eta = row.locator('[data-eta="1"]');
    await expect(eta).toBeVisible();
    await expect(eta).not.toContainText("估算中…");
    await expect(eta).toHaveText(/\S/);
  });

  test("hovering the progress shows layer, size and architecture metadata", async ({ page }) => {
    await mockApi(page, { tasks: [RUNNING_PROGRESS_TASK] });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    await page.locator('[data-progress-trigger="1"]').hover();
    await expect(page.getByText("同步详情")).toBeVisible();
    await expect(page.getByText("5/12 层", { exact: true })).toBeVisible();
    await expect(page.getByText("1.2 GB", { exact: true })).toBeVisible();
    await expect(page.getByText("≈ 45.0 MB/s")).toBeVisible();
    await expect(page.getByText("amd64", { exact: true })).toBeVisible();
    await expect(page.getByText("arm64", { exact: true })).toBeVisible();
  });

  test("non-running tasks do not render progress bars", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    await expect(page.locator('[data-progress-bar]')).toHaveCount(0);
    const row = page.locator('[role="row"][data-task-id]').first();
    const box = await row.boundingBox();
    expect(Math.round(box.height)).toBe(48);
  });

  test("SSE progress frames update the inspector header", async ({ page }) => {
    await mockApi(page, {
      tasks: [{ ...BASE_TASK, last_status: "running" }],
      logs: [{ ...LOG_ENTRY, status: "running", finished_at: null }],
    });
    await page.route("**/api/tasks/1/logs/stream", (route) => route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: 'data: {"line":"Copying blob sha256:abc123","progress":{"percent":42,"layers_total":12,"layers_done":5,"size_bytes":1288490188,"architectures":["linux/amd64","linux/arm64"]}}\n\n',
    }));
    await page.goto("/");
    await openDrawerOnFirstRow(page);

    await expect(drawer(page)).toContainText("42%", { timeout: 5000 });
    await expect(drawer(page)).toContainText("42% ·");
  });

  test("SSE zero percent falls back to the layer ratio in the inspector header", async ({ page }) => {
    await mockApi(page, {
      tasks: [{ ...BASE_TASK, last_status: "running" }],
      logs: [{ ...LOG_ENTRY, status: "running", finished_at: null }],
    });
    await page.route("**/api/tasks/1/logs/stream", (route) => route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: 'data: {"line":"Copying blob sha256:abc123","progress":{"percent":0,"layers_total":10,"layers_done":3,"size_bytes":1288490188,"architectures":["linux/amd64","linux/arm64"]}}\n\n',
    }));
    await page.goto("/");
    await openDrawerOnFirstRow(page);

    await expect(drawer(page)).toContainText("30% ·", { timeout: 5000 });
    await expect(drawer(page)).not.toContainText("估算中…");
  });

  test("live2d pet toggles via footer button and Shift+L", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    const petCanvas = page.locator('canvas[aria-label="看板娘鲸鱼娘"]');
    await expect(page.getByRole("button", { name: "隐藏看板娘" })).toBeVisible();
    await expect(petCanvas).toBeVisible({ timeout: 15000 });

    // 页脚 🐟 按钮关闭：画布销毁（不留残影），偏好持久化
    await page.getByRole("button", { name: "隐藏看板娘" }).click();
    await expect(page.getByRole("button", { name: "显示看板娘" })).toBeVisible();
    await expect(petCanvas).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("mirrorx-live2d"))).toBe("0");

    // Shift+L 重新唤起
    await page.keyboard.press("Shift+l");
    await expect(page.getByRole("button", { name: "隐藏看板娘" })).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem("mirrorx-live2d"))).toBe("1");
    await expect(petCanvas).toBeVisible({ timeout: 15000 });
  });

  test("switches to batch import mode", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);

    await page.getByRole("tab", { name: "批量导入" }).click();
    await expect(page.getByPlaceholder(/每行一个源镜像/)).toBeVisible();
    await expect(page.getByText("目标仓库地址")).toBeVisible();
    await expect(page.getByText("已输入")).toBeVisible();
  });

  test("shows children view with parent stats and admin dropdown", async ({ page }) => {
    const { actions } = await mockApi(page, { tasks: [REPO_TASK] });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]', { timeout: 10000 });

    // 悬停 repo 行 → 检查器抽屉 → 进入子任务视图
    await openDrawerOnFirstRow(page);
    await page.locator('button[title="进入子任务视图"]').first().click();
    await expect(page.getByRole("heading", { name: "任务 #1 的子任务" })).toBeVisible();
    await expect(page.getByText("子任务管理")).toBeVisible();

    // 空列表 + 计数条/检查器切父任务 children_stats 模式
    await expect(page.getByText("没有匹配的任务")).toBeVisible();
    await expect(page.getByText("父任务 #1").first()).toBeVisible();

    // 下拉菜单：全量重跑（force_full=true）
    await page.getByRole("button", { name: "子任务管理" }).click();
    await page.getByRole("menuitem", { name: "全量重跑" }).click();
    await expect(page.getByText("全量重跑已入队")).toBeVisible();
    expect(actions.some((q) => q.includes("force_full=true"))).toBe(true);
  });

  test("shows MirrorX branding", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await expect(page.getByText("MirrorX").first()).toBeVisible();
    await expect(page.locator('img[alt="MirrorX"]')).toBeVisible();
  });

  test("mobile layout keeps tasks readable and inspector full width", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await mockApi(page);
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    await expect(page.getByRole("textbox", { name: "搜索镜像名" })).toBeVisible();
    await expect(page.locator('[role="row"][data-task-id]').first()).toContainText("docker.io/library/nginx:latest");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow).toBe(false);

    await openDrawerOnFirstRow(page);
    const box = await drawer(page).boundingBox();
    expect(Math.round(box.width)).toBe(390);
    expect(box.y).toBe(0);
  });

  test("theme menu supports dark mode and system preference", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light" });
    await mockApi(page);
    await page.goto("/");

    await page.getByRole("button", { name: "主题设置" }).click();
    await page.getByRole("menuitem", { name: "深色", exact: true }).click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    expect(await page.evaluate(() => localStorage.getItem("mirrorx-theme"))).toBe("dark");

    await page.getByRole("button", { name: "主题设置" }).click();
    await page.getByRole("menuitem", { name: "跟随系统", exact: true }).click();
    expect(await page.evaluate(() => localStorage.getItem("mirrorx-theme"))).toBe("system");
    await expect(page.locator("html")).not.toHaveClass(/dark/);
  });

  test("keyboard shortcuts do not hijack buttons or search input", async ({ page }) => {
    await mockApi(page, { tasks: [BASE_TASK, { ...BASE_TASK, id: 2 }] });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    await newTaskBtn(page).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "新建同步任务" })).toBeVisible();
    await expect(drawer(page)).toHaveAttribute("data-state", "closed");
    await page.getByRole("button", { name: "取消", exact: true }).click();

    const search = page.getByRole("textbox", { name: "搜索镜像名" });
    await search.focus();
    await page.keyboard.press("j");
    await expect(search).toHaveValue("j");
    await expect(page.locator('[role="row"][data-task-id]').first()).toHaveAttribute("aria-selected", "true");
  });

  test("checkbox becomes visible on keyboard focus", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    const checkbox = page.getByRole("checkbox", { name: "选择任务 1" });
    await checkbox.focus();
    await expect(checkbox).toBeFocused();
    await expect.poll(() => checkbox.evaluate((element) => getComputedStyle(element).opacity)).toBe("1");
  });

  test("a failed query never shows stale rows from another filter", async ({ page }) => {
    await mockApi(page);
    let fail = false;
    await page.route(/\/api\/tasks(?:\?.*)?$/, async (route) => {
      if (fail && route.request().method() === "GET") {
        return route.fulfill({
          status: 500,
          json: { error: { code: "TEST_UNAVAILABLE", message: "测试服务暂不可用" }, request_id: "test-1" },
        });
      }
      return route.fallback();
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    fail = true;
    await page.getByRole("tab", { name: /失败/ }).click();
    await expect(page.getByRole("alert").filter({ hasText: "测试服务暂不可用" })).toBeVisible();
    await expect(page.locator('[role="row"][data-task-id]')).toHaveCount(0);
    await expect(page.getByText("任务列表加载失败")).toBeVisible();
    await expect(page.getByRole("alert")).not.toContainText("上次成功加载的数据");
  });

  test("refreshing the same failed query preserves its own stale rows", async ({ page }) => {
    const { listQueries } = await mockApi(page);
    let fail = false;
    await page.route(/\/api\/tasks(?:\?.*)?$/, async (route) => {
      if (fail && route.request().method() === "GET") {
        return route.fulfill({
          status: 500,
          json: { error: { code: "TEST_UNAVAILABLE", message: "测试服务暂不可用" }, request_id: "test-1" },
        });
      }
      return route.fallback();
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');

    const search = page.getByRole("textbox", { name: "搜索镜像名" });
    await search.fill("nginx");
    await expect.poll(() => listQueries.some((query) => query.includes("search=nginx"))).toBe(true);
    await expect(page.locator('[role="row"][data-task-id]')).toHaveCount(1);
    await page.getByRole("button", { name: "清除搜索" }).click();
    await expect.poll(() => listQueries.length).toBeGreaterThan(2);

    fail = true;
    await search.fill("nginx");
    await expect(page.getByRole("alert").filter({ hasText: "测试服务暂不可用" })).toBeVisible();
    await expect(page.locator('[role="row"][data-task-id]')).toHaveCount(1);
    await expect(page.getByRole("alert")).toContainText("上次成功加载的数据");
  });

  test("historical logs do not open SSE", async ({ page }) => {
    await mockApi(page);
    let streamRequests = 0;
    await page.route("**/api/tasks/1/logs/stream", async (route) => {
      streamRequests += 1;
      return route.fulfill({ status: 500 });
    });
    await page.goto("/");
    await openDrawerOnFirstRow(page);
    await page.waitForTimeout(500);
    expect(streamRequests).toBe(0);
  });

  test("queued inspector starts polling and connects when a running log appears", async ({ page }) => {
    await mockApi(page, { tasks: [{ ...BASE_TASK, last_status: "queued" }], logs: [] });
    let running = false;
    await page.route(/\/api\/tasks\/1\/logs(?:\?.*)?$/, (route) => route.fulfill({
      status: 200,
      json: running
        ? [{ ...LOG_ENTRY, status: "running", finished_at: null, output: "" }]
        : [],
    }));
    await page.route("**/api/tasks/1/logs/stream", (route) => route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: 'data: {"line":"live after queue"}\n\n',
    }));
    await page.goto("/");
    await openDrawerOnFirstRow(page);
    await expect(drawer(page)).toContainText("暂无输出");

    running = true;
    await expect(drawer(page)).toContainText("live after queue", { timeout: 10000 });
  });

  test("SSE errors never look like successful completion", async ({ page }) => {
    await mockApi(page, {
      tasks: [{ ...BASE_TASK, last_status: "running" }],
      logs: [{ ...LOG_ENTRY, status: "running", finished_at: null }],
    });
    await page.route("**/api/tasks/1/logs/stream", (route) => route.fulfill({ status: 500 }));
    await page.goto("/");
    await openDrawerOnFirstRow(page);

    await expect(drawer(page)).toContainText("实时连接已断开", { timeout: 5000 });
    await expect(drawer(page)).not.toContainText("同步完成");
    await expect(drawer(page)).not.toContainText("实时输出已结束");
  });

  test("terminal auto-scrolls and lets the user return to the bottom", async ({ page }) => {
    await mockApi(page, {
      tasks: [{ ...BASE_TASK, last_status: "running" }],
      logs: [{ ...LOG_ENTRY, status: "running", finished_at: null, output: "" }],
    });
    const body = Array.from({ length: 80 }, (_, index) => `data: {"line":"line ${index}"}\n\n`).join("");
    await page.route("**/api/tasks/1/logs/stream", (route) => route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body,
    }));
    await page.goto("/");
    await openDrawerOnFirstRow(page);

    const terminal = page.getByRole("log", { name: "实时输出终端" });
    await expect(terminal).toContainText("line 79");
    await expect.poll(() => terminal.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    await terminal.evaluate((element) => { element.scrollTop = 0; });
    await page.getByRole("button", { name: "回到底部" }).click();
    await expect.poll(() => terminal.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  });

  test("form focuses the first invalid field and associates its error", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await openCreateDialog(page);
    await page.getByRole("button", { name: "创建并入队" }).click();

    const source = page.getByLabel("源镜像 *");
    await expect(source).toBeFocused();
    await expect(source).toHaveAttribute("aria-describedby", "task-source-image-error");
    await expect(page.getByRole("alert")).toContainText("请检查下方标记的字段");
  });

  test("form surfaces domain error messages", async ({ page }) => {
    await mockApi(page);
    await page.route("**/api/tasks", (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      return route.fulfill({
        status: 400,
        json: { error: { code: "AUTH_FAILED", message: "目标仓库鉴权失败" }, request_id: "req-1" },
      });
    });
    await page.goto("/");
    await openCreateDialog(page);
    await page.getByLabel("源镜像 *").fill("docker.io/library/nginx:latest");
    await page.getByRole("button", { name: "创建并入队" }).click();
    await expect(page.getByRole("alert")).toContainText("目标仓库鉴权失败");
  });

  test("copy failures are reported instead of swallowed", async ({ page }) => {
    await mockApi(page);
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {
        configurable: true,
        value: { writeText: () => Promise.reject(new Error("denied")) },
      });
      document.execCommand = () => false;
    });
    await page.goto("/");
    await page.waitForSelector('[role="row"][data-task-id]');
    await page.getByRole("button", { name: "复制任务 1 的目标镜像地址" }).first().click();
    await expect(page.getByText("复制失败，请检查浏览器剪贴板权限")).toBeVisible();
  });
});
