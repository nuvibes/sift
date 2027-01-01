import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { rewrite } from './routes';

const WAITING = 30;
const ANSWERED = 5;

type Ask = { state: string; offset: number; limit: number };

function match(state: 'waiting' | 'answered', at: number) {
	const name = `${state}-row-${String(at).padStart(2, '0')}`;
	return {
		art: null,
		asset_id: `${state}-asset-${at}`,
		box_id: 'box-1',
		box_name: 'Example Box',
		changes: [],
		creates: [],
		decided_at: state === 'answered' ? 1_700_000_000_000 : null,
		found_at: 1_700_000_000_000,
		grade: 'strong',
		record: {
			confidence: 1,
			disambiguation: null,
			every_word: true,
			extra: {},
			fields: { title: name },
			file_count: null,
			icon_slug: null,
			image_url: null,
			name,
			remote_id: `remote-${state}-${at}`,
			source_id: 'box-1',
			source_name: 'Example Box',
			subject: 'scene'
		},
		remote_id: `remote-${state}-${at}`,
		state: state === 'answered' ? 'confirmed' : 'pending'
	};
}

async function withTaggerQueue(page: Page): Promise<void> {
	await page.route('**/api/workbench', (route) =>
		rewrite<{ queues: Record<string, unknown>[] }>(route, (board) => {
			if (!board.queues.some((queue) => queue.name === 'tagger') && board.queues.length > 0) {
				board.queues.push({
					...board.queues[0],
					name: 'tagger',
					title: 'Files recognized by a stash-box',
					count: WAITING
				});
			}
		})
	);
}

function servePile(page: Page): Ask[] {
	void withTaggerQueue(page);
	const asks: Ask[] = [];
	void page.route('**/api/stash-boxes/matches?*', async (route) => {
		const url = new URL(route.request().url());
		const state = url.searchParams.get('state') ?? 'waiting';
		const offset = Number(url.searchParams.get('offset') ?? '0');
		const limit = Number(url.searchParams.get('limit') ?? '24');
		asks.push({ state, offset, limit });
		const total = state === 'answered' ? ANSWERED : WAITING;
		const count = Math.max(0, Math.min(limit, total - offset));
		await route.fulfill({
			json: {
				answered: ANSWERED,
				total,
				offset,
				matches: Array.from({ length: count }, (_, i) =>
					match(state === 'answered' ? 'answered' : 'waiting', offset + i)
				)
			}
		});
	});
	return asks;
}

async function readout(page: Page): Promise<string> {
	const where = page.locator('.frame-footer button.where');
	await expect(where).toBeVisible();
	return (await where.innerText()).replace(/\s+/g, ' ').trim();
}

test('Waiting and Answered are two states of one pile, each with its own pages', async ({
	page
}) => {
	const asks = servePile(page);
	await signInAsAdmin(page);
	await page.goto('/organize/tagger');

	const waiting = page.getByRole('link', { name: 'Waiting', exact: true });
	const answered = page.getByRole('link', { name: 'Answered', exact: true });
	await expect(waiting).toBeVisible();
	await expect(answered).toBeVisible();

	await expect(page.getByRole('main').getByText('waiting-row-00').first()).toBeVisible();
	await expect.poll(() => readout(page)).toMatch(/^1-24 of 30/);
	expect(asks.at(-1)).toMatchObject({ state: 'waiting', offset: 0 });

	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(page.getByRole('main').getByText('waiting-row-24').first()).toBeVisible();
	await expect.poll(() => readout(page)).toMatch(/^25-30 of 30/);
	expect(asks.at(-1)).toMatchObject({ state: 'waiting', offset: 24 });

	await answered.click();
	await expect.poll(() => new URL(page.url()).searchParams.get('show')).toBe('answered');
	await expect(page.getByRole('main').getByText('answered-row-00').first()).toBeVisible();
	await expect(page.getByText('waiting-row-24')).toHaveCount(0);
	await expect.poll(() => readout(page)).toMatch(/^1-5 of 5/);
	expect(asks.at(-1)).toMatchObject({ state: 'answered', offset: 0 });

	await waiting.click();
	await expect(page).toHaveURL(/\/organize\/tagger(\?|$)/);
	await expect.poll(() => new URL(page.url()).searchParams.get('show')).toBeNull();
	await expect(page.getByRole('main').getByText('waiting-row-00').first()).toBeVisible();
	expect(asks.at(-1)).toMatchObject({ state: 'waiting', offset: 0 });
});
