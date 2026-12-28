/*
 * The file panel's frame around the view: stepping to the next and previous file, playing on to
 * the next in a run, a file deleted while open, its name as the dialog's, and Tab kept inside.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const view = vi.hoisted(() => ({
	forward: false,
	back: false,
	goesOn: false,
	showAsset: vi.fn(),
	showStranger: vi.fn(),
	lookAhead: vi.fn(),
	stepForward: vi.fn(async (): Promise<string | null> => 'f-next'),
	stepBack: vi.fn((): string | null => 'f-before'),
	playOn: vi.fn(async (): Promise<string | null> => 'f-run'),
	stepAwayFrom: vi.fn(async (): Promise<string | null> => 'f-after')
}));

vi.mock('$lib/components/AssetView.svelte', async () => ({
	default: (await import('./AssetModalProbe.test.svelte')).default
}));
vi.mock('$lib/player/asset-view', () => ({
	canStepBack: () => view.back,
	canStepForward: () => view.forward,
	dismissingAsset: () => {},
	dropAhead: () => {},
	lookAhead: view.lookAhead,
	placeInList: () => null,
	playOn: view.playOn,
	runGoesOn: () => view.goesOn,
	showAsset: view.showAsset,
	showStranger: view.showStranger,
	stepAwayFrom: view.stepAwayFrom,
	stepBack: view.stepBack,
	stepForward: view.stepForward
}));
vi.mock('$lib/player/dwell.svelte', () => ({
	dwell: { pictures: false, stopsAtTheEnd: false, mode: 'next', load: async () => {} }
}));
vi.mock('$lib/player/run.svelte', () => ({ run: { movesOnAfter: () => true } }));

import AssetModal from './AssetModal.svelte';
import { handed } from './AssetModalProbe.test.svelte';

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

beforeEach(() => {
	view.forward = false;
	view.back = false;
	view.goesOn = false;
	for (const one of [view.showAsset, view.showStranger, view.lookAhead]) one.mockClear();
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host?.remove();
	handed.props = null;
});

function open(id = 'f-here') {
	host = document.createElement('div');
	document.body.append(host);
	const onclose = vi.fn();
	instance = mount(AssetModal, { target: host, props: { id, onclose } });
	flushSync();
	return onclose;
}

const callback = (name: string) =>
	handed.props?.[name] as ((...args: unknown[]) => void) | undefined;
const sheet = () => host.querySelector('[role="dialog"]') as HTMLElement;

describe('stepping through the files it was opened from', () => {
	it('offers no step where there is nowhere to go', () => {
		open();

		expect(callback('onnext')).toBeUndefined();
		expect(callback('onprevious')).toBeUndefined();
		expect(callback('onplayedthrough')).toBeUndefined();
	});

	it('shows the next file', async () => {
		view.forward = true;
		open();

		callback('onnext')?.();

		await vi.waitFor(() => expect(view.showAsset).toHaveBeenCalledWith('f-next'));
	});

	it('shows the file before', () => {
		view.back = true;
		open();

		callback('onprevious')?.();

		expect(view.showAsset).toHaveBeenCalledWith('f-before');
	});

	it('stays put when the step finds nothing', async () => {
		view.forward = true;
		view.stepForward.mockResolvedValueOnce(null);
		open();

		callback('onnext')?.();
		await Promise.resolve();
		await Promise.resolve();

		expect(view.showAsset).not.toHaveBeenCalled();
	});
});

describe('playing on through a run', () => {
	it('shows the next in the run when a clip plays through, and says it was reached by the run', async () => {
		view.goesOn = true;
		open('f-run');

		callback('onplayedthrough')?.();

		await vi.waitFor(() => expect(view.showAsset).toHaveBeenCalledWith('f-run'));
		flushSync();
		expect(handed.props?.reachedByRun).toBe(true);
	});

	it('looks ahead to the next once a clip starts', () => {
		view.goesOn = true;
		open();

		callback('onstarted')?.();

		expect(view.lookAhead).toHaveBeenCalledWith('f-here', { pictures: false, wraps: true });
	});

	it('opens another file from inside the panel as a stranger to the run', () => {
		open();

		callback('onopen')?.('f-other', true);

		expect(view.showStranger).toHaveBeenCalledWith('f-other', 'f-here', true);
	});
});

describe('the file open is deleted', () => {
	it('steps to the next one', async () => {
		open();

		callback('ongone')?.('f-here');

		await vi.waitFor(() => expect(view.showAsset).toHaveBeenCalledWith('f-after'));
	});

	it('closes when it was the last', async () => {
		view.stepAwayFrom.mockResolvedValueOnce(null);
		const onclose = open();

		callback('ongone')?.('f-here');

		await vi.waitFor(() => expect(onclose).toHaveBeenCalledTimes(1));
	});
});

describe('the dialog', () => {
	it('is named by the file once it has loaded', () => {
		open();
		expect(sheet().getAttribute('aria-label')).toBe('File');

		callback('onloaded')?.({ id: 'f-here', filename: 'heron.mp4' });
		flushSync();

		expect(sheet().getAttribute('aria-label')).toBe('heron.mp4');
	});

	it('keeps Tab inside it, both ways round', () => {
		open();
		const buttons = [...sheet().querySelectorAll<HTMLButtonElement>('button')];
		const first = buttons[0];
		const last = buttons.at(-1) as HTMLButtonElement;

		last.focus();
		const forward = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
		window.dispatchEvent(forward);
		expect(forward.defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(first);

		const backward = new KeyboardEvent('keydown', {
			key: 'Tab',
			shiftKey: true,
			bubbles: true,
			cancelable: true
		});
		window.dispatchEvent(backward);
		expect(document.activeElement).toBe(last);
	});

	it('leaves Tab alone in the middle', () => {
		open();
		const buttons = [...sheet().querySelectorAll<HTMLButtonElement>('button')];
		buttons[0].focus();

		const middle = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
		window.dispatchEvent(middle);

		expect(middle.defaultPrevented).toBe(false);
	});
});
