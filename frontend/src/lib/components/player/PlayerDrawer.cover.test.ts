/* The player's drawer: a size chosen, a clip cut from where the video stands, the presses that
 * change what plays, and each control that cannot act saying why. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { SHOT_LABELS } from '$lib/player/snapshot';
import type { PlaybackPlan, Quality } from '$lib/player/playback';
import { LOOP_SAVES, QUALITY_CHOOSES, RANDOM_OPENS } from '$lib/tips/hints';
import { pressWithMouse } from '../../../test-setup';
import PlayerDrawer from './PlayerDrawer.svelte';

const mocks = vi.hoisted(() => ({ keep: vi.fn(), take: vi.fn() }));

vi.mock('$lib/player/snapshot', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/snapshot')>()),
	keepTheLast: mocks.keep,
	// The desktop app's three, which open as a menu.
	shotsOffered: () => ['frame', 'player', 'window'],
	takeShot: mocks.take
}));

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

type Props = ComponentProps<typeof PlayerDrawer>;

const size = (label: string, detail: string | null = null) =>
	({ label, detail, url: `/play/${label}` }) as Quality;
const SIZES = [size('Original', '4K'), size('720p')];
const PLAN = { url: '/play/Original', qualities: SIZES } as PlaybackPlan;

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

function draw(over: Partial<Props> = {}) {
	const video = document.createElement('video');
	video.currentTime = 42;
	const props = reactiveProps<Props>({
		watching: 'a1',
		id: 'a1',
		video,
		frame: null,
		plan: PLAN,
		chosen: null,
		choosable: true,
		canOpen: true,
		abLabel: 'Mark the start of a loop',
		looping: false,
		savable: true,
		saving: false,
		keepOpen: false,
		shotOpen: false,
		qualityOpen: false,
		statsOpen: false,
		onquality: vi.fn(),
		onrandom: vi.fn(),
		repeat: { mode: 'loop_all', onpress: () => {} },
		shuffle: { on: false, onpress: () => {} },
		onmark: vi.fn(),
		onsave: vi.fn(),
		onhold: vi.fn(),
		onrelease: vi.fn(),
		...over
	});
	drawn = mount(PlayerDrawer, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	return props;
}

const button = (label: string) =>
	document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
const rows = () =>
	[...document.querySelectorAll<HTMLElement>('[role^="menuitem"]')].map(
		(row) => [words(row), row] as const
	);

async function menu(label: string, first: string) {
	pressWithMouse(button(label));
	await vi.waitFor(() => {
		flushSync();
		expect(rows().map(([said]) => said)).toContain(first);
	});
}

function pick(label: string) {
	rows()
		.find(([said]) => said === label)![1]
		.click();
	flushSync();
}

describe('the size', () => {
	it('is chosen from what the file has, the one playing ticked', async () => {
		const props = draw();
		await menu('Quality', 'Original (4K)');

		expect(rows().map(([said, row]) => [said, row.getAttribute('aria-checked')])).toEqual([
			['Original (4K)', 'true'],
			['720p', 'false']
		]);
		pick('720p');

		expect(props.onquality).toHaveBeenCalledTimes(1);
		expect(vi.mocked(props.onquality).mock.calls[0][0]).toMatchObject({ url: '/play/720p' });
	});

	it('keeps the bar up while the pointer is among the sizes', async () => {
		const props = draw({ chosen: SIZES[1] });
		await menu('Quality', '720p');
		expect(rows().map(([, row]) => row.getAttribute('aria-checked'))).toEqual(['false', 'true']);
		const sizes = document.querySelector('.qualities')!;

		sizes.dispatchEvent(new PointerEvent('pointerenter'));
		expect(props.onhold).toHaveBeenCalledTimes(1);
		expect(props.onrelease).not.toHaveBeenCalled();
		sizes.dispatchEvent(new PointerEvent('pointerleave'));
		expect(props.onrelease).toHaveBeenCalledTimes(1);
	});
});

it('cuts a clip back from where the video stands', async () => {
	draw();
	await menu('Clip', 'Last 10 seconds');

	pick('Last 10 seconds');

	expect(mocks.keep.mock.calls).toEqual([['a1', 42, 10]]);
});

it('tells the player while the kinds of screenshot are open, and takes the one chosen', async () => {
	const props = draw();
	await menu('Screenshot', SHOT_LABELS.frame);
	expect(props.shotOpen).toBe(true);

	pick(SHOT_LABELS.frame);

	expect(mocks.take).toHaveBeenCalledTimes(1);
	expect(mocks.take).toHaveBeenCalledWith(
		'frame',
		expect.objectContaining({ of: 'a1', video: props.video })
	);
	expect(props.shotOpen).toBe(false);
});

it('does what each press says', () => {
	const props = draw();

	button('Randomize').click();
	button('Mark the start of a loop').click();
	button('Save as Loop').click();
	button('Stats for nerds').click();
	flushSync();

	expect(props.onrandom).toHaveBeenCalledTimes(1);
	expect(props.onmark).toHaveBeenCalledTimes(1);
	expect(props.onsave).toHaveBeenCalledTimes(1);
	expect(props.statsOpen).toBe(true);
	button('Stats for nerds').click();
	expect(props.statsOpen).toBe(false);
});

describe('a control that cannot act', () => {
	it.each([
		[{ choosable: false }, 'This file only has one quality'],
		[{ canOpen: false }, "You can't open a random file from here"],
		[{ savable: false }, 'Set the start and end of a loop to save it'],
		[{ savable: false, saving: true }, 'Saving the Loop']
	])('stays in its place and says why, given %o', (over, why) => {
		draw(over);

		expect(button(why).disabled).toBe(true);
	});
});

it.each([
	['Quality', QUALITY_CHOOSES],
	['Randomize', RANDOM_OPENS],
	['Save as Loop', LOOP_SAVES]
])('says what %s is for where the pointer rests on it', async (label, sentence) => {
	draw();

	button(label).dispatchEvent(
		new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' })
	);

	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="tooltip"]')?.textContent).toContain(sentence);
	});
});
