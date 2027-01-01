import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { words } from '$lib/design/testing.svelte';
import { flushSync, mount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import EditDialog from './EditDialog.svelte';
import type { EditableAsset } from '$lib/edit/edit.svelte';

const answers = vi.hoisted(() => ({
	frame: vi.fn(),
	preflight: vi.fn(),
	start: vi.fn()
}));

const stored = vi.hoisted(() => ({ copies: [] as { location_id: string; path: string }[] }));
vi.mock('$lib/organize/copies', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	copiesOf: async () => stored.copies
}));

vi.mock('$lib/edit/edit.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	frame: answers.frame,
	preflight: answers.preflight,
	start: answers.start
}));

function verdict(over: Partial<Record<string, unknown>> = {}) {
	return {
		asset_id: 'a1',
		allowed: true,
		reason: null,
		output_filename: 'photo-cropped-800x600.jpg',
		converted_from: null,
		lossy: false,
		approximate_start: false,
		left: 0,
		top: 0,
		width: 800,
		height: 600,
		frame_width: 800,
		frame_height: 600,
		result_width: 800,
		result_height: 600,
		...over
	};
}

const A_PHOTOGRAPH: EditableAsset = {
	id: 'a1',
	media_type: 'image',
	width: 800,
	height: 600,
	duration_ms: null,
	filename: 'a1.jpg',
	art: null,
	sprite: null
};
const A_VIDEO: EditableAsset = {
	id: 'a2',
	media_type: 'video',
	width: 1920,
	height: 1080,
	duration_ms: 600_000,
	filename: 'a2.mp4',
	art: null,
	sprite: null
};

let host: HTMLElement;

beforeEach(() => {
	answers.frame.mockReset().mockResolvedValue({ asset_id: 'a1', width: 800, height: 600 });
	answers.preflight.mockReset().mockResolvedValue(verdict());
	answers.start
		.mockReset()
		.mockResolvedValue({ job_id: 'j1', output_filename: 'photo-cropped-800x600.jpg' });
});

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

async function render(asset: EditableAsset = A_PHOTOGRAPH, mode: 'trim' | 'gif' = 'trim') {
	host = document.createElement('div');
	document.body.append(host);
	const props = reactiveProps({ open: true, asset, mode });
	mount(EditDialog, { target: host, props });
	flushSync();
	await settle();
	return props;
}

const ASK_AFTER = 150;

async function settle() {
	flushSync();
	await new Promise((wake) => setTimeout(wake, ASK_AFTER + 30));
	await Promise.resolve();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
}

function labels(): string[] {
	return [...document.querySelectorAll('button')].map((one) => words(one) || describeIt(one));
}

function describeIt(node: Element): string {
	return node.getAttribute('aria-label') ?? '';
}

function press(label: string): void {
	const found = [...document.querySelectorAll('button')].find(
		(one) => words(one) === label || describeIt(one) === label
	);
	if (!found) throw new Error(`no button called ${label}`);
	(found as HTMLButtonElement).click();
}

function onScreen(): string {
	return words(document.body);
}

function saveButton(): HTMLButtonElement | undefined {
	return [...document.querySelectorAll('button')].find((one) =>
		/^Save/.test((one.textContent ?? '').trim())
	) as HTMLButtonElement | undefined;
}

function asked(): {
	steps: Record<string, unknown>[];
	filename: string | null;
	location_id?: string | null;
} {
	return answers.preflight.mock.calls.at(-1)?.[1];
}

function grip(which: string): HTMLElement {
	const stage = document.querySelector('figure') as HTMLElement;
	stage.getBoundingClientRect = () => ({ left: 0, top: 0, width: 400, height: 300 }) as DOMRect;
	const found = document.querySelector(`[data-grip="${which}"]`) as HTMLElement;
	found.setPointerCapture = () => {};
	return found;
}

function drag(node: HTMLElement, to: { x: number; y: number }): void {
	node.dispatchEvent(new PointerEvent('pointerdown', { clientX: 0, clientY: 0, bubbles: true }));
	node.dispatchEvent(
		new PointerEvent('pointermove', { clientX: to.x, clientY: to.y, bubbles: true })
	);
	node.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
}

