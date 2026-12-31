/* A list that could not be read is said once: the four screens whose store is read by both the line
 * at the top and the list's own place drew one failure twice. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type Component } from 'svelte';

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { url: new URL('http://localhost/organize/duplicates'), state: {}, params: {} }
}));

const { api, ApiError } = await import('$lib/api/client');
const { words } = await import('$lib/design/testing.svelte');
const { session } = await import('$lib/shell/session.svelte');
const { libraryChanges } = await import('$lib/library/changes.svelte');
const CopiesPanel = (await import('./CopiesPanel.svelte')).default;
const DuplicatesPanel = (await import('./DuplicatesPanel.svelte')).default;
const QuarantinePanel = (await import('./QuarantinePanel.svelte')).default;
const SkippedPanel = (await import('./SkippedPanel.svelte')).default;

const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;
const fault = () =>
	new ApiError(500, SAID, 'Went wrong.', undefined, false, false, undefined, REFERENCE);

const QUARANTINE = { moved: [], left_alone: [], keep_days: 30 };
const SCREENS: [string, unknown, string, string, unknown][] = [
	['exact duplicates', CopiesPanel, '/reclaim', 'No exact duplicates', { assets: [] }],
	['duplicates', DuplicatesPanel, '/dedup/groups', 'No duplicates to review', { groups: [] }],
	['quarantined files', QuarantinePanel, '/library/quarantine', 'Nothing quarantined', QUARANTINE],
	['skipped files', SkippedPanel, '/library/quarantine', 'Nothing skipped', QUARANTINE]
];

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
/** What the screen's own list answers; every other read is an empty one that works. */
let list: () => unknown;

async function settle(): Promise<void> {
	for (let turn = 0; turn < 14; turn += 1) await tick();
	flushSync();
}

async function draw(panel: unknown, path: string): Promise<void> {
	vi.spyOn(api, 'get').mockImplementation(async (asked: string) =>
		asked === path ? (list() as never) : ({ groups: 0, files: 0, items: [] } as never)
	);
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(panel as Component<Record<string, never>>, { target: host });
	await settle();
}

const alerts = () => [...host.querySelectorAll('[role="alert"]')].map(words);
const fails = (error: unknown) => () => {
	throw error;
};

beforeEach(() => {
	session.viewer = { id: 'u1', role: 'admin' } as typeof session.viewer;
});

afterEach(() => {
	if (drawn) void unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	session.viewer = undefined;
	vi.restoreAllMocks();
});

describe.each(SCREENS)('%s', (name, panel, path, empty, answer) => {
	it('says a fault in Sift in one line, with one reference', async () => {
		list = fails(fault());
		await draw(panel, path);

		expect(alerts()).toEqual([`${SAID} Open the log`]);
		expect(words(host)).not.toContain(empty);
	});

	it('says any other failure in one line, in its own words', async () => {
		list = fails(new ApiError(503, 'Busy.', 'The library is busy.'));
		await draw(panel, path);

		expect(alerts()).toEqual([`Sift couldn't load ${name}. Reload the page to try again.`]);
		expect(words(host)).not.toContain(empty);
	});

	it('says one line over the list it has when a later read fails', async () => {
		list = () => answer;
		await draw(panel, path);
		expect(alerts()).toEqual([]);
		expect(words(host)).toContain(empty);

		list = fails(fault());
		libraryChanges.generation += 1;
		await settle();
		await vi.waitFor(() => expect(alerts()).toEqual([`${SAID} Open the log`]));
		expect(words(host)).toContain(empty);
	});
});
