/* The arrows of the lookalikes strip, there only while there is more that way, and the note about
 * Smart Search when the setting cannot be read. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import LooksLikeThis from './LooksLikeThis.svelte';
import { settingChanges } from '$lib/library/changes.svelte';
import { forgetLookalikes } from '$lib/player/lookalikes';
import type { SimilarItem } from '$lib/search/semantic.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { noServerAt } from '../../test-setup';

const mocks = vi.hoisted(() => ({ findSimilar: vi.fn(), settingValues: vi.fn() }));

vi.mock('$lib/search/semantic.svelte', () => ({
	findSimilar: mocks.findSimilar,
	SEMANTIC_ENABLED_KEY: 'semantic.enabled'
}));
vi.mock(import('$lib/settings-ui/settings'), async (importOriginal) => ({
	...(await importOriginal()),
	fetchSettingValues: mocks.settingValues
}));

function like(id: string): SimilarItem {
	return {
		id,
		media_type: 'video',
		width: 1920,
		height: 1080,
		duration_ms: 1000,
		art: null,
		unreachable: false
	};
}

/* Four tiles of 200 in a strip 300 wide: the end is at 500, three moves away. */
const TILE = 200;
const WIDE = 800;
const BOX = 300;

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockReturnValue(WIDE);
	vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(BOX);
	vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(TILE);
	mocks.findSimilar.mockResolvedValue({ tier: 'matches', items: ['a', 'b', 'c', 'd'].map(like) });
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host.remove();
	session.viewer = undefined;
	forgetLookalikes();
	vi.useRealTimers();
	vi.restoreAllMocks();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function shown() {
	drawn = mount(LooksLikeThis, { target: host, props: { id: 'asset-1' } }) as Record<
		string,
		unknown
	>;
	flushSync();
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelectorAll('ul li')).toHaveLength(4);
	});
	flushSync();
}

function arrow(label: string): HTMLButtonElement | null {
	return host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
}

function strip(): HTMLElement {
	return host.querySelector<HTMLElement>('.strip [data-scroll-area-viewport]')!;
}

function pointer(on: Element | null, type: string) {
	// Entering and leaving do not bubble in a browser; a press does.
	on?.dispatchEvent(
		new PointerEvent(type, { bubbles: type === 'pointerdown' || type === 'pointerup' })
	);
	flushSync();
}

describe('the arrows of the strip', () => {
	it('offers only the way there is more, and brings one tile in on a press', async () => {
		await shown();
		expect(arrow('Earlier lookalikes')).toBeNull();

		vi.useFakeTimers();
		pointer(arrow('Later lookalikes'), 'pointerdown');
		pointer(arrow('Later lookalikes'), 'pointerup');
		await vi.advanceTimersByTimeAsync(5000);
		flushSync();

		expect(strip().scrollLeft).toBe(TILE);
		expect(arrow('Earlier lookalikes')).not.toBeNull();
	});

	it('runs on while the pointer rests on it, and stops when the pointer leaves', async () => {
		await shown();
		vi.useFakeTimers();

		pointer(arrow('Later lookalikes'), 'pointerenter');
		expect(strip().scrollLeft).toBe(TILE);
		await vi.advanceTimersByTimeAsync(200);
		expect(strip().scrollLeft).toBe(2 * TILE);

		pointer(arrow('Later lookalikes'), 'pointerleave');
		await vi.advanceTimersByTimeAsync(5000);
		expect(strip().scrollLeft).toBe(2 * TILE);
	});

	it('moves one tile at once on a click, which is all a keyboard sends', async () => {
		await shown();
		vi.useFakeTimers();

		arrow('Later lookalikes')?.click();
		flushSync();

		expect(strip().scrollLeft).toBe(TILE);
	});

	it('takes the arrow away at the end, and the other one leads back to the start', async () => {
		await shown();
		vi.useFakeTimers();

		pointer(arrow('Later lookalikes'), 'pointerenter');
		await vi.advanceTimersByTimeAsync(5000);
		flushSync();
		expect(arrow('Later lookalikes')).toBeNull();

		pointer(arrow('Earlier lookalikes'), 'pointerenter');
		await vi.advanceTimersByTimeAsync(5000);
		flushSync();
		expect(strip().scrollLeft).toBeLessThanOrEqual(0);
		expect(arrow('Earlier lookalikes')).toBeNull();
		expect(arrow('Later lookalikes')).not.toBeNull();
	});
});

it('takes the note about Smart Search down when the setting can no longer be read', async () => {
	// The link in the note reads the settings for itself.
	noServerAt('/api/settings');
	session.viewer = { role: 'admin' } as Viewer;
	mocks.settingValues.mockResolvedValue(new Map([['semantic.enabled', false]]));
	await shown();
	await settle();
	expect(host.textContent).toContain('Smart Search is off');

	mocks.settingValues.mockRejectedValue(new Error('refused'));
	settingChanges.changed();

	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).not.toContain('Smart Search is off');
	});
	expect(host.querySelectorAll('ul li')).toHaveLength(4);
});
