import { readdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { SETTINGS_SECTIONS } from '../src/lib/settings-ui/sections';

const FACES = ['Archivo Variable', 'Instrument Sans Variable', 'Material Symbols Rounded'];

const BROWSER_DEFAULT_SIZE = '13.3333px';

interface Offence {
	where: string;
	what: string;
	why: string[];
}

const FEWEST_CONTROLS = 1;
const CONTROLS = ['button', 'input', 'select', 'textarea'];

async function drewControls(page: Page, where: string): Promise<void> {
	const [ground, kinds] = where.startsWith('/settings')
		? ['.settings .section-body', [...CONTROLS, 'a[href]']]
		: ['main', CONTROLS];
	const controls = page.locator(kinds.map((one) => `${ground} ${one}:visible`).join(', '));
	await expect
		.poll(() => controls.count(), {
			message:
				`${where} drew no controls of its own, so finding no fault on it would prove nothing.` +
				` Seed this screen with content before checking it, or move it to NOT_CHECKED_HERE` +
				` with the reason.`
		})
		.toBeGreaterThanOrEqual(FEWEST_CONTROLS);
}

async function nativeChromeOn(page: Page, where: string): Promise<Offence[]> {
	return (await scan(page, where)).offences;
}

async function scan(page: Page, where: string): Promise<{ offences: Offence[] }> {
	await drewControls(page, where);
	return page.evaluate(
		({ where, FACES, BROWSER_DEFAULT_SIZE }) => {
			const TEXTUAL = new Set(['BUTTON', 'SELECT', 'TEXTAREA', 'SUMMARY']);
			const TEXT_INPUTS = new Set([
				'text',
				'password',
				'search',
				'url',
				'email',
				'number',
				'tel',
				'date',
				'submit',
				'button',
				'reset'
			]);

			const shows = (el: Element) => {
				const box = el.getBoundingClientRect();
				if (box.width === 0 || box.height === 0) return false;
				const style = getComputedStyle(el);
				return style.visibility !== 'hidden' && style.opacity !== '0';
			};

			const nameOf = (el: Element) => {
				const bits = [el.tagName.toLowerCase()];
				const type = el.getAttribute('type');
				if (type) bits.push(`[type=${type}]`);
				const cls = (el.getAttribute('class') ?? '').trim().split(/\s+/).filter(Boolean);
				if (cls.length > 0) bits.push(`.${cls.join('.')}`);
				const text = (el.textContent ?? '').trim().slice(0, 30);
				if (text) bits.push(`"${text}"`);
				return bits.join('');
			};

			const found: { where: string; what: string; why: string[] }[] = [];
			const controls = document.querySelectorAll(
				'button, input, textarea, select, progress, meter, summary, dialog'
			);

			for (const el of controls) {
				if (!shows(el)) continue;
				const style = getComputedStyle(el);
				const why: string[] = [];

				const speaks = [...el.childNodes].some(
					(node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').trim() !== ''
				);

				const inked = !/^rgba\(.*,\s*0\)$/.test(style.color);

				const textual =
					inked &&
					((TEXTUAL.has(el.tagName) && speaks) ||
						(el.tagName === 'INPUT' && TEXT_INPUTS.has(el.getAttribute('type') ?? 'text')));

				if (textual) {
					const face = style.fontFamily.split(',')[0].replace(/["']/g, '').trim();
					if (!FACES.includes(face)) why.push(`font-family ${style.fontFamily}`);
					if (style.fontSize === BROWSER_DEFAULT_SIZE) {
						why.push(`font-size ${style.fontSize}, which is the browser's default`);
					}
				}

				for (const side of ['Top', 'Right', 'Bottom', 'Left'] as const) {
					const kind = style[`border${side}Style` as 'borderTopStyle'];
					if (kind === 'outset' || kind === 'inset') {
						why.push(`border-${side.toLowerCase()}-style: ${kind}`);
					}
				}

				const rgb = /rgba?\(([^)]+)\)/.exec(style.backgroundColor);
				if (rgb) {
					const [r, g, b, a = '1'] = rgb[1].split(',').map((piece) => parseFloat(piece));
					const light = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
					if (Number(a) > 0.5 && light > 0.8) {
						why.push(`background ${style.backgroundColor} on a dark-only interface`);
					}
				}

				if (why.length > 0) found.push({ where, what: nameOf(el), why });
			}

			return { offences: found };
		},
		{ where, FACES, BROWSER_DEFAULT_SIZE }
	);
}

async function settled(page: Page): Promise<void> {
	const controls = page.locator('.pane').first().locator('button, input, select, textarea');
	let before = -1;
	for (let tries = 0; tries < 20; tries += 1) {
		const now = await controls.count();
		if (now === before) return;
		before = now;
		await page.waitForTimeout(150);
	}
}

function report(offences: Offence[]): string {
	return offences
		.map((one) => `  ${one.where}  ${one.what}\n      ${one.why.join('\n      ')}`)
		.join('\n');
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test('the detector notices a control nobody dressed', async ({ page }) => {
	await page.goto('/browse');

	await page.evaluate(() => {
		const bare = document.createElement('button');
		bare.textContent = 'Cancel';
		bare.id = 'undressed-on-purpose';
		document.body.append(bare);
	});

	const offences = await nativeChromeOn(page, '/browse');
	const caught = offences.filter((one) => one.what.includes('Cancel'));

	expect(caught.length, 'the scan did not notice a browser-default button').toBe(1);
	expect(caught[0].why.join(' ')).toContain('outset');
});

const SCREENS = [
	'/browse',
	'/favorites',
	'/tags',
	'/collections',
	'/people',
	'/recent',
	'/organize',
	'/organize/known-people',
	'/organize/faces-to-name',
	'/organize/folders',
	'/sites',
	'/downloads',
	'/hidden',
	'/theater',
	'/photo-sets',
	'/loops',
	'/insights',
	'/swap',
	'/songs',
	'/more'
];

const NOT_CHECKED_HERE: Record<string, string> = {
	invite:
		"where a guest's one-time link lands, with no session and no rail: without a link it draws a" +
		" sentence, and the form it draws with one is the sign-in page's own",
	opening:
		"the desktop window's own frame before sign-in, drawn by the shell and gone at the page's" +
		' first paint: no rail, no session, nothing of the app to check',
	accounts:
		"a username's old page address, kept for links written before the page went: a 308 redirect to" +
		' the Files wall narrowed to that username, with no page of its own',
	asset: 'opened over a screen rather than navigated to; covered by the item-detail checks',
	connect:
		"the desktop client's first screen, with no rail and no session, and in a browser it draws" +
		' a sentence rather than the form, because there is no shell here to save an address to',
	design: 'draws every component on purpose, including undressed samples; it IS the reference',
	library:
		"the phone's list of the rail's own destinations, links and nothing else: no control of its" +
		' own to check, and the rail it repeats is walked on every screen here',
	'library-location':
		"the shell's own second question, asked on the shell's origin before a backend exists, with" +
		' no rail, no session, and the same DoorCard, Note and Button that /connect is checked with',
	locked: 'no rail and no session, so checked by the lock-screen spec',
	login: 'no rail and no session, so checked by the sign-in spec',
	platforms:
		"the Sites wall's old address, kept for links written before the rename: a 308 redirect" +
		' with no page of its own, so opening it here would be opening /sites under a second name',
	popout:
		"the player's own window in the desktop app, opened by the shell on one file: without a file in" +
		' its address it draws nothing, and with one the whole window is the picture',
	profile: 'reached from the session menu; covered by the users spec',
	remote:
		'the phone driving what is open at the desk: with nothing open at a desk it draws no' +
		' control of its own, which is every run of this suite',
	search: 'a results view of /browse, drawn by the same components',
	settings: 'every pane is checked below, from what the app declares',
	setup: 'first run only, and there is no install to run it against here',
	start:
		"the shell's own first question, asked on the shell's origin before a backend exists, with no" +
		' rail, no session, and the same DoorCard, ChoiceCard and Button that /connect is checked with'
};

async function fillTheThinScreens(page: Page): Promise<void> {
	const json = (body: unknown) => ({
		status: 200,
		contentType: 'application/json',
		body: JSON.stringify(body)
	});

	const entity = (id: string, name: string) => ({
		id,
		name,
		favorite: false,
		rating: null,
		vault: false,
		shared: false,
		restricted: false,
		asset_count: 3,
		item_count: 3,
		account_count: 1,
		alias_count: 0,
		kind: 'site'
	});

	const asset = (id: string) => ({
		id,
		media_type: 'video',
		width: 1080,
		height: 1920,
		duration_ms: 61_000,
		favorite: false,
		rating: null,
		concealed: false,
		thumb: true,
		shared: false,
		restricted: false,
		shared_here: false,
		restricted_here: false,
		original_filename: `${id}.mp4`
	});

	const face = (trackId: string) => ({
		track_id: trackId,
		asset_id: 'a1',
		started_ms: 0,
		ended_ms: 4000,
		person_id: null,
		person_name: null,
		confidence: null,
		attribution: null
	});

	const queue = (name: string, title: string, rest: Record<string, unknown> = {}) => ({
		name,
		title,
		decision: `Say yes or no to a ${name} group.`,
		icon: 'inbox',
		band: 'decision',
		group: null,
		group_title: null,
		count: 2,
		pending: true,
		preview: [],
		...rest
	});

	const routes: [string, unknown][] = [
		[
			'**/api/workbench',
			{
				queues: [
					queue('folders', 'Folders that look like somebody'),
					queue('faces', 'Needs your input', { group: 'faces', group_title: 'Faces' }),
					queue('faces-to-name', 'Unnamed faces', { group: 'faces' }),
					queue('known-people', 'People', {
						band: 'record',
						group: 'faces',
						pending: false
					})
				],
				decisions: [],
				waiting: 6,
				decided: 0
			}
		],
		['**/api/collections*', { items: [entity('c1', 'A collection')], total: 1, offset: 0 }],
		['**/api/sites*', { items: [entity('s1', 'A site')], total: 1, offset: 0 }],
		['**/api/photo-sets*', { items: [entity('ps1', 'A shoot')], total: 1, limit: 60, offset: 0 }],
		[
			'**/api/loops*',
			{
				items: [
					{
						id: 'o1',
						asset_id: 'a1',
						name: 'A mark',
						start_ms: 1000,
						end_ms: 5000,
						duration_ms: 4000,
						media_type: 'video',
						width: 1080,
						height: 1920,
						favorite: false,
						rating: null,
						concealed: false,
						thumb: true
					}
				],
				total: 1,
				limit: 60,
				offset: 0
			}
		],
		[
			'**/api/faces/to-check*',
			{
				items: [
					{
						id: 'g1',
						kind: 'group',
						person_name: null,
						size: 2,
						best: null,
						status: 'open',
						faces: [face('f1'), face('f2')]
					}
				],
				total: 1,
				offset: 0,
				small_groups: 0
			}
		],
		[
			'**/api/faces/groups*',
			{
				groups: [{ id: 'g1', status: 'open', size: 2, faces: [face('f1'), face('f2')] }],
				total: 1,
				offset: 0
			}
		],
		[
			'**/api/faces/identified*',
			{
				items: [
					{ ...face('f1'), person_id: 'p1', person_name: 'Ada Lovelace', attribution: 'matched' },
					{ ...face('f2'), person_id: 'p1', person_name: 'Ada Lovelace', attribution: 'confirmed' }
				],
				total: 2
			}
		],
		[
			'**/api/faces/identified/people*',
			{
				people: [
					{
						person_id: 'p1',
						person_name: 'Ada Lovelace',
						size: 2,
						waiting: 1,
						faces: [
							{
								...face('f1'),
								person_id: 'p1',
								person_name: 'Ada Lovelace',
								attribution: 'matched'
							},
							{
								...face('f2'),
								person_id: 'p1',
								person_name: 'Ada Lovelace',
								attribution: 'suggested'
							}
						]
					}
				],
				total: 1,
				offset: 0
			}
		],
		[
			'**/api/downloads*',
			{
				downloads: [
					{
						id: 'd1',
						url: 'https://example.test/one',
						state: 'done',
						progress: 1,
						created_at: 1767225600000,
						updated_at: 1767225600000,
						finished_at: null,
						notes: [],
						files: []
					}
				],
				total: 1
			}
		],
		[
			'**/api/suggestions*',
			{
				proposals: [
					{
						id: 'claim-1',
						kind: 'person',
						proposed: 'bryn calloway',
						evidence: 'name_only',
						folder: 'Bryn Calloway',
						folder_id: 'folder-1',
						path: 'Models/Bryn Calloway',
						files: 3,
						art: {},
						group_id: null,
						face_id: null,
						face_art: null,
						near_miss: null,
						site: null,
						is_username: false,
						dissenting: [],
						per_file: [],
						cover: ''
					}
				],
				total: 1,
				offset: 0
			}
		],
		['**/api/assets?*', { items: [asset('a1'), asset('a2')], total: 2, limit: 60, offset: 0 }],
		['**/api/recently-viewed*', { items: [asset('a1'), asset('a2')] }]
	];

	for (const [path, body] of routes) {
		await page.route(path, (route) =>
			route.request().method() === 'GET' ? route.fulfill(json(body)) : route.continue()
		);
	}
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.route('**/api/faces/*/crop', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.route('**/api/faces/*/cover', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
}

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

for (const screen of SCREENS) {
	test(`nothing on ${screen} is wearing the browser's look`, async ({ page }) => {
		await fillTheThinScreens(page);
		await page.goto(screen);
		await expect(page.locator('nav.rail')).toBeVisible();

		const { offences } = await scan(page, screen);
		expect(offences.length, `\n${report(offences)}\n`).toBe(0);
	});
}

test('every top-level screen is either checked here or excused by name', async () => {
	const dir = fileURLToPath(new URL('../src/routes', import.meta.url));
	const routes = (await readdir(dir, { withFileTypes: true }))
		.filter((entry) => entry.isDirectory() && !entry.name.startsWith('['))
		.map((entry) => entry.name);

	const checked = new Set(SCREENS.map((path) => path.split('/')[1]));
	const missing = routes.filter((name) => !checked.has(name) && !(name in NOT_CHECKED_HERE));

	expect(
		missing,
		`\nThese screens exist and this gate has never opened them:\n  ${missing.join('\n  ')}\n\n` +
			`Add each to SCREENS, or to NOT_CHECKED_HERE with the reason it does not belong.\n`
	).toEqual([]);
});

const SECTIONS = SETTINGS_SECTIONS.map((section) => section.id);

for (const section of SECTIONS) {
	test(`nothing in Settings > ${section} is wearing the browser's look`, async ({ page }) => {
		await page.goto(`/settings/${section}`);
		await expect(page.locator('.settings')).toBeVisible();

		await page.waitForLoadState('networkidle');
		await settled(page);

		const offences = await nativeChromeOn(page, `/settings/${section}`);
		expect(offences.length, `\n${report(offences)}\n`).toBe(0);
	});
}

const BEHIND_A_SWITCH = [
	{ section: 'semantic', switchLabel: /Search by what a picture looks like/i },
	{ section: 'faces', switchLabel: /Use facial recognition/i }
];

for (const { section, switchLabel } of BEHIND_A_SWITCH) {
	test(`nor anything Settings > ${section} only draws once it is switched on`, async ({ page }) => {
		await page.goto(`/settings/${section}`);
		await expect(page.locator('.settings')).toBeVisible();

		const consent = page.getByRole('switch', { name: switchLabel });
		const offered = await consent.count();
		if (offered === 0) {
			await expect(
				page.locator('.pane p').first(),
				`no "${switchLabel}" switch and no sentence saying why: has it been renamed?`
			).toBeVisible();
			return;
		}

		const wasOn = (await consent.getAttribute('aria-checked')) === 'true';
		if (!wasOn) await consent.click();

		try {
			const controls = page.locator('.settings button:visible, .settings select:visible');
			await expect(async () => {
				expect(await controls.count()).toBeGreaterThan(1);
			}).toPass();

			const offences = await nativeChromeOn(page, `/settings/${section} (switched on)`);
			expect(offences.length, `\n${report(offences)}\n`).toBe(0);

			const square = await squareCorners(page, `/settings/${section} (switched on)`);
			expect(square, `\n${square.join('\n')}\n`).toEqual([]);
		} finally {
			if (!wasOn) await consent.click();
		}
	});
}

test('nor anything in a form that only appears when it is opened', async ({ page }) => {
	const csrf = await page.request
		.get('/api/auth/me')
		.then(async (answer) => (await answer.json()).csrf_token as string);
	const made = await page.request.post('/api/sites', {
		data: { name: `e2e-chrome-${Date.now()}`, kind: null },
		headers: { 'x-csrf-token': csrf }
	});
	expect(made.ok(), await made.text()).toBeTruthy();
	const id = (await made.json()).id as string;

	await page.goto(`/sites/${id}`);
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await expect(page.getByRole('form', { name: /^Editing / })).toBeVisible();

	const offences = await nativeChromeOn(page, `/sites/${id} (editing)`);
	expect(offences.length, `\n${report(offences)}\n`).toBe(0);
});

test('nor the list the search box drops down while somebody is typing', async ({ page }) => {
	await page.route('**/api/search/suggest*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				token: null,
				filters: [
					{ field: 'tags', label: 'Tags', hint: 'A Tag on the file', example: 'tags:beach' }
				],
				matches: [],
				recent: [],
				replace_from: 0,
				for_query: 'tag'
			})
		})
	);
	await page.goto('/browse');
	const box = page.getByRole('combobox', { name: 'Search' });
	await box.click();
	await box.fill('tag');
	await expect(page.getByRole('listbox')).toBeVisible();

	const offences = await nativeChromeOn(page, '/browse (search suggestions)');
	expect(offences.length, `\n${report(offences)}\n`).toBe(0);
});

test('nor the controls the sidebar only grows while it is being rearranged', async ({ page }) => {
	await page.goto('/browse');
	await page.getByRole('link', { name: 'Tags', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await expect(page.getByRole('button', { name: 'Done' })).toBeVisible();

	const offences = await nativeChromeOn(page, '/browse (rearranging the sidebar)');
	expect(offences.length, `\n${report(offences)}\n`).toBe(0);
});

async function squareCorners(page: Page, where: string): Promise<string[]> {
	await drewControls(page, where);
	return page.evaluate((where) => {
		const scrim = (element: Element, style: CSSStyleDeclaration) => {
			if (style.position !== 'fixed') return false;
			const box = element.getBoundingClientRect();
			return box.width >= window.innerWidth && box.height >= window.innerHeight;
		};

		const bare = (style: CSSStyleDeclaration) => {
			const background = style.backgroundColor;
			const invisible =
				background === 'transparent' || background === 'rgba(0, 0, 0, 0)' || background === '';
			return invisible && style.borderStyle === 'none';
		};

		const drawn = (element: Element) => {
			const box = element.getBoundingClientRect();
			if (box.width === 0 || box.height === 0) return false;
			const style = getComputedStyle(element);
			return style.visibility !== 'hidden' && style.display !== 'none' && style.opacity !== '0';
		};

		return Array.from(document.querySelectorAll('button'))
			.filter(drawn)
			.filter((element) => {
				const style = getComputedStyle(element);
				if (bare(style)) return false;
				if (scrim(element, style)) return false;
				return ['borderTopLeftRadius', 'borderTopRightRadius'].every(
					(corner) => parseFloat(style[corner as never] as string) === 0
				);
			})
			.map((element) => {
				const label = (element.textContent ?? '').trim() || element.getAttribute('aria-label');
				return `${where}: "${label ?? '(no label)'}" has square corners`;
			});
	}, where);
}

for (const section of SECTIONS) {
	test(`no button in Settings > ${section} has a square corner`, async ({ page }) => {
		await page.goto(`/settings/${section}`);
		await expect(page.locator('.settings')).toBeVisible();

		const found = await squareCorners(page, `/settings/${section}`);
		expect(found, `\n${found.join('\n')}\n`).toEqual([]);
	});
}

for (const screen of SCREENS) {
	test(`no button on ${screen} has a square corner`, async ({ page }) => {
		await fillTheThinScreens(page);
		await page.goto(screen);
		await expect(page.locator('nav.rail')).toBeVisible();

		const found = await squareCorners(page, screen);
		expect(found, `\n${found.join('\n')}\n`).toEqual([]);
	});
}

test('no sweep passes a screen that drew nothing', async ({ page }) => {
	await page.goto('/browse');
	await expect(page.locator('nav.rail')).toBeVisible();
	await page.addStyleTag({ content: 'main * { display: none !important; }' });

	const said = /drew no controls of its own/;
	await Promise.all(
		[nativeChromeOn, squareCorners, visibleFilePickers].map((sweep) =>
			expect(sweep(page, '/browse')).rejects.toThrow(said)
		)
	);
});

test('and the square-corner check can tell when a corner really is square', async ({ page }) => {
	await page.goto('/browse');
	await expect(page.locator('nav.rail')).toBeVisible();

	await page.evaluate(() => {
		const planted = document.createElement('button');
		planted.textContent = 'Planted';
		planted.style.cssText =
			'position:fixed;top:0;left:0;background:#123;border:1px solid #456;border-radius:0;z-index:9999';
		document.body.append(planted);
	});

	const found = await squareCorners(page, '/browse');
	expect(found.some((one) => one.includes('Planted'))).toBe(true);
});

async function visibleFilePickers(page: Page, where: string): Promise<string[]> {
	await drewControls(page, where);
	return page.evaluate(() =>
		Array.from(document.querySelectorAll('input[type="file"]'))
			.filter((element) => {
				const box = element.getBoundingClientRect();
				const style = getComputedStyle(element);
				return (
					box.width > 2 &&
					box.height > 2 &&
					style.visibility !== 'hidden' &&
					style.display !== 'none' &&
					style.opacity !== '0'
				);
			})
			.map((element) => element.id || element.className || '(unnamed file input)')
	);
}

for (const section of SECTIONS) {
	test(`no bare file picker in Settings > ${section}`, async ({ page }) => {
		await page.goto(`/settings/${section}`);
		await expect(page.locator('.settings')).toBeVisible();

		const bare = await visibleFilePickers(page, `/settings/${section}`);
		expect(
			bare,
			`\nA file input is on screen. The browser draws its own button and label inside one and no\n` +
				`CSS can reach them. Hide it the way the backup and Identify panes do (clipped to a\n` +
				`pixel, still in the page) and put a styled <label for> in front of it.\n  ${bare.join('\n  ')}\n`
		).toEqual([]);
	});
}

test('and that check can tell when a file picker is bare', async ({ page }) => {
	await page.goto('/settings/backup');
	await expect(page.locator('.settings')).toBeVisible();

	await page.evaluate(() => {
		const planted = document.createElement('input');
		planted.type = 'file';
		planted.id = 'planted-picker';
		document.body.append(planted);
	});

	expect(await visibleFilePickers(page, '/settings/backup')).toContain('planted-picker');
});

const PICKABLE = [
	{ screen: '/organize/faces-to-name', card: 'a.faces' },
	{ screen: '/organize/known-people', card: 'a.faces' },
	{ screen: '/browse', card: '.tile' }
];

for (const { screen, card } of PICKABLE) {
	test(`no button in the selection bar on ${screen} has a square corner`, async ({ page }) => {
		await fillTheThinScreens(page);
		await page.goto(screen);
		await expect(page.locator('nav.rail')).toBeVisible();

		const first = page.locator(card).first();
		await expect(
			first,
			`${screen} drew nothing to pick, so this would prove nothing`
		).toBeVisible();
		await first.click({ modifiers: ['Control'] });

		const bar = page.getByRole('region', { name: 'Selection' });
		await expect(bar, 'picking something drew no selection bar').toBeVisible();

		const found = await squareCorners(page, `${screen} (selection bar)`);
		expect(found, `\n${found.join('\n')}\n`).toEqual([]);
	});
}
