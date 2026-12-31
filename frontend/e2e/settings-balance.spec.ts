import { type Page } from '@playwright/test';
import { SETTINGS_SECTIONS } from '../src/lib/settings-ui/sections';
import { signInAsAdmin } from './admin';
import { stillFor } from './settled';
import { expect, test } from './test';

/* How unlike a section's two empty sides may be, as a share of the pane. */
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
		/* The list of pages and an empty state count as wide as the column they fill: links end where
		 * their words do, and an empty state's words stand in its middle. */
		for (const part of body.querySelectorAll(
			'button, input, .row, .separator, .doc-menu, .empty'
		)) {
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

/** Where the rows and headings of the page start and end, each edge once. */
function edges(page: Page) {
	return page.evaluate(() => {
		const body = document.querySelector('.section-body')!;
		const blocks = [...body.querySelectorAll('.ruled-row, .section-heading')]
			.filter((one) => one.parentElement!.closest('.ruled-row') === null)
			.map((one) => one.getBoundingClientRect())
			.filter((box) => box.width > 0 && box.height > 0);
		const box = body.getBoundingClientRect();
		return {
			width: Math.round(box.width),
			blocks: blocks.length,
			lefts: [...new Set(blocks.map((one) => Math.round(one.left - box.left)))]
		};
	});
}

test('every section but the table is one column, one width at every wide window', async ({
	page
}) => {
	test.slow();
	await signInAsAdmin(page);
	const split: string[] = [];
	const widths = new Set<number>();
	let measured = 0;
	for (const { id, layout } of SETTINGS_SECTIONS) {
		if (layout === 'table') continue;
		await open(page, id);
		for (const width of [1280, 1600, 2286]) {
			await page.setViewportSize({ width, height: 1200 });
			await stillFor(page.locator('.section-body').first(), 200);
			const { width: column, blocks, lefts } = await edges(page);
			widths.add(column);
			measured += blocks;
			if (lefts.length > 1) split.push(`${id} at ${width}: rows start at ${lefts.join(', ')}`);
		}
	}
	expect(measured).toBeGreaterThan(200);
	expect(split).toEqual([]);
	expect([...widths]).toHaveLength(1);
});
