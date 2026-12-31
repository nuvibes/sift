import { mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { type Locator, type Page } from '@playwright/test';
import { signInAsAdmin } from './admin';
import { MEDIA } from './own';
import { csrfOf, removePhotos, watchFolder, type SeededFolder } from './seed';
import { expect, test } from './test';

/*
 * A large folder deleted from its menu on Browse, against the real server and real files: the task
 * takes the files that were in it and the folder itself, and nothing beside it.
 */

const PHOTO = readFileSync(
	fileURLToPath(
		new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.jpg', import.meta.url)
	)
);

/** `count` files of their own bytes, in a folder of the media area. */
function fill(directory: string, stem: string, count: number): void {
	mkdirSync(directory, { recursive: true });
	for (let at = 0; at < count; at += 1) {
		writeFileSync(
			join(directory, `${stem}-${String(at).padStart(3, '0')}.jpg`),
			Buffer.concat([PHOTO, Buffer.from(`${directory}-${stem}-${at}`)])
		);
	}
}

type Listed = { id: string; name: string; root_id: string; parent_id: string | null };

/** The folders inside this library folder, by name, as the server lists them. */
async function inside(page: Page, seeded: SeededFolder): Promise<Record<string, string>> {
	const tree = await page.request.get(`/api/library/folders?root=${seeded.rootId}`);
	const folders = ((await tree.json()).folders ?? []) as Listed[];
	return Object.fromEntries(
		folders.filter((one) => one.parent_id !== null).map((one) => [one.name, one.id])
	);
}

/** How many files the server lists in a folder. */
async function filesIn(page: Page, folderId: string): Promise<number> {
	const answer = await page.request.get(`/api/assets?in=${folderId}&limit=1`);
	return answer.ok() ? Number((await answer.json()).total) : -1;
}

/** A library folder holding `harbor`, `count` files, and `harbor2` beside it, three. */
async function seedHarbor(page: Page, holder: string, count: number): Promise<SeededFolder> {
	const directory = join(MEDIA, holder);
	fill(directory, 'beside', 1);
	fill(join(directory, 'harbor'), 'in', count);
	fill(join(directory, 'harbor2'), 'next', 3);
	const seeded = await watchFolder(page, directory, 1);
	await expect
		.poll(async () => filesIn(page, (await inside(page, seeded)).harbor ?? ''), {
			timeout: 120_000,
			message: 'the files of the folder never reached the library'
		})
		.toBe(count);
	await expect.poll(async () => filesIn(page, (await inside(page, seeded)).harbor2 ?? '')).toBe(3);
	// A file Sift is reading is held open on Windows, and a delete rightly leaves it.
	const stopped = await page.request.post('/api/jobs/cancel-all', {
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect(stopped.ok(), `could not stop the reading: ${await stopped.text()}`).toBeTruthy();
	return seeded;
}

/** Ask for the folder's delete from its menu; the question, open. */
async function askToDelete(page: Page, holder: string): Promise<Locator> {
	await page.goto('/browse');
	await page.getByRole('button', { name: 'Folders' }).click();
	await page.getByRole('button', { name: holder, exact: true }).click();
	const folder = page.getByRole('button', { name: 'harbor', exact: true });
	await expect(folder).toBeVisible();
	await folder.click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Delete' }).click();
	const sheet = page.getByRole('alertdialog');
	await expect(sheet).toContainText('Delete harbor?');
	return sheet;
}

const rowOf = (page: Page, words: string): Locator =>
	page.getByRole('row').filter({ hasText: words }).last();

for (const [width, height] of [
	[2286, 1200],
	[420, 900]
] as const) {
	test(`a folder of more files than a press waits for goes as a task, ${width} wide`, async ({
		page
	}) => {
		test.setTimeout(240_000);
		await page.setViewportSize({ width, height });
		await signInAsAdmin(page);
		const holder = `delete-${width}`;
		const seeded = await seedHarbor(page, holder, 45);
		try {
			const sheet = await askToDelete(page, holder);
			await expect(sheet).toContainText(
				"This permanently deletes 45 files from your disk. They don't go to the Recycle Bin, so you can't restore them."
			);

			// Cancel in the question leaves everything.
			await sheet.getByRole('button', { name: 'Cancel' }).click();
			await expect(sheet).toBeHidden();
			expect(readdirSync(join(seeded.directory, 'harbor'))).toHaveLength(45);

			await (await askToDelete(page, holder)).getByRole('button', { name: 'Delete' }).click();
			await expect(
				page.getByText('Deleting harbor and 45 files. You can follow it in Activity.')
			).toBeVisible();

			await expect
				.poll(async () => Object.keys(await inside(page, seeded)), { timeout: 60_000 })
				.toEqual(['harbor2']);
			expect(readdirSync(seeded.directory).sort()).toEqual(['beside-000.jpg', 'harbor2']);
			expect(readdirSync(join(seeded.directory, 'harbor2'))).toHaveLength(3);
			expect(await filesIn(page, (await inside(page, seeded)).harbor2)).toBe(3);
			// The page it was deleted from follows by itself.
			await expect(page.getByRole('button', { name: 'harbor', exact: true })).toHaveCount(0);
			await expect(page.getByRole('button', { name: 'harbor2', exact: true })).toBeVisible();

			await page.goto('/settings/tasks?show=now');
			const row = rowOf(page, 'Delete harbor and the 45 files inside');
			await row.getByRole('button', { name: /^Show more/ }).click();
			await expect(page.getByText('Deleted 45 files from disk.')).toBeVisible();

			await page.goto('/settings/tasks?show=history#activity.history');
			await expect(page.getByText('deleted 45 files from the disk').first()).toBeVisible();
		} finally {
			await removePhotos(page, seeded);
		}
	});
}
