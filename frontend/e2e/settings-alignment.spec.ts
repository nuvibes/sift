import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { stillFor } from './settled';

const SECTIONS = [
	'library',
	'downloads',
	'sites',
	'editing',
	'playback',
	'theater',
	'faces',
	'semantic',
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
	'maintenance',
	'backup',
	'general',
	'updates'
];

const CONTROLS = [
	'button',
	'input',
	'select',
	'textarea',
	'[role="combobox"]',
	'[role="switch"]',
	'[role="slider"]',
	'[role="spinbutton"]'
].join(',');

const AT_LEAST = 80;

async function edgesOn(page: Page, section: string) {
	await page.goto(`/settings/${section}`);
	await expect(page.locator('.settings-pane, .row').first()).toBeVisible();
	const body = page.locator('.section-body').first();
	await expect(body.locator('.bone, [aria-busy="true"]')).toHaveCount(0);
	await stillFor(body, 400);

	return page.evaluate((controls) => {
		const drawnRight = (element: Element, within: Element) => {
			let edge = element.getBoundingClientRect().right;
			for (let above = element.parentElement; above; above = above.parentElement) {
				if (getComputedStyle(above).overflowX !== 'visible') {
					edge = Math.min(edge, above.getBoundingClientRect().right);
				}
				if (above === within) break;
			}
			return edge;
		};

		const rows: { edge: number; what: string }[] = [];
		for (const row of document.querySelectorAll('.row')) {
			const control = row.querySelector('.control');
			if (!control) continue;
			if (!control.querySelector(controls)) continue;
			let right: number | null = null;
			let widest = '';
			for (const element of control.querySelectorAll('*')) {
				const box = element.getBoundingClientRect();
				if (box.width === 0 || box.height === 0) continue;
				const edge = drawnRight(element, control);
				if (right === null || edge > right) {
					right = edge;
					widest =
						element.tagName.toLowerCase() + (element.className ? `.${element.className}` : '');
				}
			}
			if (right !== null) {
				rows.push({ edge: Math.round(right), what: `${row.id || '(no id)'} ${widest}` });
			}
		}
		return rows;
	}, CONTROLS);
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1600, height: 1000 });
});

for (const section of SECTIONS) {
	test(`every control on ${section} stops at the same edge`, async ({ page }) => {
		const rows = await edgesOn(page, section);
		if (rows.length === 0) return;

		const edges = [...new Map(rows.map((one) => [one.edge, one.what]))];
		expect(
			edges.length,
			`${section} draws its controls at ${edges.length} different edges:\n` +
				edges.map(([edge, what]) => `  ${edge}  ${what}`).join('\n')
		).toBe(1);
	});
}

const UNBROKEN = `pz-${'a'.repeat(110)}.sqlite3`;

for (const width of [2286, 1280, 420]) {
	test(`a file name with no break stays inside its cell at ${width}`, async ({ page }) => {
		await page.setViewportSize({ width, height: 900 });
		await page.goto('/settings/backup');
		const row = page.locator('[id="backup.import"]');
		await expect(row).toBeVisible();
		const input = row.locator('input[type="file"]');
		await input.evaluate((one: HTMLInputElement) => (one.disabled = false));
		await input.setInputFiles({
			name: UNBROKEN,
			mimeType: 'application/octet-stream',
			buffer: Buffer.from('')
		});

		const name = page.locator('label[for="switcher-import-name"]');
		await expect(name).toContainText(UNBROKEN);
		const fits = await name.evaluate((label) => {
			const box = document.getElementById('switcher-import-name')!.getBoundingClientRect();
			const words = document.createRange();
			words.selectNodeContents(label);
			const drawn = words.getBoundingClientRect();
			const apart = drawn.right <= box.left || drawn.bottom <= box.top;
			return { inside: label.scrollWidth <= label.clientWidth, apart };
		});
		expect(fits, 'the name runs out of its cell or over its box').toEqual({
			inside: true,
			apart: true
		});
	});
}

test('and there are enough rows on those panes for that to have meant anything', async ({
	page
}) => {
	let counted = 0;
	for (const section of SECTIONS) {
		counted += (await edgesOn(page, section)).length;
	}
	expect(counted, 'the rows this measures have stopped being found at all').toBeGreaterThanOrEqual(
		AT_LEAST
	);
});

test('the search box and the list under it start and stop on the same two lines', async ({
	page
}) => {
	await page.goto('/settings/appearance');
	await expect(page.locator('.search-slot input')).toBeVisible();
	await expect(page.locator('.sections-slot .scroll-bar')).toBeAttached();

	const measured = await page.evaluate(() => {
		const field = document.querySelector('.search-slot input')!.getBoundingClientRect();
		const rows = [...document.querySelectorAll('.settings nav .item')].map((one) =>
			one.getBoundingClientRect()
		);
		const bar = [...document.querySelectorAll('.sections-slot .scroll-bar')].map(
			(one) => one.getBoundingClientRect().left
		);
		return {
			field: { left: Math.round(field.left), right: Math.round(field.right) },
			rows: rows.map((one) => ({ left: Math.round(one.left), right: Math.round(one.right) })),
			bar: bar.length > 0 ? Math.round(Math.min(...bar)) : null
		};
	});

	expect(measured.rows.length, 'the section list was not found at all').toBeGreaterThan(10);

	const lefts = new Set([measured.field.left, ...measured.rows.map((one) => one.left)]);
	expect(
		[...lefts],
		'the search box and the rows under it start on different vertical lines'
	).toHaveLength(1);

	const rights = new Set([measured.field.right, ...measured.rows.map((one) => one.right)]);
	expect([...rights], 'the search box is a different width from the rows').toHaveLength(1);

	expect(measured.bar, 'the section list drew no scrollbar to be clear of').not.toBeNull();
	expect(
		measured.rows[0].right,
		`a row runs to ${measured.rows[0].right} and the bar starts at ${measured.bar}`
	).toBeLessThanOrEqual(measured.bar!);
});
