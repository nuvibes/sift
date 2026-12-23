/* The rows whose press says what the things should become, or which boxes to ask. */
import { expect, it, vi } from 'vitest';
import { entityVerbs } from './verbs';

type Context = Parameters<typeof entityVerbs>[0];

function press(id: string, context: Partial<Context>) {
	const verb = entityVerbs({ isAdmin: true, handlers: {}, ...context }).find(
		(one) => one.id === id
	);
	verb?.run?.(['p1', 'p2']);
	return verb?.label;
}

it('Auto-enrich asks the boxes Settings chose where none are known here', () => {
	const enrich = vi.fn();

	press('auto-enrich', { handlers: { enrich } });

	expect(enrich.mock.calls).toEqual([[['p1', 'p2']]]);
});

it.each([
	[false, "Don't enrich", true],
	[true, 'Allow enrichment', false]
])('keeping local asks for the other answer, given %s', (keptLocal, label, asked) => {
	const keepLocal = vi.fn();

	expect(press('keep-local', { keptLocal, handlers: { keepLocal } })).toBe(label);

	expect(keepLocal.mock.calls).toEqual([[['p1', 'p2'], asked]]);
	expect(press('keep-local', { isAdmin: false, handlers: { keepLocal } })).toBeUndefined();
});

it.each([
	[false, 'Hide', true],
	[true, 'Unhide', false]
])('hiding asks for the other answer, for a guest too, given %s', (showingHidden, label, asked) => {
	const hide = vi.fn();

	expect(press('hide', { isAdmin: false, showingHidden, handlers: { hide } })).toBe(label);

	expect(hide.mock.calls).toEqual([[['p1', 'p2'], asked]]);
});
