import { expect, test } from './test';
import { signInAsAdmin } from './admin';

test('an admin is offered a link field and a file picker', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/browse');

	await page.getByRole('button', { name: 'Add', exact: true }).hover();

	const panel = page.getByRole('dialog', { name: 'Add media' });
	await expect(panel).toBeVisible();
	await expect(panel.getByText('Paste a link')).toBeVisible();
	await expect(panel.getByText('Choose files')).toBeVisible();
});

test('a signed-out visitor never reaches the add panel at all', async ({ page }) => {
	await page.context().clearCookies();
	await page.goto('/browse');

	await expect(page).toHaveURL(/\/(login|setup)(?:[?#]|$)/);
	await expect(page.getByRole('button', { name: 'Add' })).toHaveCount(0);
});
