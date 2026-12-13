/** What the accessible-names gate refuses, driven with markup written for the purpose.
 *
 * `scripts/check_accessible_names.js` holds every press to a name and every focus to a role.
 */

import { describe, expect, it } from 'vitest';

import { accessibleNameFaultsIn } from '../../../scripts/lib/accessible-names.js';

const unnamed = (code: string) =>
	accessibleNameFaultsIn(code).unnamed.map((one: { what: string }) => one.what);
const roleless = (code: string) =>
	accessibleNameFaultsIn(code).roleless.map((one: { what: string }) => one.what);

describe('a press holding only a picture', () => {
	it('is refused with no name', () => {
		expect(
			unnamed(
				'<Pressable onclick={go}>\n\t<img src={url} alt="" />\n\t<canvas></canvas>\n</Pressable>'
			)
		).toEqual(['a Pressable holding img, canvas and no name']);
		expect(unnamed('<button onclick={go}><Icon name="close" /></button>')).toEqual([
			'a button holding Icon and no name'
		]);
		expect(unnamed('<a href="/x"><img src="a.png" alt="" /></a>')).toEqual([
			'a link holding img and no name'
		]);
		expect(unnamed('<div role="button" tabindex="0" onclick={go}><svg></svg></div>')).toEqual([
			'a div holding svg and no name'
		]);
	});

	it('is refused when it holds nothing at all', () => {
		expect(unnamed('<button type="button" onclick={go}></button>')).toEqual([
			'a button holding nothing and no name'
		]);
	});

	it('passes with a name, a label on its picture, words, or hidden from the reader', () => {
		expect(
			unnamed('<Pressable aria-label="Cell {number}"><img src={u} alt="" /></Pressable>')
		).toEqual([]);
		expect(unnamed('<button aria-labelledby="t"><Icon name="x" /></button>')).toEqual([]);
		expect(unnamed('<button><Icon name="x" label="Show password" /></button>')).toEqual([]);
		expect(unnamed('<a href="/x"><img src="a.png" alt="A photo" /></a>')).toEqual([]);
		expect(unnamed('<button>{label}</button>')).toEqual([]);
		expect(unnamed('<button>Save <Icon name="save" /></button>')).toEqual([]);
		expect(unnamed('<button aria-hidden="true" tabindex="-1"><Icon name="x" /></button>')).toEqual(
			[]
		);
		expect(unnamed('<Pressable {...rest}><img src={u} alt="" /></Pressable>')).toEqual([]);
	});

	it('reads a component inside as possible words, and an anchor with no href as no press', () => {
		expect(unnamed('<Pressable onclick={go}><Checkbox state="on" /></Pressable>')).toEqual([]);
		expect(unnamed('<a id="top"></a>')).toEqual([]);
	});

	it('reads past a nested press of the same kind to its own close', () => {
		expect(
			unnamed(
				'<button>\n\t<button aria-label="Inner"><Icon name="x" /></button>\n\tWords\n</button>'
			)
		).toEqual([]);
	});

	it('does not read a script block as markup', () => {
		expect(unnamed('<script>\n\tconst x = a <button;\n</script>\n<p>Hi</p>')).toEqual([]);
	});
});

describe('a focus with no role', () => {
	it('is refused on a plain element with a tabindex and a click', () => {
		expect(roleless('<div class="row" tabindex={0} onclick={pressed}>x</div>')).toEqual([
			'a <div> with a tabindex and a click and no role'
		]);
		expect(roleless('<span tabindex="0" {onclick}>x</span>')).toEqual([
			'a <span> with a tabindex and a click and no role'
		]);
	});

	it('passes with a role, on a control of its own, or without both halves', () => {
		expect(roleless('<div role="group" tabindex="0" onclick={go}>x</div>')).toEqual([]);
		expect(
			roleless('<div role={on ? "group" : undefined} tabindex="0" onclick={go}>x</div>')
		).toEqual([]);
		expect(roleless('<button tabindex="-1" onclick={go}>x</button>')).toEqual([]);
		expect(roleless('<div onclick={go}>x</div>')).toEqual([]);
		expect(roleless('<div tabindex="-1">x</div>')).toEqual([]);
	});
});

describe('the count of presses read', () => {
	it('counts every press, named or not', () => {
		expect(
			accessibleNameFaultsIn('<button>A</button><a href="/b">B</a><Pressable>C</Pressable>').presses
		).toBe(3);
	});
});
