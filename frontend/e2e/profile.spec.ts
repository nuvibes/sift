import { expect, test } from './test';
import { signInAsAdmin, ADMIN, PASSWORD } from './admin';
import { readAll } from './settled';

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test('the rail does not carry it, and neither does the top bar', async ({ page }) => {
	await page.goto('/browse');
	await expect(page.locator('nav.rail a.item[href="/settings"]')).toBeVisible();

	await expect(page.locator('nav.rail a.item[href="/profile"]')).toHaveCount(0);
	await expect(page.locator('.account-trigger')).toHaveCount(0);
});

test('Recently viewed is the row directly under Settings', async ({ page }) => {
	await page.goto('/browse');
	await expect(page.locator('nav.rail a.item[href="/settings"]')).toBeVisible();

	const hrefs = await readAll(page.locator('nav.rail a.item'), (links) =>
		links.map((link) => link.getAttribute('href'))
	);
	expect(hrefs.indexOf('/recent')).toBe(hrefs.indexOf('/settings') + 1);
});

test('it is the first section of Personal, above Appearance', async ({ page }) => {
	await page.goto('/settings/profile');

	const sections = page
		.getByRole('navigation', { name: 'Settings sections' })
		.getByRole('list', { name: 'Personal' })
		.locator('.item');
	await expect(sections.first()).toBeVisible();
	const labels = await readAll(sections, (rows) => rows.map((row) => row.textContent?.trim()));
	const profile = labels.findIndex((label) => label?.includes('Profile'));
	const appearance = labels.findIndex((label) => label?.includes('Appearance'));

	expect(profile, 'Profile is not the first section of Personal').toBe(0);
	expect(appearance, 'Appearance is not below Profile in Personal').toBeGreaterThan(profile);
});

test('it names who is signed in and offers a way out', async ({ page }) => {
	await page.goto('/settings/profile');

	await expect(page.getByRole('heading', { name: 'Profile', level: 1 })).toBeVisible();
	await expect(page.getByText(ADMIN, { exact: true })).toBeVisible();
	await expect(page.getByText(/^You're an admin\./)).toBeVisible();
	await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
});

test('a guest gets it too, because a guest has a password and a session', async ({ page }) => {
	await page.goto('/settings/profile');
	await expect(page.getByRole('heading', { name: 'Profile', level: 1 })).toBeVisible();
});

test('changing the password checks the current one', async ({ page }) => {
	await page.goto('/settings/profile');

	await page.getByLabel('Current password').fill('definitely-not-the-password-9');
	await page.getByLabel('New password', { exact: true }).fill('A-brand-new-One-9');
	await page.getByLabel('New password again').fill('A-brand-new-One-9');
	await page.getByRole('button', { name: 'Save password' }).click();

	await expect(page.getByText("That isn't your current password.")).toBeVisible();
	await expect(page).toHaveURL(/\/settings\/profile(?:[?#]|$)/);
});

test('and it refuses when the two new passwords disagree, before asking the server', async ({
	page
}) => {
	const calls: string[] = [];
	await page.route('**/api/auth/password', (route) => {
		calls.push(route.request().url());
		return route.fulfill({ status: 204, body: '' });
	});

	await page.goto('/settings/profile');
	await page.getByLabel('Current password').fill(PASSWORD);
	await page.getByLabel('New password', { exact: true }).fill('A-brand-new-One-9');
	await page.getByLabel('New password again').fill('a-different-typo-9');
	await page.getByRole('button', { name: 'Save password' }).click();

	await expect(page.getByText("The two new passwords don't match.")).toBeVisible();
	expect(calls, 'the mismatch was sent to the server instead of caught here').toEqual([]);
});
