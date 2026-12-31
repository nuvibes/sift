import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { ADMIN, PASSWORD, signInAsAdmin, signInByForm } from './admin';
import { rewrite } from './routes';
import { removePhotos, seedPhotos } from './seed';

/* The vault in a browser: only what the API tests cannot see. Hiding itself is checked at the
 * server; here, the control, the PIN prompt, and the refetch after opening. The grid is
 * intercepted to watch when it is asked for again. */

const PIN = '531642';

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

/** The PIN, set with the password through the real endpoint. */
async function givePin(page: Page): Promise<void> {
	const response = await page.request.put('/api/auth/pin', {
		data: { pin: PIN, current_password: PASSWORD },
		headers: { 'x-csrf-token': await csrfToken(page) }
	});
	expect(response.ok(), 'could not set the PIN').toBeTruthy();
}

async function csrfToken(page: Page): Promise<string> {
	const me = await page.request.get('/api/auth/me');
	return (await me.json()).csrf_token as string;
}

function countGridRequests(page: Page): { get: () => number } {
	let seen = 0;
	void page.route('**/api/assets?*', async (route) => {
		seen += 1;
		await route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 })
		});
	});
	return { get: () => seen };
}

// Serial: every test changes the shared admin's vault state and wrong-PIN count.
test.describe.configure({ mode: 'serial' });

// The top bar's: the Hidden page's own press has no pressed state.
const vaultButton = (page: Page) =>
	page.getByRole('button', { name: /^(Lock|Unlock) Hidden$/ }).and(page.locator('[aria-pressed]'));

/** Open the vault as a person does: the control, the PIN, Show. */
async function openWithPin(page: Page): Promise<void> {
	await vaultButton(page).click();
	const prompt = page.getByRole('alertdialog');
	await prompt.getByLabel('PIN').fill(PIN);
	await prompt.getByRole('button', { name: 'Show' }).click();
	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'true');
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	// The first-run dialog is modal and depends on other files' order.
	await givePin(page);
	// Every test starts shut: the unlock is per session on a shared server.
	await page.request.post('/api/vault/lock', {
		headers: { 'x-csrf-token': await csrfToken(page) }
	});
});

test('the control says which state the vault is in', async ({ page }) => {
	await page.goto('/browse');

	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'false');
});

test('opening the prompt puts the caret straight in the PIN field', async ({ page }) => {
	// `onOpenAutoFocus` puts first focus in the field; a plain `autofocus` loses to the dialog.
	await page.goto('/browse');

	await vaultButton(page).click();
	const prompt = page.getByRole('alertdialog');
	await expect(prompt).toBeVisible();

	await expect(prompt.getByLabel('PIN')).toBeFocused();
});

test('unlocking Hidden asks for the PIN, and a wrong one is refused', async ({ page }) => {
	await page.goto('/browse');

	await vaultButton(page).click();

	const prompt = page.getByRole('alertdialog');
	await expect(prompt).toBeVisible();
	await expect(prompt).toContainText('Enter your PIN');
	// Without this the app reads as broken after a restart.
	await expect(prompt).toContainText("They'll be visible until Hidden is locked again");

	await prompt.getByLabel('PIN').fill('000000');
	await prompt.getByRole('button', { name: 'Show' }).click();

	await expect(prompt.getByRole('alert')).toContainText('Incorrect PIN.');
	await expect(prompt).toBeVisible();
});

test('a wrong PIN on the Hidden page leaves the prompt standing too', async ({ page }) => {
	// The same prompt from the Hidden screen's control, the other door.
	await page.goto('/hidden');

	await page.getByRole('main').getByRole('button', { name: 'Unlock Hidden', exact: true }).click();

	const prompt = page.getByRole('alertdialog');
	await expect(prompt).toBeVisible();

	await prompt.getByLabel('PIN').fill('000000');
	await prompt.getByRole('button', { name: 'Show' }).click();

	await expect(prompt.getByRole('alert')).toContainText('Incorrect PIN.');
	await expect(prompt, 'the prompt went away instead of saying the PIN was wrong').toBeVisible();

	// Still usable, not merely present.
	await prompt.getByLabel('PIN').fill(PIN);
	await prompt.getByRole('button', { name: 'Show' }).click();
	await expect(prompt).toBeHidden();
});

