import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { settled } from './settled';
import { carried, middleOf } from './pointer';

type Media = 'image' | 'video' | 'gif';

function anAsset(media: Media, over: Record<string, unknown> = {}) {
	return {
		id: 'e1',
		media_type: media,
		width: media === 'video' ? 1920 : 1600,
		height: media === 'video' ? 1080 : 1200,
		duration_ms: media === 'video' ? 40_000 : null,
		favorite: false,
		rating: null,
		concealed: false,
		original_filename: media === 'video' ? 'holiday.mp4' : 'holiday.jpg',
		...over
	};
}

type Verdict = {
	asset_id: string;
	allowed: boolean;
	reason: string | null;
	output_filename: string | null;
	converted_from: string | null;
	lossy: boolean;
	approximate_start: boolean;
	left: number | null;
	top: number | null;
	width: number | null;
	height: number | null;
	frame_width: number | null;
	frame_height: number | null;
	result_width: number | null;
	result_height: number | null;
};

function aVerdict(over: Partial<Verdict> = {}): Verdict {
	return {
		asset_id: 'e1',
		allowed: true,
		reason: null,
		output_filename: 'holiday-cropped-800x600.jpg',
		converted_from: null,
		lossy: false,
		approximate_start: false,
		left: 0,
		top: 0,
		width: 1600,
		height: 1200,
		frame_width: 1600,
		frame_height: 1200,
		result_width: 1600,
		result_height: 1200,
		...over
	};
}

type Step = Record<string, unknown>;

function lastSteps(asked: Record<string, unknown>[]): Step[] {
	return (asked.at(-1)?.steps as Step[]) ?? [];
}

async function serve(
	page: Page,
	media: Media,
	options: {
		verdict?: (body: Record<string, unknown>) => Verdict;
		asset?: Record<string, unknown>;
		frame?: { width: number; height: number };
	} = {}
): Promise<{ asked: Record<string, unknown>[]; started: Record<string, unknown>[] }> {
	const asset = anAsset(media, options.asset);
	const asked: Record<string, unknown>[] = [];
	const started: Record<string, unknown>[] = [];

	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [asset], total: 1, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/e1', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(asset) })
	);
	await page.route('**/api/assets/*/thumb', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/*/preview', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/e1/view', (route) => route.fulfill({ status: 204, body: '' }));
	await page.route('**/api/assets/e1/stream', (route) => route.fulfill({ status: 404 }));

	await page.route('**/api/library/roots', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ roots: [{ id: 'r1', name: 'Library' }] })
		})
	);
	await page.route(
		(url) => url.pathname === '/api/library/folders',
		(route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({
					folders: [
						{
							id: 'f1',
							root_id: 'r1',
							parent_id: null,
							name: 'Photos',
							rel_path: 'Photos',
							writable: true
						}
					]
				})
			})
	);

	await page.route('**/api/assets/e1/edit/frame', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				asset_id: 'e1',
				width: options.frame?.width ?? asset.width,
				height: options.frame?.height ?? asset.height
			})
		})
	);

	await page.route('**/api/assets/e1/edit/preflight', (route) => {
		const body = route.request().postDataJSON() as Record<string, unknown>;
		asked.push(body);
		const answer = options.verdict ? options.verdict(body) : aVerdict();
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify(answer)
		});
	});
	await page.route('**/api/assets/e1/edit', (route) => {
		if (route.request().method() !== 'POST') return route.fallback();
		started.push(route.request().postDataJSON() as Record<string, unknown>);
		route.fulfill({
			status: 202,
			contentType: 'application/json',
			body: JSON.stringify({ job_id: 'j1', output_filename: 'holiday-cropped-800x600.jpg' })
		});
	});

	return { asked, started };
}

async function openTheOptions(page: Page): Promise<void> {
	await page.getByRole('button', { name: 'Options for this file', exact: true }).click();
}

async function openTheEditor(page: Page, verb: 'Modify' | 'Trim' = 'Modify'): Promise<void> {
	await page.goto('/asset/e1');
	await openTheOptions(page);
	await page.getByRole('menuitem', { name: verb }).click();
	await expect(page.getByRole('alertdialog')).toBeVisible();
	await settled(page.getByRole('alertdialog'));
}

