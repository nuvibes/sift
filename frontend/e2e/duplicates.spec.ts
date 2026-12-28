import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { type Locator, type Page } from '@playwright/test';
import { size } from '../src/lib/library/facts';
import { expect, test } from './test';
import { signIn, signInAsAdmin } from './admin';
import { reread } from './routes';
import { csrfOf, MEDIA, removePhotos, watchFolder, type SeededFolder } from './seed';

/* Organize > Duplicates, from two real files to one: a clip and a RE-ENCODE of it, never a byte
 * copy, which the library would hold as one file in two places and never ask about here. */

const BUNDLED = fileURLToPath(
	new URL(`../../vendor/bin/ffmpeg${process.platform === 'win32' ? '.exe' : ''}`, import.meta.url)
);
const FFMPEG = existsSync(BUNDLED) ? BUNDLED : 'ffmpeg';

function ffmpeg(...args: string[]): void {
	execFileSync(FFMPEG, ['-hide_banner', '-loglevel', 'error', '-y', ...args]);
}

/** The clip and its smaller re-encodes, made in a folder of their own. `seed` draws the picture, so
 *  no two runs on one server make files that look alike. */
function makeTheClips(directory: string, clip: string, again: string[], seed: number): void {
	mkdirSync(directory, { recursive: true });
	const video = ['-c:v', 'libx264', '-pix_fmt', 'yuv420p'];
	const drawn = `life=size=16x9:rate=1:random_seed=${seed},fps=24,scale=640:360:flags=neighbor`;
	ffmpeg('-f', 'lavfi', '-i', drawn, '-t', '6', ...video, '-crf', '16', join(directory, clip));
	for (const [at, name] of again.entries())
		ffmpeg('-i', join(directory, clip), ...video, '-crf', `${30 - 4 * at}`, join(directory, name));
}

/** The queue as the server has it, less the groups made of other specs' files: a press over the
 *  page must reach only this spec's own. */
async function onlyOurs(page: Page, ids: string[]): Promise<void> {
	await page.route(
		(url) => url.pathname === '/api/dedup/groups',
		async (route) => {
			const url = new URL(route.request().url());
			url.search = '?limit=200';
			const answer = await reread(route, url.href);
			const queue = await answer.json();
			const groups = (queue.groups as { files: { id: string }[] }[]).filter((group) =>
				group.files.every((file) => ids.includes(file.id))
			);
			await route.fulfill({
				response: answer,
				json: { ...queue, groups, total: groups.length, needs_you: 0, offset: 0 }
			});
		}
	);
}

/** Wait for `count` groups holding `files` between them. A comparison takes the files fingerprinted
 *  by then, so the fingerprints are waited for first. Sift makes them as the files land, and they
 *  are not asked for: on a computer never benchmarked, Generate runs the benchmark first, and that
 *  holds every task for minutes. */
async function waitForGroups(page: Page, count: number, files: number): Promise<Locator> {
	const headers = { 'x-csrf-token': await csrfOf(page) };
	await expect
		.poll(
			async () => {
				const queue = await page.request.get('/api/dedup/groups?limit=1');
				return (await queue.json()).awaiting_fingerprint;
			},
			{ timeout: 120_000 }
		)
		.toBe(0);
	const asked = await page.request.post('/api/tasks/duplicates/run', {
		data: { at: 'now' },
		headers
	});
	expect(asked.ok(), await asked.text()).toBeTruthy();
	const groups = page.locator('.groups > li');
	await expect(groups.locator('.file')).toHaveCount(files, { timeout: 30_000 });
	await expect(groups).toHaveCount(count);
	return groups;
}

/** The names the library still holds, of these files. */
async function stillThere(page: Page, ids: string[]): Promise<string[]> {
	const names: string[] = [];
	for (const id of ids) {
		const one = await page.request.get(`/api/assets/${id}`);
		if (one.ok()) names.push(String((await one.json()).original_filename));
		else expect(one.status()).toBe(404);
	}
	return names.sort();
}

