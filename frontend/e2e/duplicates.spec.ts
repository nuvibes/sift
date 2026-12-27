import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { type Page } from '@playwright/test';
import { size } from '../src/lib/library/facts';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { reread } from './routes';
import { MEDIA, removePhotos, watchFolder, type SeededFolder } from './seed';

/* Organize > Duplicates, from two real files to one: a clip and a RE-ENCODE of it, never a byte
 * copy, which the library would hold as one file in two places and never ask about here. */

const BUNDLED = fileURLToPath(
	new URL(`../../vendor/bin/ffmpeg${process.platform === 'win32' ? '.exe' : ''}`, import.meta.url)
);
const FFMPEG = existsSync(BUNDLED) ? BUNDLED : 'ffmpeg';

function ffmpeg(...args: string[]): void {
	execFileSync(FFMPEG, ['-hide_banner', '-loglevel', 'error', '-y', ...args]);
}

/** The clip and its smaller re-encode, made in a folder of their own. `seed` draws the picture, so
 *  no two runs on one server make files that look alike. */
function makeTheClips(directory: string, clip: string, again: string, seed: number): void {
	mkdirSync(directory, { recursive: true });
	const video = ['-c:v', 'libx264', '-pix_fmt', 'yuv420p'];
	const drawn = `life=size=16x9:rate=1:random_seed=${seed},fps=24,scale=640:360:flags=neighbor`;
	ffmpeg('-f', 'lavfi', '-i', drawn, '-t', '6', ...video, '-crf', '16', join(directory, clip));
	ffmpeg('-i', join(directory, clip), ...video, '-crf', '30', join(directory, again));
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

test('Delete other copies on this page keeps the marked file and deletes its re-encode', async ({
	page
}) => {
	test.setTimeout(180_000);
	await signInAsAdmin(page);
	const stamp = Date.now();
	const clip = `${stamp}.mp4`;
	const again = `${stamp}-small.mp4`;
	const directory = join(MEDIA, `duplicates-${stamp}`);
	makeTheClips(directory, clip, again, stamp % 2 ** 32);
	const freed = size(statSync(join(directory, again)).size);
	expect(statSync(join(directory, again)).size).toBeLessThan(statSync(join(directory, clip)).size);

	let seeded: SeededFolder | undefined;
	try {
		seeded = await watchFolder(page, directory, 2);
		expect(seeded.assetIds).toHaveLength(2);
		await onlyOurs(page, seeded.assetIds);

		await page.goto('/organize/duplicates');
		const group = page.locator('.groups > li');
		const scan = page.getByRole('button', { name: 'Scan for duplicates now' });
		/* Compared once both are fingerprinted: by the press the empty page offers, or by the pass
		   that runs by itself after an import, whichever is first. */
		await expect(async () => {
			await expect(group.or(scan)).toBeVisible({ timeout: 5_000 });
			if (await group.isVisible()) return;
			await scan.click({ timeout: 2_000 });
			await expect(group).toBeVisible({ timeout: 5_000 });
		}).toPass({ timeout: 120_000 });

		await expect(group).toHaveCount(1);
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
		const names: string[] = [];
		for (const id of seeded.assetIds) {
			const one = await page.request.get(`/api/assets/${id}`);
			if (one.ok()) names.push(String((await one.json()).original_filename));
			else expect(one.status()).toBe(404);
		}
		expect(names).toEqual([clip]);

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
