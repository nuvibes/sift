/*
 * The editor's turns and mirrors carrying a crop with them, what saving says and tells, and what is
 * said when the server cannot answer.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Component, type ComponentProps } from 'svelte';

const server = vi.hoisted(() => ({ frame: vi.fn(), preflight: vi.fn(), start: vi.fn() }));
vi.mock('$lib/edit/edit.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/edit/edit.svelte')>()),
	...server
}));
vi.mock('$lib/organize/copies', async (importActual) => ({
	...(await importActual<typeof import('$lib/organize/copies')>()),
	copiesOf: async () => []
}));

import EditDialog from './EditDialog.svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import type { EditableAsset } from '$lib/edit/edit.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

type Props = ComponentProps<typeof EditDialog>;

const PICTURE: EditableAsset = {
	id: 'a1',
	media_type: 'image',
	width: 800,
	height: 600,
	duration_ms: null,
	filename: 'harbour.jpg',
	art: null,
	sprite: null
};

const VERDICT = {
	allowed: true,
	reason: null,
	output_filename: 'harbour-turned.jpg',
	converted_from: null,
	lossy: false,
	approximate_start: false,
	result_width: 600,
	result_height: 800
};

let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	server.frame.mockReset().mockResolvedValue({ width: 800, height: 600 });
	server.preflight.mockReset().mockResolvedValue(VERDICT);
	server.start.mockReset().mockResolvedValue({ output_filename: 'harbour-turned.jpg' });
	vi.spyOn(toasts, 'show').mockReturnValue(0);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function eventually(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

async function draw(extra: Partial<Props> = {}) {
	const props = reactiveProps<Props>({ open: true, asset: PICTURE, ...extra });
	mounted = mount(EditDialog as Component<Props>, {
		target: document.body.appendChild(document.createElement('div')),
		props
	});
	await eventually(() => expect(button('Turn left')).toBeDefined());
	return props;
}

const button = (label: string) =>
	[...document.querySelectorAll('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === label
	)!;
const press = (label: string) => {
	button(label).click();
	flushSync();
};

/** Drag the crop's far corner to the middle, keeping the top left quarter. */
function cropToTheQuarter() {
	const stage = document.querySelector<HTMLElement>('figure')!;
	stage.getBoundingClientRect = () => ({ left: 0, top: 0, width: 400, height: 300 }) as DOMRect;
	const corner = document.querySelector<HTMLElement>('[data-grip="se"]')!;
	corner.setPointerCapture = () => {};
	const at = (type: string, clientX: number, clientY: number) =>
		corner.dispatchEvent(new PointerEvent(type, { clientX, clientY, bubbles: true }));
	at('pointerdown', 0, 0);
	at('pointermove', 200, 150);
	at('pointerup', 200, 150);
	flushSync();
}

describe('turning a picture already cropped', () => {
	it.each([
		['Turn left', ['left'], { left: 0, top: 400, width: 300, height: 400 }],
		['Mirror across', ['mirror'], { left: 400, top: 0, width: 400, height: 300 }],
		['Mirror down', ['mirror', 'half'], { left: 0, top: 300, width: 400, height: 300 }]
	])('%s keeps the same part of the picture', async (label, turns, crop) => {
		await draw();
		cropToTheQuarter();
		press(label);

		await eventually(() =>
			expect(server.preflight.mock.calls.at(-1)?.[1].steps).toEqual([
				...turns.map((turn) => ({ operation: 'rotate', turn })),
				{ operation: 'crop', ...crop }
			])
		);
	});

	it('is the picture it began as once a mirror is taken back', async () => {
		await draw();
		press('Mirror across');
		press('Mirror across');

		expect(button('Save a copy').disabled).toBe(true);
	});
});

describe('Save a copy', () => {
	async function save() {
		press('Turn left');
		await eventually(() => expect(button('Save a copy').disabled).toBe(false));
		press('Save a copy');
	}

	it('starts the edit, names the copy, tells the page and shuts', async () => {
		const onqueued = vi.fn();
		const props = await draw({ onqueued });
		await save();

		await eventually(() => expect(props.open).toBe(false));
		expect(server.start).toHaveBeenCalledWith(
			'a1',
			expect.objectContaining({ steps: [{ operation: 'rotate', turn: 'left' }] })
		);
		expect(toasts.show).toHaveBeenCalledWith('Saving harbour-turned.jpg in the background');
		expect(onqueued).toHaveBeenCalledTimes(1);
	});

	it('says when it could not be saved, and tells the page nothing', async () => {
		server.start.mockRejectedValue(new Error('down'));
		const onqueued = vi.fn();
		await draw({ onqueued });
		await save();

		await eventually(() =>
			expect(toasts.show).toHaveBeenCalledWith("Sift couldn't save the copy", {
				tone: 'error',
				failure: expect.anything()
			})
		);
		expect(onqueued).not.toHaveBeenCalled();
	});
});

describe('what is said about the result', () => {
	it('warns when saving compresses the picture again', async () => {
		server.preflight.mockResolvedValue({ ...VERDICT, lossy: true });
		await draw();
		press('Turn left');

		await eventually(() =>
			expect(words(document.body)).toContain(
				'Saving in this format compresses the picture again, which slightly reduces its quality.'
			)
		);
	});

	it('says when it could not be worked out, and offers no Save until it can', async () => {
		server.preflight.mockRejectedValueOnce(new Error('down'));
		await draw();
		press('Turn left');
		const said = "Sift couldn't preview the result. Change a setting to try again.";
		await eventually(() => expect(words(document.body)).toContain(said));
		expect(button('Save a copy').disabled).toBe(true);

		press('Turn left');
		await eventually(() => expect(button('Save a copy').disabled).toBe(false));
		expect(words(document.body)).not.toContain(said);
	});
});
