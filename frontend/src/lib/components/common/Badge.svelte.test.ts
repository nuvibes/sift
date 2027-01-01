import { afterEach, describe, expect, it } from 'vitest';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import badgeSource from './Badge.svelte?raw';
import { mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import codepoints from '$lib/generated/icon-codepoints.json';
import Badge from './Badge.svelte';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
});

function glyph(name: keyof typeof codepoints): string {
	return String.fromCodePoint(parseInt(codepoints[name], 16));
}

function render(props: Parameters<typeof Badge>[1]) {
	host = document.createElement('div');
	document.body.append(host);
	const component = mount(Badge, { target: host, props });
	return {
		badge: host.querySelector('.badge') as HTMLElement,
		component
	};
}

describe('the state', () => {
	it('says itself, without the screen having to supply the word', () => {
		const { badge } = render({ state: 'quarantined' });

		expect(words(badge)).toBe('Quarantined');
	});

	it('can be said more precisely when the screen knows more', () => {
		const { badge } = render({ state: 'blocked', label: 'Waiting for cookies' });

		expect(words(badge)).toBe('Waiting for cookies');
		expect(badge.classList.contains('state-blocked')).toBe(true);
	});
});

describe('in a column narrower than its words', () => {
	it('is never wider than what it stands in, and cuts its words short inside the pill', async () => {
		const { badge } = render({ state: 'queued', label: 'Running, 8 in progress' });
		applyStyles(badgeSource, badge);
		try {
			expect(getComputedStyle(badge).maxInlineSize).toBe('100%');
			const word = badge.querySelector<HTMLElement>('.word');
			expect(word?.textContent).toBe('Running, 8 in progress');
			expect(getComputedStyle(word!).overflow).toBe('hidden');
			expect(getComputedStyle(word!).textOverflow).toBe('ellipsis');
			expect(getComputedStyle(word!).minInlineSize).toBe('0px');
		} finally {
			removeStyles();
		}
	});
});

describe('what is amber', () => {
	it.each(['blocked', 'quarantined'] as const)('%s is amber, because it needs you', (state) => {
		const { badge } = render({ state });

		expect(badge.classList.contains(`state-${state}`)).toBe(true);
		expect(badge.classList.contains('state-failed')).toBe(false);
	});
});

describe('what is red', () => {
	it('only failure', () => {
		const { badge } = render({ state: 'failed' });

		expect(badge.classList.contains('state-failed')).toBe(true);
	});

	it('not a job somebody stopped on purpose', () => {
		const { badge } = render({ state: 'canceled' });

		expect(badge.classList.contains('state-canceled')).toBe(true);
		expect(badge.classList.contains('state-failed')).toBe(false);
	});
});

describe('every state', () => {
	it.each(['queued', 'running', 'done', 'blocked', 'quarantined', 'canceled', 'failed'] as const)(
		'%s renders as itself',
		(state) => {
			const { badge } = render({ state });

			expect(badge.classList.contains(`state-${state}`)).toBe(true);
			expect(words(badge).length).toBeGreaterThan(0);
		}
	);
});

describe('the mark', () => {
	it.each([
		['queued', 'playlist_add_check'],
		['done', 'check_circle'],
		['blocked', 'do_not_disturb_on'],
		['quarantined', 'gpp_maybe'],
		['canceled', 'stop_circle'],
		['failed', 'cancel']
	] as const)('%s draws %s', (state, name) => {
		const { badge } = render({ state });

		expect(badge.querySelector('.icon')?.textContent).toBe(glyph(name));
	});

	it('quarantine is the shield with a QUESTION in it, not the plain one', () => {
		const { badge } = render({ state: 'quarantined' });

		expect(badge.querySelector('.icon')?.textContent).toBe(glyph('gpp_maybe'));
		expect(badge.querySelector('.icon')?.textContent).not.toBe(glyph('shield'));
	});

	it('is a turning arc for running, because a static mark cannot say "right now"', () => {
		const { badge } = render({ state: 'running' });

		expect(badge.querySelector('.icon')).toBeNull();
		expect(badge.querySelector('.spinner')).not.toBeNull();
	});

	it('can be said more precisely when the screen knows more, without moving the colour', () => {
		const { badge } = render({ state: 'blocked', icon: 'chronic', iconFilled: true });

		expect(badge.querySelector('.icon')?.textContent).toBe(glyph('chronic'));
		expect(badge.classList.contains('state-blocked')).toBe(true);
	});
});
