import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { stillFor, readAll } from './settled';

const SECTIONS = [
	'library',
	'importing',
	'downloads',
	'sites',
	'editing',
	'playback',
	'theater',
	'faces',
	'semantic',
	'watermarks',
	'stash-boxes',
	'music',
	'profile',
	'get-to-know',
	'appearance',
	'privacy',
	'shortcuts',
	'users',
	'performance',
	'jobs',
	'logs',
	'ledger',
	'schedule',
	'maintenance',
	'backup',
	'general',
	'updates'
];

const GROUP_PX = 17;

const SUB_PX = 13.5;

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1600, height: 1000 });
});

async function drawn(page: Page): Promise<void> {
	const body = page.locator('.section-body').first();
	await expect(body.locator('h1').first()).toBeVisible();
	await expect(body.locator('.bone, [aria-busy="true"]')).toHaveCount(0);
	await stillFor(body, 400);
}

for (const section of SECTIONS) {
	test(`${section} is titled with its own icon, and its groups are headed one way`, async ({
		page
	}) => {
		await page.goto(`/settings/${section}`);
		await drawn(page);

		const seen = await page.evaluate(() => {
			const body = document.querySelector('.section-body')!;
			const titles = [...body.querySelectorAll('h1')];
			const lit = document.querySelector('.settings nav .item.active');
			const iconColour = (root: Element | null) =>
				root?.querySelector('.icon') ? getComputedStyle(root.querySelector('.icon')!).color : null;
			const shown = (one: Element) => (one as HTMLElement).offsetParent !== null;
			const heads = [...body.querySelectorAll('.section-heading:not(.band)')].filter(shown);
			const ruled = heads.filter((one) => one.querySelector('.section-rule') !== null);
			const bands = [...body.querySelectorAll('.section-heading.band')].filter(shown);
			const drawn = (one: Element) => {
				const rule = one.querySelector('.section-rule');
				return rule !== null && getComputedStyle(rule).display !== 'none'
					? rule.getBoundingClientRect().height
					: 0;
			};
			const others = [...body.querySelectorAll('h2, h3, h4, h5, h6')].filter(
				(one) => shown(one) && one.closest('.section-heading.band') === null
			);
			return {
				titles: titles.map((one) => one.textContent?.trim() ?? ''),
				litLabel: lit?.textContent?.trim() ?? '',
				titleIcon: iconColour(titles[0] ?? null),
				litIcon: iconColour(lit),
				titleInk: titles[0] ? getComputedStyle(titles[0]).color : null,
				groupSizes: heads
					.filter((one) => one.querySelector('h2') !== null)
					.map((one) => parseFloat(getComputedStyle(one.querySelector('h2')!).fontSize)),
				subSizes: heads
					.filter((one) => one.querySelector('h3') !== null)
					.map((one) => parseFloat(getComputedStyle(one.querySelector('h3')!).fontSize)),
				bandSizes: bands.map((one) =>
					parseFloat(getComputedStyle(one.querySelector('h2, h3')!).fontSize)
				),
				smallest: Math.min(
					Infinity,
					...others.map((one) => parseFloat(getComputedStyle(one).fontSize))
				),
				rules: ruled.map(drawn),
				rowsBefore: (() => {
					const first = ruled[0];
					const stack = first?.closest('.section-stack');
					if (!first || !stack) return false;
					return [...stack.querySelectorAll('.ruled-row, [role="row"]')].some(
						(row) =>
							shown(row) &&
							(row.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0
					);
				})()
			};
		});

		expect(seen.titles, `${section}: the titles drawn`).toHaveLength(1);
		expect(seen.titles[0]).toContain(seen.litLabel);
		expect(seen.titleIcon, `${section}: the title has no icon`).not.toBeNull();
		expect(seen.titleIcon).toBe(seen.litIcon);
		expect(seen.titleInk).not.toBe(seen.titleIcon);
		for (const size of seen.groupSizes) expect(size, `${section}: a group heading`).toBe(GROUP_PX);
		for (const size of seen.subSizes) expect(size, `${section}: a subheading`).toBe(SUB_PX);
		if (seen.smallest !== Infinity) expect(seen.smallest).toBeGreaterThanOrEqual(13.5);
		expect(new Set(seen.bandSizes).size, `${section}: bands in two sizes`).toBeLessThanOrEqual(1);
		if (seen.rules.length > 0) {
			if (seen.rowsBefore) {
				expect(seen.rules[0], `${section}: no rule after the first group of rows`).toBeGreaterThan(
					0
				);
			} else {
				expect(seen.rules[0], `${section}: a rule over the first group`).toBe(0);
			}
			for (const [at, height] of seen.rules.slice(1).entries()) {
				expect(height, `${section}: no rule over group ${at + 2}`).toBeGreaterThan(0);
			}
		}
	});
}

test('and enough groups are drawn across Settings for that to have meant anything', async ({
	page
}) => {
	let groups = 0;
	for (const section of SECTIONS) {
		await page.goto(`/settings/${section}`);
		await drawn(page);
		groups += await page.locator('.section-body .section-heading:not(.band):visible').count();
	}
	expect(groups).toBeGreaterThanOrEqual(40);
});

test('a heading with a button beside it starts where a heading without one does', async ({
	page
}) => {
	await page.goto('/settings/performance');
	await drawn(page);
	const gaps = await readAll(page.locator('.section-body .heading-line'), (lines) =>
		lines
			.filter((line) => line.querySelector('h2'))
			.map((line) => ({
				button: line.querySelector(':scope > .actions') !== null,
				down: Math.round(
					line.querySelector('h2')!.getBoundingClientRect().top - line.getBoundingClientRect().top
				)
			}))
	);
	expect(gaps.some((one) => one.button)).toBe(true);
	for (const one of gaps) expect(one.down).toBe(0);
});
