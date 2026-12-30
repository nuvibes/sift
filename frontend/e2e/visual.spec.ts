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
import { COUNTING_THE_LIBRARY } from '../src/lib/jobs/calculating';
import { PORTS_IN_ORDER } from './launch';
import { rewrite } from './routes';
import { stillFor } from './settled';
import { PRESSED_VIEWPORTS } from './widths';

/* The interface photographed and compared with the last photographs somebody accepted.
 *
 * Every entry of the design gallery, element by element, at the width the design is drawn for, and
 * the screens people spend their time on at every size the interface is checked at (`widths.ts`),
 * the Windows snap width among them. A unit test reads one computed style; this reads the
 * whole picture, so a token that moves, a rule that reaches a stranger's element or a row that
 * loses its spacing shows up as the screens it changed.
 *
 * It runs against a server somebody names, never one it starts, and only when all four are set:
 *
 *     VISUAL_URL          the server, for example http://127.0.0.1:5171
 *     VISUAL_USERNAME     an admin on it
 *     VISUAL_PASSWORD     that admin's password
 *     VISUAL_BASELINES    the folder the accepted photographs live in, one per operating system (win32, linux)
 *
 * The photographs show whatever library that server holds, so they belong beside that library's
 * own data and never in this tree. A screen the library has nothing for (no person to open, no
 * queue with work in it) is skipped and says which.
 *
 * Two runs over an unchanged server take the same photographs. Three things keep them so: no
 * photograph is taken while Sift works (`atRest`), what an element marked `data-live` says is
 * covered and its room held (`HELD`), and Insights is read over a month that is over.
 *
 * Accepting a change is running it again with `--update-snapshots` after looking at the diff:
 *
 *     npx playwright test --project visual --update-snapshots
 */

const SERVER = process.env.VISUAL_URL;
const USERNAME = process.env.VISUAL_USERNAME;
const PASSWORD = process.env.VISUAL_PASSWORD;
const READY = Boolean(SERVER && USERNAME && PASSWORD && process.env.VISUAL_BASELINES);

interface Session {
	cookies: Cookie[];
	/** The same sign-in's own requests, for a test whose page is signed out. */
	server: APIRequestContext | null;
}

/* One sign-in per worker, lent to every test as its cookies: the server takes one sign-in at a time
 * per name and address, and a photograph per test would otherwise be a queue of logins. */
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
		// A tour not yet closed would lie over the screen. Answered as closed; nothing is written.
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

/** How long a photograph waits for Sift to finish what it is doing. */
const REST_WITHIN_MS = 60_000;
/** Between two looks at the queue: longer than one task takes to follow another. */
const LOOK_AGAIN_MS = 500;

test.describe.configure({ timeout: 3 * REST_WITHIN_MS });

/*
 * What still counts as the same photograph. One build photographed twice differs by steps of 6 in
 * 255 at most, which nobody sees; one changed word is 200 pixels and more. So a colour may drift
 * by about 10 in 255, and not one pixel by more: a share of the photograph (1 per cent is 16,000
 * pixels) lets a whole paragraph change unseen.
 */
const THE_SAME = { maxDiffPixels: 0, threshold: 0.04 } as const;

/* What the server is doing now, as one line that is the same on two looks only when nothing moved,
 * and whether any of it is running. Work held for later is queued and still, so it is at rest. */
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
	// A download and the upkeep no task row shows.
	if (running.length === 0 && (counts.running ?? 0) > 0) running.push('a task');
	return { running, line: JSON.stringify([counts, working]) };
}

/** Wait until nothing is running and nothing has moved between two looks. */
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

/* An element marked `data-live` says something else later with nobody touching the interface (an
 * age, a count of files, how the last run went). It is covered in the photograph, and held to one
 * line of its parent's width, so longer words cannot move what is under it. One marked
 * `data-live="sometimes"` is there only some of the time (a line said during quiet hours) and is
 * taken out, with the box drawn only to hold it. */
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

/* Covered by its own ground, never by the photograph's mask: that is painted over the page, on
 * whatever floats in front, a shut fold lies over or a scrolling box cuts off. */
const covered = (what: string): string => `
	:is(${what}) {
		background: magenta !important;
	}
	:is(${what}) > * {
		opacity: 0 !important;
	}
`;

/* A screen is photographed once it has stopped loading: no placeholder bone, nothing marked busy,
 * every picture decoded. A placeholder holds still, so the comparison's own retake cannot tell it
 * from the screen it stands for. */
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

/* A picture drawn blurred is the ground the interface stands on, and its box reaches past whatever
 * clips it, so `HELD` hides it rather than filling that box. */
