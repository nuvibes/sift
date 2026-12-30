import { expect, type Page } from '@playwright/test';
import { signInAsAdmin } from './admin';
import { rewrite } from './routes';
import { removePhotos, seedPhotos } from './seed';
import { test } from './test';

/* Everything a wall matches, over real files: the server keeps the selection, and its task acts on
 * the files. Only the wall's total is made up, as the offer waits for more than 1,000. */

const FILES = 5;

const bar = (page: Page) => page.getByRole('region', { name: 'Selection' });

interface Held {
	id: string;
	favorite: boolean;
}

test('a task acts on every file that matches, less the one unticked', async ({ page }) => {
	test.setTimeout(180_000);
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	const seeded = await seedPhotos(page, `everything-${Date.now()}`, FILES);
	try {
		const tree = await page.request.get(`/api/library/folders?root=${seeded.rootId}`);
		const { folders } = (await tree.json()) as { folders: { id: string; parent_id: unknown }[] };
		const top = folders.find((one) => one.parent_id === null)!.id;
		const held = async () => {
			const answer = await page.request.get(`/api/assets?in=${top}&limit=200`);
			return ((await answer.json()) as { items: Held[] }).items;
		};
		await page.route('**/api/assets?*', (route) =>
			rewrite<{ total: number }>(route, (wall) => (wall.total = 1001))
		);

		await page.goto(`/browse?folders=${top}`);
		const tiles = page.locator('.tile');
		await expect(tiles).toHaveCount(FILES);
		const everything = async () => {
			await tiles.first().click({ modifiers: ['ControlOrMeta'] });
			await bar(page).getByRole('button', { name: 'Select all 1,001' }).click();
			await expect(bar(page)).toContainText(`${FILES} files selected`);
		};

		await everything();
		await tiles.first().click();
		await expect(bar(page)).toContainText(`${FILES - 1} files selected`);
		await bar(page).getByRole('button', { name: 'Add to' }).click();
		await page.getByRole('menuitem', { name: 'Favorites' }).click();
		await expect(bar(page)).toBeHidden();
		// The task takes the next free worker, and the photos' own import may hold them all.
		await expect(page.locator('.toast .message')).toHaveText(
			`Updated Favorites for ${FILES - 1} files`,
			{ timeout: 60_000 }
		);
		expect((await held()).filter((one) => one.favorite)).toHaveLength(FILES - 1);

		/* A tag on all of them is ticked, and a press on it takes it off all of them. */
		const name = `low sun ${Date.now()}`;
		await everything();
		await bar(page).getByRole('button', { name: 'Add to' }).click();
		await page.getByRole('menuitem', { name: 'Tag', exact: true }).click();
		const list = page.locator('.pick');
		await list.locator('input').fill(name);
		await list.getByRole('menuitem', { name: `Create ${name}` }).click();
		await expect(page.locator('.toast .message').last()).toHaveText(
			`Added the tag ${name} to ${FILES} files`,
			{ timeout: 60_000 }
		);
		const tagged = async () => {
			const answer = await page.request.get('/api/assets', { params: { tags: name } });
			return ((await answer.json()) as { total: number }).total;
		};
		expect(await tagged()).toBe(FILES);
		await expect(bar(page)).toBeHidden();
		await everything();
		await bar(page).getByRole('button', { name: 'Add to' }).click();
		await page.getByRole('menuitem', { name: 'Tag', exact: true }).click();
		const row = list.getByRole('menuitemcheckbox', { name });
		await expect(row).toBeChecked();
		await row.click();
		await expect.poll(tagged, { timeout: 60_000 }).toBe(0);
		await expect(bar(page)).toBeHidden();

		await everything();
		await bar(page).getByRole('button', { name: 'Remove' }).click();
		await page.getByRole('button', { name: 'Remove from Sift' }).click();
		await expect.poll(async () => (await held()).length, { timeout: 60_000 }).toBe(0);
	} finally {
		await page.unrouteAll({ behavior: 'ignoreErrors' });
		await removePhotos(page, seeded);
	}
});
