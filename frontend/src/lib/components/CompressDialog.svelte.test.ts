/*
 * What the compression sheet promises before anything is encoded.
 *
 * Three claims are load-bearing and none of them can be read off the source:
 *
 * 1. It asks the server, and asks again when the target changes. A panel answering from a first
 *    reply would describe a target nobody chose.
 * 2. A file that cannot meet the target is named, with its own reason, and the button does not
 *    offer to compress it. A single banner over forty files says nothing anybody can act on.
 * 3. "Go ahead anyway" starts unticked every time it opens, so forcing one file never forces forty.
 *
 * Rendered rather than read: matching an expression out of the component is a second copy of the
 * component, not a check.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import CompressDialog from './CompressDialog.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import source from './CompressDialog.svelte?raw';
import pressable from '$lib/components/common/Pressable.svelte?raw';
import KindBars from '$lib/components/insights/KindBars.svelte';
import barChart from '$lib/components/charts/BarChart.svelte?raw';

const answers = vi.hoisted(() => ({
	preflight: vi.fn(),
	start: vi.fn(),
	sample: vi.fn(),
	waitForSample: vi.fn()
}));

const stored = vi.hoisted(() => ({ copies: [] as { location_id: string; path: string }[] }));
vi.mock('$lib/organize/copies', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	copiesOf: async () => stored.copies
}));

vi.mock('$lib/library/compress.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	preflight: answers.preflight,
	start: answers.start,
	sample: answers.sample,
	waitForSample: answers.waitForSample
}));

/* The chooser is a listbox that positions itself against its trigger, which needs a layout jsdom
   does not have: the trigger clicks and no options ever appear. Replaced by the smallest thing
   with the same effect on this component: something that hands a value back the way choosing one
   does. What it looks like is tested where that component lives. */
const picker = vi.hoisted(() => ({
	props: null as { value: string; onValueChange?: (value: string) => void } | null
}));

vi.mock('$lib/components/common', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	Select: (_anchor: unknown, props: { value: string }) => {
		picker.props = props as typeof picker.props;
	}
}));

function verdict(over: Partial<Record<string, unknown>> = {}) {
	return {
		asset_id: 'a1',
		filename: 'clip.mp4',
		output_filename: 'clip-8MB.mp4',
		reachable: true,
		predicted_bytes: 6_000_000,
		smallest_reachable_bytes: null,
		reason: null,
		copy_only: false,
		rewrap_only: false,
		converts_audio: false,
		estimate_unsure: false,
		skip_reason: null,
		...over
	};
}

function reply(over: Partial<Record<string, unknown>> = {}) {
	return {
		target_bytes: 8_000_000,
		files: [verdict()],
		eligible_count: 1,
		unreachable_count: 0,
		copy_only_count: 0,
		audio_conversion_count: 0,
		suggested_target_bytes: null,
		...over
	};
}

let host: HTMLElement;

beforeEach(() => {
	stored.copies = [];
	picker.props = null;
	answers.preflight.mockReset().mockResolvedValue(reply());
	answers.start.mockReset().mockResolvedValue({ job_ids: ['j1'], started: 1, skipped: 0 });
	answers.sample.mockReset().mockResolvedValue({ job_id: 'j-sample' });
	answers.waitForSample.mockReset().mockResolvedValue(1_000_000);
});

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

async function render(assetIds = ['a1']) {
	host = document.createElement('div');
	document.body.append(host);
	const props = reactiveProps({ open: true, assetIds });
	mount(CompressDialog, { target: host, props });
	flushSync();
	// The sheet asks the moment it opens, and the answer lands a microtask later.
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return props;
}

function button(): HTMLButtonElement | undefined {
	// Case-insensitive because the label says what it will do, and when it will do nothing it says
	// that instead of offering to compress no files.
	//
	// `:not(.tick)` because the insist row is a button too (the whole row is the control, so the
	// box inside it is only a picture of the state) and it says "Compress them anyway", which
	// would match this before the confirm does.
	return [...document.querySelectorAll('button:not(.tick)')].find((one) =>
		/compress/i.test(one.textContent ?? '')
	) as HTMLButtonElement | undefined;
}

