/* Where each Recognition feature stands when something is missing: which page to go to for it, and
 * what is still said when one of the answers could not be read. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import RecognitionSection, { COPY } from './RecognitionSection.svelte';
import { runsOn } from './runs-on.svelte';

const mocks = vi.hoisted(() => ({
	settings: vi.fn(),
	faces: vi.fn(),
	semantic: vi.fn(),
	watermarks: vi.fn()
}));

vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.settings
}));
vi.mock('$lib/people/faces.svelte', async (original) => ({
	...(await original<typeof import('$lib/people/faces.svelte')>()),
	faceSettings: mocks.faces
}));
vi.mock('$lib/search/semantic.svelte', async (original) => ({
	...(await original<typeof import('$lib/search/semantic.svelte')>()),
	semanticStatus: mocks.semantic
}));
vi.mock('$lib/library/watermarks.svelte', async (original) => ({
	...(await original<typeof import('$lib/library/watermarks.svelte')>()),
	watermarkStatus: mocks.watermarks
}));

const FEATURES = ['faces', 'semantic', 'watermarks'] as const;
const READY = { enabled: true, ready: true, device: 'cpu', device_problem: null, problem: null };
const COUNTS = { waiting_files: 0, unread_files: 0, read_files: 0, marks_found: 0 };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function draw() {
	drawn = mount(RecognitionSection, { target: host });
	for (let round = 0; round < 10; round += 1) await tick();
	flushSync();
}

const notes = () => [...host.querySelectorAll('.recognition-note')];

/** Where the one link inside a feature's note leads, and the words before it. */
function wayOut() {
	const links = notes().flatMap((one) => [...one.querySelectorAll('a')]);
	return links.map((one) => ({
		to: one.getAttribute('href'),
		says: one.closest('p')?.textContent?.replace(/\s+/g, ' ').trim()
	}));
}

beforeEach(() => {
	vi.spyOn(runsOn, 'read').mockResolvedValue(undefined);
	mocks.settings.mockResolvedValue([
		{
			name: 'Identify',
			settings: FEATURES.map((one) => ({ key: `${one}.enabled`, value: true, label: one }))
		}
	]);
	mocks.faces.mockResolvedValue({ ...READY, unread_files: 0, never_scanned: 0, last_run_at: null });
	mocks.semantic.mockResolvedValue({
		...READY,
		...COUNTS,
		supported: true,
		described_files: 7,
		indexed_frames: 7
	});
	mocks.watermarks.mockResolvedValue({ ...READY, ...COUNTS });
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('what is left to do', () => {
	it('is nothing while every feature is ready', async () => {
		await draw();

		expect(notes()).toHaveLength(3);
		expect(wayOut()).toEqual([]);
	});

	it.each([
		['faces', '/settings/faces#faces.download', `${COPY.models} Faces.`],
		['semantic', '/settings/semantic#semantic.download', `${COPY.models} Smart Search.`],
		['watermarks', '/settings/watermarks#watermarks.download', `${COPY.models} Watermarks.`]
	] as const)('leads to the download on its own page for %s', async (feature, to, says) => {
		mocks[feature].mockResolvedValue({ ...(await mocks[feature]()), ready: false });

		await draw();

		expect(wayOut()).toEqual([{ to, says }]);
	});

	it('is to choose another device where the one chosen cannot run it', async () => {
		mocks.faces.mockResolvedValue({
			...(await mocks.faces()),
			ready: false,
			device_problem: 'The graphics card stopped answering.'
		});

		await draw();

		expect(wayOut()).toEqual([
			{ to: '/settings/faces#faces.device', says: `${COPY.device} Faces.` }
		]);
		expect(notes()[0].textContent).toContain('The graphics card stopped answering.');
	});
});

it.each(FEATURES)(
	'claims nothing about %s when it does not answer, and still says the rest',
	async (feature) => {
		mocks[feature].mockRejectedValue(new Error('down'));

		await draw();

		expect(host.querySelectorAll('.state')).toHaveLength(3);
		expect(notes()).toHaveLength(2);
		expect(wayOut()).toEqual([]);
		expect(host.textContent).not.toContain(COPY.failed);
	}
);

it('says the switches could not be loaded, and draws none', async () => {
	mocks.settings.mockRejectedValue(new Error('down'));

	await draw();

	expect(host.textContent).toContain(COPY.failed);
	expect(host.querySelector('.state')).toBeNull();
	expect(notes()).toEqual([]);
});
