import {
	expect,
	test as base,
	type APIRequestContext,
	type Cookie,
	type LaunchOptions,
	type Locator,
	type Page
} from '@playwright/test';

import { signIn, tipsSeen } from './admin';
import { COUNTING_THE_LIBRARY } from '../src/lib/jobs/estimating';
import { PORTS_IN_ORDER } from './launch';
import { rewrite } from './routes';
import { stillFor, readAny, readAll } from './settled';
import { PRESSED_VIEWPORTS } from './widths';

const SERVER = process.env.VISUAL_URL;
const USERNAME = process.env.VISUAL_USERNAME;
const PASSWORD = process.env.VISUAL_PASSWORD;
const READY = Boolean(SERVER && USERNAME && PASSWORD && process.env.VISUAL_BASELINES);

interface Session {
	cookies: Cookie[];
	server: APIRequestContext | null;
}

const test = base.extend<object, { session: Session; launchOptions: LaunchOptions }>({
	launchOptions: [PORTS_IN_ORDER, { scope: 'worker' }],
	session: [
		async ({ browser }, use) => {
			if (!READY) {
				await use({ cookies: [], server: null });
				return;
			}
			const context = await browser.newContext({ baseURL: SERVER });
			const answer = await signIn(context.request, USERNAME as string, PASSWORD as string);
			expect(answer.ok(), `signing in to ${SERVER}: ${answer.status()}`).toBe(true);
			await use({ cookies: await context.cookies(), server: context.request });
			await context.close();
		},
		{ scope: 'worker' }
	],
	page: async ({ page, session }, use) => {
		await page.context().addCookies(session.cookies);
		const closed = session.server ? await tipsSeen(page) : {};
		await page.route('**/api/settings/interface', (route) =>
			route.request().method() === 'GET'
				? rewrite<{ state: Record<string, string> }>(route, ({ state }) =>
						Object.assign(state, closed)
					)
				: route.fallback()
		);
		await use(page);
	}
});

test.skip(!READY, 'set VISUAL_URL, VISUAL_USERNAME, VISUAL_PASSWORD and VISUAL_BASELINES');

const REST_WITHIN_MS = 60_000;
const LOOK_AGAIN_MS = 500;

test.describe.configure({ timeout: 3 * REST_WITHIN_MS });

const THE_SAME = { maxDiffPixels: 0, threshold: 0.04 } as const;

async function workOf(server: APIRequestContext): Promise<{ running: string[]; line: string }> {
	const [queue, tasks, glance] = await Promise.all([
		server.get('/api/jobs?limit=1'),
		server.get('/api/tasks'),
		server.get('/api/jobs/glance')
	]);
	expect(
		queue.ok() && tasks.ok() && glance.ok(),
		'the server did not say what it is working on'
	).toBe(true);
	type Row = { label: string; record: { state: string } };
	const { working } = (await glance.json()) as { working: number };
	const { counts, families, housekeeping } = (await queue.json()) as {
		counts: Record<string, number>;
		families: Record<string, Row>;
		housekeeping: Row[];
	};
	const rehearsing = (
		(await tasks.json()) as { tasks: { title: string; dry_running: boolean }[] }
	).tasks.filter((task) => task.dry_running);
	const running = [...Object.values(families), ...housekeeping]
		.filter((row) => row.record.state === 'working')
		.map((row) => row.label)
		.concat(rehearsing.map((task) => task.title));
	if (running.length === 0 && (counts.running ?? 0) > 0) running.push('a task');
	return { running, line: JSON.stringify([counts, working]) };
}

async function atRest(server: APIRequestContext | null): Promise<void> {
	if (server === null) return;
	let before = '';
	let running: string[] = [];
	const deadline = Date.now() + REST_WITHIN_MS;
	for (;;) {
		const now = await workOf(server);
		running = now.running;
		if (running.length === 0 && now.line === before) return;
		before = now.line;
		if (Date.now() > deadline) break;
		await new Promise((done) => setTimeout(done, LOOK_AGAIN_MS));
	}
	throw new Error(
		`Sift was still working after ${REST_WITHIN_MS / 1000} seconds (${running.join(', ') || 'tasks starting'}), ` +
			'and a screen that is still changing has no photograph to compare. ' +
			'Run this again when Settings > Tasks and Activity shows nothing running.'
	);
}

