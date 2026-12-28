/* What a paste that lands on the downloads screen means. */
import { describe, expect, it } from 'vitest';

import { forTheScreen, holdsALink, intoBox, sharedLink } from './paste';

describe('whether a paste is a link at all', () => {
	it('takes an address', () => {
		expect(holdsALink('https://example.test/clip/1')).toBe(true);
	});

	it('takes one that arrived with prose around it', () => {
		expect(holdsALink('look at this\nhttps://example.test/clip/1\nthanks')).toBe(true);
	});

	it('leaves prose alone', () => {
		expect(holdsALink('remind me to ask about the camera')).toBe(false);
	});

	/* A bare host is what somebody copies out of an address bar in a hurry, and it is also what
	   half a sentence looks like. */
	it('leaves an address with no scheme alone', () => {
		expect(holdsALink('example.test/clip/1')).toBe(false);
	});
});

describe('whose paste it is', () => {
	it('is the screen when it landed on the page', () => {
		expect(forTheScreen(document.createElement('div'))).toBe(true);
	});

	it('is not the screen when it landed in a box', () => {
		const field = document.createElement('input');
		expect(forTheScreen(field)).toBe(false);
	});

	/* A paste into something rich lands on whichever child the cursor was in, so the ancestor is
	   what has to be asked. */
	it('is not the screen when it landed inside one', () => {
		const field = document.createElement('textarea');
		const wrapper = document.createElement('label');
		wrapper.append(field);
		document.body.append(wrapper);
		expect(forTheScreen(field)).toBe(false);
		wrapper.remove();
	});
});

describe('what goes in the box', () => {
	it('fills an empty box', () => {
		expect(intoBox('', 'https://example.test/one')).toBe('https://example.test/one');
	});

	it('keeps what is already there and adds a line', () => {
		expect(intoBox('https://example.test/one', 'https://example.test/two')).toBe(
			'https://example.test/one\nhttps://example.test/two'
		);
	});
});

describe('the link in a share from another app', () => {
	const shared = (given: Record<string, string>) => sharedLink(new URLSearchParams(given));

	it('is the address, where the app sends one', () => {
		expect(
			shared({ url: 'https://example.test/one?a=1&b=2', text: 'https://example.test/two' })
		).toBe('https://example.test/one?a=1&b=2');
	});

	it('is found in the words around it, less what closes the sentence', () => {
		expect(shared({ title: 'A clip', text: 'Look at this: https://example.test/clip/1.' })).toBe(
			'https://example.test/clip/1'
		);
		expect(shared({ url: '', text: '', title: 'https://example.test/three' })).toBe(
			'https://example.test/three'
		);
	});

	it('is nothing where no web address was sent', () => {
		expect(
			shared({ url: 'ftp://example.test/one', text: 'remind me about the camera' })
		).toBeNull();
		expect(shared({})).toBeNull();
	});
});
