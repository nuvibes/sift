import { describe, expect, it } from 'vitest';
import { inviteLink } from './invite-link';

describe('an invite link', () => {
	it('uses the public address over https, with the token in the fragment', () => {
		expect(inviteLink('tok', 'sift.example.com', 'http://192.168.1.5:5171')).toEqual({
			link: 'https://sift.example.com/invite#tok',
			homeOnly: false
		});
	});

	it('falls back to this page, and says it only opens on this network', () => {
		for (const unset of ['', '  ', undefined, null, 5]) {
			expect(inviteLink('tok', unset, 'http://192.168.1.5:5171')).toEqual({
				link: 'http://192.168.1.5:5171/invite#tok',
				homeOnly: true
			});
		}
	});
});
