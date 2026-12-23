/* The arrow to the later days, and why it cannot be pressed once they reach today. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { GREYED } from '$lib/tips/greyed';
import type { InsightsPage } from './period';
import PeriodBar from './PeriodBar.svelte';

const mocks = vi.hoisted(() => ({ goto: vi.fn() }));

vi.mock('$app/navigation', () => ({ goto: mocks.goto }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const rest = (on: Element) =>
	on.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
const tip = () => words(document.querySelector('[role="tooltip"]'));
const later = () => document.querySelector<HTMLButtonElement>('button[aria-label="Later"]')!;

function draw(live: boolean) {
	drawn = mount(PeriodBar, {
		target: document.body,
		props: {
			place: { period: 'week', at: '2025-03-03' },
			answer: {
				period: 'week',
				from: '2025-03-03',
				to: '2025-03-09',
				today_is_live: live
			} as InsightsPage,
			loading: false,
			path: '/insights'
		}
	}) as Record<string, unknown>;
	flushSync();
}

it('steps to the day after the ones shown', () => {
	draw(false);

	later().click();

	expect(mocks.goto).toHaveBeenCalledOnce();
	expect(String(mocks.goto.mock.calls[0][0])).toContain('2025-03-10');
});

it('says why there is nothing later', async () => {
	draw(true);
	expect(later().disabled).toBe(true);

	rest(later());

	await vi.waitFor(() => {
		flushSync();
		expect(tip()).toBe(`Later${GREYED.reachesToday}`);
	});
	expect(mocks.goto).not.toHaveBeenCalled();
});
