import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { REGISTRY_HOME, resolveAddress, settingsPath } from '../src/lib/settings-ui/sections';
import { signInAsAdmin } from './admin';
import { removePhotos, seedPhotos } from './seed';

function row(page: Page, key: string) {
	return page.locator(`[id="${key}"]`);
}

async function rung(page: Page, key: string) {
	const one = row(page, key);
	await expect(one).toBeVisible({ timeout: 15_000 });
	await expect(one).toHaveAttribute('data-sift-found', '', { timeout: 15_000 });
	await expect(one).toBeInViewport();
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1600, height: 1000 });
});

test('a SettingLink in a sentence opens the pane and rings the row', async ({ page }) => {
	await page.route('**/api/assets/d1', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				id: 'd1',
				media_type: 'video',
				width: 1280,
				height: 720,
				duration_ms: 12_000,
				favorite: false,
				rating: null,
				concealed: false,
				enriched_by: [],
				playback_repair: 'off',
				original_filename: 'clip.mp4'
			})
		})
	);
	await page.route('**/api/assets/d1/plan*', (route) => route.fulfill({ status: 404 }));
	await page.goto('/asset/d1');
	const link = page
		.getByRole('dialog', { name: 'clip.mp4' })
		.getByRole('link', { name: 'Open the setting' })
		.first();
	await expect(link).toBeAttached({ timeout: 15_000 });
	await link.dispatchEvent('click');

	await expect(page).toHaveURL(/\/settings\/tasks#performance\.repair_playback\b/);
	await rung(page, 'performance.repair_playback');
});

