/* Browse on a phone, over a library whose first scan is waiting: it says so, and offers no second. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { TaskRecord } from '$lib/jobs/standing';
import { pageOf, passOf, record } from '$lib/jobs/testing-records';
import { imports } from '$lib/library/imports.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';

const server = vi.hoisted(() => ({ asked: [] as string[] }));

const SCAN = vi.hoisted(() => ({ rows: [{ key: 'scan', parts: [] }], record: null }));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const get = async (path: string) => {
		server.asked.push(path);
		if (path === '/library/folders') return { folders: [] };
		if (path === '/library/roots')
			return { roots: [{ id: 'r1', name: 'Shelf', abs_path: 'D:/Shelf', reachable: true }] };
		if (path === '/tasks') return { tasks: [{ id: 'scan', ...SCAN }], quiet_hours: null };
		if (path === '/assets')
			return { items: [], total: 0, limit: 24, offset: 0, complete: true, problems: [] };
		if (path === '/settings') return { sections: [] };
		throw new real.ApiError(404, 'not here');
	};
	const write = async () => ({});
	return { ...real, api: { get, post: write, put: write, del: write } };
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { state: {}, params: {}, url: new URL('http://localhost/browse') }
}));

const Browse = (await import('./+page.svelte')).default;
const { taskList } = await import('$lib/jobs/tasks.svelte');

let host: HTMLElement;
let drawn: ReturnType<typeof mount>;

/** Activity's page, with the scan as it stands. */
function stands(scan: TaskRecord) {
	imports.hold(pageOf({ scan: passOf('Scan', scan) }), imports.sent());
}

beforeEach(() => {
	session.viewer = { id: 'u1', role: 'admin' } as Viewer;
	server.asked = [];
	stands(record({ state: 'due', waiting: 1 }));
	taskList.view = null;
});

afterEach(() => {
	unmount(drawn);
	host.remove();
	phoneWidth.yes = false;
	session.viewer = undefined;
});

async function open() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Browse, { target: host });
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
	}
	flushSync();
}

it('says the scan is queued, and offers one only when none is', async () => {
	phoneWidth.yes = true;
	await open();
	expect(host.textContent).toContain('The scan of your folders is queued.');
	expect(host.textContent).toContain('Follow the task in');
	expect(host.textContent).not.toContain('Scan now');

	stands(record());
	flushSync();
	expect(host.textContent).toContain("Sift hasn't scanned your folders yet.");
	expect(host.textContent).toContain('Scan now');
});

it('asks nothing of the tasks on a desk, whose words stay as they are', async () => {
	await open();
	expect(server.asked).not.toContain('/tasks');
	expect(host.textContent).toContain("Sift hasn't scanned your folders yet.");
});