test('the right PIN opens the vault and the screen asks the server again', async ({ page }) => {
	const grid = countGridRequests(page);
	await page.goto('/browse');
	await expect(vaultButton(page)).toBeVisible();
	const before = grid.get();

	await vaultButton(page).click();
	const prompt = page.getByRole('alertdialog');
	await prompt.getByLabel('PIN').fill(PIN);
	await prompt.getByRole('button', { name: 'Show' }).click();

	await expect(prompt).toBeHidden();
	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'true');

	// What was concealed was never sent, so only a fresh request can show it.
	await expect.poll(() => grid.get()).toBeGreaterThan(before);
});

/** App History's line about one file given a report, as a run has minutes after it ends. The report
 *  leaves Hidden out for as long as the server says this session's is locked. */
async function giveItsLineAReport(page: Page, assetId: string): Promise<void> {
	await page.route(
		(url) => url.pathname === '/api/ledger',
		(route) =>
			rewrite<{ items: { report: string | null }[] }>(route, ({ items }) => {
				const its = items.find((line) => JSON.stringify(line).includes(assetId));
				if (its) its.report = 'made-up-run';
			})
	);
	await page.route('**/api/performance/runs/made-up-run/report', async (route) => {
		const vault = await page.request.get('/api/vault');
		const { unlocked } = (await vault.json()) as { unlocked: boolean };
		await route.fulfill({
			json: { text: unlocked ? 'Read 2 files' : 'Read 1 file', hidden_left_out: !unlocked }
		});
	});
}

for (const width of [2286, 420]) {
	test(`a run's report opens Hidden from beside its own sentence at ${width}`, async ({ page }) => {
		const seeded = await seedPhotos(page, `report-${width}-${Date.now()}`, 1);
		try {
			const [assetId] = seeded.assetIds;
			await giveItsLineAReport(page, assetId);
			await page.setViewportSize({ width, height: 1000 });
			await page.goto('/settings/tasks?show=history#activity.history');
			const beside = page.locator('.left-out');
			// The runs of the tests before this one have reports of their own in the same list.
			const line = page
				.getByRole('listitem')
				.filter({ has: page.locator(`a[href="/asset/${assetId}"]`) });
			await line.getByRole('button', { name: 'Show report' }).click();
			await expect(page.locator('pre.report')).toHaveText('Read 1 file');
			await expect(beside).toBeVisible();
			const unlock = beside.getByRole('button', { name: 'Unlock Hidden' });
			await expect(unlock).toBeInViewport();
			const [words, press] = [
				(await beside.locator('p').boundingBox())!,
				(await unlock.boundingBox())!
			];
			// Beside the sentence, or on the line under it, and whole on the screen.
			expect(press.y).toBeLessThan(words.y + words.height + 24);
			expect(press.x + press.width).toBeLessThanOrEqual(width);

			await unlock.click();
			const prompt = page.getByRole('alertdialog');
			await expect(prompt).toContainText('Enter your PIN');
			await expect(prompt.getByLabel('PIN')).toBeFocused();
			await prompt.getByLabel('PIN').fill(PIN);
			await prompt.getByRole('button', { name: 'Show' }).click();
			await expect(prompt).toBeHidden();

			// The report is read again, whole, so nothing is said to be left out.
			await expect(page.locator('pre.report')).toHaveText('Read 2 files');
			await expect(beside).toHaveCount(0);
		} finally {
			await removePhotos(page, seeded);
		}
	});
}

test('an already-open vault still asks for the PIN to open again', async ({ page }) => {
	// The PIN every time, even when open: tidying this away as a double prompt would be wrong.
	await page.goto('/browse');
	await openWithPin(page);

	await vaultButton(page).click();
	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'false');

	await vaultButton(page).click();
	await expect(page.getByRole('alertdialog')).toBeVisible();
});

test('opening Sift starts locked, whatever the last session left open', async ({ page }) => {
	// The tab is reopened: a restart locks everything anyway, proving nothing about the setting.
	await page.request.post('/api/vault/unlock', {
		data: { pin: PIN },
		headers: { 'x-csrf-token': await csrfToken(page) }
	});

	await page.goto('/browse');

	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'false');
});

test('hiding them again takes one press and no proof', async ({ page }) => {
	const grid = countGridRequests(page);
	await page.goto('/browse');
	await vaultButton(page).click();
	const prompt = page.getByRole('alertdialog');
	await prompt.getByLabel('PIN').fill(PIN);
	await prompt.getByRole('button', { name: 'Show' }).click();
	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'true');
	const before = grid.get();

	await vaultButton(page).click();

	// No confirmation: this is also the panic button.
	await expect(page.getByRole('alertdialog')).toBeHidden();
	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'false');
	await expect.poll(() => grid.get()).toBeGreaterThan(before);
});

