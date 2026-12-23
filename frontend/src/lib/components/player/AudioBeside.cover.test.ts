/* The Audio player beside Theater's bar: its grip, which moves it to the other end, and the presses
 * it passes on to the player it stands for. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

const put = vi.hoisted(() => vi.fn<(path: string, sent: unknown) => Promise<unknown>>());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(async () => ({ state: {} })), put }
}));

import AudioBeside from './AudioBeside.svelte';
import { rereadInterfaceState, theaterAudioEnd } from '$lib/shell/interface-state.svelte';
import { beside } from '$lib/theater/beside.svelte';

type Props = ComponentProps<typeof AudioBeside>;

const CENTRE = 500;
let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	put.mockReset().mockResolvedValue({});
	rereadInterfaceState();
	beside.foot = { centre: CENTRE, below: 0, barWide: 400, barTall: 40, spare: 900 };
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	beside.foot = null;
	beside.dragged = 0;
	rereadInterfaceState();
	vi.restoreAllMocks();
});

function draw(props: Partial<Props> = {}) {
	const presses = {
		togglePlayback: vi.fn(),
		toggleSound: vi.fn(),
		isMuted: () => false
	};
	const onwalk = vi.fn<(forward: boolean) => void>();
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(AudioBeside, {
		target: host,
		props: {
			concealed: false,
			playing: false,
			player: presses as unknown as Props['player'],
			around: { back: true, forward: true },
			onwalk,
			onexpand: vi.fn(),
			...props
		}
	});
	flushSync();
	return { ...presses, onwalk };
}

const button = (label: string) =>
	host.querySelector(`[aria-label="${label}"]`)!.closest('button') as HTMLButtonElement;
const grip = () => host.querySelector('.beside-grip') as HTMLButtonElement;

function point(kind: string, clientX: number, which = 0) {
	grip().dispatchEvent(new PointerEvent(kind, { bubbles: true, clientX, button: which }));
	flushSync();
}

/** A drag as a browser delivers one: the press, the way there, the let-go, then its click. */
function drag(from: number, to: number) {
	point('pointerdown', from);
	point('pointermove', to);
	const followed = beside.dragged;
	point('pointerup', to);
	grip().click();
	flushSync();
	return followed;
}

const saved = () => put.mock.calls.map(([, sent]) => sent);

describe('the grip', () => {
	it('moves it to the other end on a press, and back on the next', () => {
		draw();
		expect(grip().getAttribute('aria-label')).toBe('Move to the right end');

		grip().click();
		flushSync();
		expect(theaterAudioEnd()).toBe('right');
		expect(grip().getAttribute('aria-label')).toBe('Move to the left end');

		grip().click();
		flushSync();
		expect(theaterAudioEnd()).toBe('left');
	});

	it('follows the pointer and lands on the end it was let go over', () => {
		draw();

		expect(drag(100, CENTRE + 200)).toBe(CENTRE + 100);

		expect(beside.dragged).toBe(0);
		expect(theaterAudioEnd()).toBe('right');
		expect(saved(), "the drag's own click moved it again").toHaveLength(1);
	});

	it('stays where it is when let go over its own end, and a press still moves it after', () => {
		draw();
		drag(100, 200);
		expect(theaterAudioEnd()).toBe('left');
		expect(saved()).toEqual([]);

		grip().click();
		expect(theaterAudioEnd()).toBe('right');
	});

	it('takes a hand that trembled for a press', () => {
		draw();
		drag(CENTRE, CENTRE + 3);

		expect(theaterAudioEnd()).toBe('right');
		expect(saved()).toHaveLength(1);
	});

	it('follows nothing that is not a main-button press', () => {
		draw();
		point('pointermove', 300);
		point('pointerdown', 100, 2);
		point('pointermove', 900);
		expect(beside.dragged).toBe(0);
		point('pointerup', 900);

		expect(theaterAudioEnd()).toBe('left');
	});

	it('moves nobody where the end is given', () => {
		draw({ end: 'right' });
		expect(grip().getAttribute('aria-label')).toBe('Move to the left end');

		grip().click();
		drag(900, 100);

		expect(saved()).toEqual([]);
	});
});

describe('its presses', () => {
	it('play the file, step the run either way and turn the sound off', () => {
		const { togglePlayback, toggleSound, onwalk } = draw();

		button('Play').click();
		expect(togglePlayback).toHaveBeenCalledTimes(1);
		button('Previous').click();
		expect(onwalk).toHaveBeenLastCalledWith(false);
		button('Next').click();
		expect(onwalk).toHaveBeenLastCalledWith(true);
		button('Mute').click();
		expect(toggleSound).toHaveBeenCalledTimes(1);
	});
});
