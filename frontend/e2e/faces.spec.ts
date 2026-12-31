/* Recognizing faces with no model shipped: the screens exist, a fresh install reads as switched off
 * rather than broken, and the consent gate says what it consents to. */
import { type Page } from '@playwright/test';
import { expect, test } from './test';
/* `\s+` between words: Playwright does not normalise whitespace for a regular expression. */
import { signInAsAdmin } from './admin';
import { pressCrumb } from './trail';

/* Set through the endpoint: the feature is install-wide and the server is shared, so pressing the
 * switch would toggle whatever the last test left. */
async function setFaces(page: Page, on: boolean): Promise<void> {
	const me = await page.request.get('/api/auth/me');
	const token = (await me.json()).csrf_token as string;
	const written = await page.request.put('/api/settings', {
		data: { values: { 'faces.enabled': on } },
		headers: { 'x-csrf-token': token }
	});
	expect(written.ok(), await written.text()).toBeTruthy();
}

/* Serial: the switch is install-wide, and half these tests need it on. */
test.describe.configure({ mode: 'serial' });

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

/* Left off, or every later spec's files queue a scan that can never run. */
test.afterAll(async ({ browser }) => {
	const page = await browser.newPage();
	try {
		await signInAsAdmin(page);
		await setFaces(page, false);
	} finally {
		await page.close();
	}
});

test('the face queues: the board leaves an empty pile off, and one page holds them as tabs', async ({
	page
}) => {
	/* The doors that exist: the rail to the board, and tabs inside one queue. The face queues are
	 * absent from the board while recognition is off. */
	await setFaces(page, true);
	await page.goto('/browse');

	await page.locator('nav[aria-label="Main"] a[data-rail-row="organize"]').click();
	await expect(page).toHaveURL(/\/organize(\?|$)/);

	/* With no model nothing waits; the pile's card says so and still opens its page. Read on the
	 * card: the board's own sentence is about every pile, and another spec's pile may be waiting. */
	const faces = page
		.getByRole('listitem')
		.filter({ has: page.getByRole('heading', { name: 'Faces', exact: true }) });
	await expect(faces.getByText('Nothing to review', { exact: true })).toBeVisible();
	await expect(faces.getByRole('button', { name: 'Review Faces', exact: true })).toBeVisible();

	/* The group's first queue is named for it. */
	await page.goto('/organize/faces');
	await expect(page).toHaveURL(/\/organize\/faces$/);

	/* The queues sharing a page are tabs (`kernel/workbench.Queue.group`). */
	await page
		.getByRole('navigation', { name: 'Sections on this page' })
		.getByRole('link', { name: /^People/ })
		.click();
	await expect(page).toHaveURL(/\/organize\/known-people$/);
});

