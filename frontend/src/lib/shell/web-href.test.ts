import { describe, expect, it } from 'vitest';
import { webHref } from './web-href';

describe('webHref', () => {
	it.each(['https://example.com/a', 'http://example.com', 'HTTPS://example.com'])(
		'keeps the web address %s',
		(address) => expect(webHref(address)).toBe(address)
	);

	it.each([
		'javascript:void(0)',
		'search-ms:query=x',
		'ms-word:ofe|u|https://example.com/a.docx',
		'file:///c:/a.exe',
		'//example.com/a',
		'data:text/html,x',
		'',
		null,
		undefined
	])('links nothing for %s', (address) => expect(webHref(address)).toBeUndefined());
});
