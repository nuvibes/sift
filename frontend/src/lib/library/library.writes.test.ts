/* What the Library says when it reads, and after each write to a library folder or a folder in one. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Library } from './library.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { libraryChanges } from './changes.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';

const originalFetch = globalThis.fetch;

const TOP = { id: 'top-1', root_id: 'r1', parent_id: null, name: 'Videos', rel_path: '' };
const ROOT = { id: 'r1', name: 'Videos', abs_path: 'D:\\Videos' } as never;

interface Sent {
	method: string;
	path: string;
	query: string;
	body: unknown;
}

function json(body: unknown, status = 200, said = false): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'content-type': 'application/json', ...(said ? { 'Sift-Said': 'words' } : {}) }
	});
}

/** The tree and the roots, and whatever a test answers on top; every request kept as sent. */
function serving(answers: Record<string, () => Response | Promise<Response>> = {}) {
	const sent: Sent[] = [];
	globalThis.fetch = vi.fn(async (url: URL | RequestInfo, init?: RequestInit) => {
		const address = new URL(String(url), 'http://sift.test');
		const path = address.pathname.replace(/^\/api/, '');
		const method = (init?.method ?? 'GET').toUpperCase();
		sent.push({
			method,
			path,
			query: address.search,
			body: init?.body ? JSON.parse(String(init.body)) : undefined
		});
		const answer = answers[`${method} ${path}`];
		if (answer) return answer();
		if (path === '/library/folders') return json({ folders: [TOP] });
		if (path === '/library/roots') return json({ roots: [ROOT] });
		return json({});
	}) as unknown as typeof fetch;
	return sent;
}

const refused =
	(detail: string, status = 409) =>
	() =>
		json({ detail }, status, true);
const unreachable = () => Promise.reject(new TypeError('Failed to fetch'));

const said = () =>
	vi.mocked(toasts.show).mock.calls.map(([message, options]) => ({ message, options }));
const words = (message: unknown) =>
	Array.isArray(message)
		? message.map((part) => (typeof part === 'string' ? part : part.text)).join('')
		: message;

beforeEach(() => {
	session.viewer = { role: 'admin' } as Viewer;
	vi.spyOn(toasts, 'show').mockImplementation(() => 0 as never);
});

afterEach(() => {
	globalThis.fetch = originalFetch;
	session.viewer = undefined;
	vi.restoreAllMocks();
});

describe('reading the library', () => {
	it('says the screen could not load when the tree cannot be read', async () => {
		serving({ 'GET /library/folders': unreachable });
		const library = new Library();

		await library.load();

		expect(library.failed).toBe(UNREACHABLE);
		expect(library.loading).toBe(false);
	});

	it('keeps quiet when the roots are refused to an account that is no longer an admin', async () => {
		serving({ 'GET /library/roots': refused('Admins only.', 403) });
		const library = new Library();

		await library.load();

		expect(library.canManage).toBe(false);
		expect(library.roots).toEqual([]);
		expect(toasts.show).not.toHaveBeenCalled();
	});

	it('says so when the roots cannot be read for any other reason', async () => {
		serving({ 'GET /library/roots': unreachable });
		const library = new Library();

		await library.load();

		expect(library.canManage).toBe(false);
		expect(said()).toEqual([
			{ message: UNREACHABLE, options: { tone: 'error', failure: expect.anything() } }
		]);
	});
});

describe('what the library knows of one folder', () => {
	it('names a library folder as the way to its files once its folder is read', async () => {
		serving();
		const library = new Library();
		expect(library.named('r1', 'Videos')).toBe('Videos');

		await library.load();

		expect(library.named('r1', 'Videos')).toMatchObject({ text: 'Videos', id: 'top-1' });
		expect(library.folder('top-1')?.name).toBe('Videos');
		expect(library.folder('gone')).toBeUndefined();
	});

	it('reads a folder detail, and answers nothing when it cannot', async () => {
		serving({
			'GET /library/folders/top-1': () => json({ id: 'top-1', file_count: 3 }),
			'GET /library/folders/gone': refused('Not found.', 404)
		});
		const library = new Library();

		expect(await library.detail('top-1')).toEqual({ id: 'top-1', file_count: 3 });
		expect(await library.detail('gone')).toBeNull();
	});
});

describe('telling Sift where a library folder is now', () => {
	it('sends the new place, reads again and says it is reading there', async () => {
		const sent = serving();
		const library = new Library();

		expect(await library.moved(ROOT, 'E:\\Videos')).toBeNull();

		expect(sent[0]).toMatchObject({
			method: 'POST',
			path: '/library/roots/r1/moved',
			body: { abs_path: 'E:\\Videos' }
		});
		expect(words(said()[0].message)).toBe('Sift is reading Videos at its new location');
		expect(library.busy).toBe(false);
	});

	it("hands back the server's refusal for the picker to draw", async () => {
		serving({ 'POST /library/roots/r1/moved': refused('That folder is not there.') });
		const library = new Library();

		expect(await library.moved(ROOT, 'E:\\Videos')).toBe('That folder is not there.');
		expect(toasts.show).not.toHaveBeenCalled();
	});
});

