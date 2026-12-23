/* The one press that downloads every model: suggested on Browse to an admin of a new install,
 * never to a guest, put off for good with Not now, and kept in Settings. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import type { ModelsOfferView } from './models-offer';

const get = vi.fn();
const post = vi.fn();

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: {
		get: (path: string, options?: unknown) => get(path, options),
		post: (path: string, options?: unknown) => post(path, options),
		put: vi.fn(),
		del: vi.fn()
	}
}));

const held = vi.hoisted(() => ({ session: { isAdmin: true } }));
vi.mock('$lib/shell/session.svelte', () => held);

const saveSettings = vi.hoisted(() => vi.fn());
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	saveSettings
}));

const watch = vi.hoisted(() => ({
	running: false,
	outcome: null as string | null,
	state: null as string | null,
	fraction: 0,
	note: null as string | null,
	status: '',
	resume: vi.fn(async () => {}),
	follow: vi.fn()
}));
vi.mock('$lib/jobs/models-all.svelte', () => ({ modelsWatch: watch }));

import ModelsOffer from './ModelsOffer.svelte';

function offer(changes: Partial<ModelsOfferView> = {}): ModelsOfferView {
	return {
		suggested: true,
		pieces: [
			{
				key: 'faces',
				feature: 'Faces',
				purpose: 'Finds the faces in your library.',
				download_bytes: 416_000_000,
				installed: false,
				note: 'The Accurate models are licensed for non-commercial research only.',
				runs_on: 'CPU'
			},
			{
				key: 'watermarks',
				feature: 'Watermarks',
				purpose: "Finds a Site's watermark.",
				download_bytes: 12_000_000,
				installed: false,
				note: '',
				runs_on: 'CPU'
			}
		],
		gpu: { card: 'AMD Radeon RX 7800 XT', download_bytes: 25_100_000, available: true },
		missing_bytes: 453_100_000,
		job_id: null,
		running: false,
		fell_back: [],
		...changes
	};
}

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

async function draw(props: { placed: 'browse' | 'settings'; fresh?: boolean }): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	instance = mount(ModelsOffer, { target: host, props });
	await tick();
	await tick();
	flushSync();
}

beforeEach(() => {
	held.session.isAdmin = true;
	get.mockReset().mockResolvedValue(offer());
	post.mockReset().mockResolvedValue(offer({ job_id: 'j1', running: true }));
	saveSettings.mockReset().mockResolvedValue(undefined);
	Object.assign(watch, { running: false, outcome: null, state: null, note: null });
	watch.follow.mockReset();
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host?.remove();
});

it('names every piece with its size and purpose, the total, and the licence', async () => {
	await draw({ placed: 'browse' });
	const said = words(host);
	expect(said).toContain('Download every model together, 453 MB still to download:');
	expect(said).toContain('Faces, 416 MB still to download: Finds the faces in your library.');
	expect(said).toContain(
		'GPU support for AMD Radeon RX 7800 XT, 25 MB still to download: runs the models on the GPU'
	);
	expect(said).toContain('non-commercial research only');
	expect(said).toContain('Not now');
});

/* The lines and the total are what is still to come down, and the total is the lines as each
   is said: two 1.64 MB files read 1.6 MB each, so 3.2 MB in all, never 3.3. */
it('says a total that the lines add up to', async () => {
	const [faces, marks] = offer().pieces;
	get.mockResolvedValue(
		offer({
			pieces: [
				{ ...faces, download_bytes: 1_640_000 },
				{ ...marks, download_bytes: 1_640_000 }
			],
			gpu: null,
			missing_bytes: 3_280_000
		})
	);
	await draw({ placed: 'settings' });
	const said = words(host);
	expect(said).toContain('together, 3.2 MB still to download:');
	expect(said).toContain('Faces, 1.6 MB still to download');
	expect(said).toContain('Watermarks, 1.6 MB still to download');
});

it('is never asked for, nor drawn, for a guest', async () => {
	held.session.isAdmin = false;
	await draw({ placed: 'browse' });
	expect(get).not.toHaveBeenCalled();
	expect(host.textContent?.trim()).toBe('');
});

it('is not suggested on a library that already has folders, nor once put off', async () => {
	await draw({ placed: 'browse', fresh: false });
	expect(host.textContent?.trim()).toBe('');
	unmount(instance!);
	get.mockResolvedValue(offer({ suggested: false }));
	await draw({ placed: 'browse' });
	expect(host.textContent?.trim()).toBe('');
});

it('stays in Settings once put off, without Not now', async () => {
	get.mockResolvedValue(offer({ suggested: false }));
	await draw({ placed: 'settings' });
	expect(words(host)).toContain('Download the models');
	expect(words(host)).not.toContain('Not now');
});

it('one press starts the download and follows it', async () => {
	await draw({ placed: 'browse' });
	const button = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Download the models')
	)!;
	button.click();
	await tick();
	await tick();
	expect(post).toHaveBeenCalledWith('/performance/models', undefined);
	expect(watch.follow).toHaveBeenCalledWith('j1');
});

it('Not now turns the suggestion off for good', async () => {
	await draw({ placed: 'browse' });
	const button = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Not now')
	)!;
	button.click();
	await tick();
	await tick();
	flushSync();
	expect(saveSettings).toHaveBeenCalledWith({ 'performance.suggest_models': false });
	expect(host.textContent?.trim()).toBe('');
});

it('says a card whose support is not in this version runs the models on the CPU', async () => {
	get.mockResolvedValue(
		offer({ gpu: { card: 'AMD Radeon RX 7800 XT', download_bytes: 25_100_000, available: false } })
	);
	await draw({ placed: 'settings' });
	const said = words(host);
	expect(said).toContain("isn't available in this version of Sift, so the models run on the CPU");
	expect(said).not.toContain('GPU support for AMD Radeon RX 7800 XT, 25 MB');
});