test('Delete other copies on this page keeps the marked file and deletes its re-encode', async ({
	page
}) => {
	test.setTimeout(180_000);
	await signInAsAdmin(page);
	const stamp = Date.now();
	const clip = `${stamp}.mp4`;
	const again = `${stamp}-small.mp4`;
	const directory = join(MEDIA, `duplicates-${stamp}`);
	makeTheClips(directory, clip, [again], stamp % 2 ** 32);
	const freed = size(statSync(join(directory, again)).size);
	expect(statSync(join(directory, again)).size).toBeLessThan(statSync(join(directory, clip)).size);

	let seeded: SeededFolder | undefined;
	try {
		seeded = await watchFolder(page, directory, 2);
		expect(seeded.assetIds).toHaveLength(2);
		await onlyOurs(page, seeded.assetIds);

		await page.goto('/organize/duplicates');
		const group = await waitForGroups(page, 1, 2);
		await expect(group.locator('.shape')).toHaveText(`2 files, 1 would be deleted, frees ${freed}`);
		await expect(group.locator('.file')).toHaveCount(2);
		await expect(group.locator('.file.keeping .name')).toHaveText(clip);
		await expect(group.locator('.file:not(.keeping) .name')).toHaveText(again);

		await page.getByRole('button', { name: 'Delete other copies on this page' }).click();
		const asked = page.getByRole('alertdialog');
		await expect(
			asked.getByRole('heading', { name: 'Delete the other copies on this page?', exact: true })
		).toBeVisible();
		await expect(asked).toContainText(
			`Across 1 group, Sift keeps the marked file and permanently deletes the other 1 from your disk, freeing ${freed}. This can't be undone.`
		);
		// The question alone deletes nothing.
		expect(readdirSync(directory).sort()).toEqual([again, clip].sort());

		await asked.getByRole('button', { name: 'Delete other copies', exact: true }).click();
		await expect(page.locator('.toast .message')).toHaveText(
			`Kept ${clip}, and permanently deleted ${again} from your disk`
		);
		await expect(group).toHaveCount(0);

		// On the disk, and in the library.
		expect(readdirSync(directory)).toEqual([clip]);
		expect(await stillThere(page, seeded.assetIds)).toEqual([clip]);

		await page.goto('/settings/tasks?show=history#activity.history');
		const history = page.locator('main, [role=dialog]').last();
		await expect(history).toContainText(`You kept ${clip}, deleted ${again}`);
		await expect(history).toContainText(
			"Of 2 files that look alike, one was kept and 1 was deleted from your disk. Deleting can't be undone."
		);
	} finally {
		await page.unrouteAll({ behavior: 'ignoreErrors' });
		if (seeded) await removePhotos(page, seeded);
	}
});

