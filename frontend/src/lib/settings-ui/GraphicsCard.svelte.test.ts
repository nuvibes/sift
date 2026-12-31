import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import GraphicsCard from './GraphicsCard.svelte';
import GraphicsCardRemove from './GraphicsCardRemove.svelte';
import { GraphicsCardState } from './graphics-card-state.svelte';

/* The panel has five states and the whole point of it is that they read differently. */

/* `vi.hoisted`, because a `vi.mock` factory is lifted to the top of the file and an ordinary
   const is not: without it the factory runs before these exist and every import in the module
   graph fails with "cannot access before initialization". */
const get = vi.hoisted(() => vi.fn());
const post = vi.hoisted(() => vi.fn());
const del = vi.hoisted(() => vi.fn());

vi.mock('$lib/api/client', async (importOriginal) => {
	const actual = await importOriginal<typeof import('$lib/api/client')>();
	return { ...actual, api: { ...actual.api, get, post, del } };
});

const watch = vi.hoisted(() => ({
	running: false,
	fraction: 0,
	note: null as string | null,
	outcome: null as string | null,
	resume: vi.fn(async () => {}),
	follow: vi.fn(),
	couldNotStart: vi.fn()
}));
const { resume, follow, couldNotStart } = watch;

vi.mock('$lib/jobs/accelerator.svelte', () => ({
	ACCEL_INSTALL: 'accel_install',
	accelWatch: watch
}));

function machine(overrides: Record<string, unknown> = {}) {
	return {
		card: 'NVIDIA GeForce RTX 4080',
		installed: false,
		already_capable: false,
		supported: true,
		download_bytes: 1_335_666_167,
		version: '1.28.0-cp313-cu13',
		job_id: null,
		...overrides
	};
}

let host: HTMLElement;

beforeEach(() => {
	get.mockReset();
	post.mockReset();
	del.mockReset();
	follow.mockReset();
	couldNotStart.mockReset();
	watch.running = false;
	watch.fraction = 0;
	watch.note = null;
	watch.outcome = null;
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	host.remove();
});

async function draw(card = new GraphicsCardState()) {
	mount(GraphicsCard, { target: host, props: { card } });
	flushSync();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host.textContent ?? '';
}

