/* A swap once it is started: handed to the screen that drew the way to start it. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import StartSwap from './StartSwap.svelte';
import type { SwapStarted } from './swap';

const mocks = vi.hoisted(() => ({
	launch: null as { onstarted: (started: unknown) => void; way: string } | null
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: async () => ({ items: [], total: 0 }), post: async () => ({}) }
}));
vi.mock('./SwapLaunch.svelte', () => ({
	default: (_anchor: unknown, props: typeof mocks.launch) => {
		mocks.launch = props;
		return {};
	}
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('is passed on as it was started', async () => {
	const onstarted = vi.fn();
	drawn = mount(StartSwap, { target: document.body, props: { onstarted } }) as Record<
		string,
		unknown
	>;
	flushSync();
	await tick();
	const started = { session_id: 's1' } as unknown as SwapStarted;

	mocks.launch!.onstarted(started);

	expect(mocks.launch!.way).toBe('send');
	expect(onstarted.mock.calls).toEqual([[started]]);
});