describe('the compression sheet', () => {
	it('asks the server what this would do, before offering to do it', async () => {
		await render();
		expect(answers.preflight).toHaveBeenCalled();
		expect(answers.start).not.toHaveBeenCalled();
	});

	it('says once why files are left out, however many they are, and names those it can', async () => {
		const photo = 'Sift resizes a photo instead of compressing it.';
		const shut = 'That folder is read-only.';
		const out = (id: string, filename: string | null, skip_reason: string) =>
			verdict({ asset_id: id, filename, reachable: false, skip_reason });
		answers.preflight.mockResolvedValue(
			reply({
				eligible_count: 0,
				files: [
					out('s1', 'reed.mp4', shut),
					out('s2', 'dune.mp4', shut),
					...Array.from({ length: 700 }, (_, at) => out(`p${at}`, null, photo))
				]
			})
		);
		await render(['s1', 's2', 'p0']);
		const parts = [...document.querySelectorAll('.capped-list')].map((one) => [
			one.querySelector('p')?.textContent,
			[...one.querySelectorAll('li')].map((row) => row.textContent)
		]);
		expect(parts).toEqual([
			[`700 files will be skipped. ${photo}`, []],
			[`2 files will be skipped. ${shut}`, ['reed.mp4', 'dune.mp4']]
		]);

		answers.preflight.mockResolvedValue(
			reply({ eligible_count: 0, files: [out('s1', 'reed.mp4', shut)] })
		);
		document.body.innerHTML = '';
		await render(['s1']);
		expect(document.querySelector('.capped-list')?.textContent?.trim()).toBe(
			`reed.mp4 will be skipped. ${shut}`
		);
	});

	it('asks again when the target changes', async () => {
		await render();
		const first = answers.preflight.mock.calls.length;

		picker.props!.onValueChange?.('small');
		flushSync();
		await Promise.resolve();
		flushSync();

		expect(answers.preflight.mock.calls.length).toBeGreaterThan(first);
		expect(answers.preflight.mock.calls.at(-1)?.[0]).toMatchObject({ preset: 'small' });
	});

	it('drops an answer for a target no longer chosen, however late it lands', async () => {
		await render();
		let landLate!: (value: unknown) => void;
		answers.preflight.mockReturnValueOnce(new Promise((resolve) => (landLate = resolve)));
		picker.props?.onValueChange?.('large');
		flushSync();

		const unreachable = verdict({ reachable: false, reason: 'Too long for that size.' });
		answers.preflight.mockResolvedValue(reply({ files: [unreachable], unreachable_count: 1 }));
		picker.props?.onValueChange?.('small');
		flushSync();
		await vi.waitFor(() => expect(button()?.textContent).toContain('Nothing to compress'));

		landLate(reply());
		await new Promise((resolve) => setTimeout(resolve));
		flushSync();
		expect(button()?.textContent).toContain('Nothing to compress');
		expect(button()?.disabled).toBe(true);
	});

	it('names each file that cannot be made that small, with its own reason', async () => {
		answers.preflight.mockResolvedValue(
			reply({
				files: [
					verdict({
						reachable: false,
						reason: 'clip.mp4 is 2h 14m of 3840x2160 video.',
						predicted_bytes: null
					}),
					verdict({
						asset_id: 'a2',
						filename: 'other.mp4',
						reachable: false,
						reason: 'other.mp4 is 9m of 3840x2160 video.',
						predicted_bytes: null
					})
				],
				eligible_count: 2,
				unreachable_count: 2,
				suggested_target_bytes: 700_000_000
			})
		);
		await render(['a1', 'a2']);

		expect(document.body.textContent).toContain('clip.mp4 is 2h 14m of 3840x2160 video.');
		expect(document.body.textContent).toContain('other.mp4 is 9m of 3840x2160 video.');
		// And it ends in an alternative rather than a dead end.
		expect(document.body.textContent).toContain('700 MB');
	});

	it('will not start on a file it has said cannot meet the target', async () => {
		answers.preflight.mockResolvedValue(
			reply({
				files: [verdict({ reachable: false, reason: 'Too long.' })],
				eligible_count: 1,
				unreachable_count: 1
			})
		);
		await render();

		expect(button()?.disabled).toBe(true);
	});

	it('starts once the person insists, and only then', async () => {
		answers.preflight.mockResolvedValue(
			reply({
				files: [verdict({ reachable: false, reason: 'Too long.' })],
				eligible_count: 1,
				unreachable_count: 1
			})
		);
		await render();

		/* The whole ROW is the control and the box inside it is a picture of the state, so what
		   is pressed and what is read are the row's: `aria-pressed`, on the `Pressable`. */
		const insist = [...document.querySelectorAll('.tick')].at(-1) as HTMLButtonElement | undefined;
		// Unticked when it opens. The person insisting is the whole point of it being here.
		expect(insist?.getAttribute('aria-pressed')).toBe('false');

		insist!.click();
		flushSync();

		expect(button()?.disabled).toBe(false);
		button()!.click();
		await Promise.resolve();
		expect(answers.start).toHaveBeenCalledWith(expect.objectContaining({ force: true }));
	});

	it('never asks the server to force anything unless it was asked to', async () => {
		await render();
		button()!.click();
		await Promise.resolve();
		expect(answers.start).toHaveBeenCalledWith(expect.objectContaining({ force: false }));
	});

	it('says which files it will leave alone, and why', async () => {
		answers.preflight.mockResolvedValue(
			reply({
				files: [
					verdict({
						skip_reason:
							'A photograph is resized rather than compressed: open it and use the editor.',
						reachable: false
					})
				],
				eligible_count: 0
			})
		);
		await render();

		expect(document.body.textContent).toContain('resized rather than compressed');
		expect(button()?.disabled).toBe(true);
	});

	it('says when a file already meets the target, rather than encoding it', async () => {
		answers.preflight.mockResolvedValue(
			reply({ files: [verdict({ copy_only: true })], copy_only_count: 1 })
		);
		await render();

		expect(document.body.textContent?.replace(/\s+/g, ' ')).toContain(
			"clip.mp4 is already 8.0 MB or smaller, so there's nothing to compress."
		);
		// And does not offer to compress it. The server skips a file that already fits, so a button
		// counting it promises work that the message afterwards says did not happen.
		expect(button()?.disabled).toBe(true);
		expect(button()?.textContent).toContain('Nothing to compress');
	});

	it('says Sift is working until the first answer arrives', async () => {
		let land: (value: unknown) => void = () => {};
		answers.preflight.mockReturnValue(new Promise((resolve) => (land = resolve)));
		await render();

		const confirm = () =>
			[...document.querySelectorAll('button')].find((one) =>
				/Checking/.test(one.textContent ?? '')
			);
		expect(document.body.textContent).not.toContain('Nothing to compress');
		expect(confirm()?.disabled).toBe(true);

		land(reply());
		await vi.waitFor(() => {
			flushSync();
			expect(button()?.textContent).toContain('Compress 1 file');
		});
		expect(confirm()).toBeUndefined();
	});

	it('says it in the plural for several files that already meet the target', async () => {
		answers.preflight.mockResolvedValue(
			reply({
				files: [
					verdict({ copy_only: true }),
					verdict({ asset_id: 'a2', filename: 'other.mp4', copy_only: true })
				],
				copy_only_count: 2
			})
		);
		await render(['a1', 'a2']);

		expect(document.body.textContent?.replace(/\s+/g, ' ')).toContain(
			"2 files are already 8.0 MB or smaller, so there's nothing to compress."
		);
		// And which two.
		expect([...document.querySelectorAll('.capped-list li')].map((one) => one.textContent)).toEqual(
			['clip.mp4', 'other.mp4']
		);
	});

	it('counts only the files it is actually going to encode', async () => {
		// Four selected: one already fits, one cannot be made that small, two will be encoded. The
		// button has to say two: eligible is four and neither of the first two is going to happen.
		answers.preflight.mockResolvedValue(
			reply({
				files: [
					verdict({ asset_id: 'a1', copy_only: true }),
					verdict({ asset_id: 'a2', reachable: false, reason: 'Too long.' }),
					verdict({ asset_id: 'a3' }),
					verdict({ asset_id: 'a4' })
				],
				eligible_count: 4,
				unreachable_count: 1,
				copy_only_count: 1
			})
		);
		await render(['a1', 'a2', 'a3', 'a4']);

		expect(button()?.textContent).toContain('Compress 2 files');

		// Insisting brings back the one that cannot be met, and not the one there is nothing to do to.
		const insist = [...document.querySelectorAll('.tick')].at(-1) as HTMLButtonElement | undefined;
		insist!.click();
		flushSync();

		expect(button()?.textContent).toContain('Compress 3 files');
	});

	it('warns when the sound will be converted, which otherwise never happens', async () => {
		answers.preflight.mockResolvedValue(
			reply({ files: [verdict({ converts_audio: true })], audio_conversion_count: 1 })
		);
		await render();

		expect(document.body.textContent).toContain("doesn't work in the new format");
	});

	it('promises in words that nothing already there is replaced', async () => {
		// The one thing about this verb somebody could be wrong about, and the reason there is no
		// overwrite. It is stated on the sheet rather than left to be inferred from its absence.
		await render();
		expect(document.body.textContent).toMatch(/in the same folder/);
		expect(document.body.textContent).toMatch(/originals? do(es)?n't change/);
	});
});

const words = () => (document.body.textContent ?? '').replace(/\s+/g, ' ');

describe('one file', () => {
	it('is named in the question', async () => {
		await render();
		expect(words()).toContain('Compress clip.mp4?');
	});

	it('is named, and linked, in the message that it started', async () => {
		const show = vi.spyOn(toasts, 'show');
		await render();
		button()!.click();
		await vi.waitFor(() => expect(show).toHaveBeenCalled());
		expect(show.mock.calls[0][0]).toEqual([
			'Compressing ',
			{ text: 'clip.mp4', kind: 'asset', id: 'a1' },
			' in the background'
		]);
		show.mockRestore();
	});

	it('says its sizes as every other screen does', async () => {
		await render();
		expect(words()).toContain('About 6.0 MB, estimated before compressing.');
	});

	it('says when the estimate can be too low', async () => {
		answers.preflight.mockResolvedValue(reply({ files: [verdict({ estimate_unsure: true })] }));
		await render();
		expect(words()).toContain(
			"clip.mp4 uses more data for each frame than Sift's highest quality does, so the copy can come out larger than 8.0 MB. To measure the copy first, press Show a few seconds."
		);
	});
});

describe('the sample', () => {
	it('gives a measured size in the place of the estimate', async () => {
		answers.preflight.mockResolvedValue(reply({ files: [verdict({ estimate_unsure: true })] }));
		answers.sample.mockResolvedValue({ job_id: 's', whole_over_sample: 5, sound_bytes: 41_253 });
		answers.waitForSample.mockResolvedValue(6_000_000);
		await render();
		[...document.querySelectorAll('button')]
			.find((one) => /few seconds/.test(one.textContent ?? ''))!
			.click();
		await vi.waitFor(() => {
			flushSync();
			expect(words()).toContain(
				'Measured on the few seconds shown, the copy of clip.mp4 is about 30 MB, over 8.0 MB.'
			);
		});
		expect(words()).not.toContain('estimated before compressing');
		expect(words()).not.toContain('can come out larger');
	});

	it('says when the copy would be larger than the original', async () => {
		answers.preflight.mockResolvedValue(
			reply({ files: [verdict({ original_bytes: 20_000_000 })] })
		);
		answers.sample.mockResolvedValue({ job_id: 's', whole_over_sample: 5, sound_bytes: 0 });
		answers.waitForSample.mockResolvedValue(6_000_000);
		await render();
		[...document.querySelectorAll('button')]
			.find((one) => /few seconds/.test(one.textContent ?? ''))!
			.click();
		await vi.waitFor(() => {
			flushSync();
			expect(words()).toContain(
				"the copy of clip.mp4 is about 30 MB, larger than the original's 20 MB."
			);
		});
	});

	it('is offered for one file, and encodes a few seconds on request', async () => {
		answers.sample.mockResolvedValue({ job_id: 'j-sample' });
		answers.waitForSample.mockResolvedValue(1_000_000);
		await render(['a1']);

		const ask = [...document.querySelectorAll('button')].find((one) =>
			/few seconds/.test(one.textContent ?? '')
		) as HTMLButtonElement | undefined;
		expect(ask).toBeDefined();

		ask!.click();
		await Promise.resolve();
		await Promise.resolve();
		flushSync();

		expect(answers.sample).toHaveBeenCalled();
		expect(document.querySelector('video')?.getAttribute('src')).toContain('j-sample');
	});

	it('is not offered over a selection', async () => {
		// A sample of forty is a sample of one of them, presented as if it said something about the
		// other thirty-nine.
		answers.preflight.mockResolvedValue(
			reply({ files: [verdict(), verdict({ asset_id: 'a2' })], eligible_count: 2 })
		);
		await render(['a1', 'a2']);

		const ask = [...document.querySelectorAll('button')].find((one) =>
			/few seconds/.test(one.textContent ?? '')
		);
		expect(ask).toBeUndefined();
	});

	it('says so when the sample could not be made', async () => {
		answers.sample.mockResolvedValue({ job_id: 'j-sample' });
		answers.waitForSample.mockResolvedValue(null);
		await render(['a1']);

		const ask = [...document.querySelectorAll('button')].find((one) =>
			/few seconds/.test(one.textContent ?? '')
		) as HTMLButtonElement;
		ask.click();
		await Promise.resolve();
		await Promise.resolve();
		flushSync();

		expect(document.body.textContent).toContain("couldn't create the sample");
		expect(document.querySelector('video')).toBeNull();
	});
});

describe('the buttons', () => {
	afterEach(removeStyles);

	it('stand the same space under the question as on the other sheets', async () => {
		await render();
		const panel = document.querySelector('.panel') as HTMLElement;
		applyStyles(source, panel);
		expect(getComputedStyle(panel).marginBlockEnd).toBe('var(--space-5)');
	});
});

describe('the tick rows', () => {
	afterEach(removeStyles);

	it("lie in a row over Pressable's block, and leave a chart's axis label alone", async () => {
		await render();
		const tick = document.querySelector('.tick') as HTMLElement;
		applyStyles(pressable, tick);
		applyStyles(source, tick.closest('.panel'));

		/* A chart's label under its bar writes `.tick` too, and is centred as text: laid out as a
		   flex row, its words sit at the start instead. */
		const chart = document.createElement('div');
		document.body.append(chart);
		mount(KindBars, {
			target: chart,
			props: {
				chart: { unit: 'plays', bars: [{ label: 'Mon', parts: [{ kind: 'video', value: 2 }] }] },
				label: 'Plays'
			} as never
		});
		flushSync();
		const axis = chart.querySelector('.tick') as HTMLElement;
		// KindBars draws through BarChart, whose stylesheet is where `.tick` is laid out.
		applyStyles(barChart, axis);

		expect(getComputedStyle(tick).display).toBe('flex');
		expect(getComputedStyle(axis).display).not.toBe('flex');
		expect(getComputedStyle(axis).textAlign).toBe('center');
	});
});

describe('a file stored in more than one place', () => {
	it('asks which copy, and compresses next to the one chosen', async () => {
		stored.copies = [
			{ location_id: 'l1', path: '/media/Clips/clip.mp4' },
			{ location_id: 'l2', path: '/media/Kept/clip.mp4' }
		];
		await render();
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelectorAll('[role="radio"]')).toHaveLength(2);
		});
		expect(answers.preflight.mock.calls.at(-1)?.[0].location_id).toBe('l1');
		expect(document.body.textContent).toContain(
			'Sift saves the smaller copy in the same folder as the copy you choose'
		);

		(document.querySelectorAll('[role="radio"]')[1] as HTMLElement).click();
		await vi.waitFor(() => expect(answers.preflight.mock.calls.at(-1)?.[0].location_id).toBe('l2'));
		await vi.waitFor(() => expect(button()?.disabled).toBe(false));
		button()?.click();
		await vi.waitFor(() => expect(answers.start.mock.calls.at(-1)?.[0].location_id).toBe('l2'));
	});

	it('names no copy for a file stored in one place, or for a selection', async () => {
		await render();
		expect(answers.preflight.mock.calls.at(-1)?.[0].location_id).toBeNull();
		expect(document.querySelector('[role="radio"]')).toBeNull();
	});
});

it('keeps each tick clear of the ring its whole row wears', () => {
	expect(source).toMatch(
		/\.panel :global\(\.tick\) \{[^}]*inline-size: 100%;[^}]*padding: var\(--space-2\) var\(--space-3\);/
	);
});