const HELD = `
	[data-live] {
		display: block !important;
		inline-size: 100% !important;
		block-size: 1lh !important;
		overflow: hidden !important;
		background: magenta !important;
		color: transparent !important;
	}
	[data-live] > * {
		visibility: hidden !important;
	}
	[data-live='sometimes'],
	:has(> [data-live='sometimes']:only-child) {
		display: none !important;
	}
	[data-ground] {
		visibility: hidden !important;
	}
	:is(main, [role='dialog']) :is(img, video) {
		object-position: 99999px 99999px !important;
		background: magenta !important;
	}
`;

const covered = (what: string): string => `
	:is(${what}) {
		background: magenta !important;
	}
	:is(${what}) > * {
		opacity: 0 !important;
	}
`;

async function settle(page: Page): Promise<void> {
	await page.waitForLoadState('load');
	await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => undefined);
	await page.evaluate(() => document.fonts.ready);
	await page
		.waitForFunction(
			() =>
				!document.querySelector('.bone, [aria-busy="true"]') &&
				Array.from(document.images).every((image) => image.complete),
			undefined,
			{ timeout: 15_000 }
		)
		.catch(() => undefined);
}

const PICTURES = 'main img, main video, [role="dialog"] img, [role="dialog"] video';

async function markGrounds(page: Page): Promise<void> {
	await readAny(page.locator(PICTURES), (pictures) => {
		for (const picture of pictures) {
			const blurred = getComputedStyle(picture).filter.includes('blur(');
			picture.toggleAttribute('data-ground', blurred);
		}
	});
}

interface Screen {
	name: string;
	path: string;
	also?: string;
	from?: string;
}

async function screen(
	page: Page,
	server: APIRequestContext | null,
	{ name, path, also, from }: Screen
): Promise<void> {
	for (const [at, size] of PRESSED_VIEWPORTS.entries()) {
		await page.setViewportSize(size);
		await atRest(server);
		await expect(async () => {
			await page.goto(path);
			await settle(page);
			await expect(page.getByText(COUNTING_THE_LIBRARY)).toHaveCount(0, { timeout: 2_000 });
		}).toPass({ timeout: REST_WITHIN_MS });
		await page.addStyleTag({ content: also ? HELD + covered(also) : HELD });
		await markGrounds(page);
		if (from) await page.locator(from).evaluate((part) => part.scrollIntoView());
		const called = at === 0 ? `screen-${name}.png` : `screen-${name}-${size.width}.png`;
		await expect.soft(page, `${name} at ${size.width}`).toHaveScreenshot(called, THE_SAME);
	}
}

async function firstLink(page: Page, from: string, prefix: string): Promise<string | null> {
	await page.goto(from);
	await settle(page);
	const hrefs = await readAny(page.locator(`a[href^="${prefix}"]`), (links) =>
		links.map((link) => link.getAttribute('href') ?? '')
	);
	const opens = (href: string) => /^\/[a-z-]+\/[^/?#]+$/.test(href) && !href.endsWith('/new');
	return hrefs.find(opens) ?? null;
}

async function wholeInView(page: Page, entry: Locator): Promise<void> {
	const [design] = PRESSED_VIEWPORTS;
	let height: number = design.height;
	for (let tries = 0; tries < 4; tries += 1) {
		await page.setViewportSize({ width: design.width, height });
		const cut = await entry.evaluate((section) => {
			const body = section.closest('.frame-body');
			if (!body) throw new Error('the design gallery is not drawn in a page frame');
			section.scrollIntoView();
			const [box, room] = [section.getBoundingClientRect(), body.getBoundingClientRect()];
			return Math.ceil(Math.max(0, room.top - box.top) + Math.max(0, box.bottom - room.bottom));
		});
		if (cut === 0) return;
		height += cut;
	}
	throw new Error('an entry of the design gallery grows with the window, so none holds it whole');
}

async function ownBubblesOnly(entry: Locator): Promise<void> {
	await entry.evaluate((section) => {
		for (const bubble of document.querySelectorAll<HTMLElement>('body > [role="tooltip"]')) {
			const own = section.querySelector(`[aria-describedby~="${CSS.escape(bubble.id)}"]`);
			bubble.style.visibility = own ? '' : 'hidden';
		}
	});
}

test('every entry of the design gallery', async ({ page, session }) => {
	test.setTimeout(15 * 60_000);
	await atRest(session.server);
	await page.clock.setFixedTime(1_800_000_000_000);
	await page.goto('/design');
	await settle(page);
	const gallery = await page
		.locator('div.gallery')
		.first()
		.waitFor({ timeout: 10_000 })
		.then(
			() => true,
			() => false
		);
	test.skip(!gallery, `${SERVER} has no design gallery at /design`);
	await page.addStyleTag({ content: 'header.topbar { visibility: hidden; }' });
	const ids = await readAll(page.locator('section.specimen'), (sections) =>
		sections.map((section) => section.id)
	);
	expect(ids.length, 'the gallery drew no entries').toBeGreaterThan(0);
	await stillFor(page.locator('div.gallery').first());
	for (const id of ids) {
		const entry = page.locator(`section.specimen[id="${id}"]`);
		await wholeInView(page, entry);
		await ownBubblesOnly(entry);
		await page.evaluate(
			() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))
		);
		await expect.soft(entry, id).toHaveScreenshot(`design-${id}.png`, THE_SAME);
	}
});