test('Delete other copies in one group deletes that group alone, and only once it is answered', async ({
	page,
	browser
}) => {
	test.setTimeout(240_000);
	await signInAsAdmin(page);
	const stamp = Date.now();
	const [clip, small, smaller] = [`${stamp}-a.mp4`, `${stamp}-a-small.mp4`, `${stamp}-a-less.mp4`];
	const [other, otherSmall] = [`${stamp}-b.mp4`, `${stamp}-b-small.mp4`];
	const every = [clip, small, smaller, other, otherSmall].sort();
	const directory = join(MEDIA, `duplicates-one-${stamp}`);
	makeTheClips(directory, clip, [smaller, small], stamp % 2 ** 32);
	makeTheClips(directory, other, [otherSmall], (stamp + 1) % 2 ** 32);
	const sizeOf = (name: string) => statSync(join(directory, name)).size;
	const freed = size(sizeOf(clip) + sizeOf(smaller));
	const freedByOther = size(sizeOf(otherSmall));

	let seeded: SeededFolder | undefined;
	let guestId: string | undefined;
	const guests = await browser.newContext();
	try {
		seeded = await watchFolder(page, directory, 5);
		expect(seeded.assetIds).toHaveLength(5);
		await onlyOurs(page, seeded.assetIds);
		await page.setViewportSize({ width: 2286, height: 1200 });
		await page.goto('/organize/duplicates');
		const groups = await waitForGroups(page, 2, 5);
		const mine = groups.filter({ hasText: small });
		const theirs = groups.filter({ hasText: otherSmall });
		await expect(mine.locator('.file')).toHaveCount(3);
		await expect(theirs.locator('.file')).toHaveCount(2);

		// A guest has neither the page's list nor the request behind the press.
		const username = `e2e-copies-${stamp}`;
		const password = 'A-Guest-Passphrase-9';
		const made = await page.request.post('/api/auth/users', {
			data: { username, password },
			headers: { 'x-csrf-token': await csrfOf(page) }
		});
		expect(made.ok(), await made.text()).toBeTruthy();
		guestId = String((await made.json()).id);
		const guest = await guests.newPage();
		expect((await signIn(guest.request, username, password)).ok()).toBeTruthy();
		await guest.goto('/organize/duplicates');
		await expect(guest.getByText("Duplicates couldn't be loaded.")).toBeVisible();
		await expect(
			guest.getByRole('button', { name: /^Delete other copies( and keep|$)/ })
		).toHaveCount(0);
		await expect(
			guest.getByRole('button', { name: 'Delete other copies on this page' })
		).toBeDisabled();
		const asGuest = await guest.request.post('/api/dedup/groups/confirm', {
			data: { groups: [{ ids: seeded.assetIds, keep: seeded.assetIds[0] }] },
			headers: { 'x-csrf-token': await csrfOf(guest) }
		});
		expect(asGuest.status()).toBe(403);

		// Not the copy the rule keeps: the one marked by hand.
		await expect(mine.locator('.file.keeping .name')).toHaveText(clip);
		await mine.getByRole('button', { name: `Keep ${small} instead` }).click();
		const press = mine.getByRole('button', { name: `Delete other copies and keep ${small}` });
		const asked = page.getByRole('alertdialog');
		const question =
			`Sift keeps ${small} and permanently deletes the other 2 files from your disk, ` +
			`freeing ${freed}. This can't be undone.`;

		await press.click();
		await expect(
			asked.getByRole('heading', { name: 'Delete the other copies in this group?', exact: true })
		).toBeVisible();
		await expect(asked).toContainText(question);
		await asked.getByRole('button', { name: 'Cancel', exact: true }).click();
		await expect(asked).toHaveCount(0);
		expect(readdirSync(directory).sort()).toEqual(every);
		expect(await stillThere(page, seeded.assetIds)).toEqual(every);

		await press.click();
		await expect(asked).toContainText(question);
		await asked.getByRole('button', { name: 'Delete other copies', exact: true }).click();
		await expect(page.locator('.toast .message')).toHaveText(
			`Kept ${small}, and permanently deleted 2 files from your disk`
		);
		await expect(groups).toHaveCount(1);
		await expect(theirs).toBeVisible();
		const left = [small, other, otherSmall].sort();
		expect(readdirSync(directory).sort()).toEqual(left);
		expect(await stillThere(page, seeded.assetIds)).toEqual(left);

		// A group of two names the file that goes.
		await theirs
			.getByRole('button', { name: `Delete other copies and keep ${other}`, exact: true })
			.click();
		await expect(asked).toContainText(
			`Sift keeps ${other} and permanently deletes ${otherSmall} from your disk, freeing ${freedByOther}. This can't be undone.`
		);
		await asked.getByRole('button', { name: 'Cancel', exact: true }).click();
		expect(readdirSync(directory).sort()).toEqual(left);

		await page.goto('/settings/tasks?show=history#activity.history');
		const history = page.locator('main, [role=dialog]').last();
		await expect(history).toContainText(`You kept ${small}, deleted `);
		await expect(history).toContainText(
			"Of 3 files that look alike, one was kept and 2 were deleted from your disk. Deleting can't be undone."
		);
	} finally {
		await page.unrouteAll({ behavior: 'ignoreErrors' });
		await guests.close();
		if (guestId !== undefined)
			await page.request.delete(`/api/auth/users/${guestId}`, {
				headers: { 'x-csrf-token': await csrfOf(page) }
			});
		if (seeded) await removePhotos(page, seeded);
	}
});