test('with nothing found, the sections say what they are for rather than looking broken', async ({
	page
}) => {
	await setFaces(page, true);
	await page.goto('/organize/faces');

	// Every install with no model sits here, so it explains rather than errs.
	await expect(page.getByText(/look\s+like\s+People\s+you've\s+already\s+named/)).toBeVisible();

	// Discarded is a chip of Unnamed faces, and its own older address still opens it.
	await page.goto('/organize/discarded-faces');
	await expect(page).toHaveURL(/\/organize\/faces-to-name\?show=discarded$/);
	await expect(page.getByText(/You\s+can\s+restore\s+groups\s+you\s+discard\s+here/)).toBeVisible();
	const chip = page.getByRole('link', { name: '0 discarded groups' });
	await expect(chip).toHaveAttribute('aria-current', 'page');
	await chip.click();
	await expect(page).toHaveURL(/\/organize\/faces-to-name$/);
	await expect(page.getByText(/Faces\s+Sift\s+doesn't\s+recognize/)).toBeVisible();
});

/** Where the recognition switches stand; the Faces pane links there. */
async function theIdentifyPage(page: Page): Promise<void> {
	await page.goto('/settings/tasks');
	await page.getByRole('button', { name: 'More for Identify', exact: true }).click();
	await page.getByRole('menuitem', { name: 'Settings' }).click();
}

async function theFacesPane(page: Page): Promise<void> {
	await page.goto('/settings/faces');
}

test("Identify's page says where the switch stands, and its link lands beside the switch", async ({
	page
}) => {
	const row = page
		.locator('.row')
		.filter({ has: page.getByRole('link', { name: 'Open Faces settings' }) });

	await setFaces(page, false);
	await theIdentifyPage(page);
	await expect(row.locator('.state')).toHaveText('Off');

	await setFaces(page, true);
	await theIdentifyPage(page);
	await expect(row.locator('.state')).toHaveText('On');

	await row.getByRole('link', { name: 'Open Faces settings' }).click();
	await expect(page).toHaveURL(/\/settings\/faces#faces\.enabled$/);
	const turned = page.getByRole('switch', { name: /Use facial recognition/i });
	await expect(turned).toBeVisible();
	await expect(turned).toBeChecked();
	await setFaces(page, false);
});

test('the switch is drawn as a consent gate, and says what stays on the machine', async ({
	page
}) => {
	await setFaces(page, false);
	await theFacesPane(page);

	await expect(page.getByRole('switch', { name: /Use facial recognition/i })).toBeVisible();

	// The promise is the feature: this is what somebody reads to decide.
	await expect(
		page.getByText(
			/runs\s+on\s+the\s+computer\s+running\s+Sift,\s+and\s+your\s+files\s+never\s+leave\s+it/
		)
	).toBeVisible();

	// Off on a fresh install: the pane's controls are absent, one row opens the tuning page.
	await page.goto('/settings/faces');
	await expect(
		page.getByText(/Off\.\s+Sift\s+keeps\s+the\s+faces\s+it\s+already\s+found\./)
	).toBeVisible();
	await expect(page.getByText(/minimum\s+face\s+quality/i)).toBeHidden();
	// Off is a state, not a fault.
	await expect(
		page
			.getByText('Facial recognition is off. Turn it on in Settings > Faces.', { exact: true })
			.first()
	).toBeVisible();
	await expect(page.getByText("Sift couldn't load this list.")).toHaveCount(0);
});

test('switching it on does not claim it is ready, because no model ships with Sift', async ({
	page
}) => {
	// Pressed here, because the press is the subject.
	await setFaces(page, false);
	await theFacesPane(page);
	await page.getByRole('switch', { name: /Use facial recognition/i }).click();

	// What `ready` exists for: a fresh install must not read as broken.
	await expect(page.getByText(/haven't\s+downloaded\s+the\s+models\s+yet/).first()).toBeVisible();
	await page.goto('/settings/faces');
	await expect(page.getByText(/minimum\s+face\s+quality/i)).toBeVisible();
});

test('the way to delete everything is separate from the switch, and says so', async ({ page }) => {
	await setFaces(page, false);
	await page.goto('/settings/faces');
	// The switch has one home, this pane; Identify's page says where it stands and links here.
	await expect(page.getByRole('switch', { name: /Use facial recognition/i })).toHaveCount(1);
	await theIdentifyPage(page);
	await expect(page.getByRole('switch', { name: /Use facial recognition/i })).toHaveCount(0);
	await page.getByRole('link', { name: 'Open Faces settings' }).click();
	await expect(page).toHaveURL(/\/settings\/faces#faces\.enabled/);

	// What was collected is kept, so this must not be reachable by accident.
	await expect(page.getByText(/keeps\s+the\s+faces\s+it\s+already\s+found/)).toBeVisible();
	await page.getByRole('button', { name: 'Delete face data' }).click();

	const dialog = page.getByRole('alertdialog');
	await expect(dialog).toBeVisible();
	// What stays is one press away, under the consequence.
	await dialog.getByText('More about this', { exact: true }).click();
	await expect(dialog.getByText(/doesn't\s+change\s+your\s+files/i)).toBeVisible();
	await expect(dialog.getByText(/permanently\s+deletes/i)).toBeVisible();
});

test('a fresh install is offered the download, and told what it costs', async ({ page }) => {
	await setFaces(page, true);
	await page.goto('/settings/faces');

	// The one control that reaches the internet: what it fetches is licensed by others.
	const fetch = page.getByRole('button', { name: 'Download the models' });
	await expect(fetch).toBeVisible();

	// The consent gate is in front of the network call.
	await setFaces(page, false);
	await page.reload();
	await expect(fetch).toBeHidden();
});

/*
 * Back to the wall from a person's page, with tabs in between: each tab pushes history, so the
 * crumb goes to the wall's REMEMBERED address. `noteAddress` must treat a change of query as
 * standing still, and the wall must have written its row into the address.
 */
const FACE = {
	track_id: 't1',
	asset_id: 'a1',
	art: null,
	attribution: null,
	confidence: 0.9,
	started_ms: 0,
	ended_ms: 1000,
	is_reference: false,
	locked: false,
	person_id: 'idp1',
	person_name: 'Wren Halloway',
	pile_id: null,
	pile_status: null,
	teachable: true
};

/* The wall reads the people, the page one person's appearances; the patterns cannot collide. */
async function twoPeople(page: Page) {
	await page.route('**/api/faces/identified/people?*', (route) =>
		route.fulfill({
			json: {
				people: [
					{ person_id: 'idp1', person_name: 'Wren Halloway', size: 3, waiting: 0, faces: [FACE] },
					{
						person_id: 'idp2',
						person_name: 'Tobin Aske',
						size: 2,
						waiting: 0,
						faces: [{ ...FACE, track_id: 't2', person_id: 'idp2' }]
					}
				],
				total: 2,
				offset: 0
			}
		})
	);
	await page.route('**/api/faces/identified/people/*', (route) =>
		route.fulfill({
			json: { items: [FACE], total: 1, offset: 0, person_name: 'Wren Halloway' }
		})
	);
}

/** A wall of more people than one page holds, answered from a row or an offset as the server does. */
async function pagesOfPeople(page: Page) {
	const everybody = Array.from({ length: 60 }, (_, at) => {
		const nth = String(at).padStart(2, '0');
		return { id: `idp${nth}`, name: `Wren Halloway ${nth}` };
	});
	await page.route('**/api/faces/identified/people?*', (route) => {
		const asked = new URL(route.request().url()).searchParams;
		const from = everybody.findIndex((one) => one.id === asked.get('from'));
		const offset = from >= 0 ? from : Number(asked.get('offset') ?? 0);
		const shown = everybody.slice(offset, offset + Number(asked.get('limit')));
		return route.fulfill({
			json: {
				people: shown.map(({ id, name }) => ({
					person_id: id,
					person_name: name,
					size: 1,
					waiting: 0,
					faces: [{ ...FACE, track_id: `t-${id}`, person_id: id, person_name: name }]
				})),
				total: everybody.length,
				offset
			}
		});
	});
	await page.route('**/api/faces/identified/people/*', (route) => {
		const id = new URL(route.request().url()).pathname.split('/').at(-1);
		const name = everybody.find((one) => one.id === id)?.name;
		return route.fulfill({ json: { items: [FACE], total: 1, offset: 0, person_name: name } });
	});
}

test('a tab pressed on a person does not lose the wall the trail comes back to', async ({
	page
}) => {
	await setFaces(page, true);
	await pagesOfPeople(page);

	/* Matched by path: the tab it opens on is the query's. */
	const into = (id: string) => page.locator(`a[href^="/organize/known-people/${id}"]`);
	await page.goto('/organize/known-people');
	await expect(into('idp00')).toBeVisible();

	/* A page on, since the top of a wall is no place and writes nothing. */
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(into('idp00')).toHaveCount(0);

	/* The way back is FOR the row the wall names, the first one drawn. */
	const first = page.locator('a[href^="/organize/known-people/idp"]').first();
	await expect(first).toBeVisible();
	const id = /known-people\/(idp\d\d)/.exec((await first.getAttribute('href'))!)![1];
	await expect.poll(() => new URL(page.url()).searchParams.get('from')).toBe(id);
	const address = new URL(page.url()).search;

	await into(id).click();
	await expect(page).toHaveURL(new RegExp(`/organize/known-people/${id}`));
	await expect(page.getByRole('heading', { name: `Wren Halloway ${id.slice(-2)}` })).toBeVisible();

	/* A tab: this same page with a different question. */
	await page
		.getByRole('navigation', { name: 'What to show' })
		.getByRole('link', { name: 'Recognized' })
		.click();
	await expect(page).toHaveURL(new RegExp(`/organize/known-people/${id}\\?show=named`));

	/* The queue's crumb, by name. */
	await pressCrumb(page, 'People');

	await expect(page).toHaveURL(/\/organize\/known-people(\?|$)/);
	await expect(into(id)).toBeVisible();
	expect(
		new URL(page.url()).search,
		'the row the wall was showing was thrown away by the tab'
	).toBe(address);
});

test('the tabs pressed on a person are one history entry: Back leaves the page', async ({
	page
}) => {
	await setFaces(page, true);
	await twoPeople(page);

	await page.goto('/organize/known-people');
	await page.locator('a[href^="/organize/known-people/idp1"]').click();
	await expect(page).toHaveURL(/\/organize\/known-people\/idp1/);

	const tabs = page.getByRole('navigation', { name: 'What to show' });
	// Each tab is waited for by its own address: a press still navigating writes over a Back.
	const shown = {
		Recognized: 'named',
		'Needs your input': 'suggested'
	};
	for (const [name, show] of Object.entries(shown)) {
		const tab = tabs.getByRole('link', { name });
		await tab.click();
		await expect(tab).toHaveAttribute('aria-current', 'page');
		await expect(page).toHaveURL(new RegExp(`/organize/known-people/idp1\\?show=${show}$`));
	}

	await page.goBack();
	// One Back for every tab press; a loaded runner is given its time to leave.
	await expect(page).toHaveURL(/\/organize\/known-people(\?|$)/, { timeout: 20000 });
});

/** `count` faces of nobody yet. */
function unnamed(stem: string, count: number) {
	return Array.from({ length: count }, (_, at) => ({
		...FACE,
		track_id: `${stem}-${at}`,
		person_id: null,
		person_name: null
	}));
}

/** Two people with faces to confirm, and one with five groups that may be them. */
async function facesToConfirm(page: Page) {
	const card = (over: object) => ({
		kind: 'person',
		id: '',
		person_id: null,
		person_name: null,
		size: 0,
		best: 0.8,
		source: null,
		status: null,
		faces: [],
		groups: [],
		...over
	});
	const items = [
		card({ id: 'ask1', person_name: 'Wren Halloway', size: 30, faces: unnamed('w', 12) }),
		card({ id: 'ask2', person_name: 'Tobin Aske', size: 3, faces: unnamed('t', 3) }),
		card({
			kind: 'may_be',
			id: 'ask3',
			person_name: 'Orrin Blythe',
			size: 40,
			groups: Array.from({ length: 5 }, (_, at) => ({
				pile_id: `g${at}`,
				size: 8,
				ticked: at === 0,
				likeness: 0.7,
				reasons: [],
				faces: unnamed(`g${at}`, 8)
			}))
		})
	];
	await page.route('**/api/faces/to-check?*', (route) =>
		route.fulfill({ json: { items, total: items.length, offset: 0, small_groups: 0 } })
	);
	await page.route('**/api/faces/*/crop*', (route) => route.fulfill({ status: 404 }));
	await page.goto('/organize/faces');
	const cards = page.locator('.panel li');
	await expect(cards).toHaveCount(items.length);
	return cards;
}

test('a card of faces to confirm is two rows of six, and its ground opens the review', async ({
	page
}) => {
	await setFaces(page, true);
	const cards = await facesToConfirm(page);

	const many = cards.nth(0);
	await expect(many.locator('.faces > *')).toHaveCount(12);
	// Eleven faces and the count of the other nineteen.
	await expect(many.locator('.faces > *').last()).toHaveText('+19');
	await expect(cards.nth(1).locator('.faces > *')).toHaveCount(12);
	await expect(cards.nth(1).locator('.faces img')).toHaveCount(3);

	const [one, other] = [(await many.boundingBox())!, (await cards.nth(1).boundingBox())!];
	expect(Math.abs(one.height - other.height), 'the cards are two heights').toBeLessThanOrEqual(1);

	await many.locator('.detail').click();
	await expect(page).toHaveURL(/\/organize\/known-people\/ask1\?show=suggested&via=faces$/);
});

test('a card of more than three groups draws three and links to the others', async ({ page }) => {
	await setFaces(page, true);
	const groups = (await facesToConfirm(page)).nth(2);

	await expect(groups.locator('.strips .faces')).toHaveCount(3);
	await expect(groups.getByText('These 3 groups could be Orrin Blythe')).toBeVisible();
	const others = groups.getByRole('link', { name: 'and 2 more', exact: true });
	await expect(others).toHaveAttribute(
		'href',
		'/organize/known-people/ask3?show=suggested&via=faces'
	);
	await others.click();
	await expect(page).toHaveURL(/\/organize\/known-people\/ask3\?show=suggested&via=faces$/);
});
