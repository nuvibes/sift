/* The popout's own window and the page that opened it: the file handed over with its second, the
 * run walked by the page, and the file handed back where the window had got to. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$lib/bridge', () => ({
	bridge: {
		canKeepOnTop: vi.fn(() => true),
		openPopout: vi.fn(async () => true),
		closePopout: vi.fn(async () => true)
	}
}));

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn() },
	isMissing: (error: unknown) => (error as { status?: number } | null)?.status === 404
}));

vi.mock('./asset-view', () => ({
	canStepBack: vi.fn(() => true),
	canStepForward: vi.fn(() => false),
	runGoesOn: vi.fn(() => true),
	playOn: vi.fn(async () => 'C'),
	forgetAsset: vi.fn(),
	stepBack: vi.fn(() => 'A'),
	stepForward: vi.fn(async () => 'B')
}));

import { api } from '$lib/api/client';
import { bridge } from '$lib/bridge';
import { forgetAsset, stepForward } from './asset-view';
import { mini } from './mini.svelte';
import {
	answerTheWindow,
	ASK_MS,
	closeWhatTheVaultHidesInTheWindow,
	keepOnTop,
	PageLink
} from './popout-window';

/* Two ends of one channel, delivering on the next turn as a real one does. */
class End {
	other: End | null = null;
	onmessage: ((event: MessageEvent) => void) | null = null;
	closed = false;
	postMessage(data: unknown): void {
		const to = this.other;
		queueMicrotask(() => {
			if (to !== null && !to.closed) to.onmessage?.({ data } as MessageEvent);
		});
	}
	close(): void {
		this.closed = true;
	}
}

function pair(): [BroadcastChannel, BroadcastChannel] {
	const page = new End();
	const window = new End();
	page.other = window;
	window.other = page;
	return [page as unknown as BroadcastChannel, window as unknown as BroadcastChannel];
}

const RECORD = (id: string, concealed = false) => ({
	id,
	media_type: 'video',
	art: null,
	sprite: null,
	concealed
});

let stop: () => void;
let link: PageLink;

beforeEach(() => {
	vi.clearAllMocks();
	mini.close();
	const [page, window] = pair();
	stop = answerTheWindow(page);
	link = new PageLink(window);
});

afterEach(() => {
	stop();
	link.close();
	vi.useRealTimers();
});

describe('keeping the player on top', () => {
	it('hands the file, its second, its pause and its shape to the window, and closes the panel', async () => {
		mini.open({ id: 'A' }, { width: 1400, height: 900 });
		const hand = { asset: 'A', at: 42, paused: true, shape: 1.5 };
		expect(await keepOnTop(hand)).toBe(true);
		expect(bridge.openPopout).toHaveBeenCalledWith(hand);
		expect(mini.asset).toBeNull();
	});

	it('leaves the panel where it is when the window does not open', async () => {
		vi.mocked(bridge.openPopout).mockResolvedValueOnce(false);
		mini.open({ id: 'A' }, { width: 1400, height: 900 });
		expect(await keepOnTop({ asset: 'A', at: 1, paused: false, shape: null })).toBe(false);
		expect(mini.asset?.id).toBe('A');
	});
});

describe('the file handed back', () => {
	it('comes back to the corner where the window had got to', async () => {
		await keepOnTop({ asset: 'A', at: 1, paused: false, shape: null });
		vi.mocked(api.get).mockResolvedValueOnce(RECORD('A'));
		link.handBack('A', 93.5, true);
		await vi.waitFor(() => expect(mini.asset?.id).toBe('A'));
		expect(mini.asset).toMatchObject({ at: 93.5, paused: true });
	});

	it('is the one the window shows now, not one it was showing before it was moved on', async () => {
		await keepOnTop({ asset: 'A', at: 1, paused: false, shape: null });
		await keepOnTop({ asset: 'B', at: 1, paused: false, shape: null });
		link.handBack('A', 5, false);
		await new Promise((settle) => setTimeout(settle, 0));
		expect(api.get).not.toHaveBeenCalled();
		expect(mini.asset).toBeNull();
	});
});

describe('the run', () => {
	it('is walked by the page for the window, with what lies either side of the answer', async () => {
		const answer = await link.ask('forward', 'A', { pictures: false, wraps: true });
		expect(stepForward).toHaveBeenCalledWith('A');
		expect(answer).toEqual({ to: 'B', around: { back: true, forward: false, goesOn: true } });
	});

	it('takes a file the window was refused out of the run before it answers', async () => {
		vi.mocked(stepForward).mockImplementationOnce(async () => {
			expect(forgetAsset).toHaveBeenCalledWith('B');
			return 'C';
		});
		const answer = await link.ask('forward', 'A', { pictures: false, wraps: true }, 'B');
		expect(answer?.to).toBe('C');
	});

	it('answers nothing when no page is there, after a bounded wait', async () => {
		vi.useFakeTimers();
		stop();
		const asked = link.ask('forward', 'A', { pictures: false, wraps: true });
		await vi.advanceTimersByTimeAsync(ASK_MS);
		expect(await asked).toBeNull();
	});
});

describe('the vault', () => {
	it('closes the window when it now hides the window-s file', async () => {
		await keepOnTop({ asset: 'A', at: 1, paused: false, shape: null });
		vi.mocked(api.get).mockResolvedValueOnce(RECORD('A', true));
		await closeWhatTheVaultHidesInTheWindow();
		expect(bridge.closePopout).toHaveBeenCalled();
	});

	it('leaves the window open on a file it still shows', async () => {
		await keepOnTop({ asset: 'A', at: 1, paused: false, shape: null });
		vi.mocked(api.get).mockResolvedValueOnce(RECORD('A'));
		await closeWhatTheVaultHidesInTheWindow();
		expect(bridge.closePopout).not.toHaveBeenCalled();
	});
});
