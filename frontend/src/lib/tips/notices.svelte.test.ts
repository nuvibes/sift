import { beforeEach, describe, expect, it, vi } from 'vitest';

const seen = new Map<string, string>();
vi.mock('$lib/shell/interface-state.svelte', () => ({
	seenFor: async (tip: string) => seen.get(tip) ?? null,
	markSeen: (tip: string, occasion: string) => {
		if (occasion === '') seen.delete(tip);
		else seen.set(tip, occasion);
	}
}));

const { notices } = await import('./notices.svelte');
type Offer = Parameters<typeof notices.offer>[0];

function offer(id: Offer['id'], occasion = 'seen', onaction = () => {}): Promise<void> {
	return notices.offer({
		id,
		occasion,
		badge: 'New',
		tone: 'new',
		sentence: 'Something changed.',
		action: 'Look',
		onaction
	});
}

beforeEach(() => {
	seen.clear();
	for (const one of ['notice.updated', 'notice.models_changed', 'notice.new_version'] as const) {
		notices.withdraw(one);
	}
});

describe('a Notice', () => {
	it('is shown once per User for one occasion and never again once closed', async () => {
		await offer('notice.updated', '0.2.7');
		expect(notices.showing?.id).toBe('notice.updated');
		notices.close('notice.updated');
		expect(notices.showing).toBeNull();

		await offer('notice.updated', '0.2.7');
		expect(notices.showing, 'shown a second time').toBeNull();
	});

	it('is shown again for a new occasion', async () => {
		await offer('notice.updated', '0.2.7');
		notices.close('notice.updated');
		await offer('notice.updated', '0.2.8');
		expect(notices.showing?.id).toBe('notice.updated');
	});

	it('shows one at a time, the first in order, and the next after it closes', async () => {
		await offer('notice.updated', '0.2.7');
		await offer('notice.new_version', '0.2.8');
		expect(notices.showing?.id).toBe('notice.new_version');
		notices.close('notice.new_version');
		expect(notices.showing?.id).toBe('notice.updated');
	});

	it('closes and marks it seen when its action is pressed', async () => {
		const pressed = vi.fn();
		await offer('notice.models_changed', 'v2', pressed);
		notices.press('notice.models_changed');
		expect(pressed).toHaveBeenCalledOnce();
		expect(seen.get('notice.models_changed')).toBe('v2');
	});

	it('is not marked seen when its fact goes away first', async () => {
		await offer('notice.models_changed', 'v2');
		notices.withdraw('notice.models_changed');
		expect(seen.has('notice.models_changed')).toBe(false);
	});
});