test('a search result opens the pane it lands on and rings the row', async ({ page }) => {
	await page.goto('/settings/appearance');
	await page.locator('.search-slot input').fill('play the next file after');
	await page.locator('[aria-label="Search results"] .under button').first().click();

	await expect(page).toHaveURL(/\/settings\/playback#theater\.timer_seconds\b/);
	await rung(page, 'theater.timer_seconds');
});

test('an address typed or bookmarked rings its row on arrival', async ({ page }) => {
	await page.goto('/settings/editing#editing.delete.ask');

	await rung(page, 'editing.delete.ask');
});

test('a RETIRED section lands on the pane that inherited it, rewrites the address, and rings', async ({
	page
}) => {
	await page.goto('/settings/theater#theater.layout');

	await expect(page).toHaveURL(/\/settings\/playback#theater\.layout\b/);
	await rung(page, 'theater.layout');
});

test('a retired section that became a TAB lands on that tab', async ({ page }) => {
	await page.goto('/settings/ledger');

	await expect(page).toHaveURL(/\/settings\/tasks\?show=history\b/);
	await expect(page.getByRole('tab', { name: 'App History', selected: true })).toBeVisible();
});

test('a row on a pane still LOADING long past six seconds is rung once it is drawn', async ({
	page
}) => {
	await page.route('**/api/settings', async (route) => {
		await new Promise((settle) => setTimeout(settle, 8000));
		await route.continue();
	});
	await page.goto('/settings/performance#performance.repair_playback');

	await expect(page).toHaveURL(/\/settings\/tasks#performance\.repair_playback\b/);
	await rung(page, 'performance.repair_playback');
});

test('a row on a SUB-PAGE opens the sub-page and rings it', async ({ page }) => {
	await page.goto('/settings/stash-boxes#enrich.person.name');

	await rung(page, 'enrich.person.name');
});

test("a task's When, chosen in its row's menu, opens that menu", async ({ page }) => {
	await page.goto('/settings/schedule#tasks.duplicates.when');

	await rung(page, 'tasks.duplicates.when');
	const door = row(page, 'tasks.duplicates.when').locator(
		'[data-setting-door] [aria-haspopup="menu"]'
	);
	await expect(door).toHaveAttribute('aria-expanded', 'true');
	await expect(page.getByRole('menu')).toBeVisible();
	await page.getByRole('menuitem', { name: 'When to run' }).click();
	await expect(page.getByRole('menuitemradio', { checked: true })).toBeVisible();
});

test('a task row named on the old Activity address opens the Tasks tab and rings it', async ({
	page
}) => {
	await page.goto('/settings/jobs#tasks.duplicates.when');

	await expect(page).toHaveURL(/\/settings\/tasks\?show=now#tasks\.duplicates\.when\b/);
	await rung(page, 'tasks.duplicates.when');
	await expect(page.getByRole('tab', { name: 'Tasks', selected: true })).toBeVisible();
});

const MOVED: { what: string; old: string; lands: string; key: string }[] = [
	{
		what: 'a recognition switch, on its own pane',
		old: '/settings/tasks#faces.enabled',
		lands: '/settings/faces#faces.enabled',
		key: 'faces.enabled'
	},
	{
		what: 'the backup schedule, on Backup and restore',
		old: '/settings/schedule#tasks.backup.when',
		lands: '/settings/backup#tasks.backup.when',
		key: 'tasks.backup.when'
	},
	{
		what: "a folder's own import settings, on Folders",
		old: '/settings/importing#importing.folders',
		lands: '/settings/library#importing.folders',
		key: 'importing.folders'
	},
	{
		what: 'what guests can do, on User Management',
		old: '/settings/privacy#guests.can_change_sign_in',
		lands: '/settings/users#guests.can_change_sign_in',
		key: 'guests.can_change_sign_in'
	},
	{
		what: 'network sharing, in Reaching Sift on Privacy and Security',
		old: '/settings/general#privacy.network_sharing',
		lands: '/settings/privacy#privacy.network_sharing',
		key: 'privacy.reaching'
	},
	{
		what: 'the libraries, on General',
		old: '/settings/backup#backup.switcher',
		lands: '/settings/general#general.libraries',
		key: 'general.libraries'
	},
	{
		what: 'the swap tunnel, on Swaps',
		old: '/settings/sites#sites.swap_join',
		lands: '/settings/swaps#swaps.default_tunnel',
		key: 'swaps.default_tunnel'
	}
];

for (const move of MOVED) {
	test(`an old address lands on its new home: ${move.what}`, async ({ page }) => {
		const seeded = await seedPhotos(page, 'linked', 1);
		try {
			await page.goto(move.old);

			await expect(page).toHaveURL(
				new RegExp(`${move.lands.replace(/[.?]/g, '\\$&')}(?![\\w/.-])`)
			);
			await rung(page, move.key);
		} finally {
			await removePhotos(page, seeded);
		}
	});
}

const NOT_ON_THE_PAGE = "That setting isn't on this page.";

function declaredRows(): { section: string; key: string }[] {
	const here = dirname(fileURLToPath(import.meta.url));
	const folder = join(here, '..', 'src', 'lib', 'settings-ui');
	const found: { section: string; key: string }[] = [];
	for (const file of readdirSync(folder).filter((name) => name.endsWith('.search.ts'))) {
		const text = readFileSync(join(folder, file), 'utf8');
		for (const block of text.matchAll(/\{[^{}]*\}/g)) {
			const key = block[0].match(/\bkey:\s*'([^']+)'/)?.[1];
			const section = block[0].match(/\bsection:\s*'([^']+)'/)?.[1];
			if (key && section) found.push({ section, key });
		}
	}
	return found;
}

async function arrives(lit: Locator): Promise<boolean> {
	try {
		await expect(lit).toBeInViewport({ timeout: 5_000 });
		return true;
	} catch {
		return false;
	}
}

test('every address settings gives out lands on a row that is seen, or says why not', async ({
	page
}) => {
	test.setTimeout(15 * 60_000);
	const seeded = await seedPhotos(page, 'linked', 1);
	const answer = await page.request.get('/api/settings');
	const { sections } = (await answer.json()) as {
		sections: { name: string; settings?: { key: string; label?: string }[] }[];
	};
	const registered = sections.flatMap((one) =>
		(one.settings ?? [])
			.filter((entry) => entry.label)
			.map((entry) => ({
				section: REGISTRY_HOME[one.name] ?? one.name.toLowerCase(),
				key: entry.key
			}))
	);
	const walked = new Set<string>();
	const unseen: string[] = [];
	for (const named of [...registered, ...declaredRows()]) {
		const to = resolveAddress(named.section, named.key);
		const address = settingsPath(to);
		if (walked.has(address)) continue;
		walked.add(address);
		await page.goto('about:blank');
		await page.goto(address);
		const lit = page.locator('[data-sift-found]').first();
		const said = page.locator('.toast .message').first();
		await expect(lit.or(said).first(), `${address}: nothing rung or said`).toBeVisible({
			timeout: 20_000
		});
		if (await said.isVisible()) {
			const sentence = (await said.textContent()) ?? '';
			if (sentence.includes(NOT_ON_THE_PAGE)) unseen.push(`${address}: ${sentence}`);
			continue;
		}
		const ownRow = row(page, to.key ?? '');
		const litId = await page.evaluate(
			() => document.querySelector('[data-sift-found]')?.id || null
		);
		const rungRow = litId ? row(page, litId).first() : lit;
		if ((await ownRow.count()) > 0 && !(await ownRow.first().isVisible()))
			unseen.push(`${address}: rung and not visible`);
		else if (!(await lit.isVisible())) unseen.push(`${address}: rung and hidden`);
		else if (!(await arrives(rungRow))) unseen.push(`${address}: rung off screen`);
	}
	await removePhotos(page, seeded);
	expect(walked.size).toBeGreaterThan(150);
	expect(unseen).toEqual([]);
});