async function markGrounds(page: Page): Promise<void> {
	await page.locator(PICTURES).evaluateAll((pictures) => {
		for (const picture of pictures) {
			const blurred = getComputedStyle(picture).filter.includes('blur(');
			picture.toggleAttribute('data-ground', blurred);
		}
	});
}

interface Screen {
	name: string;
	path: string;
	/** What else to cover, where a screen's content is chosen afresh on every visit. */
	also?: string;
	/** What to bring to the top first, for a part of a screen that starts below the window. */
	from?: string;
}

/* The library's own pictures are covered: what is compared is the interface around them, and a
 * picture that changes because the library did is not a change to the interface. */
async function screen(
	page: Page,
	server: APIRequestContext | null,
	{ name, path, also, from }: Screen
): Promise<void> {
	for (const [at, size] of PRESSED_VIEWPORTS.entries()) {
		await page.setViewportSize(size);
		await atRest(server);
		// A first count starts when a screen asks for it, so the screen is opened again until it has it.
		await expect(async () => {
			await page.goto(path);
			await settle(page);
			await expect(page.getByText(COUNTING_THE_LIBRARY)).toHaveCount(0, { timeout: 2_000 });
		}).toPass({ timeout: REST_WITHIN_MS });
		await page.addStyleTag({ content: also ? HELD + covered(also) : HELD });
		await markGrounds(page);
		if (from) await page.locator(from).evaluate((part) => part.scrollIntoView());
		// The design width keeps the name its photographs always had; the others say their width.
		const called = at === 0 ? `screen-${name}.png` : `screen-${name}-${size.width}.png`;
		await expect.soft(page, `${name} at ${size.width}`).toHaveScreenshot(called, THE_SAME);
	}
}

/* The first link on a page that opens one of the things it lists, or null when the library has
 * none. A link to a form (`/people/new`) is not one of them. */
async function firstLink(page: Page, from: string, prefix: string): Promise<string | null> {
	await page.goto(from);
	await settle(page);
	const hrefs = await page
		.locator(`a[href^="${prefix}"]`)
		.evaluateAll((links) => links.map((link) => link.getAttribute('href') ?? ''));
	const opens = (href: string) => /^\/[a-z-]+\/[^/?#]+$/.test(href) && !href.endsWith('/new');
	return hrefs.find(opens) ?? null;
}

/* An entry is photographed whole, from its top. The page scrolls inside the window, so an entry
 * taller than that box is cut to it, at whatever offset the last scroll left: the same words higher
 * or lower on the next run. The window is made tall enough to hold the entry instead, again when
 * the entry is sized by the window. */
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

/* A tooltip an entry holds open is drawn at the window's edge while its control is scrolled away,
 * over whichever entry stands there. Shown only with the entry its control is in, and never taken
 * out of the layout: it is placed again on every scroll, from its own size. */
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
	// The entries are drawn from stand-in data, so the moment they are read at is one as well.
	await page.clock.setFixedTime(1_800_000_000_000);
	await page.goto('/design');
	await settle(page);
	// The gallery is optional and a build without it has no /design page to photograph.
	const gallery = await page
		.locator('div.gallery')
		.first()
		.waitFor({ timeout: 10_000 })
		.then(
			() => true,
			() => false
		);
	test.skip(!gallery, `${SERVER} has no design gallery at /design`);
	/* The bar is fixed over the page, so an entry scrolled under it carries a slice of the bar at
	   whatever offset the scroll landed, and two loads of the same page differ by that slice.
	   Hidden, not removed: the layout it holds stays as it is. */
	await page.addStyleTag({ content: 'header.topbar { visibility: hidden; }' });
	const ids = await page
		.locator('section.specimen')
		.evaluateAll((sections) => sections.map((section) => section.id));
	expect(ids.length, 'the gallery drew no entries').toBeGreaterThan(0);
	// Some entries grow once the one file and the one person they borrow have been read.
	await stillFor(page.locator('div.gallery').first());
	for (const id of ids) {
		const entry = page.locator(`section.specimen[id="${id}"]`);
		await wholeInView(page, entry);
		await ownBubblesOnly(entry);
		// Two frames, so a component that measures itself once it is on screen has done so.
		await page.evaluate(
			() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))
		);
		// Animations stopped at their end, so an entry that arrives on a motion is photographed at rest.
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
	// The wall plays files picked at random, each cell sized to its file.
	{ name: 'theater', path: '/theater', also: 'main .stalls' },
	{ name: 'downloads', path: '/downloads' },
	// The runs of the queue are this machine's own; the table over them is what is compared.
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

/* The first month on record rather than today: today's figures, its tiles among them, move with
 * every visit, this run's included, and a month that is over stays as it was. */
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
	await expect(page).not.toHaveURL(/\/organize$/);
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