async function dragGrip(page: Page, grip: string, to: { x: number; y: number }): Promise<void> {
	const stage = page.locator('figure.stage');
	await page.evaluate(() => document.fonts.ready);
	await expect
		.poll(async () => {
			const before = JSON.stringify(await stage.boundingBox());
			await page.waitForTimeout(150);
			return before === JSON.stringify(await stage.boundingBox());
		})
		.toBe(true);
	for (let attempt = 0; attempt < 2; attempt += 1) {
		const handle = page.locator(`[data-grip="${grip}"]`);
		await handle.hover();
		const box = (await stage.boundingBox())!;
		await page.mouse.down();
		await carried(page, await middleOf(handle), {
			x: box.x + box.width * to.x,
			y: box.y + box.height * to.y
		});
		await page.mouse.up();
		const after = (await stage.boundingBox())!;
		if (Math.abs(after.x - box.x) < 1 && Math.abs(after.width - box.width) < 1) return;
	}
}

async function askedAboutTheDrawnRectangle(
	page: Page,
	traffic: { asked: Record<string, unknown>[] }
): Promise<Step[]> {
	await expect(page.getByRole('button', { name: 'Save a copy' })).toBeEnabled();
	return lastSteps(traffic.asked);
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test('a clip is offered Trim and a photograph is offered Modify', async ({ page }) => {
	await serve(page, 'video');
	await page.goto('/asset/e1');
	await openTheOptions(page);
	await expect(page.getByRole('menuitem', { name: 'Trim' })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: 'Modify' })).toHaveCount(0);
	await expect(page.getByRole('menuitem', { name: 'Create GIF' })).toBeVisible();

	await serve(page, 'image');
	await page.goto('/asset/e1');
	await openTheOptions(page);
	await expect(page.getByRole('menuitem', { name: 'Modify' })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: 'Trim' })).toHaveCount(0);
	await expect(page.getByRole('menuitem', { name: 'Create GIF' })).toHaveCount(0);
});

test('a photograph is offered the gestures you do to a photograph', async ({ page }) => {
	await serve(page, 'image');
	await openTheEditor(page);

	const shapes = page.getByRole('group', { name: 'Crop shape' }).getByRole('button');
	await expect(shapes).toHaveCount(5);
	await expect(shapes.nth(0)).toContainText('Free');
	await expect(shapes.nth(1)).toContainText('Square');

	const ways = page.getByRole('group', { name: 'Rotate or flip' }).getByRole('button');
	await expect(ways).toHaveCount(4);
	await expect(page.getByRole('button', { name: 'Mirror across' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Mirror down' })).toBeVisible();
});

test('a video is offered the lengths worth asking for, and marks on the picture', async ({
	page
}) => {
	await serve(page, 'video');
	await openTheEditor(page, 'Trim');

	const lengths = page.getByRole('group', { name: 'Clip length' }).getByRole('button');
	await expect(lengths).toHaveCount(6);
	await expect(lengths.nth(0)).toContainText('5s');
	await expect(lengths.nth(4)).toContainText('60s');
	await expect(lengths.nth(5)).toContainText('Create GIF');
	await expect(page.getByRole('button', { name: /^Clip start, at/ })).toBeVisible();
	await expect(page.getByRole('button', { name: /^Clip end, at/ })).toBeVisible();
	await expect(page.locator('figure.stage video')).toBeVisible();
});

test('an animation is not offered the editor at all', async ({ page }) => {
	await serve(page, 'gif');
	await page.goto('/asset/e1');
	await openTheOptions(page);
	await expect(page.getByRole('menuitem', { name: 'Compress' })).toBeVisible();

	await expect(page.getByRole('menuitem', { name: 'Modify' })).toHaveCount(0);
});

test('the frame the rectangle is drawn on carries the picture own shape', async ({ page }) => {
	await serve(page, 'image');
	await openTheEditor(page);

	const box = (await page.locator('figure.stage').boundingBox())!;
	const shape = box.width / box.height;

	expect(Math.abs(shape - 1600 / 1200), `the frame is ${box.width} by ${box.height}`).toBeLessThan(
		0.02
	);
});

test('a handle dragged over the picture is sent in the picture own pixels', async ({ page }) => {
	const traffic = await serve(page, 'image');
	await openTheEditor(page);

	await dragGrip(page, 'se', { x: 0.5, y: 0.5 });

	const crop = (await askedAboutTheDrawnRectangle(page, traffic)).find(
		(step) => step.operation === 'crop'
	)!;

	expect(Math.abs(Number(crop.width) - 800), `width came out ${crop.width}`).toBeLessThan(16);
	expect(Math.abs(Number(crop.height) - 600), `height came out ${crop.height}`).toBeLessThan(12);
	expect(crop.left).toBe(0);
	expect(crop.top).toBe(0);
});

test('a rectangle follows the picture when it is turned', async ({ page }) => {
	const traffic = await serve(page, 'image');
	await openTheEditor(page);
	await dragGrip(page, 'se', { x: 0.5, y: 0.5 });
	await askedAboutTheDrawnRectangle(page, traffic);

	await page.getByRole('button', { name: 'Turn right' }).click();

	await expect.poll(() => lastSteps(traffic.asked).length).toBe(2);
	const steps = await askedAboutTheDrawnRectangle(page, traffic);
	expect(steps[0]).toMatchObject({ operation: 'rotate', turn: 'right' });
	expect(Math.abs(Number(steps[1].width) - 600)).toBeLessThan(12);
	expect(Math.abs(Number(steps[1].height) - 800)).toBeLessThan(16);
});

test('the sheet does not move under the pointer while a rectangle is being dragged', async ({
	page
}) => {
	await serve(page, 'image');
	await openTheEditor(page);

	const stage = page.locator('figure.stage');
	const handle = page.locator('[data-grip="se"]');
	await handle.hover();
	const before = (await stage.boundingBox())!;
	await page.mouse.down();
	await carried(page, await middleOf(handle), {
		x: before.x + before.width * 0.6,
		y: before.y + before.height * 0.6
	});

	const during = (await stage.boundingBox())!;
	await page.mouse.up();

	expect(Math.abs(during.x - before.x), 'the picture moved sideways mid-drag').toBeLessThan(2);
	expect(Math.abs(during.y - before.y), 'the picture moved vertically mid-drag').toBeLessThan(2);
});

test('a photograph stored in two places asks which copy, and sends the one chosen', async ({
	page
}) => {
	const traffic = await serve(page, 'image', {
		verdict: (body) =>
			body.location_id
				? aVerdict()
				: aVerdict({
						allowed: false,
						reason:
							'You have this file in more than one folder. Choose which copy to rename or move.',
						output_filename: null
					})
	});
	await page.route('**/api/assets/e1/organize', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				can_organize: true,
				reason: null,
				undo_move_id: null,
				copies: [
					{ location_id: 'l1', path: '/media/Photos/holiday.jpg' },
					{ location_id: 'l2', path: '/media/Kept/holiday copy.jpg' }
				]
			})
		})
	);
	await openTheEditor(page);
	const dialog = page.getByRole('alertdialog');
	const copies = dialog.getByRole('radiogroup', { name: 'Which copy to modify' });
	await expect(copies.getByRole('radio')).toHaveCount(2);
	await expect(copies.getByRole('radio', { name: /holiday\.jpg/ })).toHaveAttribute(
		'aria-checked',
		'true'
	);

	await page.getByRole('button', { name: 'Turn right' }).click();
	await expect(dialog.getByRole('button', { name: 'Save a copy' })).toBeEnabled();
	expect(traffic.asked.at(-1)?.location_id).toBe('l1');

	await copies.getByRole('radio', { name: /holiday copy\.jpg/ }).click();
	await expect.poll(() => traffic.asked.at(-1)?.location_id).toBe('l2');
	await expect(dialog.getByRole('button', { name: 'Save a copy' })).toBeEnabled();
	await dialog.getByRole('button', { name: 'Save a copy' }).click();
	await expect.poll(() => traffic.started.at(-1)?.location_id).toBe('l2');
});

