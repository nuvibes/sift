import { untrack } from 'svelte';

interface Step {
	ids: ReadonlySet<string>;
	anchor: string | null;
	base: ReadonlySet<string>;
	beyond: boolean;
}

const STEPS_KEPT = 50;

export class Selection {
	#ids = $state(new Set<string>());
	#anchor: string | null = null;
	#base: ReadonlySet<string> = new Set();

	#run: 'pick' | 'unpick' | null = null;

	#beyondScreen = $state(false);

	#undo: Step[] = [];
	#redo: Step[] = [];

	get ids(): ReadonlySet<string> {
		return this.#ids;
	}

	get canUndo(): boolean {
		return this.#undo.length > 0;
	}

	get canRedo(): boolean {
		return this.#redo.length > 0;
	}

	#snapshot(): Step {
		return untrack(() => ({
			ids: new Set(this.#ids),
			anchor: this.#anchor,
			base: new Set(this.#base),
			beyond: this.#beyondScreen
		}));
	}

	#restore(step: Step): void {
		this.#ids = new Set(step.ids);
		this.#anchor = step.anchor;
		this.#base = new Set(step.base);
		this.#beyondScreen = step.beyond;
	}

	#step(): void {
		this.#undo.push(this.#snapshot());
		if (this.#undo.length > STEPS_KEPT) this.#undo.shift();
		this.#redo = [];
	}

	undo(): boolean {
		const step = this.#undo.pop();
		if (!step) return false;
		this.#redo.push(this.#snapshot());
		this.#restore(step);
		return true;
	}

	redo(): boolean {
		const step = this.#redo.pop();
		if (!step) return false;
		this.#undo.push(this.#snapshot());
		this.#restore(step);
		return true;
	}

	forgetSteps(): void {
		this.#undo = [];
		this.#redo = [];
	}

	get count(): number {
		return this.#ids.size;
	}

	get isEmpty(): boolean {
		return this.#ids.size === 0;
	}

	has(id: string): boolean {
		return this.#ids.has(id);
	}

	get beyondScreen(): boolean {
		return this.#beyondScreen;
	}

	ordered(items: readonly string[]): string[] {
		if (this.#beyondScreen) return [...this.#ids];
		const shown = items.filter((id) => this.#ids.has(id));
		if (shown.length === this.#ids.size) return shown;
		const seen = new Set(shown);
		return [...shown, ...[...this.#ids].filter((id) => !seen.has(id))];
	}

	asPicked(ids: readonly string[]): string[] {
		const wanted = new Set(ids);
		const picked = [...this.#ids].filter((id) => wanted.has(id));
		return picked.length === wanted.size ? picked : [...ids];
	}

	clear(): void {
		this.#step();
		this.#ids = new Set();
		this.#anchor = null;
		this.#base = new Set();
		this.#beyondScreen = false;
	}

	only(id: string): void {
		this.#step();
		this.#ids = new Set([id]);
		this.#anchor = id;
		this.#base = new Set();
		this.#beyondScreen = false;
	}

	beginRun(id: string): void {
		this.#run = this.#ids.has(id) ? 'unpick' : 'pick';
		this.#anchor = id;
		this.#base = new Set(this.#ids);
	}

	endRun(): void {
		this.#run = null;
	}

	toggle(id: string): void {
		this.#step();
		const next = new Set(this.#ids);
		if (next.has(id)) {
			next.delete(id);
		} else {
			next.add(id);
		}
		this.#ids = next;
		this.#anchor = id;
		this.#base = new Set(next);
		this.#beyondScreen = false;
	}

	extendTo(id: string, items: readonly string[]): void {
		const from = this.#anchor === null ? -1 : items.indexOf(this.#anchor);
		const to = items.indexOf(id);

		if (to === -1) return;
		if (from === -1) {
			this.only(id);
			return;
		}

		this.#step();
		const [start, end] = from <= to ? [from, to] : [to, from];
		const next = new Set(this.#base);
		for (const between of items.slice(start, end + 1)) {
			if (this.#run === 'unpick') next.delete(between);
			else next.add(between);
		}
		this.#ids = next;
		this.#beyondScreen = false;
	}

	pick(id: string, event: { shiftKey: boolean }, items: readonly string[]): void {
		if (event.shiftKey) {
			this.extendTo(id, items);
			return;
		}
		this.toggle(id);
	}

	toggleAll(items: readonly string[]): void {
		if (items.length > 0 && items.every((id) => this.#ids.has(id))) {
			this.clear();
			return;
		}
		this.#step();
		this.#ids = new Set(items);
		this.#anchor = items.at(-1) ?? null;
		this.#base = new Set(items);
		this.#beyondScreen = false;
	}

	pickWholeQuery(items: readonly string[]): void {
		this.#step();
		this.#ids = new Set(items);
		this.#anchor = null;
		this.#base = new Set(items);
		this.#beyondScreen = true;
	}

	hold(ids: readonly string[]): void {
		this.#ids = new Set(ids);
		this.#base = new Set(ids);
		this.#beyondScreen = false;
		this.#run = null;
	}

	retain(items: readonly string[]): void {
		if (this.#beyondScreen) return;
		const present = new Set(items);
		const next = new Set([...this.#ids].filter((id) => present.has(id)));
		if (next.size !== this.#ids.size) {
			this.#ids = next;
			this.forgetSteps();
		}
		this.#base = new Set([...this.#base].filter((id) => present.has(id)));
		if (this.#anchor !== null && !present.has(this.#anchor)) this.#anchor = null;
	}
}
