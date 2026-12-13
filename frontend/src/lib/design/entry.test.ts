/* What a shared component says about itself: the anchor its specimen wears on the DESIGN GALLERY,
 * and the one spelling of what it is built on. */

import { describe, expect, it } from 'vitest';

import { BASIS_PART, CATEGORIES, specimenId } from './entry';

describe('a design entry', () => {
	it("anchors a specimen at the component's name, lower-cased", () => {
		expect(specimenId('ContextMenu')).toBe('contextmenu');
	});

	it('lists the reference in its reading order', () => {
		expect(CATEGORIES).toEqual(['primitive', 'control', 'surface', 'composition', 'shell']);
	});

	it.each([
		'bits-ui:Dialog',
		'site:<button>',
		'site:<input type=range>',
		'composes:Button,Tooltip',
		'own'
	])('takes %s as a basis part', (part) => {
		expect(BASIS_PART.test(part)).toBe(true);
	});

	it.each(['bits-ui:dialog', 'site:button', 'composes:Button, Tooltip', 'Own', ''])(
		'refuses %s',
		(part) => {
			expect(BASIS_PART.test(part)).toBe(false);
		}
	);
});
