// @ts-check
const { test, expect } = require('@playwright/test');

for (const document of [
  { path: '/llms.txt', marker: '/llms-full.txt' },
  { path: '/llms-full.txt', marker: '/api/agent/import' },
]) {
  test(`${document.path} is published as plain text, not SPA HTML`, async ({ request }) => {
    const response = await request.get(document.path);
    expect(response.status()).toBe(200);
    expect(response.headers()['content-type']).toMatch(/^text\/plain(?:;|$)/);
    const body = await response.text();
    expect(body).toContain('MirrorX');
    expect(body).toContain(document.marker);
    expect(body).toContain('/openapi.json');
    expect(body.trimStart().startsWith('<')).toBe(false);
  });
}
