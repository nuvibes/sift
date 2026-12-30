/* A pass with nothing left but files its products gave up on is up to date, says how many beside
 * that, and the words open those files: the page Import tasks' count opens, one press from
 * Activity. */
import { later, passOf, record } from './testing-records';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import type { JobsPage } from './family';
import JobsScreen from './JobsScreen.svelte';
import { imports } from '$lib/library/imports.svelte';
import { drilldown } from '$lib/settings-ui/drilldown.svelte';

const PAGE = {
	jobs: [],
	total: 0,
	counts: {},
	tallies: { all: 0 },
	by_type: {},
	names: {},
	older: [],
	work: {},
	families: {
		identify: passOf('Identify', record({ done: 10, total: 10, refused: { faces: 1 } }), {
			task: 'identify'
		})
	},
	housekeeping: [],
	stepping_back: false,
	step_back_share: 25,
	step_back_for: null,
	step_back_over: [],
	turbo_mode: false,
	password_wanted: 0,
	paused: false
} as unknown as JobsPage;

const SHEET = {
	rows: [{ key: 'faces', label: 'Faces', cannot: 1 }],
	files: 0,
	unread: 0,
	measure_first: false,
	measuring: false
};

let asked: string[] = [];
let shown = PAGE;
let host: HTMLElement;
let screen: Record<string, unknown> | null = null;

beforeEach(() => {
	history.replaceState(null, '', '/settings/tasks');
	asked = [];
	shown = PAGE;
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: URL) => {
			const address = url.toString();
			asked.push(address);
			const answer = address.includes('/api/jobs')
				? shown
				: address.includes('/api/importing/build')
					? SHEET
					: address.includes('/api/assets')
						? { items: [], total: 0 }
						: null;
			if (answer === null) return { ok: false, status: 503, json: async () => ({}) } as Response;
			return { ok: true, status: 200, json: async () => answer } as Response;
		})
	);
});

afterEach(() => {
	if (screen) void unmount(screen, { outro: false });
	screen = null;
	host?.remove();
	drilldown.close();
	imports.tasks = null;
	vi.unstubAllGlobals();
});

it("says a finished pass's left-out files, and the words open them", async () => {
	host = document.createElement('div');
	document.body.append(host);
	screen = mount(JobsScreen, { target: host });
	const press = await vi.waitFor(() => {
		const found = [...host.querySelectorAll('button')].find((one) =>
			one.textContent?.includes('1 file failed')
		);
		expect(found).toBeDefined();
		return found!;
	});
	// Beside the state, never in its place: the pass is up to date.
	expect(press.closest('.now-cell')?.textContent).toContain('Up to date');
	press.click();
	flushSync();
	expect(drilldown.title).toBe('Failed: Identify');
	await vi.waitFor(() =>
		expect(asked.some((one) => one.includes('/api/assets') && one.includes('left_out=faces'))).toBe(
			true
		)
	);
});

/* A Scan whose every task waits for a library folder that does not answer. */
async function waitingFor(reason: string, folders: { id: string | null; name: string }[]) {
	const scan = passOf('Scan', later('put_off', { said: reason, folders }), { task: 'scan' });
	shown = { ...PAGE, families: { scan } } as unknown as JobsPage;
	host = document.createElement('div');
	document.body.append(host);
	screen = mount(JobsScreen, { target: host });
	return vi.waitFor(() => {
		const cell = [...host.querySelectorAll('.now-cell')].find((one) =>
			one.textContent?.includes(reason.replace(/\.$/, ''))
		);
		expect(cell).toBeDefined();
		return cell!;
	});
}

it('links the library folder a pass waits for', async () => {
	const cell = await waitingFor('Waiting for Films to answer.', [{ id: 'F1', name: 'Films' }]);
	expect(cell.querySelector('a')?.getAttribute('href')).toBe('/browse?in=F1');
});

it('links nothing for a library folder that was never scanned', async () => {
	const cell = await waitingFor('Waiting for Films to answer.', [{ id: null, name: 'Films' }]);
	expect(cell.querySelector('a')).toBeNull();
});

it('opens the library folders a pass waits for where there are several', async () => {
	const cell = await waitingFor('Waiting for Clips and Films to answer.', [
		{ id: 'F2', name: 'Clips' },
		{ id: 'F1', name: 'Films' }
	]);
	cell.querySelector('button')!.click();
	flushSync();
	expect(drilldown.title).toBe("Library folders that don't answer");
});