const SCREENS: readonly Screen[] = [
	{ name: 'browse', path: '/browse' },
	{ name: 'people', path: '/people' },
	{ name: 'sites', path: '/sites' },
	{ name: 'collections', path: '/collections' },
	{ name: 'tags', path: '/tags' },
	{ name: 'organize', path: '/organize' },
	{ name: 'theater', path: '/theater', also: 'main .stalls' },
	{ name: 'downloads', path: '/downloads' },
	{
		name: 'activity',
		path: '/settings/tasks',
		also: '.queue',
		from: '[id="tasks.stages"]'
	},
	{ name: 'settings-general', path: '/settings/general' },
	{ name: 'settings-appearance', path: '/settings/appearance' },
	{ name: 'settings-folders', path: '/settings/library' },
	{ name: 'settings-faces', path: '/settings/faces' },
	{ name: 'settings-tasks', path: '/settings/tasks' },
	{ name: 'empty-search', path: '/browse?q=nothing-in-any-library-matches-this' }
];

for (const one of SCREENS) {
	test(`the ${one.name} screen`, async ({ page, session }) => {
		await screen(page, session.server, one);
	});
}

test('the insights screen', async ({ page, session }) => {
	const answer = await page.request.get('/api/insights?period=all');
	expect(answer.ok(), `reading Insights: ${answer.status()}`).toBe(true);
	const { from, to } = (await answer.json()) as { from: string; to: string };
	test.skip(from.slice(0, 7) === to.slice(0, 7), 'this library has no month that is over yet');
	const path = `/insights?period=month&at=${from}`;
	await screen(page, session.server, { name: 'insights', path });
});

test('a person page', async ({ page, session }) => {
	const person = await firstLink(page, '/people', '/people/');
	test.skip(person === null, 'this library has no person to open');
	await screen(page, session.server, { name: 'person', path: person as string });
});

test('a queue on Organize', async ({ page, session }) => {
	await atRest(session.server);
	await page.goto('/organize');
	await settle(page);
	const waiting = page
		.locator('.board-card')
		.filter({ hasNot: page.locator('.caught-up') })
		.getByRole('button', { name: /^Review / });
	test.skip((await waiting.count()) === 0, 'this library has no queue with work in it');
	await waiting.first().click();
	await expect(page).not.toHaveURL(/\/organize(?:[?#]|$)/);
	const { pathname, search } = new URL(page.url());
	await screen(page, session.server, { name: 'queue', path: pathname + search });
});

test('a file page', async ({ page, session }) => {
	const answer = await page.request.get('/api/assets?limit=1');
	const items = answer.ok() ? ((await answer.json()).items as { id: string }[]) : [];
	test.skip(items.length === 0, 'this library has no file to open');
	await screen(page, session.server, { name: 'file', path: `/asset/${items[0].id}` });
});

test('the sign-in screen', async ({ page, session }) => {
	await page.context().clearCookies();
	await screen(page, session.server, { name: 'sign-in', path: '/login' });
});
