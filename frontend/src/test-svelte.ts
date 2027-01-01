/* What a test gets when it imports 'svelte' (see `vite.config.ts`): the library itself, and a list of
 * what is mounted. The list is the process's, since a test may load its modules afresh. */
import { mount as put, unmount as take } from 'svelte';

export * from 'svelte';

const KEPT = Symbol.for('mounted by this test file');
const held = globalThis as unknown as Record<symbol, Map<object, () => unknown> | undefined>;
const onThePage = (held[KEPT] ??= new Map());

export const mount: typeof put = (component, options) => {
	const made = put(component, options);
	onThePage.set(made, () => take(made, { outro: false }));
	return made;
};

export const unmount: typeof take = (made, options) => {
	onThePage.delete(made);
	return take(made, options);
};

/** Take off everything still mounted. */
export function clearThePage(): void {
	for (const takeOff of onThePage.values()) takeOff();
	onThePage.clear();
}
