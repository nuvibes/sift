import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { rm } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, type Page } from '@playwright/test';
import { MEDIA } from './own';

export async function csrfOf(page: Page): Promise<string> {
	const me = await page.request.get('/api/auth/me');
	expect(me.ok(), 'not signed in').toBeTruthy();
	return String((await me.json()).csrf_token);
}

export async function seedPeople(page: Page, stem: string, count: number): Promise<string[]> {
	const token = await csrfOf(page);
	const ids: string[] = [];
	for (let at = 0; at < count; at += 1) {
		const made = await page.request.post('/api/people', {
			data: { name: `${stem}-${String(at).padStart(3, '0')}`, vault: false },
			headers: { 'x-csrf-token': token }
		});
		expect(made.ok(), `could not seed a person: ${await made.text()}`).toBeTruthy();
		ids.push(String((await made.json()).id));
	}
	return ids;
}

export async function removePeople(page: Page, ids: string[]): Promise<void> {
	const token = await csrfOf(page);
	for (const id of ids) {
		const gone = await page.request.delete(`/api/people/${id}`, {
			headers: { 'x-csrf-token': token }
		});
		expect([204, 404], `could not remove a seeded person ${id}`).toContain(gone.status());
	}
}

export async function seedCollection(page: Page, name: string): Promise<string> {
	const made = await page.request.post('/api/collections', {
		data: { name },
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect(made.ok(), `could not seed a collection: ${await made.text()}`).toBeTruthy();
	return String((await made.json()).id);
}

export async function removeCollections(page: Page, ids: string[]): Promise<void> {
	const token = await csrfOf(page);
	for (const id of ids) {
		const gone = await page.request.delete(`/api/collections/${id}`, {
			headers: { 'x-csrf-token': token }
		});
		expect([204, 404], `could not remove a seeded collection ${id}`).toContain(gone.status());
	}
}

export async function writeInterfaceState(
	page: Page,
	state: Record<string, string>
): Promise<void> {
	const put = await page.request.put('/api/settings/interface', {
		data: { state },
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect(put.ok(), `could not write the interface state: ${await put.text()}`).toBeTruthy();
}

export { MEDIA };
const PHOTO = fileURLToPath(
	new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.jpg', import.meta.url)
);

type Folder = { id: string; parent_id: string | null };

export interface SeededFolder {
	rootId: string;
	directory: string;
	assetIds: string[];
}

export async function seedPhotos(page: Page, folder: string, count: number): Promise<SeededFolder> {
	const directory = join(MEDIA, folder);
	mkdirSync(directory, { recursive: true });
	const photo = readFileSync(PHOTO);
	for (let at = 0; at < count; at += 1) {
		const tail = Buffer.from(`${folder}-${at}-${'x'.repeat(64 * (at + 1))}`);
		writeFileSync(
			join(directory, `photo-${String(at).padStart(2, '0')}.jpg`),
			Buffer.concat([photo, tail])
		);
	}
	return watchFolder(page, directory, count);
}

export async function watchFolder(
	page: Page,
	directory: string,
	count: number
): Promise<SeededFolder> {
	const added = await page.request.post('/api/library/roots', {
		data: { abs_path: directory },
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect(added.ok(), `could not add the folder: ${await added.text()}`).toBeTruthy();
	const rootId = String((await added.json()).id);
	await skipTheFirstFolderBenchmark(page);

	let assetIds: string[] = [];
	await expect
		.poll(
			async () => {
				const tree = await page.request.get(`/api/library/folders?root=${rootId}`);
				if (!tree.ok()) return -1;
				const folders = ((await tree.json()).folders ?? []) as Folder[];
				const top = folders.find((one) => one.parent_id === null);
				if (!top) return -1;
				const answer = await page.request.get(`/api/assets?in=${top.id}&limit=200`);
				if (!answer.ok()) return -1;
				const items = ((await answer.json()).items ?? []) as { id: string }[];
				assetIds = items.map((item) => item.id);
				return assetIds.length;
			},
			{ timeout: 60_000, message: 'the seeded files never reached the library' }
		)
		.toBeGreaterThanOrEqual(count);
	return { rootId, directory, assetIds };
}

export async function skipTheFirstFolderBenchmark(page: Page): Promise<void> {
	const answer = await page.request.get('/api/jobs?limit=50');
	expect(answer.ok(), `could not read the queue: ${await answer.text()}`).toBeTruthy();
	const jobs = ((await answer.json()).jobs ?? []) as { id: string; type: string; state: string }[];
	const held = jobs.filter(
		(job) =>
			job.type === 'performance_benchmark' && (job.state === 'queued' || job.state === 'running')
	);
	for (const job of held) {
		const stopped = await page.request.post(`/api/jobs/${job.id}/cancel`, {
			headers: { 'x-csrf-token': await csrfOf(page) }
		});
		expect([204, 404], `could not stop the benchmark: ${await stopped.text()}`).toContain(
			stopped.status()
		);
	}
}

export async function removePhotos(page: Page, seeded: SeededFolder): Promise<void> {
	const gone = await page.request.delete(`/api/library/roots/${seeded.rootId}`, {
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect([200, 202, 204, 404], `could not remove the seeded folder`).toContain(gone.status());
	await removeFolder(seeded.directory);
}

// quirk: Node's rmSync throws without a retry on a file that Windows holds open
export async function removeFolder(directory: string): Promise<void> {
	await rm(directory, { recursive: true, force: true, maxRetries: 10, retryDelay: 250 });
}

export async function namePeopleOn(
	page: Page,
	assetIds: string[],
	personIds: string[]
): Promise<void> {
	const done = await page.request.post('/api/assets/people', {
		data: { asset_ids: assetIds, person_ids: personIds, add: true },
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect(done.ok(), `could not name people on files: ${await done.text()}`).toBeTruthy();
}
