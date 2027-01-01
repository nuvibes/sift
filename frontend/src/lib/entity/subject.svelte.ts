import { isMissing } from '$lib/api/client';
import { reloadOnLibraryChange } from '$lib/library/changes.svelte';

export class EntitySubject<T extends { id: string }> {
	#fetch: (id: string) => Promise<T>;

	#value = $state<T | null>(null);

	get value(): T | null {
		return this.#value;
	}

	set value(next: T | null) {
		if (next !== null && this.#asked !== null && next.id !== this.#asked) return;
		this.#value = next;
	}

	amend(id: string, part: Partial<T>): void {
		if (this.#value?.id === id) this.#value = { ...this.#value, ...part };
	}

	#asked: string | null = null;

	settling = $state(true);

	unreadable = $state(false);
	failure = $state<unknown>(null);

	#wanted = 0;

	#shown: string | null = null;

	constructor(fetch: (id: string) => Promise<T>) {
		this.#fetch = fetch;
	}

	follow(id: () => string): void {
		$effect(() => {
			void this.load(id());
		});
		reloadOnLibraryChange(() => this.load(id()));
	}

	async load(id: string): Promise<void> {
		this.#asked = id || null;
		if (!id) {
			this.#value = null;
			this.#shown = null;
			this.settling = false;
			return;
		}
		const mine = ++this.#wanted;
		if (id !== this.#shown) {
			this.#value = null;
			this.#shown = null;
			this.settling = true;
		}
		try {
			const found = await this.#fetch(id);
			if (mine !== this.#wanted) return;
			this.#value = found;
			this.#shown = id;
			this.unreadable = false;
		} catch (error) {
			if (mine !== this.#wanted) return;
			this.#value = null;
			this.#shown = null;
			[this.unreadable, this.failure] = [!isMissing(error), error];
		} finally {
			if (mine === this.#wanted) this.settling = false;
		}
	}
}

const primed = new Map<string, { id: string; answer: Promise<unknown> }>();

export function prime<T>(kind: string, id: string, answer: Promise<T>): Promise<T> {
	primed.set(kind, { id, answer });
	return answer;
}

export function primedOr<T>(kind: string, id: string, ask: () => Promise<T>): Promise<T> {
	const held = primed.get(kind);
	if (held?.id !== id) return ask();
	primed.delete(kind);
	return held.answer as Promise<T>;
}

export function readingAbout<T>(
	subject: () => string,
	ask: (id: string) => Promise<T>,
	nothing: T,
	also: () => unknown = () => undefined
): { readonly value: T } {
	let held = $state<T>(nothing);
	let about: string | null = null;

	$effect(() => {
		const wanted = subject();
		also();
		if (wanted !== about) {
			held = nothing;
			about = null;
		}
		void ask(wanted)
			.then((found) => {
				if (wanted !== subject()) return;
				held = found;
				about = wanted;
			})
			.catch(() => {});
	});

	return {
		get value() {
			return held;
		}
	};
}
