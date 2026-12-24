import { type Page } from '@playwright/test';
import { MAX_SHORT } from '../src/lib/settings-ui/columns';
import { SETTINGS_SECTIONS } from '../src/lib/settings-ui/sections';
import { signInAsAdmin } from './admin';
import { stillFor } from './settled';
import { expect, test } from './test';

/* How unlike a section's two empty sides may be, as a share of the pane: a column of links ends
 * where its words do, and a band beside one narrow column is a third of it. */
const LOPSIDED = 0.1;

async function open(page: Page, section: string): Promise<void> {
	await page.goto(`/settings/${section}`);
	const body = page.locator('.section-body').first();
	await expect(body).toBeVisible();
	await expect(body.locator('.bone, [aria-busy="true"]')).toHaveCount(0);
	await stillFor(body, 400);
}

/** The empty width each side of what the section draws, and where the section list stands. */
function sides(page: Page) {
	return page.evaluate(() => {
		const pane = document.querySelector('.measure')!;
		const frame = pane.getBoundingClientRect();
		const end = frame.right - parseFloat(getComputedStyle(pane).paddingInlineEnd);
		const body = document.querySelector('.section-body')!;
		const drawn: DOMRect[] = [];
		const add = (boxes: Iterable<DOMRect>) => {
			for (const box of boxes) if (box.width > 0 && box.height > 0) drawn.push(box);
		};
		const words = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
		while (words.nextNode()) {
			if (words.currentNode.parentElement!.closest('.path-copy')) continue;
			const range = document.createRange();
			range.selectNodeContents(words.currentNode);
			add(range.getClientRects());
		}
		for (const part of body.querySelectorAll('button, input, .row, .separator')) {
			if (!part.closest('.path-copy')) add([part.getBoundingClientRect()]);
		}
		const list = document.querySelector('.sections-slot')!.getBoundingClientRect();
		return {
			left: Math.min(...drawn.map((box) => box.left)) - frame.left,
			right: end - Math.max(...drawn.map((box) => box.right)),
			width: end - frame.left,
			list: [list.left, list.width].map(Math.round).join(' ')
		};
	});
}

test('no section leaves an empty band on one side, and the section list never moves', async ({
	page
}) => {
	test.slow();
	await page.setViewportSize({ width: 1920, height: 1200 });
	await signInAsAdmin(page);
	const lopsided: string[] = [];
	const lists = new Set<string>();
	for (const { id } of SETTINGS_SECTIONS) {
		await open(page, id);
		const { left, right, width, list } = await sides(page);
		if (Math.abs(left - right) > width * LOPSIDED) {
			lopsided.push(`${id}: ${Math.round(left)} left, ${Math.round(right)} right`);
		}
		lists.add(list);
	}
	expect(lopsided).toEqual([]);
	expect([...lists]).toHaveLength(1);
});

interface Ends {
	/** The middle of each column's first line of words. */
	first: [number, number];
	/** How far down each column runs. */
	foot: [number, number];
}

/** Where each of a section's two columns starts and ends, or nothing where it has one. */
function ends(page: Page): Promise<Ends | null> {
	return page.evaluate(() => {
		const body = document.querySelector<HTMLElement>('.section-body')!;
		const second = body.querySelector('[data-column-start]')?.getBoundingClientRect().left;
		if (second === undefined) return null;
		const across = [
			...body.querySelectorAll('.settings-title, .held-note, .across-columns, .lede')
		].filter((one) => getComputedStyle(one).columnSpan === 'all');
		const foot: [number, number] = [0, 0];
		const first: [number, number] = [Infinity, Infinity];
		const words = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
		while (words.nextNode()) {
			const holder = words.currentNode.parentElement!;
			if (holder.closest('.path-copy') || across.some((wide) => wide.contains(holder))) continue;
			// A list that scrolls ends where its box does.
			let end = Infinity;
			for (let at = holder; at !== body; at = at.parentElement!) {
				if (getComputedStyle(at).overflowY !== 'visible') {
					end = Math.min(end, at.getBoundingClientRect().bottom);
				}
			}
			const range = document.createRange();
			range.selectNodeContents(words.currentNode);
			for (const box of range.getClientRects()) {
				if (box.width === 0 || box.height === 0) continue;
				const column = box.left < second ? 0 : 1;
				foot[column] = Math.max(foot[column], Math.min(box.bottom, end));
				// A glyph is taller than the words beside it, so it says nothing of their line.
				if (!holder.closest('.icon')) {
					first[column] = Math.min(first[column], (box.top + box.bottom) / 2);
				}
			}
		}
		return { first, foot };
	});
}

/** How far apart the two columns' first lines may stand: a name is set smaller than a heading. */
const LEVEL = 2;

test("a section's two columns start level, the longer one first", async ({ page }) => {
	test.slow();
	await page.setViewportSize({ width: 1920, height: 1200 });
	await signInAsAdmin(page);
	const wrong: string[] = [];
	const uneven: string[] = [];
	let measured = 0;
	for (const { id } of SETTINGS_SECTIONS) {
		await open(page, id);
		for (const width of [1600, 1920, 2286]) {
			await page.setViewportSize({ width, height: 1200 });
			await stillFor(page.locator('.section-body').first(), 200);
			const columns = await ends(page);
			if (!columns) continue;
			measured += 1;
			const { first, foot } = columns;
			if (foot[0] < foot[1] - MAX_SHORT) {
				wrong.push(`${id} at ${width}: ${foot.map(Math.round).join(' beside ')}`);
			}
			if (Math.abs(first[0] - first[1]) > LEVEL) {
				uneven.push(`${id} at ${width}: ${first.join(' beside ')}`);
			}
		}
	}
	expect(measured).toBeGreaterThan(30);
	expect(wrong).toEqual([]);
	expect(uneven).toEqual([]);
});

test('a group stays in its column when a fold above it opens', async ({ page }) => {
	await page.setViewportSize({ width: 1920, height: 1200 });
	await signInAsAdmin(page);
	await open(page, 'playback');
	const start = page.locator('[data-column-start]');
	await expect(start).toHaveCount(1);
	const name = await start.innerText();
	// On the page rather than the screen: a press scrolls a fold into view.
	const place = () =>
		start.evaluate((one) => {
			const [at, body] = [one, one.closest('.section-body')!].map((e) => e.getBoundingClientRect());
			return [at.left - body.left, at.top - body.top].map(Math.round);
		});
	const before = await place();
	const folds = page.locator('.section-body details > summary');
	expect(await folds.count()).toBeGreaterThan(2);
	for (const fold of await folds.all()) await fold.click();
	await stillFor(page.locator('.section-body').first(), 400);
	expect(await start.innerText()).toBe(name);
	expect(await place()).toEqual(before);
});
