/** What the greyed-control reader counts, and the ways a control answers for itself.
 *
 * `scripts/check_tips.js` holds every component to `scripts/lib/tips.js`: a greyed control says why
 * in a Hint, or its code names the press it is waiting on.
 */

import { describe, expect, it } from 'vitest';

import { greyedWithoutAHint, greys, sayTheirWhy } from '../../../scripts/lib/tips.js';

const counted = (markup: string, saying?: Set<string>) => greyedWithoutAHint(markup, saying).length;

describe('a greyed control', () => {
	it('is counted without a Hint and not inside one', () => {
		const button = '<Button disabled={!name.trim()}>Save</Button>';
		expect(counted(button)).toBe(1);
		expect(counted(`<Hint heading="Save" sentence={why}>${button}</Hint>`)).toBe(0);
	});

	it('is one whose own attribute says so, never one handing `disabled` to something else', () => {
		expect(greys('<LabelledRow inert={disabled} name={rowName}>')).toBe(false);
		expect(greys('<div class:off={disabled}>')).toBe(false);
		expect(greys('<Button {disabled}>')).toBe(true);
		expect(greys('<Button disabled>')).toBe(true);
		expect(greys('<Button disabled={false}>')).toBe(false);
		expect(greys('<Button aria-label="disabled now">')).toBe(false);
	});
});

describe('a press in flight', () => {
	it('is named, or is the spinner of the button itself', () => {
		expect(counted('<Button disabled={momentary(saving)}>Cancel</Button>')).toBe(0);
		expect(counted("<Button disabled={momentary(saving !== '')}>Use it</Button>")).toBe(0);
		expect(counted('<Button {busy} disabled={busy}>Save</Button>')).toBe(0);
		expect(counted('<Button busy={saving || loading} disabled={saving}>Save</Button>')).toBe(0);
		expect(counted('<Button disabled={saving}>Cancel</Button>')).toBe(1);
	});

	it('does not cover a reason beside it', () => {
		expect(counted('<Button disabled={momentary(saving) || !name}>Save</Button>')).toBe(1);
		expect(counted('<Button {busy} disabled={busy || !name}>Save</Button>')).toBe(1);
	});

	it('is not a name for something the person has not done, or nothing to act on', () => {
		expect(counted('<Button disabled={momentary(!name)}>Save</Button>')).toBe(1);
		expect(counted('<Button disabled={momentary(busy || !name)}>Save</Button>')).toBe(1);
		expect(counted('<Button disabled={momentary(chosen.length === 0)}>Save</Button>')).toBe(1);
		expect(counted("<Button disabled={momentary(name === '')}>Save</Button>")).toBe(1);
	});
});

describe('a reason given somewhere else', () => {
	it('is the caller of a control that only hands its own prop on', () => {
		expect(counted('<Button disabled={disabled || busy} {busy}>Save</Button>')).toBe(0);
		expect(counted('<Button disabled={disabled || empty}>Save</Button>')).toBe(1);
	});

	it('is the Hint a component draws from the `why` it takes', () => {
		const props = '<script lang="ts">let { why }: Props = $props();</script>';
		const saying = sayTheirWhy(
			new Map([
				['Row', `${props}<Hint heading={act} sentence={why}><Button /></Hint>`],
				['Line', `${props}<Row {why} />`],
				['Mute', `${props}<Button title={why} />`]
			])
		);
		expect([...saying].sort()).toEqual(['Line', 'Row']);
		expect(counted('<Row disabled={!on} why={reason} />', saying)).toBe(0);
		expect(counted('<Row disabled={!on} />', saying)).toBe(1);
		expect(counted('<Mute disabled={!on} why={reason} />', saying)).toBe(1);
	});

	it('is the Hint on the trigger of a menu, greyed by the same thing', () => {
		const door = (inside: string) =>
			`<MenuButton disabled={!choosable}>{#snippet trigger({ props })}${inside}{/snippet}</MenuButton>`;
		const trigger = '<Button {...props} disabled={!choosable} />';
		expect(counted(door(`<Hint heading="Quality" sentence={why}>${trigger}</Hint>`))).toBe(0);
		expect(counted(door(trigger))).toBe(2);
		expect(counted(door('<Hint heading="Quality"><Button /></Hint>'))).toBe(1);
	});
});