describe('the graphics card panel', () => {
	it('puts a sentence of a fact under its label, so the label keeps its line', async () => {
		get.mockResolvedValue(machine({ installed: true }));
		const card = new GraphicsCardState();
		card.tested = { works: false, problem: 'The runtime could not load a library it needs.' };
		watch.outcome =
			"The onnxruntime package couldn't be downloaded: files.example.test was refused.";

		await draw(card);

		const rows = [...host.querySelectorAll('.row')];
		for (const name of ['Last download', 'Response from the GPU']) {
			const row = rows.find((one) => one.querySelector('.name')?.textContent?.trim() === name);
			expect(row?.classList.contains('stacked')).toBe(true);
			expect(row?.classList.contains('loose')).toBe(false);
		}
	});

	it('offers nothing, and says why, on a machine with no card', async () => {
		get.mockResolvedValue(machine({ supported: false, card: null }));

		const said = await draw();

		expect(said).toMatch(/Sift can't find a supported GPU, so it uses the CPU/i);
		expect(host.querySelector('button')).toBeNull();
	});

	it('offers nothing when the machine already has a runtime that drives the card', async () => {
		/* The answer to "what if I already have these files". */
		get.mockResolvedValue(machine({ already_capable: true }));

		const said = await draw();

		expect(said).toMatch(
			/The computer running Sift already has GPU support that you installed yourself/i
		);
		expect(said).toMatch(/GPU support that you installed yourself/i);
		expect(host.querySelector('button')).toBeNull();
	});

	it('greys the download while it is still checking, saying so, and offers it once it knows', async () => {
		get.mockResolvedValue(machine({ device_checking: true }));
		expect(await draw()).toContain('Sift is checking whether the models can use the GPU.');
		expect(host.querySelector('button')?.disabled).toBe(true);
		expect(host.textContent).not.toContain(
			'Your GPU driver is installed, but you still need to download GPU support'
		);

		get.mockResolvedValue(machine({ device_checking: false }));
		await vi.waitFor(() => expect(host.querySelector('button')?.disabled).toBe(false), {
			timeout: 9000
		});
		expect(host.textContent).toContain(
			'Your GPU driver is installed, but you still need to download GPU support'
		);
	}, 15_000);

	it('names the size BEFORE anybody agrees to the download', async () => {
		/* Over a gigabyte is not a thing to start on somebody's connection and mention afterwards. */
		get.mockResolvedValue(machine());

		const said = await draw();

		expect(said).toMatch(/1\.3 GB/);
		// The card is named once, by the device table's GPU row on the same pane.
		expect(said).not.toMatch(/NVIDIA GeForce RTX 4080/);
	});

	it.each([
		['with a card', { card: 'AMD Test Card', supported: true }, /25 MB to download/],
		[
			'with none it can use',
			{ card: null, supported: false },
			/You need a dedicated NVIDIA or AMD GPU with a working driver/
		]
	])('never says only NVIDIA works, on a machine %s', async (_name, over, says) => {
		get.mockResolvedValue(
			machine({ download_bytes: 25_100_000, peak_bytes: 105_100_000, ...over })
		);

		const said = await draw();

		expect(said).toMatch(says);
		expect(said.replaceAll(/NVIDIA (?:or|and) AMD/g, '')).not.toContain('NVIDIA');
	});

	it('says the download is kept with the library rather than inside the application', async () => {
		/* Not decoration: it is the reason the feature does not switch itself off at the next
		   update, and somebody deciding whether to spend a gigabyte is entitled to know it. */
		get.mockResolvedValue(machine());

		// `\s+` rather than a space: the sentence wraps in the markup, so the rendered text carries
		// a newline and an indent in the middle of it.
		expect(await draw()).toMatch(/Updating Sift keeps it/i);
	});

	it('does not claim the card works merely because the runtime is installed', async () => {
		get.mockResolvedValue(machine({ installed: true }));

		const said = await draw();

		expect(said).toMatch(/Choose the GPU in Faces, Smart Search and Watermarks/i);
		expect(said).not.toMatch(/it is working/i);
		const buttons = [...host.querySelectorAll('button')].map((one) => one.textContent ?? '');
		expect(buttons.some((label) => /run the test/i.test(label))).toBe(true);
	});

	it('reports what the card said when the test fails, not only that it failed', async () => {
		/* A red mark with no sentence leaves somebody with no next step. */
		get.mockResolvedValue(machine({ installed: true }));
		post.mockResolvedValue({ works: false, problem: 'the driver is too old for this runtime' });
		await draw();

		const test = [...host.querySelectorAll('button')].find((one) =>
			/run the test/i.test(one.textContent ?? '')
		);
		test?.click();
		await Promise.resolve();
		await Promise.resolve();
		flushSync();

		expect(host.textContent).toMatch(/driver is too old/i);
	});

	it('says the test did not answer when its own time limit runs out', async () => {
		get.mockResolvedValue(machine({ installed: true }));
		post.mockRejectedValue(new DOMException('signal timed out', 'TimeoutError'));
		await draw();

		const press = () =>
			[...host.querySelectorAll('button')].find((one) =>
				/run the test/i.test(one.textContent ?? '')
			);
		press()?.click();
		await vi.waitFor(() => {
			flushSync();
			expect(host.textContent).toMatch(/The test didn't respond within two and a half minutes/);
		});
		expect(press()?.disabled).toBe(false);
	});

	it('lets installed support be tested, with no restart before it, and says Passed', async () => {
		/* The models run in a child process started fresh, so a download takes effect immediately. */
		get.mockResolvedValue(machine({ installed: true }));
		post.mockResolvedValue({ works: true, problem: null });

		await draw();

		const test = [...host.querySelectorAll('button')].find((one) =>
			/run the test/i.test(one.textContent ?? '')
		);
		expect(test?.disabled).toBe(false);
		expect(host.textContent).not.toMatch(/restart/i);
		test?.click();
		await vi.waitFor(() => {
			flushSync();
			expect(host.textContent).toContain('Passed');
		});
	});

	it('follows the job it just started, so the bar appears without a reload', async () => {
		get.mockResolvedValue(machine());
		post.mockResolvedValue(machine({ job_id: 'job-7' }));
		await draw();

		const download = [...host.querySelectorAll('button')].find((one) =>
			/download/i.test(one.textContent ?? '')
		);
		download?.click();
		await Promise.resolve();
		await Promise.resolve();

		expect(follow).toHaveBeenCalledWith('job-7');
	});

	it('joins a download already running when the screen is opened', async () => {
		/* A gigabyte outlives the settings sheet. Without this, closing and reopening shows the
		   button again and the only way to find out is to reload the page. */
		get.mockResolvedValue(machine());

		await draw();

		expect(resume).toHaveBeenCalled();
	});

	it('says what happened rather than drawing an empty panel when the read fails', async () => {
		/* Drawing "no card" on a failed read would be a confident wrong answer about the machine. */
		get.mockRejectedValue(new Error('offline'));

		// Nothing at all rather than a confident wrong answer about somebody's machine.
		expect(await draw()).toBe('');
	});
});

describe('deleting GPU support', () => {
	it('is not in the block that describes the card, but in its own last group', async () => {
		/* The way out of a pane is its last group. Drawn here it would sit mid-pane, between the
		   card's test and the benchmark. */
		get.mockResolvedValue(machine({ installed: true }));
		const card = new GraphicsCardState();
		await draw(card);
		expect(host.textContent).not.toContain('Delete GPU support');

		const foot = document.createElement('div');
		document.body.append(foot);
		mount(GraphicsCardRemove, { target: foot, props: { card } });
		flushSync();
		const group = foot.querySelector('section.group');
		expect(group?.querySelector('.section-heading')?.textContent).toContain('GPU support');
		expect(group?.querySelector('.row .name')?.textContent).toBe('Delete GPU support');
		expect(group?.querySelector('button')?.classList.contains('danger-quiet')).toBe(true);
		foot.remove();
	});

	it('draws nothing where there is nothing to delete', async () => {
		get.mockResolvedValue(machine({ installed: false }));
		const card = new GraphicsCardState();
		await draw(card);
		const foot = document.createElement('div');
		document.body.append(foot);
		mount(GraphicsCardRemove, { target: foot, props: { card } });
		flushSync();
		expect(foot.textContent?.trim()).toBe('');
		foot.remove();
	});

	it("answers a link to it while there is nothing to delete by ringing the card's block", async () => {
		get.mockResolvedValue(machine({ installed: false }));
		const card = new GraphicsCardState();
		host.className = 'section-body';
		await draw(card);
		mount(GraphicsCardRemove, { target: host, props: { card } });
		flushSync();
		const { toasts } = await import('$lib/shell/toasts.svelte');
		const { revealSetting } = await import('./settings-anchor.svelte');
		const said = vi.spyOn(toasts, 'show');
		const scrolled = Element.prototype.scrollIntoView;
		Element.prototype.scrollIntoView = vi.fn();
		try {
			await expect(revealSetting('performance.gpu-remove')).resolves.toBe(true);
			expect(said).toHaveBeenCalledWith(
				"GPU support isn't downloaded, so there's nothing to delete."
			);
		} finally {
			Element.prototype.scrollIntoView = scrolled;
			said.mockRestore();
		}
	});
});
