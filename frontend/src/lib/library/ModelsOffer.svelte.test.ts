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
import { phoneWidth } from '$lib/components/common/phone-width.svelte';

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
		device_checking: false,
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
	phoneWidth.yes = false;
});

it('names every piece with its size and purpose, the total, and the licence', async () => {
	await draw({ placed: 'browse' });
	const said = words(host);
	expect(said).toContain('Download all of them, 453 MB still to download');
	expect(said).toContain('Faces, 416 MB still to download: Finds the faces in your library.');
	expect(said).toContain('still to download. This lets the models use your GPU instead of the CPU');
	expect(said).toContain('non-commercial research only');
	expect(said).toContain('Not now');
});

it('greys the download while the GPU is still being checked, then names what it needs', async () => {
	get.mockResolvedValue(offer({ gpu: null, device_checking: true }));
	await draw({ placed: 'browse' });
	const press = () =>
		[...host.querySelectorAll('button')].find((one) => words(one).includes('Download'));
	expect(words(host)).toContain('Sift is checking whether the models can use the GPU.');
	expect(
		words(host).split('Sift is checking whether the models can use the GPU').length - 1,
		'said once'
	).toBe(1);
	// A total that grows when the answer lands was never the size of the download.
	expect(words(host)).toContain('download');
	expect(words(host)).not.toContain('453 MB');
	expect(press()?.disabled).toBe(true);

	get.mockResolvedValue(offer());
	await vi.waitFor(() => expect(press()?.disabled).toBe(false), { timeout: 9000 });
	expect(words(host)).toContain('GPU support for AMD Radeon RX 7800 XT');
	expect(words(host)).toContain('Download all of them, 453 MB still to download');
	expect(words(host)).not.toContain('still checking');
}, 15_000);

it('leaves the sentence to the GPU block over it in Settings, and gives it as the reason', async () => {
	get.mockResolvedValue(offer({ gpu: null, device_checking: true }));
	await draw({ placed: 'settings' });
	const press = [...host.querySelectorAll('button')].find((one) => words(one).includes('Download'));
	expect(press?.disabled).toBe(true);
	expect(words(host)).toContain(
		'Download the models for facial recognition, Smart Search and watermark recognition:'
	);
	expect(words(host)).not.toContain('still checking');
	const over = press?.closest('[data-tooltip-trigger], .hint, span') ?? press?.parentElement;
	over?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await vi.waitFor(() =>
		expect(document.querySelector('[role="tooltip"]')?.textContent).toContain(
			'Sift is checking whether'
		)
	);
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
	expect(said).toContain(', Smart Search and watermark recognition, 3.2 MB still to download');
	expect(said).toContain('Faces, 1.6 MB still to download');
	expect(said).toContain('Watermarks, 1.6 MB still to download');
});

it('is never asked for, nor drawn, for a guest, and is settled', async () => {
	held.session.isAdmin = false;
	const props = $state({ placed: 'browse' as const, settled: false });
	await draw(props);
	expect(get).not.toHaveBeenCalled();
	expect(host.textContent?.trim()).toBe('');
	expect(props.settled).toBe(true);
});

it('is not suggested on a library that already has folders, nor once put off', async () => {
	await draw({ placed: 'browse', fresh: false });
	expect(host.textContent?.trim()).toBe('');
	unmount(instance!);
	get.mockResolvedValue(offer({ suggested: false }));
	await draw({ placed: 'browse' });
	expect(host.textContent?.trim()).toBe('');
});

it('asks nothing of a library that has folders, and is settled', async () => {
	const props = $state({ placed: 'browse' as const, fresh: false, settled: false });
	await draw(props);
	expect(get).not.toHaveBeenCalled();
	expect(props.settled).toBe(true);
});

it('asks once, not over and over, where nothing of the offer is drawn', async () => {
	vi.useFakeTimers();
	try {
		get.mockResolvedValue(offer({ suggested: false, gpu: null, device_checking: true }));
		await draw({ placed: 'browse' });
		await vi.advanceTimersByTimeAsync(20_000);
		expect(get).toHaveBeenCalledTimes(1);
	} finally {
		vi.useRealTimers();
	}
});

it('is drawn where a press runs on a library that has folders', async () => {
	watch.running = true;
	get.mockResolvedValue(offer({ running: true }));
	await draw({ placed: 'browse', fresh: false });
	expect(words(host)).toContain('You can leave this page');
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
	expect(said).toContain("isn't available in this version of Sift, so the models use the CPU");
	expect(said).not.toContain('GPU support for AMD Radeon RX 7800 XT, 25 MB');
});

/* What the first tour waits for: its first step hangs over the offer. */
it('says it is settled only once it is read and nothing of it is drawn', async () => {
	const props = $state({ placed: 'browse' as const, settled: false });
	let answer = (_: ModelsOfferView) => {};
	get.mockReturnValue(new Promise<ModelsOfferView>((resolve) => (answer = resolve)));
	await draw(props);
	expect(props.settled, 'settled before the answer').toBe(false);

	answer(offer());
	await vi.waitFor(() => expect(words(host)).toContain('Not now'));
	expect(props.settled, 'settled under the offer').toBe(false);

	[...host.querySelectorAll('button')].find((one) => one.textContent?.includes('Not now'))!.click();
	await vi.waitFor(() => expect(props.settled).toBe(true));
});

it('is settled where the read fails, so nothing waits on it', async () => {
	get.mockRejectedValue(new Error('no'));
	const props = $state({ placed: 'browse' as const, settled: false });
	await draw(props);
	await vi.waitFor(() => expect(props.settled).toBe(true));
});

it("is one line on a phone's Browse, whose press opens the same offer as a sheet", async () => {
	phoneWidth.yes = true;
	await draw({ placed: 'browse' });
	const sheet = host.querySelector('aside.drawer')!;
	expect(host.querySelector('[aria-label="Models"]')).toBe(sheet);
	expect(sheet.getAttribute('aria-hidden')).toBe('true');
	host.querySelector<HTMLButtonElement>('.line button')!.click();
	flushSync();
	expect(sheet.getAttribute('aria-hidden')).toBe('false');
	expect(words(sheet as HTMLElement)).toContain('Faces, 416 MB still to download');

	[...sheet.querySelectorAll('button')]
		.find((one) => one.textContent?.includes('Not now'))!
		.click();
	await vi.waitFor(() => expect(host.querySelector('.line')).toBeNull());
	expect(saveSettings).toHaveBeenCalledWith({ 'performance.suggest_models': false });
});

it('says on that line that the models are downloading, and keeps the whole offer in Settings', async () => {
	phoneWidth.yes = true;
	watch.running = true;
	await draw({ placed: 'browse' });
	expect(host.querySelector('.line')?.textContent).toContain('Show the model download');
	unmount(instance!);
	host.remove();
	await draw({ placed: 'settings' });
	expect(host.querySelector('.line')).toBeNull();
	expect(words(host)).toContain(
		'Download the models for facial recognition, Smart Search and watermark recognition'
	);
});
