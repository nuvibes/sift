import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { startFakeStashBoxes, type FakeStashBoxes } from './fake-stash-box';
import { csrfOf, removePeople } from './seed';

const PERSON = 'Bryn Calloway';

let fake: FakeStashBoxes;

test.beforeAll(async () => {
	fake = await startFakeStashBoxes({
		northbox: [{ id: 'nb-1', name: PERSON, hair_color: 'Blonde' }],
		southbox: [{ id: 'sb-1', name: PERSON, hair_color: 'Auburn' }]
	});
});

test.afterAll(async () => {
	await fake.close();
});

test('taking one box value sets the other aside, says so, and Undo puts it back', async ({
	page
}) => {
	await signInAsAdmin(page);
	const token = await csrfOf(page);
	const headers = { 'x-csrf-token': token };

	const boxes: string[] = [];
	const people: string[] = [];
	try {
		for (const [name, host] of [
			['Northbox', 'northbox'],
			['Southbox', 'southbox']
		]) {
			const added = await page.request.post('/api/stash-boxes', {
				headers,
				data: {
					name,
					endpoint: fake.endpointOf(host),
					api_key: 'e2e-invented-key',
					route: fake.route
				}
			});
			expect(added.ok(), `could not add ${name}: ${await added.text()}`).toBeTruthy();
			boxes.push(String((await added.json()).id));
		}

		const made = await page.request.post('/api/people', {
			headers,
			data: { name: PERSON, vault: false }
		});
		expect(made.ok(), `could not make the person: ${await made.text()}`).toBeTruthy();
		const personId = String((await made.json()).id);
		people.push(personId);
		const edited = await page.request.put(`/api/people/${personId}`, {
			headers,
			data: { name: PERSON, record: { hair_color: 'Auburn' } }
		});
		expect(
			edited.ok(),
			`could not give the person a hair colour: ${await edited.text()}`
		).toBeTruthy();

		for (const [boxId, remote] of [
			[boxes[0], 'nb-1'],
			[boxes[1], 'sb-1']
		]) {
			const linked = await page.request.put(`/api/stash-boxes/links/person/${personId}/${boxId}`, {
				headers,
				data: { remote_id: remote }
			});
			expect(linked.ok(), `could not link: ${await linked.text()}`).toBeTruthy();
		}
		expect(fake.asked.map((one) => one.host)).toEqual(['northbox', 'southbox']);

		await page.goto(`/people/${personId}?show=history`);
		const panel = page.getByRole('region', { name: "Details that don't match a stash-box" });
		const rows = panel.locator('tbody tr');
		await expect(rows).toHaveCount(1);
		await expect(rows.first()).toContainText('Northbox');
		await expect(rows.first()).toContainText('Auburn');
		await expect(rows.first()).toContainText('Blonde');

		await rows.first().getByRole('button', { name: 'Use theirs' }).click();

		await expect(rows).toHaveCount(0);
		const receipt = page.getByText(/^Took Northbox's hair colou?r for Bryn Calloway/i).first();
		await expect(receipt).toBeVisible();
		await expect(receipt).toContainText('Blonde');
		await expect(receipt).toContainText('Auburn');
		await expect(receipt).toContainText(/discarded Southbox's Auburn/);

		const record = await page.request.get(`/api/stash-boxes/record/person/${personId}`);
		expect((await record.json()).values.hair_color).toBe('Blonde');

		await page.getByRole('button', { name: 'Undo', exact: true }).click();
		const undone = /^Undone: You chose Northbox's hair color/;
		await expect(page.locator('.toast .message').filter({ hasText: undone })).toBeVisible();
		await expect(rows).toHaveCount(1);
		await expect(page.locator('.history-row').getByText(undone)).toBeVisible();
		await expect(rows.first()).toContainText('Northbox');
		const after = await page.request.get(`/api/stash-boxes/record/person/${personId}`);
		expect((await after.json()).values.hair_color).toBe('Auburn');
	} finally {
		await removePeople(page, people);
		for (const id of boxes) {
			await page.request.delete(`/api/stash-boxes/${id}`, { headers });
		}
	}
});