test('a cold session needs the password: the PIN cannot bring one back', async ({ page }) => {
	// Signed out, there is no session for the PIN, which is why the PIN may be short.
	await page.request.post('/api/auth/logout', {
		headers: { 'x-csrf-token': await csrfToken(page) }
	});
	await page.context().clearCookies();

	const refused = await page.request.post('/api/vault/unlock', { data: { pin: PIN } });
	expect(refused.status(), 'a PIN opened a session that had none').toBe(403);

	await page.goto('/browse');
	await expect(page).toHaveURL(/\/login$/);

	await signInByForm(page, ADMIN, PASSWORD);
	await expect(page).toHaveURL(/\/browse/);
	// Signing in is not unlocking.
	await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'false');
});

test('the settings screen offers the PIN and says what it is for', async ({ page }) => {
	await page.goto('/settings/privacy');

	await expect(page.getByRole('heading', { name: 'Privacy' })).toBeVisible();
	// The claim it must never overstate: it hides, it does not encrypt.
	await expect(page.getByText(/(not|never|n't) encrypted/i).first()).toBeVisible();
	await page.goto('/settings/profile');
	// Exact: the form's own title "Change your PIN" contains it.
	await expect(page.getByRole('heading', { name: 'PIN', exact: true })).toBeVisible();
	await expect(page.getByText(/You need your PIN to unlock Hidden/)).toBeVisible();
});

test('hiding a file with the vault OPEN leaves it on the grid, marked', async ({ page }) => {
	// Hidden while shut, the file leaves the screen; while open, it stays and gains a mark.
	const asset = { id: 'v1', media_type: 'video', width: 800, height: 600, thumb: true };
	let hiddenNow = false;
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				items: [{ ...asset, hidden: hiddenNow }],
				total: 1,
				limit: 50,
				offset: 0
			})
		})
	);
	await page.route('**/api/assets/vault', async (route) => {
		hiddenNow = true;
		await route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 1, skipped: 0, vault_locked: false })
		});
	});
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);

	await page.goto('/browse');
	await openWithPin(page);
	await expect(page.locator('.tile')).toHaveCount(1);

	await page.locator('.tile-frame').first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Hide' }).click();

	/* `.mark.vaulted`: a mark is a badge, not a chip. */
	await expect(page.locator('.mark.vaulted')).toHaveCount(1);
	await expect(
		page.locator('.tile'),
		'the file vanished from a screen that can see it'
	).toHaveCount(1);
});

/* What tells the first tab that the session is another: a write refused and sent again, or being
 * asked who is signed in as the window comes to the front. */
const FINDS_OUT = [
	{
		by: 'sending a write again',
		refused: true,
		act: async (page: Page, tile: Locator) => {
			await tile.hover();
			await tile.locator('.controls-row button').first().click();
		}
	},
	{
		by: 'coming to the front',
		refused: false,
		act: (page: Page) => page.evaluate(() => void window.dispatchEvent(new Event('focus')))
	}
];

for (const { by, refused, act } of FINDS_OUT) {
	test(`Hidden shuts here after another tab signs in again, on ${by}`, async ({ page }) => {
		const seeded = await seedPhotos(page, `two-tabs-${Date.now()}`, 2);
		try {
			// The second of the wall, so the first keeps its place under the pointer as this one goes.
			const [plain, hidden] = seeded.assetIds;
			const put = await page.request.post('/api/assets/vault', {
				data: { asset_ids: [hidden], vault: true },
				headers: { 'x-csrf-token': await csrfToken(page) }
			});
			expect(put.ok(), await put.text()).toBeTruthy();

			// First, since opening Sift shuts Hidden in every tab.
			const other = await page.context().newPage();
			await other.goto('/browse');
			await expect(vaultButton(other)).toBeVisible();
			await page.goto('/browse');
			await openWithPin(page);
			const tile = (id: string) => page.locator(`.frame-body [data-tile-id="${id}"]`);
			await expect(tile(hidden)).toBeVisible();

			// The first write after it, whichever that is: the page says it is in use on its own too.
			const write = refused
				? page.waitForResponse(
						(answer) => answer.request().method() !== 'GET' && answer.status() === 403
					)
				: null;
			const again = await other.request.post('/api/auth/login', {
				data: { username: ADMIN, password: PASSWORD }
			});
			expect(again.ok()).toBeTruthy();
			await act(page, tile(plain));
			await write;

			await expect(vaultButton(page)).toHaveAttribute('aria-pressed', 'false');
			await expect(tile(hidden)).toHaveCount(0);
			await expect(tile(plain)).toBeVisible();
		} finally {
			await removePhotos(page, seeded);
		}
	});
}