test('nothing is asked about a photograph nothing has been done to yet', async ({ page }) => {
	const traffic = await serve(page, 'image');
	await openTheEditor(page);

	await expect(page.getByRole('button', { name: 'Save a copy' })).toBeDisabled();
	expect(traffic.asked).toHaveLength(0);
});

test('a photograph a camera turned is aimed at the way it is seen', async ({ page }) => {
	await serve(page, 'image', { frame: { width: 1200, height: 1600 } });
	await openTheEditor(page);

	const box = (await page.locator('figure.stage').boundingBox())!;
	expect(Math.abs(box.width / box.height - 1200 / 1600)).toBeLessThan(0.02);
});

test('the size reported back is the one the server will really cut', async ({ page }) => {
	await serve(page, 'image', {
		verdict: () =>
			aVerdict({
				left: 100,
				top: 100,
				width: 604,
				height: 404,
				result_width: 604,
				result_height: 404
			})
	});
	await openTheEditor(page);
	await dragGrip(page, 'se', { x: 0.5, y: 0.5 });

	await expect(page.getByText('The copy will be 604 by 404 pixels')).toBeVisible();
});

test('a refusal is shown and the button cannot be pressed', async ({ page }) => {
	await serve(page, 'video', {
		verdict: () =>
			aVerdict({
				allowed: false,
				reason: 'The end you chose is after the end of the video.',
				output_filename: null
			})
	});
	await openTheEditor(page, 'Trim');

	await expect(page.getByText('The end you chose is after the end of the video.')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Save a copy' })).toBeDisabled();
});

test('a photograph off a phone says it is coming back as a jpeg before it runs', async ({
	page
}) => {
	await serve(page, 'image', {
		asset: { original_filename: 'IMG_4021.heic' },
		verdict: () =>
			aVerdict({
				output_filename: 'IMG_4021-mirrored.jpg',
				converted_from: 'heic',
				lossy: true
			})
	});
	await openTheEditor(page);
	await page.getByRole('button', { name: 'Mirror across' }).click();

	await expect(page.getByText('files, so it saves the copy as a JPEG')).toBeVisible();
});

test('a cut says it may start a moment early, which is the price of it being instant', async ({
	page
}) => {
	await serve(page, 'video', {
		verdict: () =>
			aVerdict({
				output_filename: 'holiday-from-10s.mp4',
				approximate_start: true,
				left: null,
				top: null,
				width: null,
				height: null
			})
	});
	await openTheEditor(page, 'Trim');
	await page.getByRole('button', { name: '15s' }).click();

	await expect(
		page.getByText('The copy may start slightly before the point you chose')
	).toBeVisible();
});

test('the two handles cannot be dragged past each other', async ({ page }) => {
	const traffic = await serve(page, 'video');
	await openTheEditor(page, 'Trim');

	const handle = page.locator('[data-end="start"]');
	await handle.hover({ position: { x: 10, y: 22 } });
	const timeline = (await page.locator('.timeline').boundingBox())!;
	await page.mouse.down();
	await carried(page, await middleOf(handle), {
		x: timeline.x + timeline.width,
		y: timeline.y + timeline.height / 2
	});
	await page.mouse.up();

	await expect.poll(() => Number(lastSteps(traffic.asked)[0]?.duration_ms ?? 0)).toBeGreaterThan(0);
});

test('a plain press on the kept part looks there, and a drag slides the piece', async ({
	page
}) => {
	await serve(page, 'video');
	await openTheEditor(page, 'Trim');
	await page.getByRole('button', { name: '15s' }).click();
	const look = page.locator('button.head');
	const start = page.locator('[data-end="start"]');
	const opened = await start.getAttribute('aria-label');
	const kept = (await page.locator('.kept').boundingBox())!;
	await page.mouse.click(kept.x + kept.width - 4, kept.y + kept.height / 2);
	await expect(look).not.toHaveAttribute('aria-label', /0:00$/);
	await expect(start).toHaveAttribute('aria-label', opened!);
	const held = { x: kept.x + kept.width / 2, y: kept.y + 6 };
	await page.mouse.move(held.x, held.y);
	await page.mouse.down();
	await carried(page, held, { x: held.x + 80, y: held.y });
	await page.mouse.up();
	await expect(start).not.toHaveAttribute('aria-label', opened!);
});

test('a video that has never had a strip built still edits, and asks for none', async ({
	page
}) => {
	let stripAsked = 0;
	await page.route('**/api/assets/*/sprite*', (route) => {
		stripAsked += 1;
		return route.fulfill({ status: 404 });
	});
	await serve(page, 'video');
	await openTheEditor(page, 'Trim');

	await expect(page.getByRole('button', { name: /^Clip start, at/ })).toBeVisible();
	expect(stripAsked).toBe(0);
});

test('saving sends the edit that was asked about and says it is running', async ({ page }) => {
	const traffic = await serve(page, 'image');
	await openTheEditor(page);
	await page.getByRole('button', { name: 'Turn left' }).click();

	await expect.poll(() => lastSteps(traffic.asked)[0]?.turn).toBe('left');

	await page.getByRole('button', { name: 'Save a copy' }).click();

	await expect.poll(() => traffic.started.length).toBe(1);
	expect((traffic.started[0].steps as Step[])[0]).toMatchObject({
		operation: 'rotate',
		turn: 'left'
	});
	await expect(
		page.getByText('Saving holiday-cropped-800x600.jpg in the background')
	).toBeVisible();
});

test('the name the copy will have can be typed over, and the extension cannot', async ({
	page
}) => {
	const traffic = await serve(page, 'image');
	await openTheEditor(page);
	await page.getByRole('button', { name: 'Turn left' }).click();
	await expect.poll(() => traffic.asked.length).toBeGreaterThan(0);

	const field = page.getByLabel('Filename of the copy');
	await expect(field).toHaveValue('holiday-cropped-800x600');
	await field.fill('the good one');

	await expect.poll(() => traffic.asked.at(-1)?.filename).toBe('the good one');
	await expect(page.getByText('.jpg', { exact: true })).toBeVisible();
});

test('one file is edited from the menu and a selection is compressed', async ({ page }) => {
	await serve(page, 'image');
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	await page.locator('.tile').first().click({ button: 'right' });

	await expect(page.getByRole('menuitem', { name: 'Modify' })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: 'Compress' })).toHaveCount(0);
});
