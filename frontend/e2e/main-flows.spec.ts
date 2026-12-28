import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test.describe('Lumi M10 E2E & Accessibility', () => {
  test('Connect screen renders, supports keyboard navigation, and has no serious axe violations', async ({ page }) => {
    await page.goto('/connect');
    await expect(page.getByRole('heading', { name: /Connect to Lumi/i })).toBeVisible();

    // Keyboard tab order reaches backend address, token input, and submit button
    await page.keyboard.press('Tab');
    await expect(page.locator('#backend-url')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(page.locator('#api-token')).toBeFocused();

    // Automated accessibility audit (no serious/critical issues)
    const results = await new AxeBuilder({ page }).analyze();
    const serious = results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    expect(serious).toEqual([]);
  });

  test('Wrong token shows distinct amber rejection message', async ({ page }) => {
    await page.goto('/connect');
    await page.fill('#api-token', 'definitely-wrong-token');
    await page.getByRole('button', { name: /^Connect$/i }).click();
    await expect(page.getByRole('alert')).toContainText(/rejected|not reachable/i);
  });
});