describe('writing a folder inside a library', () => {
	it('moves a folder under another and tells the wall behind it', async () => {
		const sent = serving();
		const changed = vi.spyOn(libraryChanges, 'changed');
		const library = new Library();

		expect(await library.moveFolder('inner-1', 'top-1')).toBeNull();

		expect(sent[0]).toMatchObject({
			method: 'PATCH',
			path: '/library/folders/inner-1',
			body: { parent_id: 'top-1' }
		});
		expect(changed).toHaveBeenCalled();
	});

	it("answers the server's refusal in its own words", async () => {
		serving({ 'PATCH /library/folders/inner-1': refused('Sift cannot write there.', 403) });
		const library = new Library();

		expect(await library.renameFolder('inner-1', 'Dunes')).toBe('Sift cannot write there.');
		expect(library.busy).toBe(false);
	});

	it('answers that Sift could not be reached when nothing answered', async () => {
		serving({ 'POST /library/folders': unreachable });
		const library = new Library();

		expect(await library.createFolder('top-1', 'Dunes')).toBe(UNREACHABLE);
	});

	it('answers what a delete did, and its refusal', async () => {
		serving({
			'DELETE /folders/inner-1': () => json({ files: 2, left_behind: false }),
			'DELETE /folders/inner-2': refused('That folder is read-only to Sift.', 403)
		});
		const library = new Library();

		expect(await library.deleteFolder('inner-1')).toEqual({
			said: { files: 2, left_behind: false },
			refusal: null
		});
		expect(await library.deleteFolder('inner-2')).toEqual({
			said: null,
			refusal: 'That folder is read-only to Sift.'
		});
	});
});

describe('forgetting a library folder', () => {
	it('says the files stay on disk and tells the wall behind it', async () => {
		const sent = serving();
		const changed = vi.spyOn(libraryChanges, 'changed');
		const library = new Library();

		await library.removeRoot(ROOT);

		expect(sent[0]).toMatchObject({ method: 'DELETE', path: '/library/roots/r1' });
		expect(said()).toEqual([
			{
				message: 'Removed Videos from Sift. The files are still on your disk.',
				options: { tone: 'success' }
			}
		]);
		expect(changed).toHaveBeenCalled();
	});

	it('says why it could not', async () => {
		serving({ 'DELETE /library/roots/r1': unreachable });
		const library = new Library();

		await library.removeRoot(ROOT);

		expect(said()).toEqual([
			{ message: UNREACHABLE, options: { tone: 'error', failure: expect.anything() } }
		]);
		expect(library.busy).toBe(false);
	});
});

describe('checking for new files', () => {
	it('reads one folder again, and only reads it', async () => {
		const sent = serving();
		const library = new Library();

		await library.rescanFolder('r1', 'inner-1', 'Holidays');

		expect(sent[0]).toMatchObject({ method: 'POST', path: '/library/roots/r1/rescan' });
		expect(new URLSearchParams(sent[0].query).get('folder_id')).toBe('inner-1');
		expect(new URLSearchParams(sent[0].query).get('scan_only')).toBe('true');
		expect(words(said()[0].message)).toBe('Checking Holidays for new files');
	});

	it('asks nothing for a folder with no library folder known', async () => {
		const sent = serving();
		const library = new Library();

		await library.rescanFolder(undefined, 'inner-1', 'Holidays');

		expect(sent).toEqual([]);
	});

	it('says why one folder could not be read again', async () => {
		serving({ 'POST /library/roots/r1/rescan': unreachable });
		const library = new Library();

		await library.rescanFolder('r1', 'inner-1', 'Holidays');

		expect(said()).toEqual([
			{ message: UNREACHABLE, options: { tone: 'error', failure: expect.anything() } }
		]);
	});

	it('reads a whole library folder, leaving the reading-only flag out unless asked', async () => {
		const sent = serving();
		const library = new Library();

		await library.rescan(ROOT);
		await library.rescan(ROOT, { scanOnly: true });

		expect(sent[0].query).toBe('');
		expect(new URLSearchParams(sent[1].query).get('scan_only')).toBe('true');
		expect(words(said()[0].message)).toBe('Checking Videos for new files');
	});

	it('says why a library folder could not be read again', async () => {
		serving({ 'POST /library/roots/r1/rescan': unreachable });
		const library = new Library();

		await library.rescan(ROOT);

		expect(said()).toEqual([
			{ message: UNREACHABLE, options: { tone: 'error', failure: expect.anything() } }
		]);
	});
});