describe('which door the panel was opened by', () => {
	it('is named for what it does to this kind of file', async () => {
		await render(A_PHOTOGRAPH);
		expect(onScreen()).toContain('Modify this picture');

		document.body.innerHTML = '';
		await render(A_VIDEO);
		expect(onScreen()).toContain('Trim this video');
	});

	it('opens straight into making a GIF when that is the row that was pressed', async () => {
		await render(A_VIDEO, 'gif');

		expect(asked().steps[0].operation).toBe('gif');
	});

	it('opens on the cut when it was reached the ordinary way', async () => {
		await render(A_VIDEO);

		expect(asked().steps[0].operation).toBe('trim');
	});

	it('says nothing is re-encoded of a cut, and never of a GIF, which is encoded', async () => {
		await render(A_VIDEO);
		expect(onScreen()).toContain("This only takes a few seconds and doesn't reduce the quality.");

		document.body.innerHTML = '';
		await render(A_VIDEO, 'gif');
		expect(onScreen()).not.toContain("doesn't reduce the quality");
	});
});

describe('the editor panel', () => {
	it('offers a photograph the gestures you do to a photograph', async () => {
		await render(A_PHOTOGRAPH);
		expect(labels()).toEqual(
			expect.arrayContaining([
				'Free',
				'Square',
				'Turn left',
				'Turn right',
				'Mirror across',
				'Mirror down'
			])
		);
		expect(labels()).not.toEqual(expect.arrayContaining(['Resize', '5s', '15s']));
	});

	it('offers a video the lengths worth asking for, and nothing a photograph is offered', async () => {
		await render(A_VIDEO);
		expect(labels()).toEqual(expect.arrayContaining(['5s', '10s', '15s', '30s', '60s']));
		expect(labels()).not.toEqual(expect.arrayContaining(['Square', '4:5', 'Resize']));
	});

	it('shows the video itself, which is what the marks are drawn on', async () => {
		await render(A_VIDEO);
		const shown = document.querySelector('video');
		expect(shown).not.toBeNull();
		expect(shown?.getAttribute('src')).toContain('/api/assets/a2/stream');
	});

	it('asks nothing at all about a photograph nothing has been done to yet', async () => {
		await render(A_PHOTOGRAPH);
		expect(answers.preflight).not.toHaveBeenCalled();
		expect(saveButton()?.disabled).toBe(true);
	});

	it('asks the server what a cut would do, before offering to do it', async () => {
		await render(A_VIDEO);
		expect(answers.preflight).toHaveBeenCalled();
		expect(answers.start).not.toHaveBeenCalled();
	});

	it('asks which copy of a file stored in more than one place, and sends the one chosen', async () => {
		stored.copies = [
			{ location_id: 'l1', path: '/media/Photos/photo.jpg' },
			{ location_id: 'l2', path: '/media/Kept/photo.jpg' }
		];
		try {
			await render(A_PHOTOGRAPH);
			press('Turn right');
			await settle();
			expect(asked().location_id).toBe('l1');

			(document.querySelectorAll('[role="radio"]')[1] as HTMLElement).click();
			await settle();
			expect(asked().location_id).toBe('l2');
		} finally {
			stored.copies = [];
		}
	});

	it('asks again when a button is pressed', async () => {
		await render(A_PHOTOGRAPH);
		press('Turn right');
		await settle();

		expect(asked().steps).toEqual([{ operation: 'rotate', turn: 'right' }]);
	});

	it('turns a handle dragged on screen into a rectangle in the picture own pixels', async () => {
		await render(A_PHOTOGRAPH);
		drag(grip('se'), { x: 200, y: 150 });
		await settle();

		expect(asked().steps).toEqual([
			{ operation: 'crop', left: 0, top: 0, width: 400, height: 300 }
		]);
	});

	it('will not let a handle be dragged out of the picture', async () => {
		await render(A_PHOTOGRAPH);
		drag(grip('se'), { x: 5000, y: 5000 });
		await settle();

		expect(answers.preflight).not.toHaveBeenCalled();
	});

	it('carries several things in one Save, in the order they were done', async () => {
		await render(A_PHOTOGRAPH);
		drag(grip('se'), { x: 200, y: 150 });
		await settle();
		press('Turn right');
		await settle();

		expect(asked().steps).toEqual([
			{ operation: 'rotate', turn: 'right' },
			{ operation: 'crop', left: 300, top: 0, width: 300, height: 400 }
		]);
	});

	it('aims at the picture as it is SEEN, not as it is stored', async () => {
		answers.frame.mockResolvedValue({ asset_id: 'a1', width: 3000, height: 4000 });
		await render({ ...A_PHOTOGRAPH, width: 4000, height: 3000 });
		drag(grip('se'), { x: 200, y: 150 });
		await settle();

		const crop = asked().steps.find((one) => one.operation === 'crop');
		expect(crop).toBeDefined();
		expect(Number(crop?.width)).toBeLessThanOrEqual(3000);
		expect(Number(crop?.height)).toBeGreaterThan(Number(crop?.width));
	});

	it('reports the size the SERVER will really produce, not the one it sent', async () => {
		answers.preflight.mockResolvedValue(
			verdict({
				left: 400,
				top: 300,
				width: 784,
				height: 604,
				result_width: 784,
				result_height: 604
			})
		);
		await render(A_PHOTOGRAPH);
		drag(grip('se'), { x: 200, y: 150 });
		await settle();

		expect(onScreen()).toContain('The copy will be 784 by 604 pixels');
	});

	it('shows the refusal and will not let the button be pressed', async () => {
		answers.preflight.mockResolvedValue(
			verdict({ allowed: false, reason: 'That rectangle falls outside the picture.' })
		);
		await render(A_VIDEO);

		expect(onScreen()).toContain('falls outside the picture');
		expect(saveButton()?.disabled).toBe(true);
		expect(answers.start).not.toHaveBeenCalled();
	});

	it('offers the name the copy will have, with the extension fixed beside it', async () => {
		await render(A_VIDEO);
		const field = document.querySelector('input[type="text"]') as HTMLInputElement;
		expect(field.value).toBe('photo-cropped-800x600');
		expect(onScreen()).toContain('.jpg');
	});

	it('sends a typed name without an extension on it', async () => {
		await render(A_VIDEO);
		const field = document.querySelector('input[type="text"]') as HTMLInputElement;
		field.value = 'the good one';
		field.dispatchEvent(new Event('input', { bubbles: true }));
		await settle();

		expect(asked().filename).toBe('the good one');
	});

	it('says a photograph off a phone is coming back as a jpeg, before it runs', async () => {
		answers.preflight.mockResolvedValue(verdict({ converted_from: 'heic' }));
		await render(A_VIDEO);
		expect(onScreen()).toContain('HEIC');
		expect(onScreen()).toContain('files, so it saves the copy as a JPEG');
	});

	it('says a cut may begin a moment early, which is the price of it being instant', async () => {
		answers.preflight.mockResolvedValue(
			verdict({ approximate_start: true, output_filename: 'clip-from-1m30s.mp4' })
		);
		await render(A_VIDEO);
		expect(onScreen()).toContain('The copy may start slightly before the point you chose');
	});

	it('expresses a cut as the piece between the two handles', async () => {
		await render(A_VIDEO);
		expect(asked().steps).toEqual([{ operation: 'trim', start_ms: 0, duration_ms: 600_000 }]);
	});

	it('records a length asked for as a clip, and says how long the copy is', async () => {
		await render(A_VIDEO);
		press('15s');
		await settle();

		expect(asked().steps[0]).toMatchObject({ operation: 'clip', duration_ms: 15_000 });
		expect(onScreen()).toContain('0:15 long');
	});

	it('keeps a length inside a video shorter than the length asked for', async () => {
		await render({ ...A_VIDEO, duration_ms: 8_000 });
		press('60s');
		await settle();

		expect(asked().steps[0]).toMatchObject({ operation: 'clip', start_ms: 0, duration_ms: 8_000 });
	});
});
