import type { Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { holdPictures, type Door } from './held-pictures';
import { agreed } from './settled';

/*
 * A press asks for its own list while the pictures of the wall it leaves are still coming. Every
 * picture here waits until the test lets it go, so a list that queues behind one never comes: the
 * test reads order, not time.
 */

const LISTED = { waiting: 240, small: 900 };

function groups(url: URL) {
	const show = url.searchParams.get('show') === 'small' ? 'small' : 'waiting';
	const limit = Number(url.searchParams.get('limit') ?? '24');
	const from = url.searchParams.get('from');
	const offset = from ? Number(from.split('-')[1]) : Number(url.searchParams.get('offset') ?? '0');
	const total = LISTED[show];
	return {
		items: Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, at) => ({
			kind: 'group',
			id: `${show}-${offset + at}`,
			size: 12,
			status: 'open',
			faces: Array.from({ length: 12 }, (_one, face) => ({
				track_id: `${show}-${offset + at}-${face}`,
				asset_id: `file-${offset + at}`,
				art: null,
				locked: false
			}))
		})),
		total,
		offset,
		small_groups: LISTED.small
	};
}

function person(at: number) {
	return {
		id: `p${at}`,
		name: `Person ${at}`,
		vault: false,
		asset_count: 3,
		cover_asset_id: `file-${at}`,
		cover_track_id: null,
		favorite: false,
		rating: null,
		shared: false,
		restricted: false
	};
}

/** A photo on Browse. */
function photo(at: number) {
	return {
		id: `a${at}`,
		media_type: 'image',
		width: 1000,
		height: 1000,
		duration_ms: null,
		favorite: false,
		rating: null,
		concealed: false,
		thumb: `a${at}`
	};
}

/** The one pile this opens, as the board names it: face recognition itself stays as it is. */
const PILE = {
	name: 'faces-to-name',
	title: 'Unnamed faces',
	decision: 'Say who a group of faces is.',
	purpose: 'Faces that look like one person, for you to name.',
	icon: 'group',
	count: LISTED.waiting,
	verb: 'groups to name',
	verb_one: 'group to name',
	band: 'decision',
	group: null,
	group_title: null,
	pending: true,
	preview: []
};

/** Rows of a paged list, from where the request says. */
function paged(url: URL, total: number, row: (at: number) => unknown) {
	const limit = Number(url.searchParams.get('limit') ?? '24');
	const after = url.searchParams.get('after');
	const offset = after ? Number(after.slice(1)) + 1 : Number(url.searchParams.get('offset') ?? '0');
	const count = Math.max(0, Math.min(limit, total - offset));
	return {
		items: Array.from({ length: count }, (_, at) => row(offset + at)),
		total,
		limit,
		offset
	};
}

/** Held by a test that looks at the screen before a list has answered. */
let listHeld: Promise<void> | null = null;

async function answer(url: URL): Promise<unknown> {
	switch (url.pathname) {
		case '/api/workbench':
			return { queues: [PILE] };
		case '/api/faces/to-check':
			await listHeld;
			return groups(url);
		case '/api/people':
			return url.searchParams.has('limit') ? paged(url, 900, person) : undefined;
		case '/api/assets':
			return paged(url, 900, photo);
		default:
			return undefined;
	}
}

let door: Door;

test.beforeEach(async ({ page }) => {
	listHeld = null;
	door = await holdPictures(answer);
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1920, height: 1080 });
});

test.afterEach(async () => {
	await door.close();
});

/** The reads of one list since the last `forget`. */
function readsOf(path: string): URL[] {
	return door.reads().filter((url) => url.pathname === path);
}

function groupsAsked(): string[] {
	return readsOf('/api/faces/to-check').map(
		(url) => `${url.searchParams.get('show')} at ${url.searchParams.get('offset')}`
	);
}

const card = (page: Page, group: string) => page.locator(`a.faces[href*="${group}"]`).first();
const pager = (page: Page) => page.getByRole('button', { name: 'Go to a position' });
const smallGroups = (page: Page) => page.getByRole('link', { name: '900 small groups' });

/** The groups wall open and still: its page measured and read whole, its pictures waiting. */
async function openGroups(page: Page): Promise<void> {
	await page.goto(`${door.at}/organize/faces-to-name`);
	await expect(card(page, 'waiting-0')).toBeVisible();
	await expect.poll(() => door.held().length).toBeGreaterThan(0);
	await agreed(page, async () => [door.held().length, await pager(page).innerText()]);
	door.forget();
}

/** Keeps the next list from answering until the returned call. */
function holdList(): () => void {
	let release = () => {};
	listHeld = new Promise((done) => (release = done));
	return release;
}

test('the small groups are asked for while the pictures of the wall being left are still coming', async ({
	page
}) => {
	await openGroups(page);
	await smallGroups(page).click();

	await expect.poll(groupsAsked).toContain('small at 0');
	await expect(card(page, 'small-0')).toBeVisible();
	// The wall that was left holds no connection: its pictures stopped.
	await expect.poll(() => door.held().filter((path) => path.includes('waiting-'))).toEqual([]);

	door.forget();
	await page.getByRole('link', { name: 'Back to the groups' }).click();
	await expect.poll(groupsAsked).toContain('waiting at 0');
	await expect(card(page, 'waiting-0')).toBeVisible();
});

test('between a press and its answer nothing of the old list stands under the new name', async ({
	page
}) => {
	await openGroups(page);
	let release = holdList();
	await smallGroups(page).click();
	await expect(page.getByRole('link', { name: 'Back to the groups' })).toBeVisible();
	await expect(page.locator('a.faces')).toHaveCount(0);
	await expect(page.getByRole('status', { name: 'Loading' })).toBeVisible();
	await expect(pager(page)).toHaveText('');
	release();
	await expect(card(page, 'small-0')).toBeVisible();
	await expect(page.getByRole('status', { name: 'Loading' })).toHaveCount(0);
	await expect(pager(page)).toContainText('of 900 small groups');

	// A page turn keeps the total, which is this list's, and takes the old page down.
	release = holdList();
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(page.locator('a.faces')).toHaveCount(0);
	await expect(pager(page)).toContainText('of 900 small groups');
	release();
	await expect(card(page, 'small-0')).toHaveCount(0);
	await expect(page.locator('a.faces').first()).toBeVisible();
});

test('the People wall turns its page while its pictures are still coming', async ({ page }) => {
	await page.goto(`${door.at}/people`);
	await expect(page.locator('.card').first()).toBeVisible();
	await expect.poll(() => door.held().length).toBeGreaterThan(0);
	await agreed(page, async () => [door.held().length, await pager(page).innerText()]);
	door.forget();
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect.poll(() => readsOf('/api/people').length).toBeGreaterThan(0);
});

test('Browse turns its page while its pictures are still coming', async ({ page }) => {
	await page.goto(`${door.at}/browse`);
	await expect(page.locator('.tile').first()).toBeVisible();
	await expect.poll(() => door.held().length).toBeGreaterThan(0);
	await agreed(page, async () => [door.held().length, await pager(page).innerText()]);
	door.forget();
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect.poll(() => readsOf('/api/assets').length).toBeGreaterThan(0);
});
